"""REST API: auth, profile, commerce, and the streaming endpoints used by the Genie web app."""
import asyncio
import json
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import agent, auth, commerce, guardrails, seed
from .db import Session, User

router = APIRouter(prefix="/api")
CITY_ALIASES = {"bangalore": "bengaluru", "new delhi": "delhi", "bombay": "mumbai", "madras": "chennai"}


class Profile(BaseModel):
    name: str = Field("", max_length=80)
    address: str = Field("", max_length=200)
    city: str = "Hyderabad"
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: int = Field(500, ge=0, le=100000)
    lat: float | None = None
    lng: float | None = None


class Signup(Profile):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)


class Login(BaseModel):
    email: str
    password: str = Field(max_length=128)


class CartItemIn(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False


class PlaceIn(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


def bearer(authorization: str = Header("")) -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Missing bearer token.")
    return token


def current_user(token: str = Depends(bearer)) -> User:
    user = auth.user_for_token(token)
    if user is None:
        raise HTTPException(401, "Invalid or expired token.")
    return user


def _profile_fields(p: Profile) -> dict:
    cities = seed.city_locations()
    wanted = CITY_ALIASES.get(p.city.strip().lower(), p.city.strip().lower())
    city = next((c for c in cities if CITY_ALIASES.get(c.lower(), c.lower()) == wanted), None)
    if city is None:
        raise HTTPException(400, f"We deliver only in: {', '.join(sorted(cities))}.")
    lat, lng = (p.lat, p.lng) if p.lat is not None and p.lng is not None else cities[city]
    return {"name": p.name, "address": p.address or f"Central {city}", "city": city, "lat": lat, "lng": lng,
            "diet": p.diet, "allergens": sorted(guardrails.normalize_allergens(p.allergens)), "budget": p.budget}


def _create_user(email: str, password: str, profile: Profile) -> str:
    user = User(email=email.lower(), password_hash=auth.hash_password(password), **_profile_fields(profile))
    try:
        with Session.begin() as db:
            db.add(user)
    except IntegrityError:
        raise HTTPException(409, "That email is already registered.") from None
    return auth.issue_token(user.id)


def _public(u: User) -> dict:
    return {k: getattr(u, k) for k in ("email", "name", "address", "city", "diet", "allergens", "budget", "lat", "lng")}


@router.post("/auth/signup")
def signup(body: Signup):
    return {"token": _create_user(body.email, body.password, body)}


@router.post("/auth/login")
def login(body: Login):
    with Session() as db:
        user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not auth.check_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return {"token": auth.issue_token(user.id)}


@router.post("/eval/token")
def eval_token(body: Profile):
    """Required by the grading contract: a fresh user with the given profile."""
    email = f"eval-{secrets.token_hex(8)}@twiggy.test"
    return {"token": _create_user(email, secrets.token_urlsafe(24), body)}


@router.get("/eval/dishes")
def eval_dishes(ids: str = "", user: User = Depends(current_user)):
    """Raw dish facts so the eval script can check results without trusting the agent."""
    return commerce.dish_facts(user.id, [i for i in ids.split(",") if i][:50])


@router.get("/cities")
def cities():
    return sorted(seed.city_locations())


@router.get("/profile")
def get_profile(user: User = Depends(current_user)):
    return _public(user)


@router.put("/profile")
def put_profile(body: Profile, user: User = Depends(current_user)):
    fields = _profile_fields(body)
    with Session.begin() as db:
        row = db.get(User, user.id)
        for key, value in fields.items():
            setattr(row, key, value)
    return _public(row)


def _commerce(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (commerce.CommerceError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/restaurants")
def restaurants(q: str | None = None, cuisine: str | None = None, veg: bool = False, max_price: int | None = None,
                min_rating: float | None = None, max_eta: int | None = None, user: User = Depends(current_user)):
    return _commerce(commerce.search, user.id, q, cuisine, veg, max_price, min_rating, max_eta, limit=20)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(current_user)):
    return _commerce(commerce.menu, user.id, restaurant_id)


@router.get("/cart")
def cart(user: User = Depends(current_user)):
    return _commerce(commerce.view_cart, user.id)


@router.post("/cart/items")
def cart_item(body: CartItemIn, user: User = Depends(current_user)):
    return _commerce(commerce.add_to_cart, user.id, **body.model_dump())


@router.post("/orders/preview")
def preview(user: User = Depends(current_user)):
    return _commerce(commerce.preview_order, user.id)


@router.post("/orders")
def place(body: PlaceIn, user: User = Depends(current_user)):
    return _commerce(commerce.place_order, user.id, body.confirmation_id, body.confirm_high_value)


@router.get("/orders")
def orders(user: User = Depends(current_user)):
    return commerce.list_orders(user.id)


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/orders/stream")
async def order_stream(user: User = Depends(current_user)):
    """Server-Sent Events: push a message whenever one of this user's orders changes status."""
    async def events():
        seen: dict[str, str] | None = None
        while True:
            current = await asyncio.to_thread(commerce.list_orders, user.id, 5)
            for order in current:
                if seen is not None and seen.get(order.order_id) != order.status:
                    yield _sse(order.model_dump())
            seen = {o.order_id: o.status for o in current}
            yield ": keep-alive\n\n"
            await asyncio.sleep(3)

    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/orders/{order_id}")
def order(order_id: str, user: User = Depends(current_user)):
    return _commerce(commerce.track_order, user.id, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user)):
    return _commerce(commerce.cancel_order, user.id, order_id)


@router.post("/chat")
async def chat(body: Message, token: str = Depends(bearer), user: User = Depends(current_user)):
    async def events():
        try:
            async for event in agent.chat(user, token, body.text):
                yield _sse(event)
        except Exception:
            import logging
            logging.exception("chat failed")
            yield _sse({"type": "text", "text": "Something went wrong. Please try again."})

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@router.post("/chat/reset")
def reset(user: User = Depends(current_user)):
    agent.reset(user.id)
    return {"ok": True}
