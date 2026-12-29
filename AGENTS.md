# Agent handoff notes — Waterline

Read this before touching deploy config, `admin.html`, or the frontend↔backend
wiring. It's the operational context a fresh session/agent won't have —
architecture is easy to re-derive by reading code; the state below isn't.

Last updated: 2026-12-02.

## What this is

A loan-book structured-finance platform for Nigerian lenders, in three parts:

1. **Tier 1 market intelligence** (admin workspace) — private institution/
   portfolio data (NPL ratios, ratings, capital markets activity), scraped
   from public filings, seeded into Postgres.
2. **WCDS loan-tape ingestion** (admin workspace) — a canonical loan-data
   standard (`standards/wcds/`) with a 30-rule validation engine
   (`backend/app/ingest/validator.py`). Lenders' raw CSV/XLSX exports get
   mapped → canonicalized → validated → reconciled.
3. **SPV structuring** (`admin.html` only — no public UI yet) — eligibility
   screening, tranche sizing (Senior/Mezz/Equity), and a monthly cashflow
   waterfall simulation (`backend/app/spv/`).
4. **Automated finance blog** (`/blog/`, public) — SEO/AEO content on credit,
   loans and finance in Nigeria/Africa, written by a free OpenRouter model,
   QA-reviewed by a second model against curated facts + fetched news, and
   auto-published as static HTML via `.github/workflows/blog.yml`. Full
   reference: `docs/blog-pipeline.md`. Human safety valve: `admin.html`'s
   Blog tab (edit/force-publish/archive any post after the fact).
5. **Waterline Collections** (`/collections/`, public + client app + ops
   console + debtor payment links) — a debt-recovery business, built
   multi-segment: schools and estates live now; lenders (MFBs, digital
   lenders, finance companies, cooperatives) and service businesses on a
   waitlist until ops switch them on. Own tables (`cl_*`), own auth, own UI.
   Lenders are a *client segment* here, so lender/loan wording is fine under
   `/collections`; what stays out is the structured-finance product language
   (loan-book securitisation, SPVs, tranches, investors). Guarantors,
   references, relatives and employers are blocked for every segment. Full
   reference: `docs/collections.md`.
