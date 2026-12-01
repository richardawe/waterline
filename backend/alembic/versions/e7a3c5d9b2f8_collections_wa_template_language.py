"""collections: per-template WhatsApp language

cl_wa_template.language: the language Meta has the template in (a template
made by hand in WhatsApp Manager may be en_US, not the channel's "en").
Sends use it. NULL means the channel's default language, so no backfill.
Refresh status fills it in from Meta.

Revision ID: e7a3c5d9b2f8
Revises: d4f1b7c9e2a6
Create Date: 2026-11-30 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e7a3c5d9b2f8'
down_revision: Union[str, None] = 'd4f1b7c9e2a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cl_wa_template", sa.Column("language", sa.String(15), nullable=True))


def downgrade() -> None:
    op.drop_column("cl_wa_template", "language")
