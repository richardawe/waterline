// The Waterline data system (docs/design-system.md, "Data system"): one
// number format, stat tiles, one-auction tiles versus the line chart, top 10
// plus See all, the range strip, snapshot tiles, grouped offers, the table
// view, the Filter button and empty table cells. Every point below is an
// inline sample made up for the test: none is added to a data file.
// Run from pytest by backend/tests/test_hub_site.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const C = require(path.resolve(here, '../../../../assets/hub-charts.js'));
const H = require(path.resolve(here, '../../../../assets/hub.js'));

const oneAuction = [
  { key: '91d', label: '91 days', tenor_days: 91, rate_type: 'Discount rate', points: [{ date: '2026-12-23', value_pct: '16.4900' }] },
  { key: '182d', label: '182 days', tenor_days: 182, rate_type: 'Discount rate', points: [{ date: '2026-12-23', value_pct: '16.6600' }] },
  { key: '364d', label: '364 days', tenor_days: 364, rate_type: 'Discount rate', points: [{ date: '2026-12-23', value_pct: '17.7200' }] },
];
const twoAuctions = oneAuction.map((s, i) => ({ ...s, points: [{ date: '2026-12-09', value_pct: ['16.2', '16.81', '17.60'][i] }, ...s.points] }));

// ------------------------------------------------------------------ number format
test('rates show exactly 2 decimal places, rounded half up', () => {
  assert.equal(C.pct('17.7200'), '17.72%');
  assert.equal(C.pct('21.09'), '21.09%');
  assert.equal(C.pct('22'), '22.00%');
  assert.equal(C.pct('17.9'), '17.90%');
  assert.equal(C.pct('13.905'), '13.91%'); // half up on the decimal, not 13.90 from floating point
  assert.equal(C.pct('13.90500'), '13.91%');
  assert.equal(C.pct('13.9051'), '13.91%');
  assert.equal(C.pct('13.9049'), '13.90%');
  assert.equal(C.pct('22.0001'), '22.00%');
  assert.equal(C.pct('99.995'), '100.00%');
  assert.equal(C.pct('1.005'), '1.01%'); // Number(1.005).toFixed(2) would give 1.00
  assert.equal(C.pct('-1.005'), '-1.01%');
  assert.equal(C.pct('-0.004'), '0.00%');
  assert.equal(C.pct(null), 'Not published');
});

test('rounding is display only: the stored value stays 13.905', () => {
  const o = { rates: [{ label: 'Coupon (% a year)', value_pct: '13.905' }] };
  assert.deepEqual(H.rateSummary(o), [{ label: 'Coupon (% a year)', value: '13.91%' }]);
  assert.equal(o.rates[0].value_pct, '13.905');
  const row = { name: 'Sample Fund', value_pct: '13.905' };
  assert.match(C.rangeStrip([row, { name: 'Other', value_pct: '13.9' }], { id: 'rd' }), /data-v="13\.905"/);
  assert.equal(row.value_pct, '13.905');
  // medians are worked out from the published values, not the rounded ones
  assert.equal(C.median(['13.905', '13.9']), '13.9025');
});

test('changes and differences use the same 2-decimal rounding', () => {
  assert.deepEqual(C.rateChange('13.905', '13.89'), { dir: 'up', text: '0.02' }); // exact 0.015, shown 0.02
  assert.deepEqual(C.rateChange('17.7200', '17.6000'), { dir: 'up', text: '0.12' });
  assert.match(C.statTiles([{ label: 'Sample', value_pct: '13.905', date: '2026-12-23', previous: { value_pct: '13.89', date: '2026-12-09' } }]),
    /13\.91%.*Up 0\.02 pts since 9 Dec 2026/s);
});

test('hub.js and hub-charts.js share one rate format', () => {
  for (const v of ['17.7200', '21.09', '22', '0.5', '13.905', '20.5061', '007.10', '-1.5', '1.005', '99.995', '-0.004', '22.0001']) {
    assert.equal(H.fmtPercent(v), C.pct(v), v);
  }
});

test('naira is shortened only when exact, and dates read "23 Dec 2026"', () => {
  assert.equal(H.fmtMoneyShort(20000000000), '₦20bn');
  assert.equal(H.fmtMoneyShort(10000000), '₦10m');
  assert.equal(H.fmtMoneyShort(10500001), '₦10,500,001');
  assert.equal(H.fmtDate('2026-12-23'), '23 Dec 2026');
  assert.equal(C.fmtDate('2026-12-23'), '23 Dec 2026');
});

