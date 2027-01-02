# Investment hub

The waterline.ng homepage (public since 2 Jan 2027) and a tracker of open
Nigerian investment offers: published facts with sources, information only.
It publishes every Wednesday, after the Treasury bill auction, Lagos time.

## Where things are

| Part | Path |
| --- | --- |
| Pages (static, no build step) | `hub/` → copied to the site root at release; `/hub/` itself stays behind the preview password |
| Shared page code and styles | `assets/hub.js`, `assets/hub-charts.js` (inline SVG charts and icons), `assets/hub.css` (new files; existing assets untouched) |
| API | `backend/app/hub/` (`/hub/public/*`, `/hub/pages/*`, `/hub/admin/*`) |
| Tables | `hub_*`, migration `9c4e2a7b5d13` (new tables only, no data) |
| Release switch | `deploy/site-release.json` + `scripts/site_release.py` |
| Chart data (approved rows only) | `backend/app/hub/trends.py` → `GET /hub/public/trends` |
| Import and fetchers | `backend/app/hub/importer.py`, `backend/app/hub/fetchers/` (off by default) |
| Tests | `backend/tests/test_hub.py`, `backend/tests/test_hub_site.py`, `backend/tests/test_hub_phase1b.py`, `backend/tests/js/hub/`, fixtures in `backend/tests/fixtures/hub/` |

## Access (public since the 2 Jan 2027 release)

- **Public, no password** once `deploy/site-release.json` says
  `"hub_release": true`: the pages at the site root (home, offers, offer,
  archive, trends, learn, about, privacy, terms, confirm, preferences and
  `/missing-offer/`) and the API they call (`/hub/public/*`: config, schema,
  offers, closing-soon, trends, archive, offer detail, sign-up, confirm,
  preferences, unsubscribe, submissions). `assets/hub.js` never asks for a
  password; an API error shows as a message on the page.
- **How the API knows:** the backend deploy runs
  `scripts/site_release.py --backend-state backend/hub_release.json`, which
  writes only `{"hub_release": true|false}` (nothing secret, git-ignored)
  beside the app. `app/hub/release.py` reads it. No server, database or
  `.env` step. The admin "Public release" setting and
  `hub_preview_auth.json` no longer matter once released.
- **Missing-offer form:** open to everyone once released, even though the
  `submissions` feature switch stays off: a submission is only saved as a
  Draft (nothing public until approved) and sends nothing. Rate limit,
  honeypot and validation are unchanged.
- **Admin** (`/hub/admin/` page and `/hub/admin/*` API): the admin API
  credentials (HTTP Basic, `require_admin`) alone; no preview password.
  401 without or with wrong credentials; 503 (closed) in production if they
  are not configured. The `/hub/` folder itself keeps the Apache preview
  password (`hub/.htaccess`, same as `/preview/`), so the admin page needs it
  too, and `robots.txt` still disallows `/hub/`.
- **Still behind the preview password and off by default:** search pages
  (`/hub/pages/*`) and forwarding visits. Before a release, the core tracker
  API also needs the password (`X-Hub-Preview`, hash in the git-ignored
  `backend/hub_preview_auth.json`) unless the admin "Public release" setting
  is on.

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

## Pages and charts (phase 1b)

- Visual first: at most one short line under each heading; longer text sits
  behind "More" toggles (`<details class="hub-more">`). A test enforces this
  (`test_no_more_than_one_short_line_under_each_heading`).
- Home: headline figures (open offers, closing this week, lowest minimum,
  latest T-bill stop rate, each with its date), a closing-soon timeline,
  rates by tenor (dots; the shape shows the rate type), the instrument mix
  and the sign-up. Trends (`/hub/trends/`): T-bill stop rates by tenor, FGN
  Savings Bond coupons by month, money market fund yields for the latest SEC
  week. Learn: a diagram and three bullets per explainer.
- Charts are inline SVG (`assets/hub-charts.js`), no library, no CDN. Each is a
  `<figure>` with a title, description, focusable marks with labels, a
  tooltip on hover and focus, and a "Show the data" table. They are built
  only from approved rows; a chart with no data is left out (its section
  stays `hidden`). Colours (`--viz-*` in `hub.css`) were checked with a
  colour-blindness validator; the scatter adds marker shapes.
