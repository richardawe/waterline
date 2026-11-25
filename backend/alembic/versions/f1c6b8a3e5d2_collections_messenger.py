"""collections: Facebook Page messages (Messenger) in the Inbox

- cl_fb_contact: people who messaged the Page, by Page-scoped ID (PSID,
  encrypted, with a blind index), and when they last wrote (reply windows).
- cl_fb_message: Messenger replies sent from the Inbox, with delivery status.
Incoming messages go into cl_inbound (channel "Messenger"), like email and
WhatsApp. The Page connection stays in cl_channel ("facebook").

Revision ID: f1c6b8a3e5d2
Revises: d4f1b7c9e2a6
Create Date: 2026-11-25 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f1c6b8a3e5d2'
down_revision: Union[str, None] = 'd4f1b7c9e2a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cl_fb_contact",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("page_id", sa.String(64), nullable=False),
        sa.Column("psid", sa.Text(), nullable=False),
        sa.Column("psid_index", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("first_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "cl_fb_message",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("mid", sa.String(255), nullable=True, unique=True),
        sa.Column("to_psid", sa.Text(), nullable=False),
        sa.Column("to_index", sa.String(64), nullable=False),
        sa.Column("messaging_type", sa.String(12), nullable=False),
        sa.Column("tag", sa.String(20), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("sent_by", sa.String(64), nullable=True),
        sa.Column("status_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_cl_fb_message_to_index", "cl_fb_message", ["to_index"])


def downgrade() -> None:
    op.drop_table("cl_fb_message")
    op.drop_table("cl_fb_contact")
