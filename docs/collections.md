# Waterline Collections — operating reference

Debt-recovery product at `waterline.ng/collections`, built on the existing
stack: static HTML + vanilla JS under `collections/`, FastAPI routes under
`/collections/*` in `backend/app/collections/`, Postgres tables prefixed `cl_`.
It shares no UI, routes or auth with the structured-finance product. Lenders
are a client *segment* of Collections (see below), so lender wording is fine
here; the structured-finance product language (SPVs, tranches, investors,
loan-book securitisation) stays out.

## Segments

Everything that differs between client types lives in one registry,
`backend/app/collections/segments.py`. Each segment defines:

- **Client types**, for example "Secondary school" or "Microfinance bank".
- **Wording**: parent, resident or borrower, and what the reference is
  called.
- **Upload columns**, including the client's own reference column
  (admission number, unit, loan reference).
- **Message templates**, plus its own banned wording on top of the global
  conduct check.
- **Conduct policy**: contact window, frequency limits, sequence and plan
  rules.
- **Verification checklist**. Lenders add licence verification.
- **Default fee schedule** and any extra sign-up fields (for example a
  lender's licence).

| Segment | Default status | Notes |
| --- | --- | --- |
| `school` | live | optional child first name; `admission_number` reference |
| `estate` | live | `unit` reference; bans eviction/disconnection wording |
| `lender` | waitlist | `loan_reference` required, days past due, disbursement date; default fee tiered by debt age; **needs an Admin-confirmed policy review (after counsel) before it can go live** |
| `service` | waitlist | gyms, clubs, ISPs, subscriptions |

**Switching a segment on** (ops → Segments, Admin only):

- Set a segment to live, waitlist or hidden.
- Status controls only the landing page and new sign-ups. Existing clients
  of a segment keep working.
- The landing page cards and the sign-up list come from
  `/collections/public/config`, so switching needs no deploy. The hero
  copy is static and only mentions schools and estates; update it when
  lenders go live.
- Ops can **tighten** a segment's conduct policy (later start, fewer
  messages, slower sequence, fewer contact days) but never loosen it past
  the baseline. `validate_policy_override` enforces this.
- Ops can also change a segment's default fee for new clients.

**Adding a new segment**:

1. Add a `Segment(...)` definition. `_check_definitions` (run in the tests)
   rejects definitions that are missing core columns, have an incomplete
   template set or declare a third-party column.
2. Deploy.
3. Switch it on in ops when ready.

No migration is needed.

## Fees and fee proposals

Each client has a fee schedule stored as JSON:

- **Flat**: `{"type": "flat", "percent": 20}`.
- **Tiered by how overdue the debt was when paid**:
  `{"type": "tiered_by_age", "tiers": [{"max_days": 90, "percent": 15}, …, {"max_days": null, "percent": 25}]}`.

Debt age is counted from the account's due date. Without a due date, it's
the days past due given at upload plus the time since. Without either, it's
the time since upload. The rate applied is stored on each payment and each
invoice line, and the invoice shows an effective rate.

New clients get their segment's default. A client may **propose** a
different fee:

- **When**: at sign-up (a flat rate) or from Settings (flat or tiered).
- **Only one pending at a time**: a newer proposal replaces the older one.
- **Decision**: a Waterline Admin approves or rejects it in ops → Fee
  proposals. The client is emailed either way.
- **Effect**: approval applies to payments confirmed from then on; fees
  already calculated never change. Ops can also set a client's schedule
  directly (Clients → Limits & fee).

## Balance updates

An "update balances" upload changes existing open accounts, matched on the
client's own reference.

- **Higher balance**: added (interest, new charges).
- **Lower balance, reason `payment`** (the default): recorded as a
  client-recorded, confirmed payment, so the normal fee rules apply. A
  balance update can't quietly skip a recovery.
- **Lower balance, reason `correction`**: only adjusts the balance.
  Correcting to zero withdraws the account (no fee).

Disputed and closed accounts are refused.

## Adding one person by hand

`POST /collections/client/accounts` (Uploads → "Add one by hand") takes the
segment's upload columns as a form. Same validation, duplicate check and
attestation as a file; unknown fields (guarantors, relatives …) are refused.
It's recorded as a one-row imported batch named "Added by hand", so audit,
default recovery rules and the account timeline work the same.

## Prospects (Waterline's own sales outreach)

Ops → Leads is a small CRM for organisations we want as clients. The
migration `a7c4e91b2d30` creates `cl_prospect_list`, `cl_prospect` and
`cl_prospect_touch` and loads "Waterline Collections — First 20 Prospects"
(14 schools in Lagos/Abuja, 5 facility managers, 1 gym).

- Only an organisation's official, published contacts — no personal emails
  or numbers. Stored in plain text for that reason (and so the list can be
  seeded by migration).
- Named heads may be out of date: messages greet the role ("Dear Head of
  School", "Dear Facility Manager") until ops tick "confirmed".
- **Email** sends from the app via SMTP (kind `prospect` in `cl_email`) with
  Reply-To set to the `contact_email` config, so replies land in the
  Collections inbox. **WhatsApp** is sent from the portal through the Cloud
  API ("Send on WhatsApp", `POST /collections/ops/prospects/{id}/whatsapp`,
  `prospects.send_whatsapp`). Outside WhatsApp's 24-hour window (the
  prospect hasn't messaged us on WhatsApp in the last day, which includes
  every first message) only an APPROVED MARKETING template can go:
  `wl_prospect_{school,estate}_{intro,follow_up}_v1`, built in
  `prospects.wa_template_specs()` from the WhatsApp drafts plus the footer,
  with variables `recipient` ("Head of School" or the confirmed name),
  `sender_first` and `org_name`; the rest of the wording is fixed per
  segment, so the compose box is read-only. Inside the window ops can type
  any text (the footer is still added). Other segments have no prospect
  template, so they can only be messaged on WhatsApp after they write in.
  Each send is a `cl_wa_message` row with `prospect_id` and a
  `cl_prospect_touch` linked by `wa_message_id` (alembic `b9d2e6f1a3c7`), so
  History shows sent / delivered / read / failed. The templates are
  submitted and synced with the rest under Channels.