test('changes and medians are worked out exactly from the published strings', () => {
  assert.deepEqual(C.rateChange('17.72', '17.60'), { dir: 'up', text: '0.12' });
  assert.deepEqual(C.rateChange('16.49', '16.81'), { dir: 'down', text: '0.32' });
  assert.deepEqual(C.rateChange('16.4900', '16.49'), { dir: 'same', text: '0.00' });
  assert.equal(C.median(['10.5', '21.09', '17.9']), '17.9');
  assert.equal(C.median(['17.9', '17.95']), '17.925');
  assert.equal(C.median([]), null);
});

// ------------------------------------------------------------------ stat tiles
test('a stat tile shows the change only when an earlier figure exists', () => {
  const withPrev = C.statTiles([{ label: '364 days', value_pct: '17.72', date: '2026-12-23', previous: { value_pct: '17.60', date: '2026-12-09' } }]);
  assert.match(withPrev, /Up 0\.12 pts since 9 Dec 2026/);
  const none = C.statTiles([{ label: '364 days', value_pct: '17.72', date: '2026-12-23', previous: null }]);
  assert.match(none, /17\.72%/);
  assert.doesNotMatch(none, /wl-stat-change|since|pts/);
  assert.equal(C.statTiles([]), '');
});

test('a sparkline needs at least two points', () => {
  assert.equal(C.sparkline([{ date: '2026-12-23', value_pct: '17.72' }]), '');
  assert.match(C.sparkline(twoAuctions[2].points), /<svg class="wl-spark"[^>]*aria-hidden="true"/);
});

// ------------------------------------------------------------------ T-bills: tiles at one auction, line chart from two
test('one auction: three stat tiles, no line chart, the date printed once', () => {
  const html = C.tbillView(oneAuction, { id: 'tb' });
  assert.equal((html.match(/<li class="wl-stat">/g) || []).length, 3);
  assert.doesNotMatch(html, /hub-line|<svg class="hub-svg"/);
  assert.match(html, /16\.49%.*16\.66%.*17\.72%/s);
  assert.doesNotMatch(html, /wl-stat-change/); // no earlier figure, so no change is shown
  assert.equal((html.match(/auction 23 Dec 2026/g) || []).length, 1);
  assert.match(html, /Show the data/);
});

test('two or more auctions switch to the line chart, with the change on each tile', () => {
  const html = C.tbillView(twoAuctions, { id: 'tb2', width: 358 });
  assert.match(html, /<path class="hub-line"/);
  assert.equal((html.match(/<li class="wl-stat">/g) || []).length, 3);
  assert.match(html, /Up 0\.12 pts since 9 Dec 2026/);
  assert.match(html, /9 Dec 2026<\/text>.*23 Dec 2026<\/text>/s);
  assert.match(html, /364d 17\.72%/); // short end labels stay inside 390 px
});

test('the line chart never prints the same date at both ends of its axis', () => {
  const html = C.stopRates(oneAuction, { id: 'sr' });
  const axisDates = (html.match(/<text class="hub-axis"[^>]*>[^<]*2026<\/text>/g) || []);
  assert.equal(axisDates.length, 1);
  assert.match(axisDates[0], /text-anchor="middle">23 Dec 2026/);
});

test('one Savings Bond month shows tiles; two months show the column chart', () => {
  const one = C.savingsView([{ month: '2026-12', values: { '2y': '13.905', '3y': '14.905' } }], { id: 'sb' });
  assert.match(one, /13\.91%.*14\.91%/s);
  assert.doesNotMatch(one, /\.905%/);
  assert.doesNotMatch(one, /<path class="hub-mark"/);
  const two = C.savingsView([{ month: '2026-11', values: { '2y': '14.2' } }, { month: '2026-12', values: { '2y': '14.5' } }], { id: 'sb2' });
  assert.match(two, /<path class="hub-mark"/);
});

// ------------------------------------------------------------------ money market funds: top 10 + See all, range strip
const funds = Array.from({ length: 14 }, (_, i) => ({ name: `Sample Fund ${String.fromCharCode(65 + i)}`, value_pct: (21.5 - i * 0.5).toFixed(4), slug: `sample-${i}` }));

test('fund yields show the 10 highest, and See all reveals the rest of the same list', () => {
  const html = C.fundYields({ valuation_date: '2026-12-18', rows: funds.slice().reverse() }, { id: 'mmf', limit: 10 });
  const items = html.match(/<li class="wl-bar"[^>]*>/g);
  assert.equal(items.length, 14); // nothing is dropped
  assert.equal(items.filter((li) => /hidden data-extra/.test(li)).length, 4);
  assert.match(html, /<button type="button" class="wl-seeall" data-see-all="mmf-list" aria-expanded="false" aria-controls="mmf-list"[^>]*>See all 14 funds<\/button>/);
  assert.match(html, /The 10 highest published figures/);
  const order = [...html.matchAll(/<span class="wl-bar-v">([^<]+)</g)].map((m) => m[1]);
  assert.deepEqual(order.slice(0, 2), ['21.50%', '21.00%']); // highest first
  for (const f of funds) assert.match(html, new RegExp(C.pct(f.value_pct).replace('.', '\\.')));
  assert.doesNotMatch(C.fundYields({ rows: funds.slice(0, 5) }), /wl-seeall/); // 10 or fewer: no button
});

