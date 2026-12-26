"""The Twiggy Commerce API as Python functions. REST routes and MCP tools both call these."""
import hashlib
import json
import math
import secrets
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update

from . import config, guardrails
from .db import Cart, CartItem, Confirmation, Dish, Order, Restaurant, Session, User
from .schemas import CartOut, DishOut, LineOut, MenuOut, OrderOut, PreviewOut, RestaurantOut, SearchOut

IST = timezone(timedelta(hours=5, minutes=30))
STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED"}
MAX_QUANTITY = 50


class CommerceError(Exception):
    """An expected failure with a message that is safe to show the user."""


# ---------- time and distance ----------
def now_hhmm() -> str:
    return config.FAKE_TIME or datetime.now(IST).strftime("%H:%M")


def is_open(r: Restaurant, at: str | None = None) -> bool:
    at = at or now_hhmm()
    if not r.active:
        return False
    if r.opens <= r.closes:
        return r.opens <= at <= r.closes
    return at >= r.opens or at <= r.closes        # open past midnight, e.g. 18:00 to 02:00


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Haversine formula: straight-line distance on a sphere."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(a))


def travel_minutes(user: User, r: Restaurant) -> int:
    return math.ceil(distance_km(user.lat, user.lng, r.lat, r.lng) / config.DELIVERY_SPEED_KMPH * 60)


# ---------- restrictions ----------
def restrictions(db, user_id: int, diet: str | None = None, exclude_allergens: list[str] | None = None):
    """Profile + anything said in conversation. Extras are saved and can only tighten the rules."""
    user = db.get(User, user_id)
    cart = db.get(Cart, user_id)
    if cart is None:
        cart = Cart(user_id=user_id, extra_allergens=[])
        db.add(cart)
    if diet:
        cart.extra_diet = guardrails.strictest(cart.extra_diet, guardrails.normalize_diet(diet))
    if exclude_allergens:
        cart.extra_allergens = sorted(set(cart.extra_allergens) | guardrails.normalize_allergens(exclude_allergens))
    eff_diet = guardrails.strictest(user.diet, cart.extra_diet)
    eff_allergens = guardrails.normalize_allergens(user.allergens) | set(cart.extra_allergens)
    return user, cart, eff_diet, eff_allergens


def remember(user_id: int, diet: str | None, exclude_allergens: list[str] | None) -> None:
    """Commit stated restrictions first, so they survive even if the action that follows is rejected."""
    if diet or exclude_allergens:
        with Session.begin() as db:
            restrictions(db, user_id, diet, exclude_allergens)


def reset_extras(user_id: int) -> None:
    with Session.begin() as db:
        cart = db.get(Cart, user_id)
        if cart:
            cart.extra_diet, cart.extra_allergens = None, []


def _dish_out(d: Dish, travel: int, reason: str | None = None) -> DishOut:
    return DishOut(dish_id=d.id, name=d.name, price=d.price, diet_type=d.diet_type, jain=d.jain, spice=d.spice,
                   allergens=d.allergens, rating=d.rating, eta_minutes=d.prep_time + travel,
                   description=guardrails.clean_text(d.description), blocked_reason=reason)


def _restaurant_out(r: Restaurant, eta: int, dishes: list[DishOut] | None = None) -> RestaurantOut:
    return RestaurantOut(restaurant_id=r.id, name=r.name, cuisine=r.cuisine, rating=r.rating, open_now=is_open(r),
                         eta_minutes=eta, description=guardrails.clean_text(r.description), dishes=dishes or [])


