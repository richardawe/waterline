"""hub: investment tracker preview tables

New `hub_*` tables only (offers, investor list, forwarding visits, settings,
email outbox, drafts, weekly editions, audit log). Nothing existing changes
and no rows are inserted: the guide's test rows are loaded from the hub admin
screen, never by a migration. Kept apart from Collections (`cl_*`).

Revision ID: 9c4e2a7b5d13
Revises: b5d2e8f4a7c3
Create Date: 2027-01-02 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9c4e2a7b5d13'
down_revision: Union[str, None] = 'b5d2e8f4a7c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('hub_draft',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('offer_id', sa.String(length=36), nullable=True),
    sa.Column('recipient_count', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('hub_edition',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('edition_date', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('offer_ids', sa.JSON(), nullable=False),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('edition_date')
    )
    op.create_table('hub_email_outbox',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('action', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=True),
    sa.Column('recipient_id', sa.String(length=36), nullable=True),
    sa.Column('subject', sa.String(length=300), nullable=True),
    sa.Column('body_text', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('hub_event',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('detail', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('hub_forward_visit',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('code', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hub_forward_visit_code_created', 'hub_forward_visit', ['code', 'created_at'], unique=False)
    op.create_table('hub_offer',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('slug', sa.String(length=200), nullable=False),
    sa.Column('instrument_type', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('series', sa.String(length=200), nullable=True),
    sa.Column('tranche', sa.String(length=200), nullable=True),
    sa.Column('opening_date', sa.Date(), nullable=True),
    sa.Column('closing_date', sa.Date(), nullable=True),
    sa.Column('fields', sa.JSON(), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=True),
    sa.Column('source_checked_on', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('is_test_data', sa.Boolean(), nullable=False),
    sa.Column('origin', sa.String(length=30), nullable=False),
    sa.Column('duplicate_of', sa.String(length=36), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug')
    )
    op.create_index('ix_hub_offer_status', 'hub_offer', ['status'], unique=False)
    op.create_index('ix_hub_offer_type', 'hub_offer', ['instrument_type'], unique=False)
    op.create_table('hub_setting',
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('value', sa.JSON(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_table('hub_subscriber',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('investor_type', sa.String(length=40), nullable=False),
    sa.Column('organisation_role', sa.String(length=300), nullable=True),
    sa.Column('investment_size', sa.String(length=20), nullable=False),
    sa.Column('preferred_tenor', sa.String(length=20), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('weekly_consent', sa.Boolean(), nullable=False),
    sa.Column('weekly_consent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('consent_method', sa.String(length=200), nullable=True),
    sa.Column('alert_consent', sa.Boolean(), nullable=False),
    sa.Column('alert_consent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('alert_instruments', sa.JSON(), nullable=False),
    sa.Column('alert_tenor_bands', sa.JSON(), nullable=False),
    sa.Column('confirm_token_hash', sa.String(length=64), nullable=True),
    sa.Column('manage_token', sa.String(length=64), nullable=False),
    sa.Column('forward_code', sa.String(length=32), nullable=False),
    sa.Column('referred_by_code', sa.String(length=32), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('unsubscribed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('confirm_token_hash'),
    sa.UniqueConstraint('email'),
    sa.UniqueConstraint('forward_code'),
    sa.UniqueConstraint('manage_token')
    )
    op.create_index('ix_hub_subscriber_referred_by', 'hub_subscriber', ['referred_by_code'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_hub_subscriber_referred_by', table_name='hub_subscriber')
    op.drop_table('hub_subscriber')
    op.drop_table('hub_setting')
    op.drop_index('ix_hub_offer_type', table_name='hub_offer')
    op.drop_index('ix_hub_offer_status', table_name='hub_offer')
    op.drop_table('hub_offer')
    op.drop_index('ix_hub_forward_visit_code_created', table_name='hub_forward_visit')
    op.drop_table('hub_forward_visit')
    op.drop_table('hub_event')
    op.drop_table('hub_email_outbox')
    op.drop_table('hub_edition')
    op.drop_table('hub_draft')
