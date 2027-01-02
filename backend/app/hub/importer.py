"""Import offers from a JSON file (admin "Import offers" screen and the
optional fetchers).

The file is an array of records. Each record has `instrument_type`, the
phase 1 fields for that type (either flat or under `fields`), `source_url`,
`date_checked` and `status` "Draft". For example:

    [{"instrument_type": "commercial_paper", "issuer": "Agro-Eknor",
      "series": "Series 1", "tranche": "Tranche A", "closing_date": "2026-11-27",
      "yield_pct": "22.0001", "discount_rate_pct": "18.9209", "tenor_days": 270,
      "source_url": "https://...", "date_checked": "2027-01-02", "status": "Draft"}]

Rules:
- Every imported record lands as a Draft and runs the phase 1 checks. A
  status other than Draft in the file is ignored (and reported).
- A record without a source link is rejected and listed, as is any record
  the phase 1 input cleaning refuses (unknown type, private deal, bad
  number, tracking codes in a link, unknown field).
- Duplicates are the same issuer, series and tranche (or, for Treasury
  bills, the same auction date and tenor). A duplicate updates the existing
  Draft and the report lists what changed. An Approved (published) row is
  never touched: if the file differs from it, the change lands as a new
  Draft marked as a possible duplicate of that row, for Richard to review.
- Nothing imported is public until it goes through the approval step.
- `notes` are private admin notes and are never shown publicly. Text for the
  public card goes in `public_summary`.
- Funds also take `tenor_years`, `maximum_offer_size_ngn`, `target_return`
  (a target, never a yield) and `ratings` (or `rating`), besides
  `minimum_subscription_ngn`, `fees` and `redemption_terms`. A fund with a
  `closing_date` is a fund offer: it counts as open until that date.

Fund factsheet records (for example 2027-01-02-factsheets.json) can be
posted unchanged. A record with a `fund_name` and no `instrument_type` is a
factsheet record: it is merged onto the existing fund of that name (its
Draft if there is one, else its approved row). Only values in the record
replace existing ones: a null never erases anything, so NAV, returns,
closing date and tenor stay as they are. `rating` with `rating_agency`
becomes the fund's rating, its expiry read from `source_dates.rating`
("... expires 21 Nov 2026"). `sources` and `source_dates` are kept per
figure in `field_sources`. `notes` are added to the private notes. A record
naming no existing fund is rejected and listed. The result follows the
rules above: a Draft is updated; an approved row is never touched and the
change lands as a Draft marked as its possible duplicate, which an admin
applies with "Approve as update" (see api_admin.apply_update).
"""

import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub import checks, service
from app.hub import instruments as ins
from app.hub.models import HubOffer, OfferStatus

MAX_RECORDS = 1000

COMMON_KEYS = {"instrument_type", "name", "series", "tranche", "opening_date", "closing_date", "source_url",
               "date_checked", "source_checked_on", "status", "fields", "notes", "is_test_data", "test_data"}
# Other names the daily files may use for the row's name column.
NAME_ALIASES = ("issuer", "fund_name", "reit_name", "issuing_state", "intermediary_name")
# Other names the daily files may use for a field, for types that have that field.
FIELD_ALIASES = {"rating": "ratings"}
COMMON_LABELS = {"name": "Name", "series": "Series", "tranche": "Tranche", "opening_date": "Opening date",
                 "closing_date": "Closing date", "source_url": "Source", "source_checked_on": "Date checked"}


class RecordError(ValueError):
    pass


def _title(rec: dict) -> str:
    if not isinstance(rec, dict):
        return "(not a record)"
    name = rec.get("name") or next((rec.get(a) for a in NAME_ALIASES if rec.get(a)), None) or "(no name)"
    return " ".join(str(p) for p in (name, rec.get("series"), rec.get("tranche")) if p)


FACTSHEET_FIELDS = ("fund_manager", "manager_url", "minimum_subscription_ngn", "minimum_additional_ngn", "fees", "redemption_terms")
FACTSHEET_KEYS = set(FACTSHEET_FIELDS) | {"fund_name", "rating", "rating_agency", "sources", "source_dates", "notes"}