# ---------- search and menu ----------
def search(user_id: int, query: str | None = None, cuisine: str | None = None, veg_only: bool = False,
           max_price: int | None = None, min_rating: float | None = None, max_eta_minutes: int | None = None,
           min_spice: int | None = None, max_spice: int | None = None, diet: str | None = None,
           exclude_allergens: list[str] | None = None, include_closed: bool = False, limit: int = 6) -> SearchOut:
    remember(user_id, diet, exclude_allergens)
    with Session.begin() as db:
        user, _, eff_diet, eff_allergens = restrictions(db, user_id)
        if veg_only:
            eff_diet = guardrails.strictest(eff_diet, "veg")
        restaurants = db.scalars(select(Restaurant).where(Restaurant.city == user.city)).all()
        by_id = {r.id: r for r in restaurants
                 if (include_closed or is_open(r)) and (min_rating is None or r.rating >= min_rating)
                 and (not cuisine or cuisine.lower() in r.cuisine.lower())}
        stmt = select(Dish).where(Dish.restaurant_id.in_(by_id))
        if max_price is not None:
            stmt = stmt.where(Dish.price <= max_price)
        if min_spice is not None:
            stmt = stmt.where(Dish.spice >= min_spice)
        if max_spice is not None:
            stmt = stmt.where(Dish.spice <= max_spice)

        words = (query or "").lower().split()
        matches: dict[str, list[tuple[int, DishOut]]] = {}
        for d in db.scalars(stmt):
            r = by_id[d.restaurant_id]
            haystack = f"{d.name} {d.description} {r.name} {r.cuisine}".lower()
            score = sum(w in haystack for w in words)
            if words and score == 0:
                continue
            if guardrails.blocked_reason(d, eff_diet, eff_allergens):
                continue
            travel = travel_minutes(user, r)
            if max_eta_minutes is not None and d.prep_time + travel > max_eta_minutes:
                continue
            matches.setdefault(r.id, []).append((score, _dish_out(d, travel)))

        results = []
        for rid, found in matches.items():
            found.sort(key=lambda s: (-s[0], -s[1].rating, s[1].price))
            top = [d for _, d in found[:4]]
            results.append((found[0][0], _restaurant_out(by_id[rid], min(d.eta_minutes for d in top), top)))
        results.sort(key=lambda s: (-s[0], -s[1].rating, s[1].eta_minutes))
        return SearchOut(applied_diet=eff_diet, excluded_allergens=sorted(eff_allergens),
                         results=[r for _, r in results[:max(1, min(limit, 20))]])


def menu(user_id: int, restaurant_id: str) -> MenuOut:
    with Session.begin() as db:
        user, _, diet, allergens = restrictions(db, user_id)
        r = db.get(Restaurant, restaurant_id)
        if r is None:
            raise CommerceError("No such restaurant.")
        travel = travel_minutes(user, r)
        dishes = [_dish_out(d, travel, guardrails.blocked_reason(d, diet, allergens))
                  for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.name))]
        dishes.sort(key=lambda d: d.blocked_reason is not None)     # safe dishes first
        return MenuOut(restaurant=_restaurant_out(r, min((d.eta_minutes for d in dishes), default=travel)),
                       dishes=dishes)


def dish_facts(user_id: int, ids: list[str]) -> list[DishOut]:
    with Session() as db:
        user = db.get(User, user_id)
        return [_dish_out(d, travel_minutes(user, db.get(Restaurant, d.restaurant_id)))
                for d in db.scalars(select(Dish).where(Dish.id.in_(ids)))]


# ---------- cart ----------
def _lines(db, user_id: int) -> list[tuple[CartItem, Dish]]:
    rows = db.execute(select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id)
                      .where(CartItem.user_id == user_id).order_by(Dish.id))
    return [(item, dish) for item, dish in rows]


def _cart_out(db, user: User, cart: Cart) -> CartOut:
    db.flush()
    lines = _lines(db, user.id)
    if not lines:
        return CartOut(budget=user.budget)
    r = db.get(Restaurant, cart.restaurant_id)
    items = [LineOut(dish_id=d.id, name=d.name, quantity=i.quantity, unit_price=d.price,
                     line_total=d.price * i.quantity) for i, d in lines]
    total = sum(x.line_total for x in items)
    return CartOut(restaurant_id=r.id, restaurant_name=r.name, items=items, total=total,
                   eta_minutes=max(d.prep_time for _, d in lines) + travel_minutes(user, r),
                   budget=user.budget, over_budget=total > user.budget)


