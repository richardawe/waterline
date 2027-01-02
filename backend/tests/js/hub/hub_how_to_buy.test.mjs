// How to buy (offer page panel, card line) and "Connect me with this firm".
// No information-only note in the panel or card (it is on About and Terms); the form has
// name, email, optional phone and amount range and an unticked consent box,
// and never a BVN, bank or ID field. The button is there only when the API
// sends a partner. Run from pytest by backend/tests/test_hub_site.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const H = require(path.resolve(here, '../../../../assets/hub.js'));

const BUY = { key: 'fgn_savings_bond', text: 'Buy through a stockbroker approved by the DMO (Debt Management Office). The minimum for this offer is ₦5,000.',
  short: 'Through a DMO-approved stockbroker. From ₦5,000.', manager_url: null, manager_name: null };
const CONSENT = 'I agree Waterline can pass my details to Sample Securities Limited, a firm licensed by the SEC, who will contact me. Waterline does not hold money or give advice';
const CONNECT = { partner: { id: 'p1', name: 'Sample Securities Limited', sec_licence_type: 'Broker/Dealer', sec_licence_number: 'SAMPLE-0001' },
  consent_text: CONSENT, amount_ranges: { under_5m: 'Under ₦5m', '5m_25m': '₦5m to ₦25m' }, turnstile_site_key: null };

function offer(extra) {
  return Object.assign({ slug: 'fgn-savings', instrument_type: 'fgn_savings_bond', instrument_label: 'FGN Savings Bond', name: 'FGN Savings Bond',
    status: 'Open', time_limited: true, closing_date: '2026-12-15', fields: {}, rates: [], how_to_buy: BUY, connect: null }, extra || {});
}

test('the panel shows the wording with no information-only note', () => {
  const html = H.buyPanel(offer());
  assert.match(html, /<h2 id="buy-h">How to buy<\/h2><p>Buy through a stockbroker approved by the DMO/);
  assert.match(html, /The minimum for this offer is ₦5,000\.<\/p><\/section>$/);
  assert.doesNotMatch(html, /hub-buy-note|Information only/);
});

test('no panel and no card line when the type has no wording', () => {
  assert.equal(H.buyPanel(offer({ how_to_buy: null })), '');
  assert.equal(H.buyShort(offer({ how_to_buy: null })), '');
  assert.doesNotMatch(H.card(offer({ how_to_buy: null })), /How to buy/);
});

test('the card carries the short line with no information-only note', () => {
  const html = H.card(offer());
  assert.match(html, /<p class="hub-card-buy"><span class="hub-card-buy-k">How to buy<\/span> Through a DMO-approved stockbroker\. From ₦5,000\.<\/p>/);
  assert.doesNotMatch(html, /hub-buy-note|Information only/);
});

test("a fund panel links the manager's own site", () => {
  const html = H.buyPanel(offer({ instrument_type: 'fund', how_to_buy: Object.assign({}, BUY, { text: 'Buy units directly from the fund manager.', manager_url: 'https://www.testmanagers.example.com/', manager_name: 'Test Managers Ltd' }) }));
  assert.match(html, /<a href="https:\/\/www\.testmanagers\.example\.com\/" rel="nofollow noopener">Test Managers Ltd: testmanagers\.example\.com<\/a>/);
});

test('the connect button is absent without a partner', () => {
  assert.doesNotMatch(H.buyPanel(offer()), /Connect me with this firm|connect-form/);
  assert.equal(H.connectHtml(offer()), '');
});

test('with a partner: the button, the firm and licence, and the form with the exact consent', () => {
  // Since 2 Jan 2027 the button shows after "I want to buy this" is answered, not in the How to buy panel.
  assert.doesNotMatch(H.buyPanel(offer({ connect: CONNECT })), /Connect me with this firm/);
  const html = H.demandHtml(offer({ connect: CONNECT, demand: { questions: [], consent_text: 'x', connect_after: true } }), true);
  assert.match(html, />Connect me with this firm<\/button>/);
  assert.match(html, /<strong>Sample Securities Limited<\/strong> <span class="hub-sub">SEC licence: Broker\/Dealer, SAMPLE-0001<\/span>/);
  assert.match(html, /<form id="connect-form"[^>]* hidden/);
  assert.ok(html.includes('<span>' + CONSENT + '</span>'));
  const names = [...html.matchAll(/name="([a-z_]+)"/g)].map((m) => m[1]);
  assert.deepEqual(names.sort(), ['amount_range', 'consent', 'email', 'name', 'phone', 'website']);
  assert.doesNotMatch(html, /bvn|\bnin\b|bank|account|passport|id_document/i);
  assert.match(html, /<input type="checkbox" name="consent" required>/); // not ticked
  assert.match(html, /<input id="cn-phone" name="phone" type="tel" maxlength="40"/); // optional: no required
  assert.doesNotMatch(html.match(/<input id="cn-phone"[^>]*>/)[0], /required/);
  assert.match(html, /<option value="">Prefer not to say<\/option><option value="under_5m">Under ₦5m<\/option>/);
});

test('partner names are escaped', () => {
  const c = Object.assign({}, CONNECT, { partner: Object.assign({}, CONNECT.partner, { name: '<b>X</b>' }), consent_text: 'I agree <b>X</b>' });
  const html = H.connectHtml(offer({ connect: c }));
  assert.doesNotMatch(html, /<b>X<\/b>/);
  assert.match(html, /&lt;b&gt;X&lt;\/b&gt;/);
});
