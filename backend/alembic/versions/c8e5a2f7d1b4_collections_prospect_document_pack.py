"""collections: personalised document-pack link for prospects

Adds cl_prospect.doc_token (the unlisted link to the organisation's sales
document pack, /collections/info/<token>; NULL until ops create one or after
they turn it off) and cl_prospect.doc_viewed_at (when the link was last
opened). Both nullable, so existing prospects are unaffected.

Revision ID: c8e5a2f7d1b4
Revises: b9d2e6f1a3c7
Create Date: 2026-11-25 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c8e5a2f7d1b4'
down_revision: Union[str, None] = 'b9d2e6f1a3c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('cl_prospect', sa.Column('doc_token', sa.String(length=64), nullable=True))
    op.add_column('cl_prospect', sa.Column('doc_viewed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_cl_prospect_doc_token', 'cl_prospect', ['doc_token'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_cl_prospect_doc_token', table_name='cl_prospect')
    op.drop_column('cl_prospect', 'doc_viewed_at')
    op.drop_column('cl_prospect', 'doc_token')
