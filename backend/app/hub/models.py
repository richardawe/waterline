"""Investment hub tables. Prefixed `hub_`, and kept apart from Collections:
the investor list never shares a table with Collections contacts.

Rates and prices are stored as decimal strings inside `HubOffer.fields`;
money is whole naira (the full number). All timestamps are UTC; every
calendar date (opening, closing, checked, edition) is a Lagos date.
"""

import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def new_uuid() -> str:
    return str(uuid.uuid4())


class OfferStatus:
    DRAFT = "Draft"
    APPROVED = "Approved"
    OPEN = "Open"
    CLOSED = "Closed"
    WITHDRAWN = "Withdrawn"

    ALL = [DRAFT, APPROVED, OPEN, CLOSED, WITHDRAWN]
    # Statuses a row can only reach through the approval step.
    PUBLISHED = [APPROVED, OPEN, CLOSED]


class HubOffer(Base):
    __tablename__ = "hub_offer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    instrument_type: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)  # issuer, fund, REIT, state or intermediary
    series: Mapped[Optional[str]] = mapped_column(String(200))
    tranche: Mapped[Optional[str]] = mapped_column(String(200))
    opening_date: Mapped[Optional[date]] = mapped_column(Date)  # Lagos date
    closing_date: Mapped[Optional[date]] = mapped_column(Date)  # Lagos date
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source_url: Mapped[Optional[str]] = mapped_column(Text)
    source_checked_on: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=OfferStatus.DRAFT)
    is_test_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    origin: Mapped[str] = mapped_column(String(30), nullable=False, default="admin")  # admin | issuer_submission | test_data
    duplicate_of: Mapped[Optional[str]] = mapped_column(String(36))  # flagged at submission
    notes: Mapped[Optional[str]] = mapped_column(Text)  # private, admin only
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_hub_offer_status", "status"),
        Index("ix_hub_offer_type", "instrument_type"),
    )


class SubscriberStatus:
    PENDING = "pending"
    CONFIRMED = "confirmed"
    UNSUBSCRIBED = "unsubscribed"


class HubSubscriber(Base):
    """One person on the weekly investor list. No BVN, NIN, ID documents or
    account numbers are ever collected."""

    __tablename__ = "hub_subscriber"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)  # stored lower-case
    investor_type: Mapped[str] = mapped_column(String(40), nullable=False)
    organisation_role: Mapped[Optional[str]] = mapped_column(String(300))
    investment_size: Mapped[str] = mapped_column(String(20), nullable=False)
    preferred_tenor: Mapped[Optional[str]] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=SubscriberStatus.PENDING)
    weekly_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    weekly_consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    consent_method: Mapped[Optional[str]] = mapped_column(String(200))  # how consent was given
    alert_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    alert_consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    alert_instruments: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    alert_tenor_bands: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    confirm_token_hash: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    manage_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # unsubscribe / preferences link
    forward_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)  # anonymous, no email in it
    referred_by_code: Mapped[Optional[str]] = mapped_column(String(32))
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    unsubscribed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_hub_subscriber_referred_by", "referred_by_code"),)


class HubForwardVisit(Base):
    """A visit from a subscriber's forwarding link: the code and the time only."""

    __tablename__ = "hub_forward_visit"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_hub_forward_visit_code_created", "code", "created_at"),)


class HubSetting(Base):
    """Admin-editable settings (feature switches, sender address, Brevo list
    id). Kept in the database because the server .env can't be edited."""

    __tablename__ = "hub_setting"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class HubEmailOutbox(Base):
    """Every Brevo call the hub would make, recorded instead of made. In
    phase 1 sending is switched off, so every row stays `not_sent`."""

    __tablename__ = "hub_email_outbox"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    action: Mapped[str] = mapped_column(String(40), nullable=False)  # send_email | upsert_contact | unsubscribe_contact
    kind: Mapped[Optional[str]] = mapped_column(String(40))  # confirmation | weekly | alert
    recipient_id: Mapped[Optional[str]] = mapped_column(String(36))  # hub_subscriber.id, never the address
    subject: Mapped[Optional[str]] = mapped_column(String(300))
    body_text: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="not_sent")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HubDraft(Base):
    """Admin drafts: Learn pages, the monthly data recap, alert emails and
    the weekly email. Drafts are never published or sent from here."""

    __tablename__ = "hub_draft"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # learn | monthly_recap | alert_email
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    offer_id: Mapped[Optional[str]] = mapped_column(String(36))
    recipient_count: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class HubEdition(Base):
    """A weekly edition, dated the Wednesday it publishes (Lagos)."""

    __tablename__ = "hub_edition"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    edition_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")  # draft | approved
    offer_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HubEvent(Base):
    """Audit log: approvals, status changes, exports, settings changes."""

    __tablename__ = "hub_event"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
