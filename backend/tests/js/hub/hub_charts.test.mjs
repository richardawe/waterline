// Tests for assets/hub-charts.js (phase 1b). Run from pytest by
// backend/tests/test_hub_site.py (node --test backend/tests/js/hub/).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const C = require(path.resolve(here, '../../../../assets/hub-charts.js'));
const H = require(path.resolve(here, '../../../../assets/hub.js'));

const points = [
  { slug: 'agro-a', title: 'Agro-Eknor Series 1 Tranche A', instrument_label: 'Commercial paper', tenor_days: 270, rate_type: 'Yield', rate_label: 'Yield (% a year)', value_pct: '22.0001', is_test_data: true },
  { slug: 'veritasi', title: 'Veritasi Non-Interest SPV Series 1', instrument_label: 'Commercial paper', tenor_days: 364, rate_type: 'Profit rate', rate_label: 'Profit rate (% a year)', value_pct: '23.00', is_test_data: true },
  { slug: 'tb-91', title: 'Federal Government of Nigeria', instrument_label: 'Treasury bill', tenor_days: 91, rate_type: 'Discount rate', rate_label: 'Stop rate', value_pct: '15.00' },
];
const builders = {
  yieldByTenor: [points],
  instrumentMix: [[{ key: 'commercial_paper', label: 'Commercial paper', count: 3 }, { key: 'treasury_bill', label: 'Treasury bills', count: 2 }]],
  stopRates: [[{ key: '91d', label: '91 days', tenor_days: 91, points: [{ date: '2026-11-04', value_pct: '14.80' }, { date: '2026-11-18', value_pct: '15.00' }] },
               { key: '364d', label: '364 days', tenor_days: 364, points: [{ date: '2026-11-04', value_pct: '17.50' }, { date: '2026-11-18', value_pct: '18.00' }] }]],
  savingsCoupons: [[{ month: '2026-11', values: { '2y': '14.20', '3y': '15.20' } }, { month: '2026-12', values: { '2y': '14.50', '3y': '15.50' } }]],
  fundYields: [{ valuation_date: '2026-11-20', rows: [{ name: 'Fund B', value_pct: '21.35', period: 'Yield (%)' }, { name: 'Fund A', value_pct: '19.10' }] }],
};

test('with no approved data every chart is omitted, not drawn empty', () => {
  for (const name of Object.keys(builders)) {
    assert.equal(C[name]([]), '', name);
    assert.equal(C[name](null), '', name);
  }
  assert.equal(C.fundYields({ valuation_date: '2026-11-20', rows: [] }), '');
  assert.equal(C.stopRates([{ key: '91d', label: '91 days', points: [] }]), '');
});

test('every chart has a text alternative: title, description, focusable marks and a data table', () => {
  for (const [name, args] of Object.entries(builders)) {
    if (name === 'fundYields') continue; // HTML bars since the data system: checked below
    const html = C[name](...args);
    assert.match(html, /<figure class="hub-chart"/, name);
    assert.match(html, /<svg[^>]+role="group"[^>]+aria-labelledby="[^"]+-t"[^>]+aria-describedby="[^"]+-d"/, name);
    assert.match(html, /<title>[^<]+<\/title>/, name);
    assert.match(html, /<details class="hub-more hub-data"><summary>Show the data<\/summary>.*<table/s, name);
    const marks = html.match(/class="hub-mark"[^>]*>/g) || [];
    assert.ok(marks.length > 0, name);
    for (const m of marks) assert.ok(/tabindex="0"/.test(m) || /^class="hub-mark" href=/.test(m), `${name}: mark not focusable: ${m}`);
    for (const m of marks) assert.match(m, /aria-label="[^"]+"/, name);
  }
});

test('fund bars are text (each figure readable without the chart) and keep a data table', () => {
  const html = C.fundYields(...builders.fundYields);
  assert.match(html, /<figure class="hub-chart[^"]*" id="([^"]+)"><figcaption><strong id="\1-t">/);
  assert.match(html, /<span class="wl-bar-v">21\.35%<\/span>/);
  assert.match(html, /<span class="wl-bar-track" aria-hidden="true">/); // the bar is decoration; the figure is text
  assert.match(html, /<details class="hub-more hub-data"><summary>Show the data<\/summary>.*<table/s);
});

test('the scatter keeps each rate type: a profit rate is never plotted as a yield', () => {
  const html = C.yieldByTenor(points);
  assert.match(html, /Veritasi Non-Interest SPV Series 1: Profit rate 23\.00%/);
  assert.doesNotMatch(html, /Veritasi[^"]*Yield/);
  assert.match(html, /<th scope="row">Veritasi Non-Interest SPV Series 1 \(TEST DATA\)<\/th><td>Commercial paper<\/td><td>364<\/td><td>Profit rate<\/td>/);
  // Legend names the rate types present, each with its own marker shape.
  assert.match(html, /<ul class="hub-legend">.*Yield.*Profit rate.*Discount rate/s);
  assert.match(html, /TEST DATA/);
  // Each dot links to its offer page.
  assert.match(html, /href="offer\/\?o=agro-a"/);
});

test('chart text is escaped', () => {
  const html = C.yieldByTenor([{ ...points[0], title: '<img src=x onerror=alert(1)>' }]);
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;img/);
});

test('fund bars show the published figure with no ranking words', () => {
  const html = C.fundYields(...builders.fundYields);
  assert.match(html, /Fund B: published yield or return 21\.35%/);
  assert.doesNotMatch(html.toLowerCase(), /\bbest\b|\btop\b|\bsafe\b|guaranteed|winner|\bleader/);
});

test('offer timeline shows only the published dates: no Not published gaps', () => {
  const html = C.offerTimeline({ time_limited: true, opening_date: '2026-12-01', closing_date: '2026-12-05', fields: { settlement_date: '2026-12-10' } });
  for (const s of ['Opens', 'Closes', 'Settles']) assert.match(html, new RegExp(s));
  assert.match(html, /1 Dec 2026/);
  assert.doesNotMatch(html, /Matures|Not published|is-missing/);
  assert.equal(C.offerTimeline({ time_limited: false, fields: {} }), '');
  assert.equal(C.offerTimeline({ time_limited: true, fields: {} }), '');
});

test('every instrument type has an icon, marked decorative', () => {
  for (const t of ['commercial_paper', 'treasury_bill', 'fgn_bond', 'fgn_savings_bond', 'sukuk', 'green_bond', 'corporate_bond',
    'state_bond', 'fund', 'reit', 'crowdfunding']) {
    assert.ok(C.ICON_TYPES.includes(t), t);
    assert.match(C.icon(t), /aria-hidden="true"/);
  }
});

test('the formatters still say Not published (admin screens and the table use them)', () => {
  assert.deepEqual(H.rateSummary({ rates: [] }), [{ label: 'Rate', value: 'Not published' }]);
  assert.equal(H.tenorText({ tenor_days: null }), 'Not published');
});