test('the range strip puts every fund on the level as a dot, with low, median and high', () => {
  const html = C.rangeStrip(funds, { id: 'st', width: 358 });
  assert.equal((html.match(/<g class="wl-dot/g) || []).length, 14);
  assert.match(html, /High 21\.50%/);
  assert.match(html, /Low 15\.00%/);
  assert.match(html, /Median 18\.25%/);
  assert.match(html, /class="wl-waterline"/);
  assert.match(html, /<input id="st-q" type="search"[^>]*data-strip-search="st"/);
  assert.match(html, /<svg class="hub-svg wl-strip"[^>]*role="img"[^>]*aria-labelledby="st-t st-d"/);
  assert.match(html, /Show the data/);
  // Above the water line is filled, at or below is a ring: shape, not colour alone.
  assert.equal((html.match(/class="wl-dot is-above"/g) || []).length, 7);
  assert.equal(C.rangeStrip([]), '');
});

test('search finds a fund on the strip and says where it sits', () => {
  const ref = { value_pct: '18.25', short: 'median' };
  assert.equal(C.stripSearch(funds, 'fund a', ref).text, 'Sample Fund A: 21.50%, above the median (18.25%).');
  assert.equal(C.stripSearch(funds, 'Fund N', ref).text, 'Sample Fund N: 15.00%, below the median (18.25%).');
  assert.equal(C.stripSearch(funds, 'sample', ref).matches.length, 14);
  assert.match(C.stripSearch(funds, 'zzz', ref).text, /No fund matches/);
  assert.equal(C.stripSearch(funds, '  ', ref).text, '');
});

test('the level chart labels its waterline', () => {
  const pts = [{ slug: 'a', title: 'Sample', instrument_label: 'FGN bond', tenor_days: 855, rate_type: 'Yield', value_pct: '17.65' }];
  const html = C.yieldByTenor(pts, { id: 'lv', reference: { label: '364-day T-bill stop rate', value_pct: '17.7200', date: '2026-12-23' } });
  assert.match(html, /<text class="wl-water-label"[^>]*>364-day T-bill stop rate 17\.72% \(23 Dec 2026\)<\/text>/);
  assert.match(html, /Waterline: 364-day T-bill stop rate/); // in the data table too
  assert.doesNotMatch(C.yieldByTenor(pts, { id: 'lv2' }), /wl-waterline/);
});

test('small multiples say when a series has one figure so far', () => {
  const html = C.smallMultiples([twoAuctions[0], { label: 'One', points: [{ date: '2026-12-23', value_pct: '14.905' }] }], { id: 'sm' });
  assert.equal((html.match(/<li class="wl-sm">/g) || []).length, 2);
  assert.match(html, /One figure so far/);
  assert.equal(C.smallMultiples([]), '');
});

// ------------------------------------------------------------------ homepage snapshot tiles
const schema = { types: [{ key: 'treasury_bill', plural: 'Treasury bills' }, { key: 'fgn_bond', plural: 'FGN bonds' }, { key: 'fund', plural: 'Money market and mutual funds' }, { key: 'reit', plural: 'REITs' }] };
const offers = [
  { slug: 'f1', instrument_type: 'fund', rates: [{ type: 'Yield', label: 'Published yield or return (%)', value_pct: '19.5' }] },
  { slug: 'f2', instrument_type: 'fund', rates: [{ type: 'Yield', label: 'Published yield or return (%)', value_pct: '21.09' }] },
  { slug: 'b1', instrument_type: 'fgn_bond', rates: [{ type: 'Coupon', label: 'Coupon (% a year)', value_pct: '21.00' }, { type: 'Yield', label: 'Marginal rate (% a year)', value_pct: '17.35' }] },
  { slug: 'b2', instrument_type: 'fgn_bond', rates: [{ type: 'Coupon', label: 'Coupon (% a year)', value_pct: '19.30' }, { type: 'Yield', label: 'Marginal rate (% a year)', value_pct: '17.65' }] },
  { slug: 'r1', instrument_type: 'reit', rates: [] },
  { slug: 't1', instrument_type: 'treasury_bill', rates: [{ type: 'Discount rate', label: 'Stop rate (discount rate, % a year)', value_pct: '17.7200' }] },
];

test('one snapshot tile per instrument type, each linking to Offers filtered to that type', () => {
  const html = H.snapshotTiles(offers, schema, '');
  const links = [...html.matchAll(/<a class="wl-snap-link" href="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(links, ['offers/?instrument=treasury_bill', 'offers/?instrument=fgn_bond', 'offers/?instrument=fund', 'offers/?instrument=reit']);
  assert.match(html, /21\.09%<\/span><span class="wl-snap-d">Highest published yield or return \(%\)/);
  assert.match(html, /17\.72%<\/span><span class="wl-snap-d">Highest published stop rate/);
  // A coupon is used only when nothing else is published: the FGN tile shows the marginal rate.
  assert.match(html, /17\.65%<\/span><span class="wl-snap-d">Highest published marginal rate/);
  assert.doesNotMatch(html, /\bbest\b|recommend|top pick/i);
});

test('a type with no published figure shows its count and no figure', () => {
  const tile = H.snapshot(offers, schema).find((t) => t.key === 'reit');
  assert.deepEqual([tile.count, tile.figure], [1, null]);
  const html = H.snapshotTiles(offers.filter((o) => o.instrument_type === 'reit'), schema, '');
  assert.match(html, /<strong>1<\/strong> offer/);
  assert.doesNotMatch(html, /wl-snap-v|%/);
  assert.equal(H.snapshotTiles([], schema, ''), '');
});

// ------------------------------------------------------------------ offers: groups, table view, Filter button, empty cells
function offer(o) {
  return { status: 'Open', fields: {}, rates: [], time_limited: false, data_date: '2026-12-18', instrument_label: 'x', name: 'Sample', ...o };
}
const many = Array.from({ length: 12 }, (_, i) => offer({ slug: `m${i}`, instrument_type: 'fund', instrument_label: 'Money market fund', fields: { fund_type: 'Money market fund' } }));
const rows = [offer({ slug: 't', instrument_type: 'treasury_bill', instrument_label: 'Treasury bill', tenor_days: 364 }), ...many, offer({ slug: 'r', instrument_type: 'reit', instrument_label: 'REIT' })];

test('offers are grouped by instrument in collapsible sections, each with its count', () => {
  const groups = H.groupOffers(rows, schema);
  assert.deepEqual(groups.map((g) => [g.key, g.offers.length]), [['treasury_bill', 1], ['fund', 12], ['reit', 1]]);
  const html = H.groupedList(rows, schema, 'cards', '../');
  const sections = [...html.matchAll(/<details class="wl-group wl-i-([a-z_]+)" data-group="[^"]+"( open)?>/g)];
  assert.deepEqual(sections.map((m) => [m[1], !!m[2]]), [['treasury_bill', true], ['fund', false], ['reit', true]]); // a long group starts folded
  assert.match(html, /Money market and mutual funds<\/span><span class="wl-group-n">12<span class="sr-only"> offers<\/span>/);
  assert.match(H.groupedList(many, schema, 'cards', '../'), /<details[^>]+ open>/); // the only group is open
});

test('the table view toggle switches every group to the compact table', () => {
  assert.match(H.viewToggle('table'), /data-view="cards" aria-pressed="false">Cards<\/button><button type="button" data-view="table" aria-pressed="true">Table/);
  const html = H.groupedList(rows, schema, 'table', '../');
  assert.equal((html.match(/<table class="hub-table">/g) || []).length, 3);
  assert.doesNotMatch(html, /hub-card"/);
});

test('the desktop table leaves an empty cell empty: no dash, no "Not published", seen or read out', () => {
  const html = H.table([offer({ slug: 'e', instrument_type: 'reit', instrument_label: 'REIT', data_date: null })], '../');
  assert.doesNotMatch(html, /Not published|–|sr-only">(?!Offers)/);
  assert.ok((html.match(/<td><\/td>/g) || []).length >= 4); // rate, tenor, minimum, rating, date
  assert.equal(H.cell(null), '<td></td>');
  assert.equal(H.cell('Not published'), '<td></td>');
});

test('phones get one Filter button that opens the filter panel', () => {
  assert.match(H.filterButton(0), /^<button type="button" class="btn btn-outline wl-filter-btn" id="filter-toggle" aria-expanded="false" aria-controls="offer-filters">Filter<\/button>$/);
  assert.match(H.filterButton(2), /Filter <span class="wl-filter-n">2<span class="sr-only"> on<\/span>/);
  assert.deepEqual(H.activeFilters({ instrument: 'fund', view: 'table' }, { instrument: { fund: 'Funds' } }), ['Funds']);
});
