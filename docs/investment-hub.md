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
| Tables | `hub_*`, migrations `9c4e2a7b5d13` and `d4b8f1a6c2e9` (new tables only, no data) |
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
- A fund with a closing date is a fund offer (for example a closed-ended
  fund's subscription period): it is time-limited, shows "Open" from its
  opening date to its closing date (Lagos) and counts in "Open offers",
  "Closing this week" and the closing-soon list. The day after its closing
  date it is "Closed" and moves to the archive, like any offer.
- A fund row is labelled by its fund type (shortened, for example
  "Infrastructure fund (closed-ended)"), or "Money market or mutual fund"
  when it has none. Money market funds never show a tenor. Funds also take
  tenor (years), maximum offer size, target return (a target, never a yield)
  and ratings.
- Offers move to the archive the day after their closing date (Lagos) and keep
  the same address.
- Cards and offer details leave out any figure that is not published (no
  "Not published" box, no headline rate when none is published). The table,
  exports and emails still say "Not published". Rates keep their own labels: coupon,
  yield, discount rate, profit rate, fund return and distribution yield are
  never merged; a profit rate is never called a yield.
- Private deals are not an instrument type and cannot be added. Links with
  tracking or referral codes are refused (route links too; the UTM
  parameters are added only by the /go/ redirect). Crowdfunding rows link only to the
  intermediary's own portal and need an SEC register link (sec.gov.ng) or a
  checked date.
- No payments, reservations, expressions of interest or invest actions; no
  BVN, NIN, ID documents or account numbers. The forms on an offer are
  "I want to buy this" (tap answers, email optional) and then "Connect me
  with this firm" (below), which passes a visitor's details to one licensed
  firm with their consent.
- Every type has an optional public **Summary** field (`public_summary`, at
  most 400 characters) shown on the card and at the top of the offer page.
  The **Private notes** (`notes`) stay admin only: they can hold collection
  details, so they are never published or copied into the summary.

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
- Data system (Jan 2027): snapshot tiles per instrument on Home; on Trends,
  T-bill stat tiles at one auction (the line chart from two), the 10
  highest fund figures with See all and a range strip with search; Offers
  grouped by instrument with a Cards/Table toggle and one Filter button on
  phones. Rules, references and the colour checks: `docs/design-system.md`,
  "Data system". Showcase: `/hub/design-system/` (not released publicly).

## Information-only notice (Jan 2027)

The full notice ("Waterline publishes information only. We do not sell
securities, take investments or give investment advice. Check the official
offer documents and speak to a licensed adviser before investing.") is on
the **About** page (a visible paragraph under "Information only") and the
**Terms** page (its notice box). It is not repeated on the other public hub
pages, in the How to buy panels or cards, or on the server-rendered
`/hub/pages/` pages (Richard, 2 Jan 2027): every page's footer links to
About, Terms and Privacy instead. The "Connect me with this firm" consent
wording is unchanged. The public config API, emails and exports still carry
`service.NOTICE`.

## How to buy and "Connect me with this firm" (Jan 2027)

- **How to buy.** Every offer page has a "How to buy" panel and every card a
  short "How to buy" line. The wording is one config per instrument type:
  `backend/app/hub/how_to_buy.py` holds the defaults (Treasury bills, FGN
  bonds, FGN Savings Bonds, money market and mutual funds, REITs, and
  `fund_offer` for a fund with a closing date, such as FSDH; FSDH keeps its
  stored type `fund`). Hub admin → **How to buy** edits it without code
  (saved in `hub_setting` `how_to_buy`; `GET/PUT /hub/admin/how-to-buy`).
  Empty panel text hides the panel for that type; "Go back to the default"
  resets it. Other types show no panel unless admin sets wording.
- **No minimum unless the record has one.** `{minimum}` is the record's own
  minimum subscription and `{fund_manager}` its fund manager; a sentence
  whose placeholder has no value is left out. The defaults carry no figures.
- **`manager_url`** (funds, optional): the manager's own site, linked from
  the panel. Admin and the importer (fund records and factsheet records) can
  set it; tracking codes are refused as for every link.
- **Partners** (hub admin → Partners, table `hub_partner`): name, SEC
  licence type and number, instrument types covered, intro email, active.
  No partner is ever added by code or a migration.
- **The button** shows on an offer page only when an active partner covers
  that offer's type (not on archived or withdrawn rows). With none, it is
  hidden. The form asks for name, email, optional phone and amount range and
  an unticked consent box: "I agree Waterline can pass my details to
  [partner name], a firm licensed by the SEC, who will contact me. Waterline
  does not hold money or give advice". Any other field (BVN, bank, ID) is
  refused with 422. `POST /hub/public/intro-requests`.
- **Requests** (table `hub_intro_request`, hub admin → Intro requests) keep
  the exact consent text and time, with status new → sent to partner →
  closed, and a ready-to-forward text. **Nothing is sent**: intro emails need
  `SENDING_ENABLED` (off in code) and `BREVO_API_KEY`; until then requests are
  forwarded by hand.
- **Abuse protection** reuses PR #112's form guard: Turnstile (existing
  `TURNSTILE_SITE_KEY` / `TURNSTILE_SECRET_KEY`, skipped until both are set),
  the email check, one request per address per offer a day and the hourly
  cap (`COLLECTIONS_FORM_EMAIL_HOURLY_CAP`, default 30), plus the hub
  honeypot and per-IP limit. A failed check stores nothing and gets the
  usual answer.
- Migration `d4b8f1a6c2e9` adds the two tables only (no rows).
- Privacy page: "Introductions to a licensed firm", under the Nigeria Data
  Protection Act 2023.

## Where you can buy this, click counts and demand (Jan 2027)

- **Routes** (table `hub_route`, hub admin → **Routes**): firm, instrument
  types, an optional offer (its slug), the firm's own sign-up or product
  page, the published minimum if known, the firm's official page as the
  source, the date checked, and active. An offer-specific route shows on that
  offer only; a route with no offer shows on every offer of its types.
  Offer pages list the active routes as "Where you can buy this",
  alphabetically by firm, with no ranking or scores; cards say how many
  firms are listed. With no active route the How to buy wording above is
  the fallback. `GET/POST/PUT/DELETE /hub/admin/routes`.
- **Seed** (checked 2 Jan 2027): `data/investment-hub/hub-routes-2027-01-02.json`,
  53 routes from the partner shortlist and the fund factsheets. Every link
  and source returned 200 with a browser user agent on that date. It is
  loaded only by hand: hub admin → Routes → Import routes ("Check file"
  first; `POST /hub/admin/routes/import?dry_run=true`). Same firm, link,
  offer and types updates a route; nothing is deleted. No migration inserts
  routes. `data/` is not uploaded to the site.
- **Click tracking.** Every route link is
  `https://api.waterline.ng/go/<route_id>?offer=<slug>&s=<tab id>`. It logs
  the offer, route, firm, instrument type, time, the referring hub page and
  a SHA-256 hash of a random id the page keeps for the browser tab
  (sessionStorage, no cookie) in `hub_route_click`, then redirects (302) to
  the stored route URL with `utm_source=waterline&utm_medium=referral&utm_campaign=<instrument>`,
  keeping the URL's own query string. No IP address, user agent or
  personal data is stored; known bots and empty user agents are redirected
  but not counted. Only a stored, active route URL can be the target: there
  is no parameter for another address. Another site's referrer is kept as
  its host only. Hub admin → **Route clicks**: by offer, firm and instrument
  over 7 days, 30 days and all time, with a CSV (`/hub/admin/clicks.csv`).
- **"I want to buy this"** (table `hub_demand`) is on every offer page:
  amount range, timing (this week, this month, just looking) and preferred
  route (bank, broker app, fund manager, not sure), each one tap. Email is
  optional; with one, the consent box ("Waterline may contact me about this
  offer. My details go to a licensed firm only if I agree to that later.")
  must be ticked, and its text and time are kept. Without one, the answers
  are stored with no contact details. Any other field (BVN, bank, ID) is
  refused with 422. One set of answers per tab and offer.
  `POST /hub/public/demand`. After answering, "Connect me with this firm"
  shows when an active partner covers the type (hidden otherwise). Abuse
  protection: the honeypot and per-IP limit for every answer; with an email,
  also Turnstile, the email check, one per address per offer a day and the
  hourly cap. Hub admin → **Demand**: by offer and by instrument with the
  latest answers, and a CSV of counts only (`/hub/admin/demand.csv`).
- **Homepage question** "How do you invest today?" (table
  `hub_invest_answer`): bank, broker app, fund manager app, a friend or
  adviser, I don't yet. One answer per tab (unique hashed id).
  `POST /hub/public/invest-question`. The tally and its CSV are under hub
  admin → Demand (`/hub/admin/invest-question.csv`).
- Migration `e6a2c9d4f1b7` adds the four tables only (no rows). Nothing is
  sent. The privacy page covers the answers and click counts.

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
- `notes` in a file are private admin notes. Put public card text in
  `public_summary`. `rating` (one rating or a list) is read as `ratings`.
- **Fund factsheets.** A file of records with `fund_name` and no
  `instrument_type` (for example `2027-01-02-factsheets.json`: fund manager,
  minimum subscription, minimum additional investment, fees, redemption
  terms, rating, rating agency, `sources`, `source_dates`, notes) can be
  posted unchanged. Each record is merged onto the existing fund of that
  name (its Draft if it has one, else its approved row). Only non-empty
  values are used, so NAV, returns, closing date and tenor are never
  erased. `rating` + `rating_agency` become the fund's rating, with its
  expiry read from `source_dates.rating` ("expires 21 Nov 2026"), or marked
  expired when the source says so. `sources` / `source_dates` are kept per
  figure (`field_sources`) and listed on the offer page. Factsheet `notes`
  are added to the private notes. Records naming no fund are listed as
  "Factsheet records that match no fund" and rejected.
- **Approve as update.** A change to an approved row lands as a Draft marked
  as its possible duplicate (plain Approve stays blocked by the duplicate
  check). "Approve as update to the published row" (`POST
  /hub/admin/offers/{draft id}/approve-update`), or "Approve all imported
  updates to published rows" (`POST /hub/admin/offers/approve-updates`,
  body `{}` or `{"ids": [...]}`), runs the approval checks on the Draft
  (the row it replaces is not counted as a duplicate), copies its facts and
  notes onto the published row, which keeps its address and is approved
  again, and removes the Draft: no second public row and nothing
  unapproved is published. Updates that fail a check stay as Drafts and are
  listed. Each is logged as `offer_update_approved`.
- Expired ratings: the public API marks every rating `expired` (by its
  expiry date, Lagos, or as published). Cards leave expired ratings out and
  show a "Rating expired" badge; offer pages label them "expired <date>".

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