- **Leads** is one pipeline: prospects plus the website waitlist sign-ups
  (`cl_waitlist`, statuses New / Contacted / Invited, changed in the row).
  It sorts by date added, newest first (or "Best fit first", prospects by fit
  then sign-ups). Filters: status, and list — All leads, "Waitlist sign-ups",
  "No list" (prospects added by hand) or a named list. Opening any page from
  the menu clears leftover filters (`?plist=` etc.) so new leads aren't
  hidden. Home shows "New leads" (new prospects added today + New waitlist
  sign-ups), with each part linked. The merge is done in `ops.js` on top of
  the unchanged `GET /prospects` and `GET /waitlist`.
- Every message gets a fixed footer (3D7 Technologies Limited, RC 6979200,
  contact number, and "reply 'no thanks'"). Ops can edit the body, not the
  footer.
- Rules (`prospects.check_can_message`): "Do not contact" blocks all
  channels; one message per organisation per Lagos day; three unanswered
  messages is the limit until a reply is logged.
- Statuses: New → Contacted → Replied → Interested → Signed up, or Not
  interested / Do not contact. Delete (Admin only) erases the organisation
  and its history, for erasure requests.

### Proposal letters

A prospect's page → **Proposal letter** (Ops and Admin; `GET
/collections/ops/prospects/{id}/letter`, code in `proposal_letter.py`) opens
a letter pre-filled from who it's going to: segment wording (fees vs.
service charges, parents vs. residents), the organisation's address, the
named head only once ops have confirmed them (otherwise "The Head of
School" / "Dear Head of School … Yours faithfully"), the segment's current
default fee, and the sender's name. Everything except the letterhead is
editable; edits are kept in the browser (localStorage) until "Start again".

- **Download Word**: `POST …/letter.docx` builds a real .docx with the
  standard library (`zipfile`, no new pip package).
- **Print / Save as PDF**: the browser's print dialog with an A4 print
  layout; PDF comes from "Save as PDF" (iPhone: Print → Share → Save to
  Files). `POST …/letter/printed` records it.
- Both keep the final text in the prospect's History as a **Letter** entry
  and in the audit log. A letter doesn't change the prospect's status or
  count towards the one-a-day / three-unanswered messaging limits.

### Sales documents (document packs)

Designed packs for **schools and estates**, kept in the repo under
`backend/app/collections/sales_docs/`: `<segment>.json` (the words),
`pack.html` + `pack.css` (layout and brand styles) and `images/*.svg` (logo
and illustration, inlined). Four pages: a one-page introduction, how it
works, pricing at the segment's current default success fee (Segments; 20%
unless changed, tiered fees shown as tiers) with a worked example, and a
sample monthly report. The report is fixed, made-up data with references
like `P-0142` / `R-0217`: no real debtor name appears. Only the
organisation's name and the fee are filled in from the record.

- **Library**: Leads → **Sales documents** (`GET /collections/ops/sales-docs`)
  previews each pack with a placeholder name, downloads a sample PDF and shows
  the WhatsApp pack template's status.
- **Per prospect**: a prospect → **Document pack** previews their copy.
  Print / Save as PDF uses the browser (like the proposal letter); Download
  PDF is the server-built file that gets attached. Both are noted in History
  as a **Document** entry (not a message: no status change, no limits used).
- **PDF**: built with the standard library (`app/collections/pdf.py`, the
  standard Helvetica fonts, nothing embedded). Same content and layout as the
  HTML, drawn more simply. ₦ shows as "NGN" (not in the PDF fonts).
- **Private link**: `/collections/info/<token>` (32-character random token in
  `cl_prospect.doc_token`; `.htaccess` rewrite, `robots.txt` disallow,
  noindex/no-referrer). The static page fetches `GET
  /collections/public/info/<token>` (rate-limited) and shows the pack with a
  Print and a Download PDF button (`…/info/<token>.pdf`). Opening it sets
  `doc_viewed_at`, shown as "Last opened". Ops make the link on the pack
  page or by sending it; **Turn off** clears the token at once (a new
  address is made next time).
- **Email**: the compose box has "Attach the document pack (PDF)" and "Add
  the pack link" (a line before the footer). The touch and the Sent log note
  `[Document pack attached: …]`.
- **WhatsApp**: outside the 24-hour window, "Attach" sends the MARKETING
  template `wl_prospect_<school|estate>_pack_v1`, whose header is the PDF:
  it's uploaded to `/<phone number id>/media` for each send and the media id
  goes in the header parameter. Its wording is fixed, so no link. Inside the
  window, typed text can get the link and/or go as the caption of the PDF
  (1,024 characters max). Template submission needs a sample document, sent
  through Meta's Resumable Upload API, which needs the **Meta app ID**
  (Channels → WhatsApp → App ID; not a secret). Without it Submit marks the
  pack templates "Not accepted" with that reason and submits the rest.
  The pack's text names `{{org_name}}` only once ("a short guide for
  you"): Meta rejected the first version, which used it twice, with
  "component of type BODY is missing expected field(s) (example)" (it counts
  every placeholder but takes one example per named variable). The payload
  builder now refuses any template that repeats a variable.

### Daily leads digest (internal, WhatsApp)

Leads → **Send today's digest** (Ops or Admin; `GET/POST
/collections/ops/leads-digest[/send]`, code in `leads_digest.py`) sends the
prospects created today (Lagos date) that are still **New** to our own team:
one WhatsApp message per number in Config → `leads_digest_recipients`, each
logged in Inbox → Sent log as "Daily leads digest".

- Template `wl_internal_leads_digest_v1` (UTILITY, English; wording in
  `whatsapp.LEADS_DIGEST`, not in `cl_message_template`). It's part of
  Channels → Submit templates / Refresh status like the segment templates.
  Each line: organisation, city, phone, why they fit (`fit_note`, else the
  fit level). WhatsApp parameters can't contain line breaks, so the list is
  one numbered line, cut short with "…and N more in the portal" past ~660
  characters.
- Recipients: only an Admin can edit the list (Config). Numbers are
  normalised to E.164 on save; Nigerian local formats and `+` international
  numbers are accepted; at most 10. `whatsapp._send` refuses any
  `wl_internal_*` template to a number not on its list, before calling Meta.
- A recipient who already got today's digest is skipped; the UI asks before
  re-sending. Nothing is sent when there are no new prospects or the template
  isn't approved yet. (Only if the portal is ever back on Meta's test
  number must recipients also be on its allowed list.)

## Facebook Page posts (ops)

Ops → **Facebook** (code: `facebook.py`, `api/ops_facebook.py`, table
`cl_fb_post`, migration `e2b7f4a9c6d1`) writes posts to the Waterline
Collections Facebook Page: text, an optional link (Collections home,
schools or estates page, or any https address) and one optional JPG/PNG
image (5 MB, private storage), published now or scheduled 10 minutes to 30
days ahead (Lagos time).

- **Connection** (Channels, Admin only): Page ID and a Page access token
  from a system user with `pages_manage_posts` and `pages_read_engagement`.
  Stored encrypted in `cl_channel["facebook"]`, never returned. "Save and
  check" asks Facebook for the Page name. Posting to our own Page doesn't
  need Meta App Review.
- **Who publishes**: Config → `facebook_posts_need_approval` (default
  true). When true, Ops "Send for approval" (Admins are emailed) and an
  Admin approves (publishes) or rejects with a reason; when false, Ops
  publish directly. Admins can always publish. Anyone can save drafts.
- **Statuses**: Draft → Pending approval → Scheduled / Published, or
  Rejected, Failed (Facebook's error is kept; edit and retry) and Cancelled
  (a scheduled post withdrawn before it went out).
- **Scheduling** is Facebook's own (`published=false` +
  `scheduled_publish_time`), so it doesn't depend on our cron. Opening the
  Facebook tab asks Facebook about scheduled posts whose time has passed and
  marks them Published with their link.
- **Images** are uploaded unpublished first, then attached to the post. A
  photo post can't carry a link preview, so the link is added to the text.
- **Safety check** (`facebook.check_safe`, on save, submit and publish):
  refuses text or a link containing a debtor's name (full name, or first +
  last in either order; single-word names are skipped) or a debtor's phone
  number (matched by blind index). The message doesn't repeat what matched.
  Images can't be checked; the tab tells ops to check them.
- Every step is in the audit log (`facebook.post_*`, `channel.facebook_saved`).

## Draft with AI (ops, optional)

A **Draft with AI** button writes a first draft into the box ops already
edit. It's on a prospect's message box (Email, and WhatsApp while their
24-hour window is open, since outside that the template wording is fixed).
With **Attach the document pack** ticked, it drafts a cover note for the pack.
It's also on the Facebook composer: **Shout-out to a client**, which drafts a
thank-you post about an approved client. Code: `app/collections/ai_drafts.py`
and `api/ops_ai.py`; UI in `assets/ops.js`.

- **A person sends, never the AI.** The endpoints only return text. After a
  draft, Send / Publish / Send for approval stay off until the operator
  changes the text. The normal send endpoints then apply every usual rule
  and add the footer as always.
- **What the model sees**: only fields already on the record, which are the
  organisation name, city, segment and (for prospects) "why they fit". It
  never sees contact names, emails, phones, notes, history or anything about
  debtors. A fixed system prompt (`ai_drafts.SYSTEM_PROMPT`) sets Waterline's
  conduct rules: no threats, no shaming, no debtor names, and the footer is
  ours and stays.
- **Output check**: a draft with enforcement, threat or "tell others"
  wording, or the name or phone number of anyone in our debtor records
  (`facebook.check_safe`), is refused and not shown.
- **Model**: the blog's OpenRouter client and free fallback chain
  (`OPENROUTER_API_KEY`, `OPENROUTER_WRITER_MODEL`), 45 s per model. There is
  no paid provider. If the key isn't set in the server `.env`, or every free
  model fails, ops see a clear error and the box is left unchanged.
- **Logged**: each draft is `ai.drafted` (or `ai.draft_refused`) in the
  audit log with the record, kind and model, but not the text. Sends and
  posts that started from a draft carry `"ai_assisted": true` in
  `prospect.emailed`, `prospect.whatsapp_sent` and `facebook.post_created` /
  `facebook.post_edited`.

## Inbox and Channels (ops)

- **Channels** (Admin only): enter the collections mailbox login
  (`collections@waterline.ng` and its webmail password). It's stored
  encrypted in `cl_channel` and never returned by the API. Once saved, every
  portal email is sent through that mailbox (SMTP, default
  `mail.waterline.ng:465`), so replies come back to it; without it, the
  server's `SMTP_*` env vars are used as before. "Send test email" checks
  sending and logs in to the mailbox to check reading.
- **Inbox** (all ops): `mailbox.py` reads the mailbox over IMAP, read-only
  (`EXAMINE` + `BODY.PEEK`, so webmail is untouched). It checks when the
  Inbox is opened (at most every 2 minutes), on "Check mail now" and in the
  daily job. The first check looks back 14 days. Each message is matched by
  In-Reply-To to the email we sent (every `cl_email` row now has a
  `message_id`), then by the sender's address. Debtor "STOP" opts out on
  every channel. Prospect "no thanks" sets Do not contact. Any other debtor
  reply counts as a response. Auto-replies are filed as handled. Unmatched
  mail has its own filter (Not matched).
- **One conversation list.** Inbox → "All conversations"
  (`GET /inbox?view=everyone`) lists everyone we heard from *or* wrote to —
  debtors, prospects and clients — newest activity first, with the latest
  message either way ("You: …" when it was ours). Opening one shows the
  person's whole timeline across email, WhatsApp and SMS marked sent, plus
  replies logged by hand (`logged_replies` on `/inbox/thread`). Team-only
  messages (leads digest, notices to staff) aren't conversations. The other
  views (`needs_reply`, `unmatched`, `all`) are unchanged.
- **Replies from the Inbox** go by email, threaded to the person's message.
  They are *not* outreach: no `OutreachItem`, no daily/weekly limits. Debtor
  replies still pass the forbidden-wording check, and opted-out debtors and
  Do-not-contact prospects can't be written to. A failed send stays in the
  Sent log. With no message from them yet there's nothing to reply to: new
  messages go through the Outreach queue (debtors) or the prospect's page.
- **Sent log** (Inbox → Sent log; was the Outbox, `GET /outbox`): every
  `cl_email` row plus WhatsApp/SMS queue items marked sent, newest first,
  with channel and "Failed or not sent" filters. Each row carries
  `party_type`/`party_id` so it opens the conversation.
- **Logged replies** (Inbox → Logged replies; was Replies, `GET /replies`):
  replies logged by hand in the last 14 days, each linked to the debtor's
  conversation.
- **WhatsApp** (`whatsapp.py`, Meta's WhatsApp Cloud API, called with
  `urllib` so no new package is needed). An Admin saves the phone number ID,
  WhatsApp Business account ID, a permanent system-user token and the app
  secret under Channels. The token and secret are encrypted in `cl_channel`
  and never returned. "Save and check" asks Meta for the number to prove
  they work. Since 2026-11-08 it is the **live number +234 911 310 4482**
  (verified name "Waterline"; phone number ID 1405717812630116, WhatsApp
  Business account 197998776723610, app 1135652565604978, portfolio 3d7
  Technologies 704327953862393), the same number as the site's
  (Config → `contact_whatsapp`). Meta's test number (+1 555 058 4319, phone
  number ID 1335405489665397) is no longer used. Channels shows which kind
  of number is connected (`number_mode`: test if the display number starts
  +1 555 or the phone number ID is a known test one, live otherwise,
  unknown until Save and check), and a hint when the app ID is empty.
  - **Billing (131042):** since 2026-10-01 Meta charges every delivered
    template, and the account has no usable payment method (INR account
    from AiSensy, ticket #153734184). A send refused with **131042** shows
    plain-English text ("…no working payment method (Meta billing)…
    Nothing was sent."), is kept failed in Inbox → Sent log, and sets
    `billing_blocked_at` in `cl_channel.state` (also from a failed
    delivery status on the webhook). Channels shows a red banner until the
    next successful send clears it. 131049 (Meta limiting marketing to that
    person) and 132001 (template not in this language) have friendly text
    too.
  - **Templates:** "Submit templates" sends each live segment's active
    templates to Meta as `wl_<segment>_<key>_v<version>` (UTILITY, except
    `PLAN_OFFER` which is MARKETING; named parameters = our placeholders).
    WhatsApp refuses empty parameters, so a template with `{{discount_line}}`
    also gets an `_nd` variant without it. A name Meta already has (e.g.
    made by hand in WhatsApp Manager) is linked into `cl_wa_template` with
    its id, status and language instead of being submitted again. Editing a
    template makes a new version that has to be submitted again.
    Pressing Submit again only POSTs rows that aren't on Meta
    (`NOT_SUBMITTED`, `ERROR`, `NOT_ON_META`); everything else (APPROVED,
    PENDING, IN_APPEAL, PAUSED…) is left alone and counted as "skipped" in
    the result and toast. A `REJECTED` name can't be POSTed again (Meta
    refuses an existing name): its reason says to edit or delete it in
    WhatsApp Manager first. The payload is built by
    `whatsapp.build_template_payload` (pure, unit-tested): every BODY with
    `{{variables}}` carries `example.body_text_named_params`, one per
    variable in order of first appearance (the spec's example, then
    `EXAMPLES`, then "Example"); a DOCUMENT header carries
    `example.header_handle`. When Meta refuses a submission, the row's
    reason keeps Meta's message plus what was sent (component types and
    variable names only, never values).
  - **Send a test** (Admin) sends one of our own APPROVED templates, not
    Meta's `hello_world` (this account doesn't have it: error 132001). It
    picks `wl_estate_intro_v2`, then `wl_school_intro_v2`, then any other
    approved debtor template without a variant (never internal or
    prospect ones), in the row's own language, filled with obvious test
    values ("Test", "Waterline test message", "₦0.00",
    https://waterline.ng). A number typed as 0803… gets +234. With no
    approved template nothing is sent and it says to press Submit
    templates, then Refresh status. A failure says which template was used
    ("Test failed using wl_estate_intro_v2: …"); 131042 still sets the
    billing banner and a later successful send clears it.
  - **Refresh status** reads every page of the account's templates (name,
    status, reason, id, language, category). For each template we use with
    no `cl_wa_template` row it **imports** the one Meta has; existing rows
    get status, reason, id and language updated; a row whose name Meta no
    longer has becomes `NOT_ON_META` ("Not found on WhatsApp (deleted or
    never created)"), except rows already `NOT_SUBMITTED` or `ERROR`, which
    keep their own reason. Submit treats `NOT_ON_META` like
    `NOT_SUBMITTED`. Templates we don't use (e.g. Meta's `hello_world`) are never
    imported. When a name exists in several languages, the approved one is
    preferred, then `en`, `en_GB`, `en_US`.
  - **Language:** each `cl_wa_template` row has its own `language` (alembic
    `e7a3c5d9b2f8`; NULL = the channel default `en`). Sends use it, so a
    template made by hand in WhatsApp Manager as `en_US` is sent as
    `en_US`. Channels lists the language and flags any that isn't `en`.
  - **Version 2 (Nov 2026):** Meta deleted the 12 English v1 templates and
    blocks those names until about 8 Dec 2026. The same wording was
    resubmitted in WhatsApp Manager as `wl_{school,estate}_{intro,reminder,
    plan_offer,instalment_due,dispute_resolved}_v2` plus
    `wl_{school,estate}_reminder_v2_nd`. Alembic `a7c3e9f2d4b8` copies each
    active v1 `cl_message_template` row to an active v2 (same body),
    deactivates v1 and moves unsent queue items to version 2; new databases
    start at version 2. Old v1 `cl_wa_template` rows stay as history.
    `wl_internal_leads_digest_v1` is unchanged.
  - **Queue:** items store the values they were built from
    (`render_values`). When the item's template version and variant is
    APPROVED, the card shows "Send on WhatsApp" (and "Send all"). It runs
    the same `_check_sendable` rules as Mark sent, sends the template and
    records the item as sent. Otherwise the card says why (not connected,
    or the template isn't approved yet) and offers SMS or Skip; there's no
    wa.me fallback any more. (The public pages' "WhatsApp us" links are
    unchanged.)
  - **Webhook:** `/collections/whatsapp/webhook`. GET is Meta's verification
    using the verify token shown on Channels. POST must carry a valid
    `X-Hub-Signature-256` for the app secret. Incoming messages land in the
    Inbox (matched by the number we last messaged, then a debtor's
    `phone_index`, then a prospect's phone; STOP opts out). Statuses move
    `cl_wa_message` through sent, delivered and read (never backwards) or
    failed.
  - **Inbox replies on WhatsApp** are free text, so they are only allowed
    within 24 hours of the person's last WhatsApp message (Meta's rule).
    After that, reply by email or wait for the next template in the queue.
    Media (photos, PDFs) is noted in the Inbox but not downloaded yet.
- **Facebook Page messages (Messenger)** (code: `messenger.py`,
  `api/facebook_webhook.py`, Inbox code in `api/ops_messages.py`; tables
  `cl_fb_contact`, `cl_fb_message`; migration `f1c6b8a3e5d2`). Branch only,
  not deployed.
  - **Connection** reuses Channels → Facebook Page (same `cl_channel["facebook"]`
    row as Page posts). Added there: the app secret (encrypted, never
    returned; checks webhook signatures), a generated verify token, the
    callback URL to paste into Meta, and "Subscribe the Page to messages"
    (`POST /<page id>/subscribed_apps` for `messages`, `messaging_postbacks`,
    `message_deliveries`, `message_reads`). The token also needs
    `pages_messaging` (and `pages_manage_metadata` to subscribe).
  - **Webhook:** `/collections/facebook/webhook`. GET verifies with the
    verify token; POST must carry a valid `X-Hub-Signature-256` for the app
    secret. Only events for our Page are used; echoes of our own messages
    are ignored. A message or button tap (postback) from a person creates or
    updates their `cl_fb_contact` (Page-scoped ID, encrypted, blind index
    `psid_index`; name from the User Profile API when allowed) and lands in
    `cl_inbound` with channel `Messenger`. Threads are "Not matched"
    conversations of kind Messenger (a PSID can't be matched to a debtor).
    STOP opts the person out of Messenger replies; START undoes it.
    Delivery and read receipts move `cl_fb_message` to delivered/read.
  - **Sending** (Send API, `POST /<page id>/messages`) only happens when
    someone in ops clicks Send in the Inbox. Nothing automated, no bulk.
    - We never start a conversation: a reply needs a contact, and a contact
      exists only because the person messaged the Page.
    - Within 24 hours of their last message: `messaging_type: RESPONSE`.
    - 24 hours to 7 days: only `MESSAGE_TAG` + `HUMAN_AGENT`, and only when
      the sender ticks "This is my own reply to their enquiry, with no
      promotional content" (recorded in the audit log). Needs Meta's Human
      Agent permission for the app (App Review).
    - After 7 days: refused until they write again.
    - No other tag is ever sent (`messenger.ALLOWED_TAGS`). ACCOUNT_UPDATE
      and the other tags Meta removed on 27 April 2026 fail with error 100.
  - Sent log: filter "Messenger"; failed sends are kept with Meta's error.

## Team expenses (ops)

Ops → Expenses (`api/ops_expenses.py`, table `cl_expense`):

- Any ops user adds a claim: date (not in the future), amount in naira
  (stored in kobo, up to ₦10m), category, what it was for, and an optional
  receipt (JPG/PNG/PDF ≤5 MB, private storage, 15-minute signed links). They
  see only their own claims, and can delete one while it's still
  Submitted.
- "Where to pay you" stores the person's bank, 10-digit account number and
  account name, encrypted on `cl_ops_user.payout_details`. Only Admins see it.
- Admins get "To pay" (what's owed per person, with bank details, plus paid
  this month), "All claims" and "My expenses". Claims go Submitted →
  Approved → Paid, or Rejected with a reason the person sees. "Mark paid"
  also works on a Submitted claim and takes an optional transfer reference.
- Emails: Admins on a new claim; the person when it's rejected or paid.
  These go through the collections mailbox if it's connected, otherwise
  they're only logged. Every step is in the audit log.
- The portal records the payment; the money itself is sent from the bank.

## Map

| Path | Who | File |
| --- | --- | --- |
| `/collections/` | Public landing (segment cards + waitlist) | `collections/index.html` + `assets/landing.js` |
| `/collections/signup/`, `login/`, `verify/`, `reset/` | Clients | `assets/auth.js` |
| `/collections/app/…` (dashboard, uploads, uploads/new, accounts, accounts/<id>, confirmations, disputes, invoices, settings) | Clients | `assets/app.js` (picks the page from `<body data-page>`) |
| `/collections/ops/` | Waterline ops (pages via `#hash`; see "Ops console layout") | `assets/ops.js` (API: `api/ops.py`, `api/ops_messages.py`) |
| `/collections/p/<token>` | Debtors | `p/index.html` + `assets/pay.js` (~25 KB total) |
| `/collections/privacy/`, `terms/` (DPA at `terms/#dpa`) | Public | static (**drafts, need a Nigerian lawyer's review before launch**) |

`collections/.htaccess` rewrites `p/<token>` and `app/accounts/<uuid>`. A
plain local static server can't do that, so in local dev use
`/collections/p/?t=<token>` (account links switch to `view/?id=` on localhost
automatically).

Backend modules: `models.py` (schema), `service.py` (account, payment and
dispute state changes), `outreach.py` (queue and conduct rules), `billing.py`
(invoices and daily jobs), `templates.py` (fixed message templates and the
forbidden-wording check), `upload.py` (CSV/XLSX validation), `crypto.py`
(field encryption, blind indexes, signed URLs), `auth.py` (sessions and rate
limits), `api/*.py` (thin HTTP handlers).

## Auth model

- **Clients**: email + bcrypt password. A bearer token is kept in
  localStorage and sent in the `Authorization` header. There are no cookies,
  so a cross-site request can't carry the credential. That is how the
  build meets the CSRF requirement. Client sessions last 7 days.
- **Ops**: separate `cl_ops_user` table. Login needs a password, plus a TOTP
  code for users who have 2FA on. The token is kept in sessionStorage and the
  session lasts 12 hours. Admins add, deactivate and reactivate ops users in
  the console's **Team** tab, and choose per user whether 2FA is required (off
  by default since 2026-11-02, owner decision; an empty `totp_secret` means
  no 2FA). Deactivating someone ends their sessions at once. When 2FA is on,
  the secret is shown once at creation. Everyone can change their own
  password under **My account**. The first Admin is still created on the
  server with
  `python scripts/collections_create_ops_user.py --name … --email … --role Admin`
  (always with 2FA), and that script's `--reset-totp` re-issues a secret.
  Only `Admin` can edit templates, config, fees and data deletion, and manage
  the team.
- **Debtors**: an unguessable 43-character token in the link. Any problem
  with the token returns the same 404. The link dies 30 days after the
  account closes. Ops can reissue a link, which revokes the old one.
- Every client handler loads rows through `_owned()`, which scopes them to
  the caller's `client_id`. `tests/test_collections_api.py::test_client_a_cannot…`
  covers this.
- Rate limits use an in-process sliding window, counted per Passenger worker.

## Rules enforced in code (each covered by tests)

The values below are the baseline policy. Each segment uses it unless ops
have tightened it (see Segments).

- Contact window is 08:00–19:00 WAT, Monday to Saturday, with no public
  holidays. The holiday list is the `public_holidays` config (moveable feasts
  are estimates, so update them yearly). **Only enforced when the
  `enforce_contact_window` config is true — off by default since 2026-10-10
  (owner decision), so the queue builds every day and messages can be marked
  sent at any time.** When on, sending outside the window is refused at
  **mark-sent time**, not just at queue build. Turn it on before opening the
  lender segment (CBN/FCCPC conduct rules expect fixed contact hours).
- At most 1 message per day. This is also a database unique constraint on
  (account, day).
- At most 2 messages per rolling 7 days. The window is **7 WAT calendar
  days** (today + 6). A 168-hour window would block the spec's own Day 7 plan
  offer.
- Sequence: Day 0 intro → Day 3 reminder → Day 7 plan offer → weekly. After
  6 messages with no response the account becomes Unresponsive. Any reply,
  plan, proof or dispute resets the count.
- Plan holders get only `INSTALMENT_DUE`: once from 2 days before the due
  date, and once 1+ days after a missed date. If an instalment is more than
  14 days late (`plan_broken_after_days`), the plan becomes Broken and the
  normal sequence resumes.
- Queued items are pulled immediately on opt-out, dispute, pause, withdraw
  or client suspension.
- **Email fallback**: when ops skip a phone send and the debtor has an email
  address, the same text goes by email and counts as that day's message.
  Turn this off with `email_fallback_enabled`.
- **List-Unsubscribe** (approved 2026-12-06): outreach email (the
  `debtor_outreach` fallback above) carries `List-Unsubscribe` with a signed
  one-click link plus `mailto:collections@waterline.ng?subject=unsubscribe`,
  and `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058). The
  link is on the API: `/collections/d/unsubscribe/<account id>/<sig>`, an
  HMAC of the account id with the collections signing key that never
  expires. GET only shows a "Stop messages?" confirm page (link scanners
  fetch GET URLs); POST opts the debtor account out exactly like STOP
  (`service.opt_out`, audit `via: "email unsubscribe"`). A bad signature is
  404. Opt-out is per debtor account; no new column. Transactional mail
  (receipts, ops alerts, approvals, password resets, expenses) has no such
  headers.
- Templates must contain `{{client_name}}`, "via Waterline", `{{link}}` and
  "Reply STOP to stop messages." Threats, enforcement, blacklisting,
  exams/results/exclusion, shaming and third-party disclosure are rejected.
  The spec drafts of PLAN_OFFER, INSTALMENT_DUE and DISPUTE_RESOLVED lacked
  "via Waterline" (and DISPUTE_RESOLVED lacked the STOP line), so the
  defaults add them with minimal wording changes.
- Uploads reject any column outside the template.
  `dependant_first_name` must be a single word (no surnames). The row cap
  starts at `first_upload_row_cap` (500) and ops can raise it per client.
- If more than 15% of a batch opts out or disputes, the client is flagged.
- Messenger: no message to anyone who hasn't messaged the Page; standard
  replies within 24 hours of their last message; after that only a
  HUMAN_AGENT-tagged reply, confirmed by the sender, within 7 days; nothing
  after 7 days; no other message tags; only sent when an ops user clicks Send.

## Money and fees

All amounts are integer kobo. A payment is **fee-eligible** when:

1. the client confirmed it,
2. the account had a Sent message on or before the payment date (WAT day),
   and
3. the payment date is within `attribution_days` of the most recent such
   message.

Withdrawn accounts and reversed confirmations never count. The fee is
`amount_confirmed × the rate from the client's fee schedule` (see Fees and
fee proposals), rounded half-up to the kobo.

If a debtor pays the discounted full amount by the deadline, the client's
confirmation writes off the discount and the balance goes to zero.
"Undo confirmation" is allowed until the payment is on an issued invoice.

Invoices are drafted on the 1st for the previous month's confirmations, by
WAT confirmation date. Re-drafting adds new lines to an existing draft. Ops
issue the invoice, which emails the client with Waterline's bank details
(the `waterline_bank_details` config, **set this before launch**), and mark
it Paid. An Issued invoice past its due date becomes Overdue. More than 30
days overdue flags the client, and ops decide whether to suspend.

## Data protection

- Encrypted at rest (Fernet, `COLLECTIONS_ENCRYPTION_KEY`): debtor name,
  phone, email and dependant name; client bank details; user emails and
  phones; staged upload rows; message text; email bodies.
- Lookups use HMAC blind indexes (`COLLECTIONS_SIGNING_KEY`).
- **Losing the encryption key loses the data. Back it up outside the
  server.**
- Proofs and evidence are stored on disk in `COLLECTIONS_STORAGE_DIR`,
  outside the docroot. They're only served through 15-minute HMAC-signed
  URLs. Uploads are checked by magic bytes (JPG, PNG or PDF) and limited to
  5 MB.
- Retention: closed accounts are anonymised after `retention_months` (12),
  and their files are deleted.
- Clients can export a CSV from Settings and request deletion, which is
  logged and emailed to ops. An Admin carries out deletion with "Delete
  data…" in ops → Clients.
- `cl_audit_log` is append-only. Export it as CSV from ops → Audit.

## Deployment checklist

1. **Server `.env`** (backend):
   - `COLLECTIONS_ENCRYPTION_KEY`, `COLLECTIONS_SIGNING_KEY`: long random
     strings, **required in production**.
   - `COLLECTIONS_SITE_BASE_URL=https://waterline.ng`
   - `COLLECTIONS_API_BASE_URL=https://api.waterline.ng`
   - `COLLECTIONS_STORAGE_DIR`: an absolute path outside `public_html`.
   - `COLLECTIONS_CRON_TOKEN`: a random string.
   - `COLLECTIONS_OPS_ALERT_EMAIL`
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
     `SMTP_FROM`, and optionally `SMTP_USE_SSL`. Use a sending subdomain
     such as `mail.waterline.ng` with SPF/DKIM. Without `SMTP_HOST`, emails
     are only logged to `cl_email`.
2. `pip install -r requirements.txt` (new: `bcrypt`, `cryptography`) through
   cPanel Terminal, because SSH is still blocked. Database migrations apply
   by themselves when the app restarts (`app/migrate_on_start.py`).
3. Create the first Admin ops user with the script above.
4. **Daily job**: add a cPanel cron entry for 07:30 WAT (06:30 UTC):
   `curl -fsS -X POST -H "Authorization: Bearer $COLLECTIONS_CRON_TOKEN" https://api.waterline.ng/collections/jobs/daily`.
   The job:
   - builds the queue,
   - sends confirmation reminders,
   - checks for overdue invoices,
   - drafts invoices on the 1st,
   - applies retention.

   Ops can also run it from the Overview tab, and the queue tab's "Build"
   button is idempotent.
5. In ops → Config, set:
   - `waterline_bank_details`
   - `contact_whatsapp`
   - `contact_email`
   - this year's `public_holidays`
6. The frontend deploys with the existing FTP job.
   `deploy.yml` stamps `__ASSET_VERSION__` in `collections/**/*.html` and
   excludes `private_uploads/` from the backend upload.

## Phase-1 limitations

- Rate limits are counted per worker, not shared.
- There's no logo upload (`logo_url` exists, and the debtor page shows the
  client name).
- The Terms, DPA and Privacy text are drafts pending legal review.
- Only English templates (`LANGUAGES = {"en"}`).
- WhatsApp is on the live number (+234 911 310 4482) but can't send until
  Meta billing is fixed (error 131042; see Inbox and Channels).
- Photos and PDFs sent on WhatsApp or by email aren't downloaded into the
  portal. The Inbox notes them; email attachments stay in webmail.
- Prospect WhatsApp needs `wl_prospect_*_v1` submitted and approved by
  Meta before a first message can go (the pack templates also need the app
  ID in Channels).

## School and estate shoutouts (ops)

Ops → Publish → **Shoutouts** (`#shoutouts`; code: `app/collections/shoutouts.py`,
`api/ops_shoutouts.py`, tables `cl_shoutout` and `cl_client_consent`,
migration `d4f1b7c9e2a6`). Public thank-you/welcome posts about approved
**school and estate** clients.

