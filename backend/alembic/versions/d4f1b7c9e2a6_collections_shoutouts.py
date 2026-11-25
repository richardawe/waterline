"""collections: client consent records and school/estate shoutouts

- cl_client_consent: who at a client agreed to be featured, when, and
  whether their name, logo, a quote or a photo may be used. The newest
  record is the one in force. Informational only: nothing is blocked
  without one.
- cl_shoutout: a shoutout post (text, share image, caption), its approval,
  and the cl_fb_post it was published through.

Revision ID: d4f1b7c9e2a6
Revises: c8e5a2f7d1b4
Create Date: 2026-11-25 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd4f1b7c9e2a6'
down_revision: Union[str, None] = 'c8e5a2f7d1b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cl_client_consent",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("client_id", sa.String(64), sa.ForeignKey("cl_client.id"), nullable=False),
        sa.Column("consented_by", sa.String(160), nullable=False),
        sa.Column("consented_by_role", sa.String(120), nullable=True),
        sa.Column("consented_on", sa.Date(), nullable=False),
        sa.Column("how", sa.String(40), nullable=True),
        sa.Column("allow_name", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_logo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_quote", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_photo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("recorded_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_cl_client_consent_client_id", "cl_client_consent", ["client_id"])
    op.create_table(
        "cl_shoutout",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("client_id", sa.String(64), sa.ForeignKey("cl_client.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("headline", sa.String(120), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("quote_by", sa.String(160), nullable=True),
        sa.Column("uses_logo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("uses_photo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("image_key", sa.String(200), nullable=True),
        sa.Column("ai_assisted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="Draft"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("approved_by", sa.String(64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fb_post_id", sa.String(64), nullable=True),
        sa.Column("published_by", sa.String(64), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pack_downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_cl_shoutout_client_id", "cl_shoutout", ["client_id"])
    op.create_index("ix_cl_shoutout_status", "cl_shoutout", ["status"])


def downgrade() -> None:
    op.drop_table("cl_shoutout")
    op.drop_table("cl_client_consent")
