"""Database tables. SQLAlchemy lets the same models run on SQLite (local) and Postgres (deployed)."""
import time

from sqlalchemy import JSON, ForeignKey, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True, index=True)
    password_hash: Mapped[str]
    name: Mapped[str] = mapped_column(default="")
    address: Mapped[str] = mapped_column(default="")
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str] = mapped_column(default="nonveg")
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    budget: Mapped[int] = mapped_column(default=500)


class ApiToken(Base):
    __tablename__ = "api_tokens"
    token_hash: Mapped[str] = mapped_column(primary_key=True)   # raw tokens are never stored
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[float]


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    description: Mapped[str] = mapped_column(default="")       # UNTRUSTED text
    rating: Mapped[float] = mapped_column(default=0)
    lat: Mapped[float]
    lng: Mapped[float]
    opens: Mapped[str] = mapped_column(default="00:00")
    closes: Mapped[str] = mapped_column(default="23:59")
    active: Mapped[bool] = mapped_column(default=True)


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    description: Mapped[str] = mapped_column(default="")
    price: Mapped[int]
    diet_type: Mapped[str]                                       # veg | egg | nonveg
    jain: Mapped[bool] = mapped_column(default=False)
    spice: Mapped[int] = mapped_column(default=1)               # 0 none .. 5 very hot
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    prep_time: Mapped[int] = mapped_column(default=20)
    rating: Mapped[float] = mapped_column(default=0)


class Cart(Base):
    __tablename__ = "carts"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    restaurant_id: Mapped[str | None] = mapped_column(default=None)
    # Restrictions the user stated in conversation. They only ever make the profile stricter.
    extra_diet: Mapped[str | None] = mapped_column(default=None)
    extra_allergens: Mapped[list] = mapped_column(JSON, default=list)


class CartItem(Base):
    __tablename__ = "cart_items"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]


class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    cart_hash: Mapped[str]
    total: Mapped[int]
    expires_at: Mapped[float]
    used: Mapped[bool] = mapped_column(default=False)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str]
    restaurant_name: Mapped[str]
    items: Mapped[list] = mapped_column(JSON)
    total: Mapped[int]
    eta_minutes: Mapped[int]
    status: Mapped[str] = mapped_column(default="PLACED", index=True)
    history: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[float] = mapped_column(default=time.time)
    updated_at: Mapped[float] = mapped_column(default=time.time)


class ChatState(Base):
    __tablename__ = "chat_states"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


_args = {"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(config.DATABASE_URL, connect_args=_args, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