1. **Pick a client** (approved, school or estate segment).
2. **Draft the post** in the editor, optionally with **Draft with AI**
   (the same `/facebook/ai-shoutout` endpoint; Save stays off until the AI
   text is changed, and the shoutout is marked AI-assisted).
3. **Generate the share image and caption.** The 1080×1080 PNG is drawn in
   the browser (canvas: headline, optional quote, optional client logo and
   photo, Waterline footer) and uploaded; an own JPG/PNG can be uploaded
   instead. No server image library is needed (standard library only). The
   caption starts as the post text plus the school or estate page link and
   stays editable.
4. **Approve.** A person clicks Approve on the exact text, image and caption.
   Same rule as Facebook posts: Admins always; Ops only when Config →
   `facebook_posts_need_approval` is false. Approve posts nothing. Editing an
   approved shoutout sends it back to Draft.
5. **Publish to Facebook** goes through the existing Page flow: a
   `cl_fb_post` is created (with its own copy of the image, the shoutout's
   approver as its approver) and published by `ops_facebook._do_publish`,
   so it also appears in the Facebook tab. A Facebook failure marks the
   shoutout Failed; retrying reuses the same post.
6. **Download pack (WhatsApp)**: a zip of the image, `caption.txt` and
   `how-to-post.txt`, for posting by hand to WhatsApp Status or the WhatsApp
   Channel. The WhatsApp Cloud API can't post to Status or Channels, so
   there is no API path for them. Only approved or published shoutouts can
   be downloaded; downloads are logged.

