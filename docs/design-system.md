# Waterline design system ("Hybrid")

One system for every page: the main site, preview, blog, admin and all of
Collections. Chosen from four directions (see the comparison artifact from
2026-10-10). In short: a glow hero on marketing pages, calm neutral tools,
and motion only where it explains a state change.

## Files

| File | What it holds |
| --- | --- |
| `assets/tokens.css` | Colours, type, radius, motion tokens; the `.glow` hero; motion primitives (`.press`, `.tick`, `.toast-spring`); the waterline meter (`.tank`). **Loaded first on every page.** |
| `assets/theme.css` | Main site, blog and admin components (nav, buttons, cards, chips…), built on the tokens. |
| `collections/assets/cl.css` | Collections components, built on the same tokens (with short aliases such as `--dim`). |
| `assets/motion.js` | `WLMotion.countUp / countAll / fill / tick`; honours reduced motion. |

## Rules

- **Colour.** Neutrals with a slight green bias. One brand accent (deep
  green `--accent`) for primary actions. Water blue (`--water`) for data,
  progress and the waterline meter. Semantic red, amber and green only for
  state.
- **Type.**
  - Geist for everything, and Geist Mono for figures and labels.
  - Bricolage Grotesque only for headlines on marketing pages: add
    `class="marketing"` to `<body>` and use `.glow` heroes.
  - Tools (admin, ops, client portal) never use Bricolage.
- **Fonts per page.**
  - Marketing pages load Bricolage, Geist and Geist Mono.
  - Tools load Geist and Geist Mono.
  - The debtor payment page loads Geist (400/600/700) only, to stay well
    under its 200 KB budget.
- **Glow.** Only on marketing heroes and the pricing panel. Never in tools,
  and never on the debtor page.
- **Motion.**
  - Allowed for: count-ups on dashboard figures, the confirm → tick
    morph, toasts, button press, and the waterline meter.
  - Nothing animates in a way that hides content at rest.
  - `prefers-reduced-motion` turns all of it off.
- **New pages.** Link the right font set, then `tokens.css`, then
  `theme.css` (or `cl.css`). Use tokens, never literal colours.
- **Not done yet.** The tokens are structured for a dark mode in the
  tools, but it isn't switched on yet.

## Data system ("Waterline level")

The part of the system for figures and charts on the investment hub (home,
Offers, Trends, About). It sits on top of the rules above and changes none
of them. Showcase of every component, in light and dark, with the empty and
one-point states: `/hub/design-system/` (sample values, clearly labelled;
behind the `/hub/` preview password, `noindex`, and not copied to the public
site at release).

### Files

| File | What it holds |
| --- | --- |
| `assets/hub-data.css` | Data tokens (instrument colours, the waterline, type scale, tap size, dark values) and the components below. Loaded after `hub.css`. |
| `assets/hub-charts.js` | Chart helpers (`WLCharts`): pure functions that return HTML, or `""` when there is no data. |
| `assets/hub.js` | Snapshot tiles, grouped offers, the table view and the Filter button (`WLHub.fmt`). |

### The signature: the waterline

A horizontal level drawn across a chart at a reference figure, with water
(a light fill) below it. Items sit above or below the line. The line is always
labelled with what it is, its figure and its date.

| Where | Reference used | Why |
| --- | --- | --- |
| Home, "Rates by tenor" (level chart) | The latest published **364-day T-bill stop rate** | The market's one-year reference; shown with its rate type (a discount rate). |
| Trends, "Where each fund sits" (range strip) | The **median** of the money market fund figures for that SEC week | Same kind of figure as the dots, so no discount rate is set against fund returns. With an even count it is the exact midpoint of the two middle figures. |

One waterline per chart. A reference is a published figure or an exact
statistic of published figures; it is never estimated.

### Colour: one hue per instrument family

