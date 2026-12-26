"""Add group_orders and group_order_items tables for shared group ordering.

Revision ID: 0003_add_group_orders
Revises: 0002_add_accepted_order_status
Create Date: 2026-12-26 20:55:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_add_group_orders"
down_revision: Union[str, None] = "0002_add_accepted_order_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

diet_enum = postgresql.ENUM(
    "veg",
    "nonveg",
    "jain",
    "eggetarian",
    name="diet_enum",
    create_type=False,
)
string_array = postgresql.ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=24), nullable=False),
        sa.Column("host_user_id", sa.String(length=36), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["host_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_group_orders_code", "group_orders", ["code"], unique=True)
    op.create_index("ix_group_orders_host_user_id", "group_orders", ["host_user_id"], unique=False)
    op.create_index("ix_group_orders_restaurant_id", "group_orders", ["restaurant_id"], unique=False)

    op.create_table(
        "group_order_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("group_order_id", sa.String(length=36), nullable=False),
        sa.Column("participant_name", sa.String(length=80), nullable=False),
        sa.Column("participant_diet", diet_enum, nullable=False),
        sa.Column("participant_allergens", string_array, nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0 AND quantity <= 10", name="ck_group_items_qty_range"),
        sa.CheckConstraint("unit_price_paise >= 0", name="ck_group_items_price_nonneg"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_order_id"], ["group_orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_group_order_items_group_order_id", "group_order_items", ["group_order_id"], unique=False)
    op.create_index("ix_group_order_items_dish_id", "group_order_items", ["dish_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_group_order_items_dish_id", table_name="group_order_items")
    op.drop_index("ix_group_order_items_group_order_id", table_name="group_order_items")
    op.drop_table("group_order_items")
    op.drop_index("ix_group_orders_restaurant_id", table_name="group_orders")
    op.drop_index("ix_group_orders_host_user_id", table_name="group_orders")
    op.drop_index("ix_group_orders_code", table_name="group_orders")
    op.drop_table("group_orders")
