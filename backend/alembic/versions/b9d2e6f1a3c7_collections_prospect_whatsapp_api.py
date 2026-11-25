"""collections: prospects get WhatsApp from the portal (Cloud API)

Adds cl_prospect_touch.wa_message_id, linking a WhatsApp touch to the
cl_wa_message row it sent, so the prospect's History can show sent /
delivered / read / failed. Nullable; older touches (sent by hand from the
phone) stay unlinked.

Revision ID: b9d2e6f1a3c7
Revises: a7c3e9f2d4b8
Create Date: 2026-11-25 16:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b9d2e6f1a3c7'
down_revision: Union[str, None] = 'a7c3e9f2d4b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('cl_prospect_touch', sa.Column('wa_message_id', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('cl_prospect_touch', 'wa_message_id')
