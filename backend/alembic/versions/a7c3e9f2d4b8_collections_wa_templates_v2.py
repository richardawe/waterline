"""collections: message templates move to version 2 (WhatsApp _v2 names)

Meta deleted our English v1 WhatsApp templates and blocks those names until
about Dec 2026. The same wording was resubmitted in WhatsApp Manager as
wl_<segment>_<key>_v2 (and _v2_nd). WhatsApp names come from the active
cl_message_template version, so:

- each active version-1 cl_message_template row gets an active version-2
  copy with the same body; the v1 row is deactivated (kept for history);
- unsent cl_outreach_item rows on version 1 of a moved template are bumped
  to 2, so approved_template() still finds them;
- old v1 cl_wa_template rows are left alone; the internal leads digest
  (wording in code, not in cl_message_template) is untouched.

Data only, no schema change.

Revision ID: a7c3e9f2d4b8
Revises: e2b7f4a9c6d1
Create Date: 2026-11-25 12:00:00

"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a7c3e9f2d4b8'
down_revision: Union[str, None] = 'e2b7f4a9c6d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MARKER = "migration:wa_v2"  # created_by on the copies, so downgrade can find them


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT t.id, t.segment, t.key, t.language, t.body FROM cl_message_template t "
        "WHERE t.version = 1 AND t.is_active "
        "AND NOT EXISTS (SELECT 1 FROM cl_message_template o WHERE o.segment = t.segment AND o.key = t.key "
        "AND o.language = t.language AND o.version = 2)")).mappings().all()
    for r in rows:
        conn.execute(sa.text(
            "INSERT INTO cl_message_template (id, segment, key, language, version, body, is_active, created_by) "
            "VALUES (:id, :segment, :key, :language, 2, :body, true, :by)"),
            {"id": str(uuid.uuid4()), "segment": r["segment"], "key": r["key"], "language": r["language"],
             "body": r["body"], "by": MARKER})
        conn.execute(sa.text("UPDATE cl_message_template SET is_active = false WHERE id = :id"), {"id": r["id"]})
    for segment, key in sorted({(r["segment"], r["key"]) for r in rows}):
        conn.execute(sa.text(
            "UPDATE cl_outreach_item SET template_version = 2 "
            "WHERE template_version = 1 AND status <> 'Sent' AND template_key = :key "
            "AND client_id IN (SELECT id FROM cl_client WHERE segment = :segment)"),
            {"segment": segment, "key": key})


def downgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT segment, key, language FROM cl_message_template WHERE version = 2 AND created_by = :by"),
        {"by": MARKER}).mappings().all()
    for r in rows:
        conn.execute(sa.text(
            "UPDATE cl_message_template SET is_active = true "
            "WHERE segment = :segment AND key = :key AND language = :language AND version = 1"), dict(r))
    for segment, key in sorted({(r["segment"], r["key"]) for r in rows}):
        conn.execute(sa.text(
            "UPDATE cl_outreach_item SET template_version = 1 "
            "WHERE template_version = 2 AND status <> 'Sent' AND template_key = :key "
            "AND client_id IN (SELECT id FROM cl_client WHERE segment = :segment)"),
            {"segment": segment, "key": key})
    conn.execute(sa.text("DELETE FROM cl_message_template WHERE version = 2 AND created_by = :by"), {"by": MARKER})
