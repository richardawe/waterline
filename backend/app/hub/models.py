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


class HubPartner(Base):
    """A firm licensed by the SEC that visitors can ask to be introduced to
    ("Connect me with this firm"). Admin-managed; no rows are ever added by
    code or a migration. The button shows only when an active partner
    covers the offer's instrument type."""

    __tablename__ = "hub_partner"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sec_licence_type: Mapped[str] = mapped_column(String(120), nullable=False)  # as on the SEC register
    sec_licence_number: Mapped[str] = mapped_column(String(80), nullable=False)
    instrument_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # instrument type keys covered
    intro_email: Mapped[str] = mapped_column(String(320), nullable=False)  # where introductions are forwarded
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class IntroStatus:
    NEW = "new"
    SENT = "sent_to_partner"
    CLOSED = "closed"

    ALL = [NEW, SENT, CLOSED]
    LABELS = {NEW: "New", SENT: "Sent to partner", CLOSED: "Closed"}


class HubIntroRequest(Base):
    """A visitor's request to be connected with a partner about one offer.
    Name, email, optional phone and amount range, and the consent they
    ticked (its exact text). Never a BVN, bank details or ID. Shown in admin
    for forwarding by hand while sending is off."""

    __tablename__ = "hub_intro_request"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    offer_id: Mapped[Optional[str]] = mapped_column(String(36))
    offer_slug: Mapped[str] = mapped_column(String(200), nullable=False)
    offer_title: Mapped[str] = mapped_column(String(400), nullable=False)  # as shown when the request was made
    instrument_type: Mapped[str] = mapped_column(String(40), nullable=False)
    partner_id: Mapped[Optional[str]] = mapped_column(String(36))
    partner_name: Mapped[str] = mapped_column(String(200), nullable=False)  # as named in the consent
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)  # stored lower-case
    phone: Mapped[Optional[str]] = mapped_column(String(40))
    amount_range: Mapped[Optional[str]] = mapped_column(String(20))
    consent_text: Mapped[str] = mapped_column(Text, nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=IntroStatus.NEW)
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_hub_intro_request_status", "status"),
        Index("ix_hub_intro_request_email_created", "email", "created_at"),
        Index("ix_hub_intro_request_created", "created_at"),
    )


class HubRoute(Base):
    """A named place to buy an instrument type, or one specific offer or fund
    ("Where you can buy this" on offer pages). Admin-managed (hub admin →
    Routes), loaded from a checked data file through the admin import; no
    rows are ever added by a migration. Listed alphabetically by firm, with
    no ranking."""

    __tablename__ = "hub_route"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    firm: Mapped[str] = mapped_column(String(200), nullable=False)
    instrument_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # instrument type keys
    offer_slug: Mapped[Optional[str]] = mapped_column(String(200))  # optional: this offer or fund only
    url: Mapped[str] = mapped_column(Text, nullable=False)  # the firm's own sign-up or product page
    minimum: Mapped[Optional[str]] = mapped_column(String(120))  # as published, for example "₦5,000"
    source_url: Mapped[str] = mapped_column(Text, nullable=False)  # the firm's official page
    checked_date: Mapped[date] = mapped_column(Date, nullable=False)  # Lagos date the links were checked
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_hub_route_offer", "offer_slug"),)


class HubRouteClick(Base):
    """One click on a route link (/go/<route_id>). The offer, route, firm,
    instrument type, time, the referring hub page and a hashed random
    session id. No IP address, no user agent and no personal data."""

    __tablename__ = "hub_route_click"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    route_id: Mapped[str] = mapped_column(String(36), nullable=False)
    offer_id: Mapped[Optional[str]] = mapped_column(String(36))
    offer_slug: Mapped[Optional[str]] = mapped_column(String(200))
    firm: Mapped[str] = mapped_column(String(200), nullable=False)  # as shown when clicked
    instrument_type: Mapped[str] = mapped_column(String(40), nullable=False)
    referrer: Mapped[Optional[str]] = mapped_column(String(300))  # hub page path, or another site's host only
    session_hash: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_hub_route_click_created", "created_at"),)


class HubDemand(Base):
    """An "I want to buy this" answer: amount range, timing and preferred
    route, stored with the offer. Email is optional and kept only with the
    consent ticked (its exact text). Never a BVN, bank account or ID."""

    __tablename__ = "hub_demand"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    offer_id: Mapped[Optional[str]] = mapped_column(String(36))
    offer_slug: Mapped[str] = mapped_column(String(200), nullable=False)
    offer_title: Mapped[str] = mapped_column(String(400), nullable=False)  # as shown when answered
    instrument_type: Mapped[str] = mapped_column(String(40), nullable=False)
    amount_range: Mapped[str] = mapped_column(String(20), nullable=False)
    timing: Mapped[str] = mapped_column(String(20), nullable=False)
    preferred_route: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(320))  # only with consent; stored lower-case
    consent_text: Mapped[Optional[str]] = mapped_column(Text)
    consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    session_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_hub_demand_offer", "offer_slug"),
        Index("ix_hub_demand_session_offer", "session_hash", "offer_slug"),
        Index("ix_hub_demand_created", "created_at"),
    )


class HubInvestAnswer(Base):
    """The homepage question "How do you invest today?": one answer per
    session (a hashed random session id). No personal data."""

    __tablename__ = "hub_invest_answer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    answer: Mapped[str] = mapped_column(String(30), nullable=False)
    session_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_hub_invest_answer_created", "created_at"),)