Fixed order, never cycled. Checked with the colour validator (the dataviz
skill's `validate_palette.js`) in both modes.

| Slot | Family | Light | Dark | Icon |
| --- | --- | --- | --- | --- |
| 1 | Bills: Treasury bills, commercial paper | `#00a386` | `#00a888` | columns |
| 2 | Government: FGN bonds, FGN Savings Bonds, state bonds | `#e0702f` | `#e76624` | certificate / coins / pin |
| 3 | Funds: money market and mutual funds | `#6a4ce2` | `#9887ef` | pie |
| 4 | Corporate: corporate and green bonds, sukuk | `#c99400` | `#d28e05` | building / leaf |
| 5 | REITs | `#d2578a` | `#e24d8b` | house |
| 6 | Crowdfunding intermediaries | `#2f8a2f` | `#0aac23` | people |

Validator results: adjacent pairs pass in both modes (worst colour-blind
ΔE 10.8 light, 10.1 dark; normal vision 22.1 / 22.0). The first three slots
(bills, government, funds: the families with published rates today) also
pass as all pairs (CVD 11.4 light, 12.8 dark). Light slot 4 is below 3:1 on
white, so it is only used with a visible label or icon. Dark values were
checked against the dark surface `#141c19`.

Colour is never the only cue: every instrument also has its own icon and
label; the rate chart uses marker shapes per rate type; range-strip dots are
filled above the line and rings at or below it; change arrows (▲ ▼) come
with words. Text always wears text colours, never a series colour. Up and
down are not coloured good or bad: a higher rate is not advice.

### Type and numbers

- Geist, with tabular figures (`font-variant-numeric: tabular-nums`) for
  every number. Scale: figure 21–36 px (`--wl-fs-figure`), stat 26 px,
  body 14 px, labels 12 px, micro 11 px.
- **One number format everywhere.** Formatting only: the stored value stays
  as published.
  - Rates: exactly 2 decimal places, rounded half up on the published
    decimal (not on a floating-point number). `13.905` → 13.91%,
    `17.7200` → 17.72%, `22` → 22.00%, `22.0001` → 22.00%. This is for
    display only: the stored value and the API value stay exactly as
    published, and sorting, medians, changes and chart positions use the
    published value. `rateText` in `hub.js` and `hub-charts.js` is the same
    rule, and so is `service.rate_text` for the server-made pages and
    emails; tests keep them identical. Chart axis labels are scale marks,
    not published rates, and are not padded to 2 decimals.
  - Naira: shortened only when exact. 20000000000 → ₦20bn, 10000000 →
    ₦10m; otherwise the full figure with commas.
  - Dates: "23 Dec 2026".
  - Changes and differences: in percentage points, worked out exactly from
    the published decimals, then shown with the same 2-decimal rounding
    ("Up 0.12 pts since 9 Dec 2026").

### Components and when to use each

| Component | Use it for | Empty | One data point |
| --- | --- | --- | --- |
| Stat tile (`statTiles`) | A few headline figures. Shows the change since the last figure only when an earlier published figure exists. | Left out. | The figure alone, no change line. |
| Snapshot tile (`snapshotTiles`) | Home: one per instrument type with current offers. Count, plus the highest published figure of the rate kind most of its rows publish (a coupon only when nothing else is), named ("Highest published stop rate…"). Links to `offers/?instrument=<type>`. Never worded as a recommendation. | No tiles. | A type with no published rate shows its count only. |
| Level chart (`yieldByTenor` with `reference`) | Many items on one value scale against a reference. | Left out. | One dot on the level. |
| Range strip (`rangeStrip`) | Where every item of one kind sits: low, median and high, each item a dot, with a search box. Value runs up the page, so it fits a phone. | Left out. | One dot (low = median = high). |
| Ranked bars (`fundYields`) | A long ranked list: the 10 highest, then one "See all" button that reveals the rest of the same list. HTML bars from 0%, so names wrap at 390 px. | Left out. | One bar. |
| Line chart (`stopRates`) | A series over time, from 2 points. `tbillView` switches automatically: one auction → three stat tiles; two or more → tiles with the change plus the line chart. A date is never printed at both ends of the axis. | Left out. | Stat tiles instead (`tbillView`, `savingsView`). |
| Small multiples (`smallMultiples`) | Several series that would tangle on one chart; each panel has its own range, so read the figure. | Left out. | "One figure so far". |
| Sparkline (`sparkline`) | Inside a tile, once live history builds (2 or more points). Decorative: the figure beside it is the text. | Nothing. | Nothing. |
| Compact table (`table`, grouped by `groupedList`) | Offers, as a Cards/Table toggle, in collapsible sections per instrument with their counts. An empty cell is empty: no dash, no "Not published", not even for screen readers. | "No approved offers match these filters." | — |

History comes only from live data gathered from now on: nothing is
backfilled, and no previous figure is ever made up.

When a whole page has no data it says one sentence about when charts appear
(`.wl-empty` / `.hub-empty`).

### Offers filters on a phone

One **Filter** button (with the number of filters on) opens a panel that
holds every filter; chips wrap, nothing scrolls sideways. From 900 px the
panel is always open and the button is hidden. The URL parameters are
unchanged (`instrument`, `tenor`, `max_minimum`, `closing_within`, plus
`view=cards|table` when chosen), so homepage tiles link straight to a
filtered view.

### Accessibility

- Tap targets at least 44 px (`--wl-tap`): buttons, chips, tiles, group
  headers (56 px), the search box and the view toggle.
- Every chart has a title and a description, and a "Show the data" table
  as its text alternative; tiles and ranked bars are text already.
- Tooltips on hover and focus; Escape closes them. Reduced motion and forced
  colours are respected.

### Dark

Dark values are a documented class, `.wl-dark`, on any container. It
redefines the surface, text, border and data tokens inside that container.
It is not switched on for any live page yet (the site has no dark theme);
the showcase shows both.