6. **School Fee Tracker** (`/fee-tracker/`, public, free) — an offline PWA
   for school bursars with no backend: records live only in the browser
   (IndexedDB). Optional handoff file uses the Collections school upload
   columns. Also downloadable as one offline HTML file and a starter-pack
   zip, **generated** by `scripts/build_fee_tracker_offline.py` (re-run and
   commit after editing the tracker; a test fails while they're stale). The
   website asks for an email before the download (ops → Leads → Fee tracker
   downloads). Full reference: `docs/fee-tracker.md`.

## Architecture

- **Frontend**: plain static HTML + vanilla JS, no build step, no framework.
  `index.html` is the public stealth page, `preview/index.html` is the
  password-protected product preview, and `admin.html` is the unified internal
  workspace. Shared look: `assets/tokens.css` (design tokens, loaded first on
  every page) + `assets/theme.css` (main site/blog/admin) or
  `collections/assets/cl.css` — see `docs/design-system.md`. Each
  API-calling page reads `window.WATERLINE_API_BASE` (set by
  `assets/config.js`, falls back to `http://localhost:8001` for local dev).
- **Backend**: FastAPI + SQLAlchemy + Postgres (`backend/app/`), routes in
  `backend/app/api/*.py`. Alembic migrations in `backend/alembic/`.
- **`admin.html`** is the only UI for live market data, WCDS validation and
  downloads, deals, SPVs, and founder profiles. It also has an "Explain this,
  simply" button that renders a plain-English tranche/waterfall walkthrough
  computed from the real per-period waterfall output, not restated
  assumptions.

## Local dev

`cd backend && uvicorn app.main:app --reload` (needs Postgres + pgvector —
`docker-compose.yml` in `backend/`, or Homebrew Postgres 16+pgvector). Static
frontend: `python3 -m http.server 5500` from repo root. Full details in
`backend/README.md`. `assets/config.js` in git is an intentional no-op
placeholder — don't hardcode a URL into it, that's what the deploy workflow
overwrites at push time.

## Production deployment — cPanel, GitHub Actions, FTP

Full mechanics in `DEPLOYMENT.md`. Summary: `.github/workflows/deploy.yml`
runs on push to `main`, deploys the static frontend and backend separately
over FTP to a cPanel account, using Phusion Passenger
(`backend/passenger_wsgi.py`, an ASGI-to-WSGI bridge via `a2wsgi`) to run the
backend.

### Current state

- **Frontend deploy pipeline is working** with an FTP account scoped to the
  live document root.

- **Access model:** `/` is public; `/preview/` has one Apache Basic Auth gate;
  `admin.html` uses its own API credentials. All data API routes require admin
  authentication. Only `/health` is public, and API docs are off in production.

- **Backend is live** under `/home/waterline/waterline_backend`, served by
  Passenger at `api.waterline.ng`. `bootstrap` FTP deployment stamps
  `tmp/restart.txt`; full server automation still needs SSH.

- **Postgres is live.** Since 2026-11-02 migrations apply **automatically**
  when Passenger starts the app (i.e. after every deploy):
  `passenger_wsgi.py` calls `app/migrate_on_start.py`, which runs
  `alembic upgrade head` under a Postgres advisory lock, logs to
  `tmp/migrate.log`, and lets the app start even if a migration fails. Turn
  it off with `AUTO_MIGRATE=false` in the server `.env`. Tier 1 seed data is
  loaded. Keep `DATABASE_URL` only in the server `.env`. Never
  copy database credentials into this repository.

- **SSH: blocked.** Ports 22/2222/22022 all timeout from outside, while
  cPanel (2083)/WHM (2087)/Webmail (2096) connect fine — looks like a
  firewall dropping non-allowlisted IPs rather than SSH being disabled
  outright. cPanel does have a browser-based Terminal (cPanel → Advanced →
  Terminal) that doesn't need SSH and goes over 2083, which is the
  documented fallback for running `pip install`, `alembic upgrade head`,
  and `CREATE EXTENSION vector` by hand. The GitHub Actions workflow has an
  *optional* SSH-based automation path (`CPANEL_SSH_HOST` etc., see
  `DEPLOYMENT.md`) that's simply skipped with a warning if unconfigured —
  it is currently unconfigured. Migrations no longer need it (see above),
  but a **new Python dependency still needs a manual `pip install`** via
  that Terminal, so prefer the standard library for new backend features.

- **cPanel access: currently unavailable to the owner** (since 2026-11-02).
  So nothing that needs the cPanel Terminal or the server `.env` can be done
  right now: new pip packages, cron entries, `.env` edits. That's why the
  recent Collections features use only the standard library, keep their
  settings in the database (Admin-editable, encrypted) and rely on
  automatic migrations.

- **Collections ops state (2026-11-07).** All of this is live on production;
  details are in `docs/collections.md`.
  - **Team:** Admins add, deactivate and reactivate ops users in ops → Team.
    2FA (TOTP) is optional per user and off by default (owner decision).
    Tosin Bashua (`tosinbashua@gmail.com`) runs collections with the **Ops**
    role and no 2FA. The owner is the Admin.
  - **Email:** ops → Channels holds the collections@waterline.ng mailbox
    login. Portal mail is sent through it, and replies are read over IMAP
    into the Inbox. Inbox → Sent log (the old Outbox) lists everything sent.
  - **WhatsApp:** Meta Cloud API, connected from ops → Channels. Since
    2026-11-08 the portal is on the **live number +234 911 310 4482**
    (verified name "Waterline"; phone number ID 1405717812630116, WhatsApp
    Business account 197998776723610, app 1135652565604978, portfolio
    "3d7 Technologies" 704327953862393). Meta's test number
    (+1 555 058 4319) is no longer used. IDs aren't secrets, but the token
    and app secret are only ever entered by the owner in the portal; never
    ask for them in chat. Templates are linked to `cl_wa_template` by
    Channels → Refresh status (also imports ones made by hand in WhatsApp
    Manager and marks ones Meta no longer has `NOT_ON_META`) or Submit
    templates; each row keeps its own language, which sends use.
  - **WhatsApp billing (2026-11-30):** the WhatsApp Business account has no
    usable payment method (an INR account from AiSensy; Meta support ticket
    #153734184). Since 2026-10-01 every delivered template is charged, so
    any send will fail with error **131042** until billing is fixed in
    Meta Business Suite → Billing & payments. The portal records it and
    shows a red banner in Channels. Nothing has ever been sent from the
    portal yet (`cl_wa_message` was empty on 2026-11-30).
  - **Expenses:** team members claim money they spent. Admins approve and
    mark claims paid in ops → Expenses.
  - **Owner's open to-dos:** fix **Meta billing** (131042 risk; INR/AiSensy
    account, ticket #153734184), enter the **app ID** in Channels, press
    Refresh status, then Submit templates for the prospect, document-pack
    and leads-digest templates; enter the mailbox password in Channels, and
    check `waterline_bank_details` in Config. Whether the daily-job cron was ever
    set up is unknown; until confirmed, an Admin uses "Run daily jobs now".

- **Collections additions (2026-11-12/13), all live; details in
  `docs/collections.md`:**
  - **Daily leads digest:** Leads → "Send today's digest" sends today's
    New prospects on WhatsApp (template `wl_internal_leads_digest_v1`) only
    to Config → `leads_digest_recipients` (Admin-edited). Owner's number
    is on the list; the template still needs submitting/approval in
    Channels (the old v1 row was never approved).
  - **Proposal letters:** a prospect → "Proposal letter": pre-filled,
    editable, Word (.docx via stdlib) or print/Save as PDF; kept in History.
  - **Facebook Page posts:** Facebook tab (write, link, image, now or
    scheduled, approval flow, debtor name/phone safety check). The
    "Waterline Collections" Page is **connected** (2026-11-13) via system
    user `waterline-collections` (app "Waterline", 3d7 Technologies
    portfolio). Config → `facebook_posts_need_approval` defaults to true.
    Two Save-and-check diagnostics commits (`95645cd`, `4610b16`, clearer
    errors / auto-find the Page from the token) are on the dev branch, not
    deployed: the owner got connected without them.
  - **Sales documents (branch `collections-sales-docs`, PR only, not deployed):**
    designed school/estate document packs (intro, how it works, pricing at
    the segment fee, anonymised sample report) in
    `backend/app/collections/sales_docs/`, a stdlib PDF writer, an unlisted
    per-prospect link `/collections/info/<token>`, and attach/link options in
    prospect email and WhatsApp (new MARKETING template
    `wl_prospect_<segment>_pack_v1` with a PDF header; needs the Meta app ID
    in Channels to submit). Migration `c8e5a2f7d1b4` adds two nullable columns.
  - Config boxes accept phone "smart quotes"; the recipients box takes
    plain numbers.
  - Facebook page images (profile, cover, intro post) were made for the
    owner in a session scratchpad; they aren't in the repo.
- **Facebook Page messages in the Inbox (branch `collections-messenger`, PR
  only, not deployed, 2026-11-25):** Messenger threads next to WhatsApp and
  email; replies only on an ops click, RESPONSE within 24 h, HUMAN_AGENT
  (sender confirms, no promotion) up to 7 days, never first contact, no
  other tags. Migration `f1c6b8a3e5d2` adds `cl_fb_contact` and
  `cl_fb_message`. Details in `docs/collections.md` → Inbox and Channels.
  **Owner to-dos before it works:** add `pages_messaging` (and
  `pages_manage_metadata`) to the system user token and save it again;
  enter the app secret under Channels → Facebook Page; set the Messenger
  webhook in the Meta App Dashboard (callback URL and verify token from
  Channels); click "Subscribe the Page to messages"; App Review (including
  Human Agent for replies after 24 h) and Business Verification.

- **WhatsApp test button and pack templates (2026-12-02, branch
  `collections-wa-test-and-pack-fix`, PR only, not deployed):** "Send a
  test" now sends an approved template of ours (estate intro first) with
  test values instead of `hello_world`, which this account doesn't have.
  The two `wl_prospect_*_pack_v1` templates were rejected by Meta because
  `{{org_name}}` appeared twice; the text now uses it once. Submit
  templates only POSTs rows not on Meta (NOT_SUBMITTED, ERROR,
  NOT_ON_META) and reports the rest as skipped. Live state that day: 12
  segment templates APPROVED, 4 prospect intro/follow-up and the leads
  digest PENDING, both packs ERROR. After deploy the owner must save the
  Meta **App ID** in Channels before pressing Submit templates (the packs
  need it for the sample PDF upload).

- **`CREATE EXTENSION vector;` unresolved, deliberately deprioritized.**
  Failed via phpPgAdmin's query box (it wraps every query in
  `SELECT COUNT(*) FROM (...) AS sub` for pagination, which chokes on DDL —
  not a real syntax error). Nothing in the app currently depends on
  pgvector (`backend/app/models/embedding.py`'s `document_embedding` table
  is unused elsewhere), so this only matters once semantic search actually
  gets built. Don't spend time on it unless that's the task at hand.

## Known decisions — don't "fix" these without reading why first

- **`data/market-intelligence/*.json` and `standards/wcds/samples/*.csv` are
  still in the repo, not deleted.** They are backend seed sources and private
  admin download sources; deleting them would break deployment or re-seeding.
- **`admin.html` is deliberately not linked from public navigation.** It is
  reachable only by direct URL (`/admin.html`). Its sensitive operations are
  gated by backend API authentication. Don't add public nav links to it.
- **Frontend and backend deploy as two independent FTP targets on purpose**,
  even though right now they'd resolve to the same account/root if
  misconfigured (see the guard above). This split exists because cPanel's
  Application Manager expects the Python app in its own directory, separate
  from the static docroot — don't collapse them into one job/target.
- **The backend API URL is injected at deploy time via `assets/config.js`**,
  not hardcoded into the HTML and not read from a build tool. If you're
  adding a new page that calls the API, follow the same pattern: `const
  API_BASE = window.WATERLINE_API_BASE || 'http://localhost:8001';`, and
  include `<script src="assets/config.js"></script>` in `<head>` before your
  page's own script block.

- **Collections decisions by the owner (2026-11-02):**
  - **The site's call/WhatsApp number is now +234 911 310 4482** (owner,
    2026-11-13). It lives in Config → `contact_whatsapp` (the live value;
    portal footers, letters and the public pages read it) and is also
    written into the public pages' HTML (FAQ, JSON-LD, before-JS text,
    terms, privacy) and the code default. Change all of them together.
    Earlier numbers: +234 903 410 4100 (until 2026-11-13), +234 809 410
    4100 (wrong). The earlier number was kept on the phone app and **not
    moved to the WhatsApp API** (coexistence reportedly isn't available for
    Nigerian numbers, so moving is one-way). The new number **is** on the
    WhatsApp API: the portal has used it since 2026-11-08 (see Collections
    ops state).
  - **Outreach limits stay as they are** (1 a day, 2 a week per debtor). The
    owner asked to remove them, then said "leave for now" after hearing the
    WhatsApp-ban and harassment-rule risks. Inbox replies to someone who
    wrote in don't count toward them.
  - The contact window is not enforced (since 2026-10-10).
- **Ask before building, and don't deploy unasked.** The owner wants options
  first ("tell me what's possible before you start building"). Pushing to
  `main` deploys to production, so only push when they've asked for it to
  go live.

## Where to look next

- Full deploy secrets/variables reference and one-time cPanel setup steps:
  `DEPLOYMENT.md`
- Backend local setup: `backend/README.md`
- WCDS spec/validation rules: `standards/wcds/`, `backend/app/ingest/`
- SPV eligibility/sizing/waterfall logic: `backend/app/spv/`
- Blog pipeline (generation/QA/publish, secrets, how to extend):
  `docs/blog-pipeline.md`
