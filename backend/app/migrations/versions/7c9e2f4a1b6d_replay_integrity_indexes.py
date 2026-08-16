"""add replay lineage and active-run indexes

Revision ID: 7c9e2f4a1b6d
Revises: fa35cec389a9
Create Date: 2026-08-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7c9e2f4a1b6d"
down_revision: Union[str, None] = "fa35cec389a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_conversations_parent",
        "conversations",
        ["parent_conversation_id"],
        unique=False,
    )
    op.create_index(
        "uq_conversations_ticket_active_replay",
        "conversations",
        ["ticket_id"],
        unique=True,
        postgresql_where=sa.text(
            "parent_conversation_id IS NOT NULL AND status = 'running'"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_conversations_ticket_active_replay",
        table_name="conversations",
        postgresql_where=sa.text(
            "parent_conversation_id IS NOT NULL AND status = 'running'"
        ),
    )
    op.drop_index("ix_conversations_parent", table_name="conversations")
