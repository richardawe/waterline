"""hub: buy routes, route clicks, "I want to buy this" answers and the homepage question

Four new tables only: `hub_route` (admin-managed places to buy), `hub_route_click`
(clicks through /go/, with no IP, user agent or personal data), `hub_demand`
("I want to buy this" answers) and `hub_invest_answer` ("How do you invest
today?", one per session). Nothing existing changes and no rows are
inserted: routes are loaded through hub admin → Routes → Import.

Revision ID: e6a2c9d4f1b7
Revises: d4b8f1a6c2e9
Create Date: 2027-01-02 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e6a2c9d4f1b7'
down_revision: Union[str, None] = 'd4b8f1a6c2e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('hub_route',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('firm', sa.String(length=200), nullable=False),
    sa.Column('instrument_types', sa.JSON(), nullable=False),
    sa.Column('offer_slug', sa.String(length=200), nullable=True),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('minimum', sa.String(length=120), nullable=True),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('checked_date', sa.Date(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hub_route_offer', 'hub_route', ['offer_slug'], unique=False)
    op.create_table('hub_route_click',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('route_id', sa.String(length=36), nullable=False),
    sa.Column('offer_id', sa.String(length=36), nullable=True),
    sa.Column('offer_slug', sa.String(length=200), nullable=True),
    sa.Column('firm', sa.String(length=200), nullable=False),
    sa.Column('instrument_type', sa.String(length=40), nullable=False),
    sa.Column('referrer', sa.String(length=300), nullable=True),
    sa.Column('session_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hub_route_click_created', 'hub_route_click', ['created_at'], unique=False)
    op.create_table('hub_demand',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('offer_id', sa.String(length=36), nullable=True),
    sa.Column('offer_slug', sa.String(length=200), nullable=False),
    sa.Column('offer_title', sa.String(length=400), nullable=False),
    sa.Column('instrument_type', sa.String(length=40), nullable=False),
    sa.Column('amount_range', sa.String(length=20), nullable=False),
    sa.Column('timing', sa.String(length=20), nullable=False),
    sa.Column('preferred_route', sa.String(length=20), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=True),
    sa.Column('consent_text', sa.Text(), nullable=True),
    sa.Column('consent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('session_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hub_demand_offer', 'hub_demand', ['offer_slug'], unique=False)
    op.create_index('ix_hub_demand_session_offer', 'hub_demand', ['session_hash', 'offer_slug'], unique=False)
    op.create_index('ix_hub_demand_created', 'hub_demand', ['created_at'], unique=False)
    op.create_table('hub_invest_answer',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('answer', sa.String(length=30), nullable=False),
    sa.Column('session_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_hash')
    )
    op.create_index('ix_hub_invest_answer_created', 'hub_invest_answer', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_hub_invest_answer_created', table_name='hub_invest_answer')
    op.drop_table('hub_invest_answer')
    op.drop_index('ix_hub_demand_created', table_name='hub_demand')
    op.drop_index('ix_hub_demand_session_offer', table_name='hub_demand')
    op.drop_index('ix_hub_demand_offer', table_name='hub_demand')
    op.drop_table('hub_demand')
    op.drop_index('ix_hub_route_click_created', table_name='hub_route_click')
    op.drop_table('hub_route_click')
    op.drop_index('ix_hub_route_offer', table_name='hub_route')
    op.drop_table('hub_route')
