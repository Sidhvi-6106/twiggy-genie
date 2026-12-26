"""Load the official dataset (data/restaurants.json and data/dishes.json) into an empty database."""
import json
import logging
from pathlib import Path

from sqlalchemy import func, select

from . import config, guardrails
from .db import Dish, Restaurant, Session


def _read(name: str) -> list[dict]:
    return json.loads((Path(config.DATA_DIR) / name).read_text(encoding="utf-8"))


def parse_restaurant(row: dict) -> Restaurant:
    opens, closes = row["open_hours"].split("-")          # "18:00-02:00"
    return Restaurant(id=row["id"], name=row["name"], city=row["city"], cuisine=row["cuisine"],
                      description=row["description"], rating=row["rating"], lat=row["lat"], lng=row["lng"],
                      opens=opens, closes=closes, active=row["is_open"])


def parse_dish(row: dict) -> Dish:
    return Dish(id=row["id"], restaurant_id=row["restaurant_id"], name=row["name"], price=row["price"],
                diet_type=row["veg_type"], jain=row["jain_friendly"], spice=row["spice_level"],
                allergens=sorted(guardrails.normalize_allergens(row["allergens"])),
                prep_time=row["prep_minutes"], rating=row["rating"])


def seed_if_empty() -> None:
    with Session.begin() as db:
        if db.scalar(select(func.count()).select_from(Restaurant)):
            return
        restaurants, dishes = _read("restaurants.json"), _read("dishes.json")
        db.add_all(parse_restaurant(r) for r in restaurants)
        db.flush()                                        # restaurants must exist before their dishes
        db.add_all(parse_dish(d) for d in dishes)
        logging.info("Seeded %d restaurants and %d dishes", len(restaurants), len(dishes))


def city_locations() -> dict[str, tuple[float, float]]:
    """City name -> average restaurant position, used as the default delivery point."""
    with Session() as db:
        rows = db.execute(select(Restaurant.city, func.avg(Restaurant.lat), func.avg(Restaurant.lng))
                          .group_by(Restaurant.city))
        return {city: (lat, lng) for city, lat, lng in rows}
