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
| `fee-tracker/db.js` | IndexedDB storage (`kv`, `students`, `payments` stores); falls back to one `localStorage` value when a browser blocks IndexedDB (e.g. a local file), then to memory |
| `fee-tracker/hosted.js` | Website only: download capture (email, then the file) and the **Install app** button. Not in the offline copy |
| `fee-tracker/Waterline-School-Fee-Tracker.html` | **Generated.** The whole tracker in one file that runs from `file://` with no network |
| `fee-tracker/Waterline-School-Fee-Tracker-Starter-Pack.zip` | **Generated.** The HTML file, `Waterline-Fee-Tracker-Import-Template.xlsx` and `Quick-Start-Guide.html` |
| `fee-tracker/app.js` | The UI (tabs, dialogs, printing) |
| `fee-tracker/sw.js` | Service worker: network first, cache fallback, 4-second timeout |
| `fee-tracker/manifest.webmanifest` | PWA manifest (not `.json`: the site `.htaccess` denies `.json`) |
| `fee-tracker/fee-tracker.css` | Page styles on top of `assets/tokens.css` and `collections/assets/cl.css` |

Tests: `backend/tests/js/fee_tracker_logic.test.mjs` (`node --test`) and
`backend/tests/test_fee_tracker.py`, which runs the Node suite from pytest and
feeds a generated handoff file through the real Collections upload parser.
`backend/tests/test_fee_tracker_offline.py` checks the generated downloads, and
`backend/tests/test_collections_fee_tracker_downloads.py` the capture endpoint.

## The downloadable copy (offline file + starter pack)

`python3 scripts/build_fee_tracker_offline.py` (standard library only) builds
both generated files from `index.html`, `assets/tokens.css`,
`collections/assets/cl.css`, `fee-tracker.css`, `logic.js`, `db.js`, `app.js`
and `icon.svg`. **Re-run it after any change to those files and commit the
output**: `test_fee_tracker_offline.py` fails while they are stale
(`--check` tells you without writing).

- Parts of `index.html` between `<!-- hosted-only -->` and
  `<!-- /hosted-only -->` (manifest, web fonts, install and download buttons,
  the email dialog, `config.js`, `hosted.js`) are left out of the copy; text in
  `<!-- offline-only … offline-only -->` is switched on. Root-relative links
  become `https://waterline.ng/…` links.
- The copy carries a Content-Security-Policy with `default-src 'none'` and
  `connect-src 'none'`, so it cannot make any request. `app.js` only registers
  the service worker over https/localhost, never from `file://`.
- In the copy, `app.js` adds `ft-local` to `<html>`: anything marked
  `data-hosted` is hidden, links go to waterline.ng, and Setup shows a note
  to keep the file in one place (some browsers key the stored records to the
  file's path).
- **Save to a file** (Setup & backup, Chrome and Edge only, hidden elsewhere):
  the File System Access API writes the backup JSON to a file the bursar
  chooses and rewrites it after every change while the page is open. **Open
  saved file** restores from it. Same format as the downloaded backup.
- The Excel template has the exact `TEMPLATE_HEADERS` from `logic.js`, a
  `Notes (not imported)` column, two yellow example rows and a second
  "How to fill it in" sheet. A test pushes it through `readXlsx` + `importRows`.
- The site `.htaccess` (`deploy/.htaccess.preview.template`) denies `.zip`, so
  it has a named `<Files>` exception for the starter pack only.

## Download capture (website only)

**Download offline copy** / **Download starter pack (.zip)** on the website
open a dialog asking for an **email only**, post it with the file
(`html`/`zip`) to `POST /collections/public/fee-tracker/downloads`, then start
the download and set `waterline-fee-tracker-download-registered` in
`localStorage` so that browser isn't asked again. If the API can't be reached,
the download still starts (nothing is remembered). Rows go to
`cl_fee_tracker_download` (email encrypted + blind index, file, time; the same
address and file within 10 minutes counts once); ops see them in
ops → Leads → **Fee tracker downloads**, and a 7-day count on Today. The
fee records themselves never reach the API.

## Rules worth keeping

- **No network calls with records.** No `fetch`, no API base, no analytics
  in `app.js`, `logic.js` or `db.js` (Clarity is deliberately not loaded: the
  page is full of pupils' names). Data leaves only as files the bursar
  downloads or saves, or `wa.me` links the bursar opens. The website's one
  network call is `hosted.js` sending the download email. Tests enforce this.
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
- The service worker cache name (`wl-fee-tracker-v2`) only needs bumping if
  the list of cached files changes; contents refresh on every online visit.
  It only serves the page itself from cache, never the downloads.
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