**Consent record** (client card → Shoutouts & permission, or from the
composer): who agreed, their role, the date, how (email, WhatsApp, signed
form…), and whether the **name, logo, quote or photo** may be used. The
newest record is in force; withdraw by recording one with nothing ticked.
It **never blocks** anything: a shoutout can be drafted, approved and
published without one. Instead the page always shows "get the school's or
estate's permission before posting", and each shoutout lists reminders (no
record, or a record that doesn't cover the name, logo, quote or photo it
uses); Approve and Publish confirmations repeat them. The audit log records
whether consent was on file at approval.

**Refused copy** (post, headline, quote, quote-by and caption, on every
save, approval, publish and pack download): the Facebook check
(`facebook.check_safe`: a debtor's name or phone number), plus any phone
number other than Waterline's own (`contact_whatsapp`). Images can't be
checked automatically.

The client card shows the shoutout history (`GET /clients/{id}/shoutouts`).
Not in scope: LinkedIn posting and any WhatsApp Status/Channel API.

## Ops console layout

The menu (`AREAS` in `assets/ops.js`) has seven areas; areas with more than
one page show them as a second row.

| Area | Pages (`#hash`) |
| --- | --- |
| Home | Today (`#overview`): counts for leads, inbox, collection and money |
| Leads | Pipeline (`#leads`); a prospect, its letter and Add prospect stay at `#prospects/…` |
| Inbox | Conversations (`#inbox`), with Needs reply, All conversations, Not matched, Sent log and Logged replies |
| Collection | Outreach queue (`#queue`), Clients (`#clients`, "Waiting for approval" is a filter: `?f=Pending`), Payment proofs & disputes (`#proofs`, was Follow-ups) |
| Money | Invoices, Fee proposals, Expenses |
| Publish | Facebook posts (`#facebook`), Shoutouts (`#shoutouts`) |
| Settings | Channels (Admin), Templates, Segments, Config, Team (Admin), Audit, My account |

Old addresses still work (`MOVED` in `ops.js`): `#approvals` →
`?f=Pending#clients`, `#followups` → `#proofs`, `#waitlist` →
`?plist=waitlist#leads`, `#outbox` / `#replies` → the Inbox's Sent log /
Logged replies, `#prospects` → `#leads`. Admin-only pages are hidden from
Ops and still refuse them (page check and API). The API didn't change apart
from additions: `/inbox?view=everyone`, `party_type`/`party_id` on `/outbox`
rows, `logged_replies` on `/inbox/thread`, and `inbox_needs_reply` on
`/overview`. `tests/test_collections_ops_menu.py` checks every old page is
still reachable.
