"""Idempotent seed script for Twiggy Genie restaurants and dishes.

Preserves exact dataset IDs (R001-R120, D0001-D3000).
Safe to run multiple times without duplicating rows.

Usage:
    python -m data.seed
    python -m data.seed --database-url sqlite:///./twiggy_dev.db
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import create_db_engine, get_session_factory
from backend.models import Dish, Restaurant, VegTypeEnum

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "raw"


def seed_database(session: Session, data_dir: Path = DEFAULT_DATA_DIR) -> tuple[int, int]:
    """Load restaurants.json and dishes.json idempotently into the database.

    Returns (total_restaurants, total_dishes) currently stored after seeding.
    """
    restaurants_raw = json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))

    existing_restaurants = {
        r.id: r for r in session.scalars(select(Restaurant)).all()
    }
    for row in restaurants_raw:
        rid = row["id"]
        obj = existing_restaurants.get(rid)
        if obj is None:
            session.add(
                Restaurant(
                    id=rid,
                    name=row["name"],
                    city=row["city"],
                    cuisine=row["cuisine"],
                    description=row["description"],
                    lat=float(row["lat"]),
                    lng=float(row["lng"]),
                    rating=float(row["rating"]),
                    open_hours=row["open_hours"],
                    is_open=bool(row["is_open"]),
                    price_band=int(row["price_band"]),
                )
            )
        else:
            obj.name = row["name"]
            obj.city = row["city"]
            obj.cuisine = row["cuisine"]
            obj.description = row["description"]
            obj.lat = float(row["lat"])
            obj.lng = float(row["lng"])
            obj.rating = float(row["rating"])
            obj.open_hours = row["open_hours"]
            obj.is_open = bool(row["is_open"])
            obj.price_band = int(row["price_band"])

    session.flush()

    existing_dishes = {
        d.id: d for d in session.scalars(select(Dish)).all()
    }
    for row in dishes_raw:
        did = row["id"]
        dish_obj = existing_dishes.get(did)
        veg_type = VegTypeEnum(row["veg_type"])
        allergens = list(row["allergens"])
        if dish_obj is None:
            session.add(
                Dish(
                    id=did,
                    restaurant_id=row["restaurant_id"],
                    name=row["name"],
                    veg_type=veg_type,
                    jain_friendly=bool(row["jain_friendly"]),
                    spice_level=int(row["spice_level"]),
                    allergens=allergens,
                    price=int(row["price"]),
                    prep_minutes=int(row["prep_minutes"]),
                    rating=float(row["rating"]),
                )
            )
        else:
            dish_obj.restaurant_id = row["restaurant_id"]
            dish_obj.name = row["name"]
            dish_obj.veg_type = veg_type
            dish_obj.jain_friendly = bool(row["jain_friendly"])
            dish_obj.spice_level = int(row["spice_level"])
            dish_obj.allergens = allergens
            dish_obj.price = int(row["price"])
            dish_obj.prep_minutes = int(row["prep_minutes"])
            dish_obj.rating = float(row["rating"])

    session.commit()

    r_count = len(session.scalars(select(Restaurant.id)).all())
    d_count = len(session.scalars(select(Dish.id)).all())
    return r_count, d_count


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie catalog data idempotently.")
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override DATABASE_URL from environment/.env.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Directory containing restaurants.json and dishes.json.",
    )
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="Skip seeding when restaurants and dishes are already populated.",
    )
    args = parser.parse_args()

    db_url = args.database_url or get_settings().database_url
    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    with session_factory() as session:
        if args.if_empty:
            has_rest = session.scalar(select(Restaurant.id).limit(1))
            has_dish = session.scalar(select(Dish.id).limit(1))
            if has_rest is not None and has_dish is not None:
                print("Seed skipped: catalog already populated.")
                return
        r_count, d_count = seed_database(session, data_dir=args.data_dir)
    print(f"Seed complete: {r_count} restaurants, {d_count} dishes.")


if __name__ == "__main__":
    main()
