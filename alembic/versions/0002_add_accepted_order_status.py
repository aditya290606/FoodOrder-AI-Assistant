"""Add 'accepted' state to order_status_enum.

Revision ID: 0002_add_accepted_order_status
Revises: 0001_initial_schema
Create Date: 2026-12-23 06:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_add_accepted_order_status"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

old_enum = sa.Enum(
    "placed",
    "preparing",
    "out_for_delivery",
    "delivered",
    "cancelled",
    name="order_status_enum",
)
new_enum = sa.Enum(
    "placed",
    "accepted",
    "preparing",
    "out_for_delivery",
    "delivered",
    "cancelled",
    name="order_status_enum",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TYPE order_status_enum ADD VALUE IF NOT EXISTS 'accepted' BEFORE 'preparing'")
    else:
        with op.batch_alter_table("orders") as batch_op:
            batch_op.alter_column(
                "status",
                existing_type=old_enum,
                type_=new_enum,
                existing_nullable=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # PostgreSQL does not support dropping an enum value in place cleanly.
        pass
    else:
        with op.batch_alter_table("orders") as batch_op:
            batch_op.alter_column(
                "status",
                existing_type=new_enum,
                type_=old_enum,
                existing_nullable=False,
            )
