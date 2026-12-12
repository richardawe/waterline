"""collections: free School Fee Tracker download sign-ups

cl_fee_tracker_download: one row per download of the tracker's offline copy
(single HTML file or starter pack zip) from /fee-tracker/, with the email the
downloader gave (encrypted, plus a keyed hash to spot repeat downloads).
New table only, so nothing to backfill.

Revision ID: a1f6c3e8d2b5
Revises: e7a3c5d9b2f8
Create Date: 2026-12-12 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a1f6c3e8d2b5'
down_revision: Union[str, None] = 'e7a3c5d9b2f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cl_fee_tracker_download",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("email_index", sa.String(64), nullable=False),
        sa.Column("file", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cl_fee_tracker_download_email_index", "cl_fee_tracker_download", ["email_index"])


def downgrade() -> None:
    op.drop_index("ix_cl_fee_tracker_download_email_index", table_name="cl_fee_tracker_download")
    op.drop_table("cl_fee_tracker_download")
