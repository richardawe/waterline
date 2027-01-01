# Investment hub (phase 1: tracker preview)

A password-protected preview of the new waterline.ng homepage and a tracker
of open Nigerian investment offers: published facts with sources, information
only. It publishes every Wednesday, after the Treasury bill auction, Lagos time.
Nothing here is live until Richard approves a release.

## Where things are

| Part | Path |
| --- | --- |
| Pages (static, no build step) | `hub/` → served at `/hub/` behind the preview password |
| Shared page code and styles | `assets/hub.js`, `assets/hub.css` (new files; existing assets untouched) |
| API | `backend/app/hub/` (`/hub/public/*`, `/hub/pages/*`, `/hub/admin/*`) |
| Tables | `hub_*`, migration `9c4e2a7b5d13` (new tables only, no data) |
| Release switch | `deploy/site-release.json` + `scripts/site_release.py` |
| Tests | `backend/tests/test_hub.py`, `backend/tests/test_hub_site.py`, `backend/tests/js/hub/` |

## Password preview

- `/hub/` uses the same Apache Basic Auth as `/preview/`: deploy writes
  `hub/.htaccess` from `deploy/.htaccess.private-preview.template`, with
  `X-Robots-Tag: noindex` and `no-store`. `robots.txt` disallows `/hub/`.
- The API checks the same password. Deploy writes a salted PBKDF2 hash of
  `PREVIEW_BASIC_AUTH_PASSWORD` to `backend/hub_preview_auth.json`
  (`scripts/hub_preview_auth.py`; git-ignored). Pages send it as
  `X-Hub-Preview` and ask for it when the API answers 401. Without the file
  the hub API is closed in production (503) and open in local development.
- Admin (`/hub/admin/`) needs the preview password **and** the existing admin
  API credentials.

## Rules the code enforces

- Only rows that went through **Approve** appear (list, detail, archive,
  search pages, sitemap, exports). Saving a change returns a row to Draft.
- Approval needs a source link and the date checked; time-limited offers need
  a closing date; closing on or after opening; no duplicate issuer + series +
  tranche; yield = d / (1 − d × days / 365) within 0.05 percentage points where
  yield, discount rate and tenor are all published. Expired ratings and rows
  not checked within their normal update period are flagged.
- Funds, REITs, listed instruments, auction results and crowdfunding links
  need no closing date; they show the date of their latest data.
- Offers move to the archive the day after their closing date (Lagos) and keep
  the same address.
- Missing figures show "Not published". Rates keep their own labels: coupon,
  yield, discount rate, profit rate, fund return and distribution yield are
  never merged; a profit rate is never called a yield.
- Private deals are not an instrument type and cannot be added. Links with
  tracking or referral codes are refused. Crowdfunding rows link only to the
  intermediary's own portal and need an SEC register link (sec.gov.ng) or a
  checked date.
- No payments, reservations, expressions of interest or invest actions; no
  BVN, NIN, ID documents or account numbers.

## Email (Brevo, mocked)

Sending is **off in code** (`SENDING_ENABLED = False` in
`backend/app/hub/brevo.py`). The app uses a recording client that writes to
`hub_email_outbox` (status `not_sent`) and makes no network call. The live
client refuses to start while sending is off. The API key would be read only
from the server env var `BREVO_API_KEY`; it is never in the repo. The sender
address (on waterline.ng) and Brevo list id are admin settings.

## Attention engine

Search pages and sitemap, alerts, forwarding links, issuer submissions,
exports and drafts: all behind the preview password, all switched off by
default (hub admin → Settings). Nothing can be sent, posted or scheduled.

## Release (only after Richard's approval and the lawyer's clearance)

1. In hub admin → Settings, tick **Public release** (the core tracker API then
   answers without the preview password).
2. In an approved PR, set `"hub_release": true` in `deploy/site-release.json`.
   At deploy, `scripts/site_release.py` moves the former homepage to the
   lenders path (unchanged apart from absolute asset paths and its canonical
   link), installs `hub/index.html` at `/`, copies the public hub pages to the
   site root, adds the redirects, and adds the lenders page to `sitemap.xml`.
   Admin and attention engine pages stay under `/hub/`.
3. The lenders address is `lenders_path` in the same file (one place).

`python3 scripts/site_release.py --redirects` prints every redirect.

## Backup of the former homepage

Branch `backup/homepage-2027-01-01` is `main` at `d12f0f6`, before this work.
The repository's `index.html` is not changed by the hub; the release only
swaps it in the deploy runner.