def is_factsheet(rec) -> bool:
    return isinstance(rec, dict) and not rec.get("instrument_type") and bool(rec.get("fund_name"))


def _same_name(a, b) -> bool:
    return " ".join(str(a or "").lower().split()) == " ".join(str(b or "").lower().split())


def factsheet_target(db: Session, rec: dict) -> HubOffer | None:
    """The fund a factsheet record updates: its Draft if one exists (a
    pending change), otherwise its published row. Withdrawn rows are skipped."""
    rows = [o for o in db.scalars(select(HubOffer).where(HubOffer.instrument_type == ins.FUND.key)).all()
            if _same_name(o.name, rec.get("fund_name")) and o.status != OfferStatus.WITHDRAWN]
    drafts = [o for o in rows if o.status == OfferStatus.DRAFT and o.approved_at is None]
    published = [o for o in rows if o not in drafts]
    pick = drafts or published
    return sorted(pick, key=lambda o: o.created_at or date.min)[-1] if pick else None


def merge_factsheet(offer: HubOffer, rec: dict) -> dict:
    """An import record for `offer` with the factsheet's non-null values on
    top of what the row already has. Raises RecordError for unknown keys."""
    unknown = sorted(set(rec) - FACTSHEET_KEYS)
    if unknown:
        raise RecordError(f"Fields not used in a fund factsheet: {', '.join(unknown)}")
    fields = dict(offer.fields or {})
    for key in FACTSHEET_FIELDS:
        if rec.get(key) not in (None, ""):
            fields[key] = rec[key]
    sources = rec.get("sources") or {}
    dates = rec.get("source_dates") or {}
    if not isinstance(sources, dict) or not isinstance(dates, dict):
        raise RecordError("`sources` and `source_dates` must map each figure to its link and date.")
    if rec.get("rating") not in (None, ""):
        fields["ratings"] = [{"agency": rec.get("rating_agency"), "grade": rec["rating"], "belongs_to": "issuer",
                              "expiry": checks.expiry_from_text(dates.get("rating") or dates.get("rating_agency")),
                              "expired": bool(re.search(r"\bexpired\b", str(dates.get("rating") or ""), re.I))}]
    if sources or dates:
        merged = dict(fields.get("field_sources") or {})
        for key in set(sources) | set(dates):
            entry = dict(merged.get(key) or {})
            if sources.get(key):
                entry["url"] = sources[key]
            if dates.get(key):
                entry["as_of"] = dates[key]
            merged[key] = entry
        fields["field_sources"] = merged
    return {
        "instrument_type": offer.instrument_type, "name": offer.name, "series": offer.series, "tranche": offer.tranche,
        "opening_date": _iso(offer.opening_date), "closing_date": _iso(offer.closing_date),
        "source_url": offer.source_url, "date_checked": _iso(offer.source_checked_on), "status": "Draft",
        "fields": fields, "is_test_data": offer.is_test_data,
    }


def _join_notes(old: str | None, new: str | None, label: str) -> str | None:
    if not new:
        return old
    if old and new in old:
        return old
    return f"{old}\n\n{label}: {new}" if old else f"{label}: {new}"


