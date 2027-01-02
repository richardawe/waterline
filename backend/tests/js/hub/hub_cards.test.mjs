// Offer cards and offer details: empty boxes are left out, money market
// funds have no tenor, the public summary is shown and private notes never
// are, fund labels come from the fund type, and a fund offer shows its facts.
// Run from pytest by backend/tests/test_hub_site.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const H = require(path.resolve(here, '../../../../assets/hub.js'));

const FUND_TYPE = {
  key: 'fund', series_label: null, tranche_label: null, can_be_listed: false,
  fields: [
    { key: 'fund_manager', label: 'Fund manager', type: 'text' },
    { key: 'fund_type', label: 'Fund type', type: 'text' },
    { key: 'unit_price_ngn', label: 'Unit price (₦)', type: 'decimal' },
    { key: 'published_return_pct', label: 'Published yield or return (%)', type: 'percent' },
    { key: 'minimum_subscription_ngn', label: 'Minimum subscription (₦)', type: 'money' },
    { key: 'ratings', label: 'Rating', type: 'ratings' },
    { key: 'tenor_years', label: 'Tenor (years)', type: 'int' },
    { key: 'maximum_offer_size_ngn', label: 'Maximum offer size (₦)', type: 'money' },
    { key: 'target_return', label: 'Target return (as stated)', type: 'text' },
    { key: 'public_summary', label: 'Summary', type: 'longtext' },
  ],
};

// As the public API serialises the corrected FSDH row (no `notes`: it is admin only).
const fsdh = {
  slug: 'money-market-or-mutual-fund-fsdh-infrastructure-debt-fund-series-1', instrument_type: 'fund',
  instrument_label: 'Infrastructure fund (closed-ended)', name: 'FSDH Infrastructure Debt Fund Series 1', name_label: 'Fund name',
  series: null, tranche: null, opening_date: '2026-07-20', closing_date: '2027-01-07', status: 'Open', time_limited: true,
  tenor_days: 3650, tenor_years: 10, minimum_subscription_ngn: null, rates: [], expired_ratings: [],
  public_summary: 'A closed-ended infrastructure debt fund.',
  source_url: 'https://www.proshare.co/articles/x', source_checked_on: '2027-01-02',
  fields: {
    fund_manager: 'FSDH Asset Management Limited', fund_type: 'Infrastructure fund (closed-ended collective investment scheme)',
    unit_price_ngn: '100', tenor_years: 10, maximum_offer_size_ngn: 20000000000,
    target_return: '300–500 bps over the FGN 10-year bond benchmark', public_summary: 'A closed-ended infrastructure debt fund.',
  },
};

const mmf = {
  slug: 'coral', instrument_type: 'fund', instrument_label: 'Money market fund', name: 'Coral Money Market Fund', name_label: 'Fund name',
  series: null, tranche: null, opening_date: null, closing_date: null, status: 'Latest published data', time_limited: false,
  tenor_days: 365, tenor_years: 1, minimum_subscription_ngn: null, data_date: '2026-12-18', expired_ratings: [],
  rates: [{ type: 'Fund return', label: 'Published yield or return (%)', value_pct: '20.1454' }],
  fields: { fund_type: 'Money market fund', published_return_pct: '20.1454', unit_price_ngn: '100', tenor_years: 1 },
};

test('a card never shows a Not published box, and drops the headline rate when there is none', () => {
  const html = H.card(fsdh, '');
  assert.doesNotMatch(html, /Not published/);
  assert.doesNotMatch(html, /is-missing/);
  assert.doesNotMatch(html, /hub-rate-v/);
  assert.doesNotMatch(html, /Minimum|Rating/);
  assert.equal(H.bigRate({ rates: [] }), '');
  assert.equal(H.chips({ fields: {}, rates: [], time_limited: true, closing_date: null }), '');
  const sparse = H.card({ slug: 's', instrument_type: 'commercial_paper', instrument_label: 'Commercial paper', name: 'Sparse Ltd',
    rates: [], fields: {}, time_limited: true, closing_date: null, status: 'Open' }, '');
  assert.doesNotMatch(sparse, /Not published|hub-chip|hub-rate/);
});

