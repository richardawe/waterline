// "Where you can buy this" routes and "I want to buy this" (2 Jan 2027).
// Routes are alphabetical by firm with no ranking; each link goes through
// /go/<route_id>?offer=<slug>; the generic line is only a fallback. The
// questions are three tap choices with an optional email and an unticked
// consent box, never a BVN, bank or ID field; "Connect me with this firm"
// shows only after answering, and only when the API sends a partner.
// Run from pytest by backend/tests/test_hub_site.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const H = require(path.resolve(here, '../../../../assets/hub.js'));

const API = 'https://api.example.com';
const route = (id, firm, extra) => Object.assign({ id, firm, what: 'Treasury bills', minimum: null, host: firm.toLowerCase().replace(/\W/g, '') + '.example.com',
  source_url: 'https://www.example.com/about', source_host: 'example.com', checked_date: '2027-01-02', go: '/go/' + id + '?offer=tbill-364' }, extra || {});
const CONNECT = { partner: { id: 'p1', name: 'Sample Securities Limited', sec_licence_type: 'Broker/Dealer', sec_licence_number: 'SAMPLE-0001' },
  consent_text: 'I agree', amount_ranges: {}, turnstile_site_key: null };
const DEMAND = {
  questions: [
    { key: 'amount_range', label: 'How much?', options: { under_100k: 'Under ₦100,000', '100k_1m': '₦100,000 to ₦1m' } },
    { key: 'timing', label: 'When?', options: { this_week: 'This week', this_month: 'This month', just_looking: 'Just looking' } },
    { key: 'preferred_route', label: 'How would you like to buy?', options: { bank: 'Bank', broker_app: 'Broker app', fund_manager: 'Fund manager', not_sure: 'Not sure' } },
  ],
  consent_text: 'Waterline may contact me about this offer. My details go to a licensed firm only if I agree to that later.',
  connect_after: false, turnstile_site_key: null,
};
const GENERIC = { key: 'treasury_bill', text: 'Buy Treasury bills through your bank or a stockbroker.', short: 'Through your bank or a stockbroker.' };

function offer(extra) {
  return Object.assign({ slug: 'tbill-364', instrument_type: 'treasury_bill', instrument_label: 'Treasury bill', name: 'Federal Government of Nigeria',
    status: 'Open', fields: {}, rates: [], routes: [], route_firms: 0, how_to_buy: GENERIC, connect: null, demand: DEMAND }, extra || {});
}