- Rates by tenor and the mix show only the latest auction per T-bill tenor or
  FGN bond; the history is on Trends.

## Daily data: import and fetchers

**Import offers** (hub admin → Import offers, `POST /hub/admin/import`, add
`?dry_run=true` to check a file without saving). The file is a JSON array of
records: `instrument_type`, that type's fields (flat or under `fields`; the
name may be `name` or `issuer`), `source_url`, `date_checked` and `status`
"Draft". Sample daily files are expected at
`/workspace/waterline-invest/offers/YYYY-MM-DD.json` and `latest.json`; the
test fixture `backend/tests/fixtures/hub/offers-test-rows.json` holds the
guide's test rows.

- Every record lands as a Draft and runs the phase 1 checks. Another status in
  the file is ignored and reported.
- A record without a source link is rejected and listed (so is anything the
  phase 1 cleaning refuses: unknown type, private deal, tracking codes, bad
  numbers, unknown fields).
- Duplicates: same issuer, series and tranche, or for T-bills the same auction
  date and tenor (the approval check uses the same rule). A duplicate
  updates the existing Draft and the screen lists each changed field. An
  approved row is never touched: a change to it lands as a new Draft marked
  as its possible duplicate; withdraw the approved row before approving it.

**Fetchers** (`backend/app/hub/fetchers/`): CBN T-bill results, DMO FGN bond
results, DMO Savings Bond offer, SEC weekly NAV report. **All off by default.**
Each runs only when the master switch and its own switch are on (hub admin →
Daily fetchers), its page address is set on its own site (cbn.gov.ng,
dmo.gov.ng, sec.gov.ng), the date its site's terms were checked is recorded,
it has not run today (Lagos), and robots.txt allows it. User agent
`WaterlineHubFetcher/1.0 (+https://waterline.ng/about/; …)`. Records go
through the importer, so they are Drafts only. On failure it logs a
`fetch_failed` event and does nothing else. The parsers read HTML pages with
the standard library; they were written against saved test fixtures shaped
like those pages (made-up figures), so check each against its live page
before switching it on. PDF notices are not parsed.

Cron (named, **not installed**; use the app's Python virtualenv), once a day:

```
15 7 * * * cd ~/waterline_backend && python -m app.hub.fetchers >> tmp/hub-fetchers.log 2>&1
```

No new env key and no migration: settings live in `hub_setting`.

## Email (Brevo, mocked)

Sending is **off in code** (`SENDING_ENABLED = False` in
`backend/app/hub/brevo.py`). The app uses a recording client that writes to
`hub_email_outbox` (status `not_sent`) and makes no network call. The live
client refuses to start while sending is off. The API key would be read only
from the server env var `BREVO_API_KEY`; it is never in the repo. The sender
address (on waterline.ng) and Brevo list id are admin settings.

## Attention engine

Search pages and sitemap, alerts, forwarding links, issuer submissions,
exports and drafts: all switched off by default (hub admin → Settings).
Exports and drafts are admin routes; search pages and forwarding stay behind
the preview password. Issuer submissions are the exception after a release
(see Access). Nothing can be sent, posted or scheduled.

## Release (only after Richard's approval and the lawyer's clearance)

1. (No longer needed.) The admin **Public release** setting only opens the
   core tracker API before a site release; the release below opens it.
2. In an approved PR, set `"hub_release": true` in `deploy/site-release.json`.
   At deploy, `scripts/site_release.py` moves the former homepage to the
   lenders path (unchanged apart from absolute asset paths and its canonical
   link), installs `hub/index.html` at `/`, copies the public hub pages
   (including `/missing-offer/`) to the site root, adds the redirects, and
   adds the lenders page to `sitemap.xml`. Admin stays under `/hub/`. The
   backend deploy copies the switch into `backend/hub_release.json`.
3. The lenders address is `lenders_path` in the same file (one place).

`python3 scripts/site_release.py --redirects` prints every redirect.

## Backup of the former homepage

Branch `backup/homepage-2027-01-01` is `main` at `d12f0f6`, before this work.
The repository's `index.html` is not changed by the hub; the release only
swaps it in the deploy runner.