test('the FSDH fund card shows closing date, tenor, units, offer size and the target labelled as a target', () => {
  const facts = Object.fromEntries(H.cardFacts(fsdh).map((f) => [f.key, f]));
  assert.equal(facts.when.label, 'Closes');
  assert.equal(facts.when.value, '7 Jan 2027');
  assert.equal(facts.tenor.value, '10 years');
  assert.equal(facts.unit_price.value, '₦100');
  assert.equal(facts.offer_size.value, 'Up to ₦20bn');
  assert.equal(facts.target.label, 'Target return');
  assert.equal(facts.target.value, '300–500 bps over the FGN 10-year bond benchmark');
  assert.doesNotMatch(facts.target.label, /yield/i);
  const html = H.card(fsdh, '');
  assert.match(html, /Infrastructure fund \(closed-ended\)/);
  assert.match(html, /hub-badge is-open">Open</);
  assert.match(html, /Up to ₦20bn/);
  assert.doesNotMatch(html, /Money market or mutual fund/);
});

test('money market funds never show a tenor', () => {
  assert.ok(H.isMoneyMarket(mmf));
  assert.equal(H.tenorText(mmf), 'Not published');
  assert.ok(!H.cardFacts(mmf).some((f) => f.key === 'tenor'));
  assert.doesNotMatch(H.card(mmf, ''), /Tenor/);
  assert.ok(!H.detailRows(mmf, FUND_TYPE).some((r) => /Tenor/.test(r[0])));
  // A money market fund shows its rate and date of latest data, not a unit price box.
  const facts = H.cardFacts(mmf).map((f) => f.key);
  assert.deepEqual(facts, ['when']);
  assert.match(H.card(mmf, ''), /20\.1454%/);
});

test('the public summary shows on the card; private notes never do', () => {
  const withNotes = Object.assign({}, fsdh, { notes: 'Internal: collected from a call with the arranger' });
  const html = H.card(withNotes, '');
  assert.match(html, /hub-card-summary">A closed-ended infrastructure debt fund\.</);
  assert.doesNotMatch(html, /Internal: collected/);
  assert.doesNotMatch(H.card(mmf, ''), /hub-card-summary/);
  assert.match(H.card({ ...mmf, public_summary: '<b>x</b>' }, ''), /&lt;b&gt;x&lt;\/b&gt;/);
});

test('offer details list only fields with a value', () => {
  const rows = H.detailRows(fsdh, FUND_TYPE);
  const labels = rows.map((r) => r[0]);
  assert.ok(rows.every((r) => r[1] !== 'Not published'));
  assert.ok(!labels.includes('Minimum subscription (₦)'));
  assert.ok(!labels.includes('Published yield or return (%)'));
  assert.ok(!labels.includes('Summary'));  // shown above the facts instead
  assert.deepEqual(rows.find((r) => r[0] === 'Maximum offer size (₦)'), ['Maximum offer size (₦)', '₦20,000,000,000']);
  assert.deepEqual(rows.find((r) => r[0] === 'Closing date (Lagos)'), ['Closing date (Lagos)', '7 Jan 2027']);
  const long = H.cardFacts(fsdh, { long: true }).map((f) => f.label);
  assert.ok(long.includes('Closing date (Lagos)'));
});

test('short naira amounts only shorten exact figures', () => {
  assert.equal(H.fmtMoneyShort(20000000000), '₦20bn');
  assert.equal(H.fmtMoneyShort(200000000000), '₦200bn');
  assert.equal(H.fmtMoneyShort(2500000), '₦2.5m');
  assert.equal(H.fmtMoneyShort(1234567), '₦1,234,567');
  assert.equal(H.fmtMoneyShort(5000), '₦5,000');
  assert.equal(H.tenorText({ tenor_years: 1 }), '1 year');
  assert.equal(H.tenorText({ tenor_days: 91 }), '91 days');
});

// --- fund factsheets (addendum) ---------------------------------------------

const withFactsheet = (ratings, extra = {}) => ({
  ...mmf, minimum_subscription_ngn: 5000,
  expired_ratings: ratings.filter((r) => r.expired),
  fields: { ...mmf.fields, minimum_subscription_ngn: 5000, minimum_additional_ngn: 5000, ratings,
    field_sources: { minimum_subscription_ngn: { url: 'https://www.example.org/fund-page', as_of: 'checked 2 Jan 2027' },
      rating: { as_of: 'Agusto release, expires 25 Jun 2027' } }, ...extra },
});

test('a money market fund card shows its factsheet minimum and current rating', () => {
  const o = withFactsheet([{ agency: 'Agusto & Co', grade: 'Aa-(f)', expiry: '2027-06-25', belongs_to: 'issuer', expired: false }]);
  const facts = Object.fromEntries(H.cardFacts(o).map((f) => [f.key, f.value]));
  assert.equal(facts.minimum, '₦5,000');
  assert.equal(facts.rating, 'Agusto & Co Aa-(f)');
  assert.ok(!('tenor' in facts));
  const html = H.card(o, '');
  assert.match(html, /Agusto &amp; Co Aa-\(f\)/);
  assert.doesNotMatch(html, /Rating expired|Not published/);
});

test('an expired rating is never shown as current', () => {
  const o = withFactsheet([{ agency: 'Agusto & Co', grade: 'A+(f)', expiry: '2026-11-21', belongs_to: 'issuer', expired: true }]);
  assert.ok(!H.cardFacts(o).some((f) => f.key === 'rating'));  // not on the card as a current rating
  const html = H.card(o, '');
  assert.match(html, /Rating expired/);
  assert.doesNotMatch(html, /hub-chip-v">Agusto/);
  assert.equal(H.ratingText(o.fields.ratings[0]), "Agusto & Co A+(f) (Issuer's rating; expired 21 Nov 2026)");
  const row = H.detailRows(o, FUND_TYPE).find((r) => r[0] === 'Rating');
  assert.match(row[1], /expired 21 Nov 2026/);
  assert.doesNotMatch(row[1], /expiry/);
  // Expired as published, with no date.
  assert.equal(H.ratingText({ agency: 'GCR', grade: 'A(f)', expiry: null, belongs_to: 'issuer', expired: true }), "GCR A(f) (Issuer's rating; expired)");
  // Mixed: the current one stays on the card, the expired one does not.
  const mixed = withFactsheet([{ agency: 'GCR', grade: 'AA(f)', expiry: '2027-09-01', expired: false }, { agency: 'Agusto', grade: 'A(f)', expiry: '2026-01-01', expired: true }]);
  assert.equal(H.cardFacts(mixed).find((f) => f.key === 'rating').value, 'GCR AA(f)');
});

test('each figure keeps its own source and date on the offer page', () => {
  const type = { ...FUND_TYPE, fields: FUND_TYPE.fields.concat([{ key: 'field_sources', label: 'Sources for these figures', type: 'sources' }]) };
  const o = withFactsheet([]);
  assert.deepEqual(H.figureSources(o, type), [
    ['Minimum subscription (₦)', 'https://www.example.org/fund-page', 'checked 2 Jan 2027'],
    ['Rating', null, 'Agusto release, expires 25 Jun 2027'],
  ]);
  assert.ok(!H.detailRows(o, type).some((r) => r[0] === 'Sources for these figures'));
});
