"""hub: partners and "Connect me with this firm" requests

Two new tables only: `hub_partner` (admin-managed firms licensed by the SEC)
and `hub_intro_request` (visitors' requests to be connected). Nothing
existing changes and no rows are inserted: partners are added in hub admin.

Revision ID: d4b8f1a6c2e9
Revises: 9c4e2a7b5d13
Create Date: 2027-01-02 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4b8f1a6c2e9'
down_revision: Union[str, None] = '9c4e2a7b5d13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('hub_partner',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('sec_licence_type', sa.String(length=120), nullable=False),
    sa.Column('sec_licence_number', sa.String(length=80), nullable=False),
    sa.Column('instrument_types', sa.JSON(), nullable=False),
    sa.Column('intro_email', sa.String(length=320), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('hub_intro_request',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('offer_id', sa.String(length=36), nullable=True),
    sa.Column('offer_slug', sa.String(length=200), nullable=False),
    sa.Column('offer_title', sa.String(length=400), nullable=False),
    sa.Column('instrument_type', sa.String(length=40), nullable=False),
    sa.Column('partner_id', sa.String(length=36), nullable=True),
    sa.Column('partner_name', sa.String(length=200), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('amount_range', sa.String(length=20), nullable=True),
    sa.Column('consent_text', sa.Text(), nullable=False),
    sa.Column('consent_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hub_intro_request_status', 'hub_intro_request', ['status'], unique=False)
    op.create_index('ix_hub_intro_request_email_created', 'hub_intro_request', ['email', 'created_at'], unique=False)
    op.create_index('ix_hub_intro_request_created', 'hub_intro_request', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_hub_intro_request_created', table_name='hub_intro_request')
    op.drop_index('ix_hub_intro_request_email_created', table_name='hub_intro_request')
    op.drop_index('ix_hub_intro_request_status', table_name='hub_intro_request')
    op.drop_table('hub_intro_request')
    op.drop_table('hub_partner')