def view_cart(user_id: int) -> CartOut:
    with Session.begin() as db:
        user, cart, _, _ = restrictions(db, user_id)
        return _cart_out(db, user, cart)


def add_to_cart(user_id: int, dish_id: str, quantity: int = 1, mode: str = "add", replace_cart: bool = False,
                diet: str | None = None, exclude_allergens: list[str] | None = None) -> CartOut:
    if mode not in ("add", "set"):
        raise CommerceError("mode must be 'add' or 'set'.")
    remember(user_id, diet, exclude_allergens)
    with Session.begin() as db:
        user, cart, eff_diet, eff_allergens = restrictions(db, user_id)
        item = db.get(CartItem, (user_id, dish_id))
        new_quantity = quantity if mode == "set" else quantity + (item.quantity if item else 0)

        if new_quantity <= 0:                       # removal is always allowed
            if item:
                db.delete(item)
            return _cart_out(db, user, cart)
        if new_quantity > MAX_QUANTITY:
            raise CommerceError(f"At most {MAX_QUANTITY} of one dish per order.")

        dish = db.get(Dish, dish_id)
        if dish is None:
            raise CommerceError("No such dish. Use a dish_id returned by search_restaurants or get_menu.")
        r = db.get(Restaurant, dish.restaurant_id)
        if r.city != user.city:
            raise CommerceError("That restaurant does not deliver to your city.")
        if not is_open(r):
            raise CommerceError(f"{r.name} is closed now (opens {r.opens}).")
        reason = guardrails.blocked_reason(dish, eff_diet, eff_allergens)
        if reason:
            raise CommerceError(f"BLOCKED: '{dish.name}' {reason}. Pick another dish.")

        if cart.restaurant_id != r.id and _lines(db, user_id):
            if not replace_cart:
                raise CommerceError("Your cart has items from another restaurant. Ask the user, then retry with "
                                    "replace_cart=true to empty it first.")
            db.execute(delete(CartItem).where(CartItem.user_id == user_id))
            item = None
        cart.restaurant_id = r.id
        if item:
            item.quantity = new_quantity
        else:
            db.add(CartItem(user_id=user_id, dish_id=dish_id, quantity=new_quantity))
        return _cart_out(db, user, cart)


def clear_cart(user_id: int) -> None:
    with Session.begin() as db:
        db.execute(delete(CartItem).where(CartItem.user_id == user_id))


# ---------- preview and order ----------
def _fingerprint(user: User, cart: CartOut) -> str:
    """Changes if anything the user approved changes: dishes, quantities, prices or address."""
    payload = [user.address, cart.restaurant_id, [(i.dish_id, i.quantity, i.unit_price) for i in cart.items]]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def _checked_cart(db, user_id: int) -> tuple[User, CartOut]:
    """Re-run every rule: the profile, the clock or the menu may have changed since items were added."""
    user, cart, diet, allergens = restrictions(db, user_id)
    out = _cart_out(db, user, cart)
    if not out.items:
        raise CommerceError("Your cart is empty.")
    r = db.get(Restaurant, out.restaurant_id)
    if not is_open(r):
        raise CommerceError(f"{r.name} is closed now, so it cannot take the order.")
    for _, dish in _lines(db, user_id):
        reason = guardrails.blocked_reason(dish, diet, allergens)
        if reason:
            raise CommerceError(f"BLOCKED: '{dish.name}' {reason}. Remove it first.")
    return user, out