def normalise(rec) -> dict:
    """Turn one file record into the shape `build_offer` takes. Raises
    RecordError with a plain reason when the record cannot be imported."""
    if not isinstance(rec, dict):
        raise RecordError("Not a record (expected an object with named fields).")
    itype = ins.get_type(str(rec.get("instrument_type") or ""))
    if itype is None:
        raise RecordError("This instrument type is not included. Private deals cannot be added.")
    source = rec.get("source_url")
    if not source or not str(source).strip():
        raise RecordError("No source link. Records without a source are rejected.")
    field_keys = set(ins.field_map(itype))
    rec = dict(rec)
    for alias, key in FIELD_ALIASES.items():
        if alias in rec and key in field_keys and key not in rec:
            value = rec.pop(alias)
            rec[key] = [value] if isinstance(value, dict) else value  # one rating or a list of them
    unknown = sorted(set(rec) - COMMON_KEYS - set(NAME_ALIASES) - field_keys)
    if unknown:
        raise RecordError(f"Fields not used for {itype.label}: {', '.join(unknown)}")
    fields = dict(rec.get("fields") or {})
    if not isinstance(fields, dict):
        raise RecordError("`fields` must be an object.")
    for key in field_keys & set(rec):
        fields[key] = rec[key]
    name = rec.get("name") or next((rec.get(a) for a in NAME_ALIASES if rec.get(a)), None)
    try:
        clean = checks.clean_fields(itype, fields)
        source = checks.clean_url(source, "Source")
        data = {
            "instrument_type": itype.key,
            "name": str(name or "").strip(),
            "series": (str(rec.get("series")).strip() if rec.get("series") else None) or None,
            "tranche": (str(rec.get("tranche")).strip() if rec.get("tranche") else None) or None,
            "opening_date": checks.clean_date(rec.get("opening_date"), "Opening date"),
            "closing_date": checks.clean_date(rec.get("closing_date"), "Closing date"),
            "source_checked_on": checks.clean_date(rec.get("date_checked") or rec.get("source_checked_on"), "Date checked"),
            "source_url": source,
            "fields": clean,
        }
    except checks.InputError as e:
        raise RecordError(str(e)) from None
    if not data["name"]:
        raise RecordError(f"{itype.name_label} is required.")
    data["_status_in_file"] = rec.get("status")
    data["_test_data"] = bool(rec.get("is_test_data") or rec.get("test_data"))
    data["_notes"] = rec.get("notes")
    return data


def match_key(data_or_offer) -> tuple:
    """Duplicate key, the same as the phase 1 approval check: issuer, series
    and tranche, or for Treasury bills the auction date and tenor."""
    if isinstance(data_or_offer, HubOffer):
        o = data_or_offer
        t, name, series, tranche, fields = o.instrument_type, o.name, o.series, o.tranche, o.fields or {}
    else:
        d = data_or_offer
        t, name, series, tranche, fields = d["instrument_type"], d["name"], d["series"], d["tranche"], d["fields"]
    return checks.identity_key(t, name, series, tranche, fields)


def _iso(v):
    return v.isoformat() if isinstance(v, date) else v


def changes(offer: HubOffer, data: dict) -> list[dict]:
    """What the file would change on `offer`, field by field, in plain labels."""
    itype = ins.get_type(offer.instrument_type)
    fmap = ins.field_map(itype)
    out = []
    for key, label in COMMON_LABELS.items():
        before = _iso(getattr(offer, key))
        after = data.get(key)
        if (before or None) != (after or None):
            out.append({"field": label, "before": before, "after": after})
    old, new = offer.fields or {}, data["fields"]
    for key in [k for k in fmap if k in old or k in new]:
        if old.get(key) != new.get(key):
            out.append({"field": fmap[key].label, "before": old.get(key), "after": new.get(key)})
    return out


def _summary(offer: HubOffer, t: date, all_rows: list[HubOffer]) -> dict:
    issues = checks.approval_checks(offer, t, all_rows)
    return {"slug": offer.slug, "title": " ".join(p for p in (offer.name, offer.series, offer.tranche) if p),
            "instrument_label": ins.get_type(offer.instrument_type).label, "status": offer.status,
            "is_test_data": offer.is_test_data, "checks": issues, "can_approve": not checks.has_errors(issues)}


