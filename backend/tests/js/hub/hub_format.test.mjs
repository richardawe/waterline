// Tests for the pure formatting in assets/hub.js. Run from pytest by
// backend/tests/test_hub_site.py (node --test backend/tests/js/hub/).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const H = require(path.resolve(here, '../../../../assets/hub.js'));

test('missing figures show Not published, never a guess', () => {
  for (const type of ['percent', 'money', 'decimal', 'date', 'text', 'names', 'ratings', 'int', 'url', 'choice']) {
    assert.equal(H.fmtValue({ type }, null), 'Not published', type);
    assert.equal(H.fmtValue({ type }, undefined), 'Not published', type);
    assert.equal(H.fmtValue({ type }, ''), 'Not published', type);
  }
  assert.equal(H.fmtMoney(null), 'Not published');
  assert.equal(H.tenorText({ tenor_days: null }), 'Not published');
  assert.deepEqual(H.rateSummary({ rates: [] }), [{ label: 'Rate', value: 'Not published' }]);
  assert.equal(H.ratingSummary({ fields: {} }), 'Not published');
});

test('money is the full number in naira', () => {
  assert.equal(H.fmtMoney(5000000), '₦5,000,000');
  assert.equal(H.fmtMoney(0), '₦0');
});

test('dates are shown as published, in Lagos calendar days', () => {
  assert.equal(H.fmtDate('2026-11-27'), '27 Nov 2026');
  assert.equal(H.whenText({ time_limited: true, closing_date: null }).value, 'Not published');
  assert.equal(H.whenText({ time_limited: false, data_date: '2026-11-19' }).label, 'Date of latest data');
});

test('each rate keeps its own label: a profit rate is never a yield', () => {
  const veritasi = { rates: [{ type: 'Profit rate', label: 'Profit rate (% a year)', value_pct: '23.00' }] };
  const out = H.rateSummary(veritasi);
  assert.deepEqual(out, [{ label: 'Profit rate (% a year)', value: '23.00%' }]);
  assert.ok(!/yield/i.test(out[0].label));
  const agro = { rates: [{ label: 'Yield (% a year)', value_pct: '22.0001' }, { label: 'Discount rate (% a year)', value_pct: '18.9209' }] };
  assert.deepEqual(H.rateSummary(agro).map((r) => r.label), ['Yield (% a year)', 'Discount rate (% a year)']);
});

test("ratings say whose they are, and missing parts say Not published", () => {
  assert.equal(H.ratingText({ agency: null, grade: null, expiry: null, belongs_to: 'originator' }),
    "Not published (Originator's rating; expiry Not published)");
  assert.equal(H.ratingText({ agency: 'DataPro', grade: 'A2 / A-', expiry: '2027-06-30', belongs_to: 'parent' }),
    "DataPro A2 / A- (Parent's rating; expiry 30 Jun 2027)");
});

test('text is escaped', () => {
  assert.equal(H.esc('<b>"x"</b>'), '&lt;b&gt;&quot;x&quot;&lt;/b&gt;');
});