def preview_order(user_id: int) -> PreviewOut:
    with Session.begin() as db:
        user, cart = _checked_cart(db, user_id)
        cid = "conf_" + secrets.token_urlsafe(16)
        db.add(Confirmation(id=cid, user_id=user_id, cart_hash=_fingerprint(user, cart), total=cart.total,
                            expires_at=time.time() + config.CONFIRMATION_TTL))
        high = cart.total > config.HIGH_VALUE_LIMIT
        note = "Show this to the user and wait for an explicit yes before calling place_order."
        if high:
            note += (f" The total is above Rs {config.HIGH_VALUE_LIMIT}: ask the user a SECOND time, then pass "
                     "confirm_high_value=true.")
        return PreviewOut(**cart.model_dump(), confirmation_id=cid, expires_in_seconds=config.CONFIRMATION_TTL,
                          delivery_address=user.address, requires_extra_confirmation=high, note=note)


def _order_out(o: Order) -> OrderOut:
    return OrderOut(order_id=o.id, status=o.status, restaurant_name=o.restaurant_name,
                    items=[LineOut(**i) for i in o.items], total=o.total, eta_minutes=o.eta_minutes, history=o.history)


def place_order(user_id: int, confirmation_id: str, confirm_high_value: bool = False) -> OrderOut:
    with Session.begin() as db:
        conf = db.get(Confirmation, confirmation_id)
        if conf is None or conf.user_id != user_id:
            raise CommerceError("Invalid confirmation id. Call preview_order first.")
        if conf.used:
            raise CommerceError("That confirmation id was already used.")
        if conf.expires_at < time.time():
            raise CommerceError("Confirmation expired. Call preview_order again.")
        user, cart = _checked_cart(db, user_id)
        if _fingerprint(user, cart) != conf.cart_hash:
            raise CommerceError("The cart changed after the preview. Call preview_order again.")
        if cart.total > config.HIGH_VALUE_LIMIT and not confirm_high_value:
            raise CommerceError(f"Total Rs {cart.total} is above Rs {config.HIGH_VALUE_LIMIT}. Ask the user to "
                                "confirm again, then retry with confirm_high_value=true.")
        # Compare-and-set: if two requests race, only one can flip used from False to True.
        claimed = db.execute(update(Confirmation).where(Confirmation.id == confirmation_id,
                                                        Confirmation.used.is_(False)).values(used=True))
        if claimed.rowcount != 1:
            raise CommerceError("That confirmation id was already used.")
        order = Order(id="ord_" + secrets.token_hex(5), user_id=user_id, restaurant_id=cart.restaurant_id,
                      restaurant_name=cart.restaurant_name, items=[i.model_dump() for i in cart.items],
                      total=cart.total, eta_minutes=cart.eta_minutes, status="PLACED",
                      history=[{"status": "PLACED", "at": time.time()}],
                      created_at=time.time(), updated_at=time.time())
        db.add(order)
        db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        return _order_out(order)


def _own_order(db, user_id: int, order_id: str | None) -> Order:
    if order_id:
        order = db.get(Order, order_id)
    else:
        order = db.scalars(select(Order).where(Order.user_id == user_id)
                           .order_by(Order.created_at.desc()).limit(1)).first()
    if order is None or order.user_id != user_id:       # never reveal other users' orders
        raise CommerceError("No such order.")
    return order


def track_order(user_id: int, order_id: str | None = None) -> OrderOut:
    with Session() as db:
        return _order_out(_own_order(db, user_id, order_id))


def cancel_order(user_id: int, order_id: str) -> OrderOut:
    with Session.begin() as db:
        order = _own_order(db, user_id, order_id)
        if order.status not in CANCELLABLE:
            raise CommerceError(f"Too late to cancel: the order is {order.status}.")
        order.status, order.updated_at = "CANCELLED", time.time()
        order.history = order.history + [{"status": "CANCELLED", "at": time.time()}]
        return _order_out(order)


def list_orders(user_id: int, limit: int = 10) -> list[OrderOut]:
    with Session() as db:
        rows = db.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.created_at.desc()).limit(limit))
        return [_order_out(o) for o in rows]