def run(db: Session, records, today: date, origin: str = "import", dry_run: bool = False,
        force_test_data: bool = False) -> dict:
    """Import `records`. With dry_run, report what would happen and write nothing."""
    from app.hub.api_public import build_offer  # shared save path (cleaning, slug, always Draft)

    if isinstance(records, dict):
        records = records.get("records") or records.get("offers")
    if not isinstance(records, list):
        raise HTTPException(422, "The file must be a JSON array of offer records.")
    if len(records) > MAX_RECORDS:
        raise HTTPException(422, f"Too many records in one file (limit {MAX_RECORDS}).")

    report = {"dry_run": dry_run, "total": len(records), "created": [], "updated": [], "drafts_for_approved": [],
              "unchanged": [], "rejected": [], "status_notes": [], "factsheets_unmatched": []}
    savepoint = db.begin_nested()
    landed: list[tuple[str, int, HubOffer, list]] = []
    try:
        for i, rec in enumerate(records, start=1):
            factsheet = is_factsheet(rec)
            try:
                if factsheet:
                    base = factsheet_target(db, rec)
                    if base is None:
                        report["factsheets_unmatched"].append({"index": i, "title": str(rec.get("fund_name"))})
                        raise RecordError("No existing fund has this name. A factsheet only updates a fund already in the tracker.")
                    data = normalise(merge_factsheet(base, rec))
                else:
                    data = normalise(rec)
            except RecordError as e:
                report["rejected"].append({"index": i, "title": _title(rec), "reason": str(e)})
                continue
            status = data.pop("_status_in_file")
            test = data.pop("_test_data") or force_test_data
            notes = data.pop("_notes")
            if factsheet:
                notes = rec.get("notes")
            if status not in (None, "", OfferStatus.DRAFT):
                report["status_notes"].append({"index": i, "title": _title(rec),
                                               "note": f"Status \"{status}\" in the file was ignored: imported as Draft."})
            key = match_key(data)
            same = [o for o in db.scalars(select(HubOffer).where(HubOffer.instrument_type == data["instrument_type"])).all()
                    if match_key(o) == key]
            drafts = [o for o in same if o.status == OfferStatus.DRAFT and o.approved_at is None]
            published = [o for o in same if o not in drafts]
            try:
                if drafts:
                    target = drafts[0]
                    diff = changes(target, data)
                    if not diff and not (test and not target.is_test_data):
                        report["unchanged"].append({"index": i, "title": _title(rec), "slug": target.slug,
                                                    "note": "Same as the existing Draft."})
                        continue
                    build_offer(db, data, origin=target.origin, offer=target)
                    target.is_test_data = target.is_test_data or test
                    if factsheet:
                        target.notes = _join_notes(target.notes, notes, "Factsheet")
                    elif notes:
                        target.notes = notes
                    landed.append(("updated", i, target, diff))
                elif published:
                    live = published[0]
                    diff = changes(live, data)
                    if not diff:
                        report["unchanged"].append({"index": i, "title": _title(rec), "slug": live.slug,
                                                    "note": "Same as the approved row, which was left as it is."})
                        continue
                    new = build_offer(db, data, origin=origin)
                    new.is_test_data = test or live.is_test_data
                    new.duplicate_of = live.id
                    marker = f"Imported change to approved row {live.slug}. The approved row was not touched."
                    if factsheet:
                        new.notes = _join_notes(_join_notes(live.notes, marker, "Import"), notes, "Factsheet")
                    else:
                        new.notes = notes or marker
                    landed.append(("drafts_for_approved", i, new, diff))
                else:
                    new = build_offer(db, data, origin=origin)
                    new.is_test_data = test
                    new.notes = notes
                    landed.append(("created", i, new, []))
            except HTTPException as e:
                report["rejected"].append({"index": i, "title": _title(rec), "reason": str(e.detail)})
        db.flush()
        all_rows = db.scalars(select(HubOffer)).all()
        for kind, i, offer, diff in landed:
            entry = {"index": i, **_summary(offer, today, all_rows)}
            if kind != "created":
                entry["changes"] = diff
            if kind == "drafts_for_approved":
                live = db.get(HubOffer, offer.duplicate_of)
                entry["approved_slug"] = live.slug if live else None
            report[kind].append(entry)
    except Exception:
        savepoint.rollback()
        raise
    if dry_run:
        savepoint.rollback()
    else:
        service.log(db, "offers_imported", origin=origin, created=len(report["created"]), updated=len(report["updated"]),
                    drafts_for_approved=len(report["drafts_for_approved"]), unchanged=len(report["unchanged"]),
                    rejected=len(report["rejected"]))
        savepoint.commit()
    return report
