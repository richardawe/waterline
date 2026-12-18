"""collections: public-form email send log

cl_email_send_log: one row each time the sign-up, resend-verification or
forgot-password form emails an address (keyed hash only). Backs the
one-email-per-address-per-day and site-wide hourly limits, which must
survive restarts. New table only, so nothing to backfill.

Revision ID: b5d2e8f4a7c3
Revises: a1f6c3e8d2b5
Create Date: 2026-12-16 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b5d2e8f4a7c3'
down_revision: Union[str, None] = 'a1f6c3e8d2b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cl_email_send_log",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("form", sa.String(30), nullable=False),
        sa.Column("email_index", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cl_email_send_log_form_created", "cl_email_send_log", ["form", "created_at"])
    op.create_index("ix_cl_email_send_log_index_form_created", "cl_email_send_log",
                    ["email_index", "form", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_cl_email_send_log_index_form_created", table_name="cl_email_send_log")
    op.drop_index("ix_cl_email_send_log_form_created", table_name="cl_email_send_log")
    op.drop_table("cl_email_send_log")
