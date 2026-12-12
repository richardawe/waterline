# School Fee Tracker (`/fee-tracker/`)

A free, zero-login, offline school fee tracker for bursars in Nigeria. It is a
static page with no backend: every record stays in the bursar's browser
(IndexedDB). It exists to earn trust with school leads, with a quiet, optional
handoff into Waterline Collections.

## Files

| File | What it does |
| --- | --- |
| `fee-tracker/index.html` | Page shell, SEO metadata, JSON-LD (`WebApplication`, free) |
| `fee-tracker/logic.js` | Pure logic: balances, statuses, sibling discounts, promises, CSV/XLSX import, exports, backup format, WhatsApp text, handoff file |
| `fee-tracker/db.js` | IndexedDB storage (`kv`, `students`, `payments` stores) |
| `fee-tracker/app.js` | The UI (tabs, dialogs, printing) |
| `fee-tracker/sw.js` | Service worker: network first, cache fallback, 4-second timeout |
| `fee-tracker/manifest.webmanifest` | PWA manifest (not `.json`: the site `.htaccess` denies `.json`) |
| `fee-tracker/fee-tracker.css` | Page styles on top of `assets/tokens.css` and `collections/assets/cl.css` |

Tests: `backend/tests/js/fee_tracker_logic.test.mjs` (`node --test`) and
`backend/tests/test_fee_tracker.py`, which runs the Node suite from pytest and
feeds a generated handoff file through the real Collections upload parser.

## Rules worth keeping

- **No network calls with records.** No `fetch`, no API base, no analytics
  (Clarity is deliberately not loaded: the page is full of pupils' names). Data
  leaves only as files the bursar downloads or `wa.me` links the bursar opens.
  A test enforces this.
- **Money is kobo integers**, dates are `YYYY-MM-DD` strings in Lagos time.
- **Overdue** = owes money and is past the term's due date, or still owes
  arrears from earlier terms.
- **Sibling discount**: the child with the highest tuition pays in full; the
  others get the percentage off tuition (not levies). Siblings are linked by
  family code, else by the parent's phone.
- **Handoff file** uses the exact Collections school upload columns
  (`backend/app/collections/segments.py`). If those columns change, update
  `HANDOFF_HEADERS` in `logic.js`; the pytest cross-check will fail first.
  The WhatsApp message to Waterline carries only counts and totals.
- The Waterline WhatsApp number appears in `index.html` and `app.js`; a test
  checks it matches the Collections pages.
- The service worker cache name (`wl-fee-tracker-v1`) only needs bumping if
  the list of cached files changes; contents refresh on every online visit.
- Wording: UK English, school fees only. Never mention the lending or
  structured-finance side (a test checks for the obvious words).

## Not in v1

Class promotion at the start of a new term, multi-computer sync, SMS, and a
sitemap entry (the sitemap is rebuilt by the blog pipeline's static list in
`backend/scripts/build_blog_static.py`, so adding it means touching that
script).

## Screenshots

`docs/fee-tracker/*.png`: desktop overview, defaulters and handoff; 375px
students and defaulters; printed receipt and clearance pass.