test('routes are listed under "Where you can buy this", alphabetically by firm', () => {
  const o = offer({ routes: [route('r3', 'Zeta Brokers'), route('r1', 'alpha Capital', { minimum: '₦5,000' }), route('r2', 'Midway Bank')], route_firms: 3, how_to_buy: null });
  const html = H.buyPanel(o, API, 'sess123');
  assert.match(html, /<h2 id="buy-h">Where you can buy this<\/h2>/);
  const firms = [...html.matchAll(/class="hub-route-firm"[^>]*>([^<]+) </g)].map((m) => m[1]);
  assert.deepEqual(firms, ['alpha Capital', 'Midway Bank', 'Zeta Brokers']);
  assert.doesNotMatch(html, /\b(best|top|rank|ranked|score|recommended|#1)\b/i);
  assert.doesNotMatch(html, /How to buy|Information only|hub-notice/);
});

test('each route shows the firm, what you can buy, the minimum if known, the source and the date checked', () => {
  const html = H.routesPanel(offer({ routes: [route('r1', 'Alpha Capital', { minimum: '₦5,000' }), route('r2', 'Beta Bank')] }), API, 'sess123');
  assert.ok(html.includes('<a class="hub-route-firm" href="https://api.example.com/go/r1?offer=tbill-364&amp;s=sess123" rel="nofollow noopener" referrerpolicy="no-referrer-when-downgrade">Alpha Capital <span class="hub-route-host">alphacapital.example.com</span></a>'));
  assert.ok(html.includes('<span class="hub-route-what">Treasury bills</span><span class="hub-route-min">Minimum ₦5,000</span>'));
  assert.ok(html.includes('<span class="hub-route-src">Source: <a href="https://www.example.com/about" rel="nofollow noopener">example.com</a> · Checked 2 Jan 2027</span>'));
  assert.equal((html.match(/hub-route-min/g) || []).length, 1); // no minimum unless known
  assert.doesNotMatch(html, /href="https:\/\/(?!api\.example\.com\/go\/|www\.example\.com\/about)/); // firm links only through /go/
});

test('with no route the generic line is the fallback', () => {
  const html = H.buyPanel(offer(), API, 's');
  assert.match(html, /<h2 id="buy-h">How to buy<\/h2><p>Buy Treasury bills through your bank or a stockbroker\.<\/p><\/section>$/);
  assert.equal(H.routesPanel(offer(), API, 's'), '');
});

test('the card names the route count, or the generic short line without routes', () => {
  assert.match(H.buyShort(offer({ route_firms: 3, how_to_buy: null })), /<span class="hub-card-buy-k">Where you can buy this<\/span> 3 firms listed<\/p>/);
  assert.match(H.buyShort(offer({ route_firms: 1, how_to_buy: null })), / 1 firm listed<\/p>/);
  assert.match(H.buyShort(offer()), /How to buy<\/span> Through your bank or a stockbroker\./);
});

test('"I want to buy this" has three tap questions, an optional email and an unticked consent box', () => {
  const html = H.demandHtml(offer(), false);
  assert.match(html, /<h2 id="demand-h">I want to buy this<\/h2>/);
  assert.deepEqual([...html.matchAll(/<legend>([^<]+)<\/legend>/g)].map((m) => m[1]), ['How much?', 'When?', 'How would you like to buy?']);
  assert.deepEqual([...html.matchAll(/name="timing" value="([a-z_]+)"/g)].map((m) => m[1]), ['this_week', 'this_month', 'just_looking']);
  assert.deepEqual([...html.matchAll(/name="preferred_route" value="([a-z_]+)"/g)].map((m) => m[1]), ['bank', 'broker_app', 'fund_manager', 'not_sure']);
  assert.match(html, /<input type="radio" name="amount_range" value="under_100k" required>/);
  const email = html.match(/<input id="dm-email"[^>]*>/)[0];
  assert.doesNotMatch(email, /required/);
  assert.match(html, /<input type="checkbox" name="consent"> <span>Waterline may contact me about this offer\. My details go to a licensed firm only if I agree to that later\.<\/span>/);
  assert.doesNotMatch(html, /name="consent"[^>]*checked/);
  const names = [...new Set([...html.matchAll(/name="([a-z_]+)"/g)].map((m) => m[1]))].sort();
  assert.deepEqual(names, ['amount_range', 'consent', 'email', 'preferred_route', 'timing', 'website']);
  assert.doesNotMatch(html, /bvn|\bnin\b|bank_|account|passport|id_document|id_number/i);
  assert.doesNotMatch(html, /Connect me with this firm/); // not before answering
});

test('after answering: "Connect me with this firm" only when a partner covers the type', () => {
  const none = H.demandHtml(offer(), true);
  assert.match(none, /Thank you\. Your answers are saved\./);
  assert.doesNotMatch(none, /Connect me with this firm|demand-form/);
  const withPartner = H.demandHtml(offer({ connect: CONNECT, demand: Object.assign({}, DEMAND, { connect_after: true }) }), true);
  assert.match(withPartner, />Connect me with this firm<\/button>/);
  const flagOnly = H.demandHtml(offer({ connect: null, demand: Object.assign({}, DEMAND, { connect_after: true }) }), true);
  assert.doesNotMatch(flagOnly, /Connect me with this firm/);
});

test('"I want to buy this" is drawn whenever the API sends it, on any offer type', () => {
  for (const t of ['treasury_bill', 'fgn_bond', 'fund', 'reit', 'commercial_paper']) {
    assert.match(H.demandHtml(offer({ instrument_type: t }), false), /I want to buy this/, t);
  }
  assert.equal(H.demandHtml(offer({ demand: null }), false), '');
});

test('route text is escaped', () => {
  const html = H.routesPanel(offer({ routes: [route('r1', '<b>X</b>', { what: '<i>y</i>' })] }), API, 's');
  assert.doesNotMatch(html, /<b>X<\/b>|<i>y<\/i>/);
  assert.match(html, /&lt;b&gt;X&lt;\/b&gt;/);
});

test('goHref keeps the offer and adds the tab id', () => {
  assert.equal(H.goHref({ go: '/go/r1?offer=a-b' }, API, 'abc'), 'https://api.example.com/go/r1?offer=a-b&s=abc');
  assert.equal(H.goHref({ go: '/go/r1?offer=a-b' }, API, ''), 'https://api.example.com/go/r1?offer=a-b');
});
