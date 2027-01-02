/* Waterline investment hub. Shared by every hub page.
 *
 * Information only: this file never renders a payment, reservation or
 * "invest" action. A missing figure is left out of cards and offer details
 * (no empty box, no headline rate when none is published); the formatters
 * still return "Not published" for the admin screens and the table.
 * The public pages never ask for a password: an API error is shown as a
 * message on the page. See docs/investment-hub.md.
 */
(function (root) {
  "use strict";

  var NOT_PUBLISHED = "Not published";
  var OWNERS = { issuer: "Issuer's rating", parent: "Parent's rating", originator: "Originator's rating" };
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  // ---------------------------------------------------------------- formatting (pure; tested with node)
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function missing(v) { return v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0); }
  function fmtDate(iso) {
    if (missing(iso)) return NOT_PUBLISHED;
    var p = String(iso).split("-");
    return Number(p[2]) + " " + MONTHS[Number(p[1]) - 1] + " " + p[0];
  }
  function fmtMoney(v) {
    if (missing(v)) return NOT_PUBLISHED;
    return "₦" + String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }
  // One number format (docs/design-system.md, "Data system"): exactly 2
  // decimal places, rounded half up on the published decimal (13.905 ->
  // 13.91). Display only: the stored value is unchanged. Same rule as
  // rateText in hub-charts.js (a test keeps them identical).
  function rateText(v) {
    var m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(v).trim());
    if (!m) return String(v);
    var f = (m[3] || "") + "000", h = Number(m[2] + f.slice(0, 2)) + (f.charAt(2) >= "5" ? 1 : 0);
    var s = String(h);
    while (s.length < 3) s = "0" + s;
    return (m[1] && h ? "-" : "") + s.slice(0, -2) + "." + s.slice(-2);
  }
  function fmtPercent(v) { return missing(v) ? NOT_PUBLISHED : rateText(v) + "%"; }
  // An expired rating (the API marks it, from its expiry date or the source)
  // always says so: it is never shown as current.
  function ratingText(r) {
    var what = [r.agency, r.grade].filter(function (x) { return !missing(x); }).join(" ") || NOT_PUBLISHED;
    if (r.expired) return what + " (" + (OWNERS[r.belongs_to || "issuer"] || "") + "; expired" + (missing(r.expiry) ? "" : " " + fmtDate(r.expiry)) + ")";
    return what + " (" + (OWNERS[r.belongs_to || "issuer"] || "") + "; expiry " + fmtDate(r.expiry) + ")";
  }
  function fmtValue(field, v) {
    switch (field.type) {
      case "bool": return v ? "Yes" : "No";
      case "percent": return fmtPercent(v);
      case "money": return fmtMoney(v);
      case "decimal": return missing(v) ? NOT_PUBLISHED : "₦" + v;
      case "date": return fmtDate(v);
      case "names": return missing(v) ? NOT_PUBLISHED : v.join(", ");
      case "ratings": return missing(v) ? NOT_PUBLISHED : v.map(ratingText).join("; ");
      default: return missing(v) ? NOT_PUBLISHED : String(v);
    }
  }
  function rateSummary(o) {
    // Each published rate keeps its own label: a profit rate is never a yield.
    if (!o.rates || !o.rates.length) return [{ label: "Rate", value: NOT_PUBLISHED }];
    return o.rates.map(function (r) { return { label: r.label, value: fmtPercent(r.value_pct) }; });
  }
  function ratingSummary(o) {
    var rs = (o.fields && o.fields.ratings) || [];
    if (!rs.length) return NOT_PUBLISHED;
    return rs.map(ratingText).join("; ");
  }
  function offerTitle(o) { return [o.name, o.series, o.tranche].filter(function (x) { return !missing(x); }).join(" "); }
  function whenText(o) {
    if (o.time_limited) return { label: "Closing date (Lagos)", value: fmtDate(o.closing_date) };
    return { label: "Date of latest data", value: fmtDate(o.data_date) };
  }
  function isMoneyMarket(o) { return o.instrument_type === "fund" && /money\s*market/i.test(String((o.fields && o.fields.fund_type) || "")); }
  function tenorText(o) {
    if (isMoneyMarket(o)) return NOT_PUBLISHED; // money market funds have no tenor
    if (!missing(o.tenor_years)) return o.tenor_years + (Number(o.tenor_years) === 1 ? " year" : " years");
    return missing(o.tenor_days) ? NOT_PUBLISHED : o.tenor_days + " days";
  }
  // Short naira amounts for cards: ₦20bn, ₦5m. Only exact figures are shortened.
  function fmtMoneyShort(v) {
    if (missing(v)) return NOT_PUBLISHED;
    var n = Number(v);
    var units = [[1e12, "tn"], [1e9, "bn"], [1e6, "m"]];
    for (var i = 0; i < units.length; i++) {
      var q = n / units[i][0];
      if (q >= 1 && Math.round(q * 100) === q * 100) return "₦" + String(Math.round(q * 100) / 100) + units[i][1];
    }
    return fmtMoney(v);
  }
  // The facts a card (and an offer's summary boxes) shows, in order. A fact
  // with no value is left out: there is never a "Not published" box.
  function cardFacts(o, opts) {
    opts = opts || {};
    var f = o.fields || {}, out = [];
    function add(key, label, value, title, wide) {
      if (missing(value) || value === NOT_PUBLISHED) return;
      out.push({ key: key, label: label, value: value, title: title || null, wide: !!wide });
    }
    add("tenor", "Tenor", tenorText(o));
    add("minimum", opts.long ? "Minimum subscription" : "Minimum", fmtMoney(o.minimum_subscription_ngn));
    add("rating", "Rating", shortRatingText(o), ratingSummary(o));
    if (!missing(f.maximum_offer_size_ngn)) add("offer_size", "Offer size", "Up to " + fmtMoneyShort(f.maximum_offer_size_ngn), fmtMoney(f.maximum_offer_size_ngn));
    else if (opts.long && !missing(f.offer_size_ngn)) add("offer_size", "Offer size", fmtMoneyShort(f.offer_size_ngn), fmtMoney(f.offer_size_ngn));
    if (o.instrument_type === "fund" && o.time_limited && !missing(f.unit_price_ngn)) add("unit_price", "Unit price", "₦" + f.unit_price_ngn);
    var when = whenText(o);
    add("when", opts.long ? when.label : (o.time_limited ? "Closes" : "Latest data"), when.value);
    // A target stays labelled as a target: it is never shown as a yield.
    if (!missing(f.target_return)) add("target", "Target return", f.target_return, "A target, not a published yield", true);
    return out;
  }
  // Current ratings only: an expired rating is left off the card (the card
  // shows a "Rating expired" badge instead).
  function shortRatingText(o) {
    var rs = ((o.fields && o.fields.ratings) || []).filter(function (r) { return !r.expired; });
    if (!rs.length) return NOT_PUBLISHED;
    return rs.map(function (r) {
      var what = [r.agency, r.grade].filter(function (x) { return !missing(x); }).join(" ") || NOT_PUBLISHED;
      return what + (r.belongs_to && r.belongs_to !== "issuer" ? " (" + OWNERS[r.belongs_to].replace(" rating", "") + ")" : "");
    }).join(" · ");
  }
  // Rows for "All published fields": only rows with a value.
  function detailRows(o, type) {
    var f = o.fields || {}, rows = [[o.name_label, o.name]];
    if (type.series_label && !missing(o.series)) rows.push([type.series_label, o.series]);
    if (type.tranche_label && !missing(o.tranche)) rows.push([type.tranche_label, o.tranche]);
    if (!missing(o.opening_date)) rows.push(["Opening date (Lagos)", fmtDate(o.opening_date)]);
    if (!missing(o.closing_date)) rows.push(["Closing date (Lagos)", fmtDate(o.closing_date)]);
    type.fields.forEach(function (fl) {
      if (fl.key === "is_listed" && !type.can_be_listed) return;
      if (fl.key === "tenor_years" && isMoneyMarket(o)) return;
      if (fl.key === "public_summary" || fl.type === "sources") return; // shown separately
      var v = f[fl.key];
      if (fl.type === "bool" ? v !== true : missing(v)) return;
      rows.push([fl.label, fmtValue(fl, v)]);
    });
    if (!o.time_limited && !missing(o.data_date)) rows.push(["Date of latest data", fmtDate(o.data_date)]);
    return rows;
  }

  // Where each figure was published: [label, url, date text], labelled with the field's own name.
  function figureSources(o, type) {
    var src = (o.fields && o.fields.field_sources) || {}, labels = { rating: "Rating", rating_agency: "Rating agency" };
    (type.fields || []).forEach(function (fl) { labels[fl.key] = fl.label; });
    return Object.keys(src).filter(function (k) { return src[k] && (src[k].url || src[k].as_of); }).map(function (k) {
      return [labels[k] || k, src[k].url || null, src[k].as_of || null];
    });
  }

  // ---------------------------------------------------------------- cards (pure; tested with node)
  // Chart and icon helpers load after this file on some pages, so look them up when drawing.
  function C() { return root.WLCharts || { icon: function () { return ""; } }; }
  function badge(text, cls) { return '<span class="hub-badge ' + (cls || "") + '">' + esc(text) + "</span>"; }
  function badges(o) {
    var out = badge(o.status, o.status === "Open" ? "is-open" : "");
    if (o.is_test_data) out += badge("TEST DATA", "is-test");
    if (o.out_of_date) out += badge("Out of date", "is-warn");
    if (o.expired_ratings && o.expired_ratings.length) out += badge("Rating expired", "is-warn");
    return out;
  }
  function detailHref(o, base) { return (base || "") + "offer/?o=" + encodeURIComponent(o.slug); }
  function chip(label, value, title, wide) {
    return '<span class="hub-chip' + (wide ? " is-wide" : "") + '"' + (title ? ' title="' + esc(title) + '"' : "") + '><span class="hub-chip-k">' + esc(label) +
      '</span><span class="hub-chip-v">' + esc(value) + "</span></span>";
  }
  function chips(o) {
    var facts = cardFacts(o);
    if (!facts.length) return "";
    return '<div class="hub-chips">' + facts.map(function (x) { return chip(x.label, x.value, x.title, x.wide); }).join("") + "</div>";
  }
  // The headline rate is left out when no rate is published.
  function bigRate(o, cls) {
    if (!o.rates || !o.rates.length) return "";
    var rates = rateSummary(o), first = rates[0];
    var more = rates.slice(1).map(function (r) { return '<span class="hub-rate-more">' + esc(r.label) + " <strong>" + esc(r.value) + "</strong></span>"; }).join("");
    return '<div class="hub-rate ' + (cls || "") + '"><span class="hub-rate-v">' + esc(first.value) +
      '</span><span class="hub-rate-k">' + esc(first.label) + "</span>" + more + "</div>";
  }
  function summaryHtml(o, cls) {
    var text = o.public_summary || (o.fields && o.fields.public_summary);
    return missing(text) ? "" : '<p class="' + (cls || "hub-card-summary") + '">' + esc(text) + "</p>";
  }
  function card(o, base) {
    return '<article class="hub-card"><div class="hub-card-head"><span class="hub-card-icon">' + C().icon(o.instrument_type) + '</span><div class="hub-card-title"><p class="hub-type">' +
      esc(o.instrument_label) + '</p><h3><a href="' + esc(detailHref(o, base)) + '">' + esc(offerTitle(o)) + "</a></h3></div></div>" +
      '<div class="hub-card-badges">' + badges(o) + "</div>" + bigRate(o) + summaryHtml(o) + chips(o) + buyShort(o) + "</article>";
  }

  // ---------------------------------------------------------------- how to buy (pure; tested with node)
  // "Where you can buy this": named routes from the API (hub admin → Routes),
  // alphabetically by firm, with no ranking. Each link goes through
  // /go/<route_id>?offer=<slug> (counted, then on to the firm). With no route
  // the generic wording (hub admin → How to buy) is the fallback. The
  // information-only notice is on About and Terms (footer links), not here.
  var ROUTES_LABEL = "Where you can buy this";
  function byFirm(a, b) {
    var x = String(a.firm).toLowerCase(), y = String(b.firm).toLowerCase();
    return x < y ? -1 : x > y ? 1 : String(a.what).toLowerCase() < String(b.what).toLowerCase() ? -1 : 1;
  }
  function goHref(r, apiBase, session) {
    return (apiBase || "") + r.go + (session ? "&s=" + encodeURIComponent(session) : "");
  }
  function buyShort(o) {
    if (o.route_firms) {
      return '<p class="hub-card-buy"><span class="hub-card-buy-k">' + ROUTES_LABEL + "</span> " + o.route_firms + (o.route_firms === 1 ? " firm" : " firms") + " listed</p>";
    }
    var b = o.how_to_buy;
    if (!b || missing(b.short)) return "";
    return '<p class="hub-card-buy"><span class="hub-card-buy-k">How to buy</span> ' + esc(b.short) + "</p>";
  }
  function routesPanel(o, apiBase, session) {
    var rs = (o.routes || []).slice().sort(byFirm);
    if (!rs.length) return "";
    return '<section class="hub-buy hub-routes" aria-labelledby="buy-h"><h2 id="buy-h">' + ROUTES_LABEL + '</h2><ul class="hub-route-list">' +
      rs.map(function (r) {
        return '<li class="hub-route"><a class="hub-route-firm" href="' + esc(goHref(r, apiBase, session)) + '" rel="nofollow noopener" referrerpolicy="no-referrer-when-downgrade">' +
          esc(r.firm) + ' <span class="hub-route-host">' + esc(r.host) + "</span></a>" +
          '<span class="hub-route-what">' + esc(r.what) + "</span>" +
          (missing(r.minimum) ? "" : '<span class="hub-route-min">Minimum ' + esc(r.minimum) + "</span>") +
          '<span class="hub-route-src">Source: <a href="' + esc(r.source_url) + '" rel="nofollow noopener">' + esc(r.source_host) + "</a> · Checked " + esc(fmtDate(r.checked_date)) + "</span></li>";
      }).join("") + "</ul></section>";
  }
  function buyPanel(o, apiBase, session) {
    if (o.routes && o.routes.length) return routesPanel(o, apiBase, session);
    var b = o.how_to_buy;
    if (!b || missing(b.text)) return "";
    var link = b.manager_url ? '<p class="hub-buy-link"><a href="' + esc(b.manager_url) + '" rel="nofollow noopener">' +
      esc((b.manager_name ? b.manager_name + ": " : "Fund manager: ") + hostName(b.manager_url)) + "</a></p>" : "";
    return '<section class="hub-buy" aria-labelledby="buy-h"><h2 id="buy-h">How to buy</h2><p>' + esc(b.text) + "</p>" + link + "</section>";
  }
  // "I want to buy this": on every offer page. Three tap questions, an
  // optional email and an unticked consent box; never a BVN, bank or ID
  // field. Once answered, "Connect me with this firm" shows when the API
  // sends a partner (an active partner covers the type); otherwise nothing.
  function demandHtml(o, answered) {
    var dm = o.demand;
    if (!dm) return "";
    var head = '<section class="hub-buy hub-demand" id="demand" aria-labelledby="demand-h"><h2 id="demand-h">I want to buy this</h2>';
    if (answered) {
      return head + '<p class="hub-demand-done" role="status">Thank you. Your answers are saved.</p>' + (dm.connect_after ? connectHtml(o) : "") + "</section>";
    }
    return head + '<form id="demand-form" class="hub-form hub-demand-form" novalidate>' +
      (dm.questions || []).map(function (q) {
        return '<fieldset class="hub-taps"><legend>' + esc(q.label) + '</legend><div class="hub-tap-row">' + Object.keys(q.options).map(function (k) {
          return '<label class="hub-tap"><input type="radio" name="' + esc(q.key) + '" value="' + esc(k) + '" required><span>' + esc(q.options[k]) + "</span></label>";
        }).join("") + "</div></fieldset>";
      }).join("") +
      '<div><label for="dm-email">Email <span class="hub-sub">Optional</span></label><input id="dm-email" name="email" type="email" maxlength="320" autocomplete="email"></div>' +
      '<label class="hub-check"><input type="checkbox" name="consent"> <span>' + esc(dm.consent_text) + "</span></label>" +
      '<div class="sr-only" aria-hidden="true"><label for="dm-website">Leave this empty</label><input id="dm-website" name="website" tabindex="-1" autocomplete="off"></div>' +
      '<div class="hub-turnstile" id="demand-turnstile"></div>' +
      '<div><button class="btn btn-primary" type="submit">Send my answers</button></div><p class="hub-status" role="status"></p></form></section>';
  }
  function hostName(url) { var m = /^https?:\/\/(?:www\.)?([^\/?#:]+)/i.exec(String(url)); return m ? m[1] : String(url); }
  // "Connect me with this firm": only when an active partner covers this
  // type (the API sends `connect`, or null). Name, email, optional phone and
  // amount range, and an unticked consent box. Never a BVN, bank details or ID.
  function connectHtml(o) {
    var c = o.connect;
    if (!c || !c.partner) return "";
    var p = c.partner, ranges = c.amount_ranges || {};
    return '<div class="hub-connect"><p class="hub-connect-firm"><strong>' + esc(p.name) + '</strong> <span class="hub-sub">SEC licence: ' +
      esc(p.sec_licence_type) + ", " + esc(p.sec_licence_number) + "</span></p>" +
      '<button type="button" class="btn btn-primary" id="connect-open" aria-expanded="false" aria-controls="connect-form">Connect me with this firm</button>' +
      '<form id="connect-form" class="hub-form hub-connect-form" hidden novalidate>' +
      '<div><label for="cn-name">Your name</label><input id="cn-name" name="name" required maxlength="200" autocomplete="name"></div>' +
      '<div><label for="cn-email">Email</label><input id="cn-email" name="email" type="email" required maxlength="320" autocomplete="email"></div>' +
      '<div><label for="cn-phone">Phone <span class="hub-sub">Optional</span></label><input id="cn-phone" name="phone" type="tel" maxlength="40" autocomplete="tel"></div>' +
      '<div><label for="cn-amount">Amount range <span class="hub-sub">Optional</span></label><select id="cn-amount" name="amount_range"><option value="">Prefer not to say</option>' +
      Object.keys(ranges).map(function (k) { return '<option value="' + esc(k) + '">' + esc(ranges[k]) + "</option>"; }).join("") + "</select></div>" +
      '<label class="hub-check"><input type="checkbox" name="consent" required> <span>' + esc(c.consent_text) + "</span></label>" +
      '<div class="sr-only" aria-hidden="true"><label for="cn-website">Leave this empty</label><input id="cn-website" name="website" tabindex="-1" autocomplete="off"></div>' +
      '<div class="hub-turnstile" id="connect-turnstile"></div>' +
      '<div><button class="btn btn-primary" type="submit">Send my details</button></div><p class="hub-status" role="status"></p></form></div>';
  }

  // A missing figure is an empty cell: no dash and no "Not published", seen or read out.
  function cell(v, title) {
    if (v === NOT_PUBLISHED || missing(v)) return "<td></td>";
    return "<td" + (title ? ' title="' + esc(title) + '"' : "") + ">" + esc(v) + "</td>";
  }
  function table(offers, base, caption) {
    var rows = offers.map(function (o) {
      var when = whenText(o), rates = o.rates && o.rates.length ? rateSummary(o) : [];
      return '<tr><th scope="row"><span class="hub-cell-offer">' + C().icon(o.instrument_type, "hub-icon hub-icon-sm") + '<span><a href="' + esc(detailHref(o, base)) + '">' + esc(offerTitle(o)) +
        '</a><span class="hub-sub">' + esc(o.instrument_label) + "</span></span></span></th><td>" +
        (rates.length ? rates.map(function (r) { return '<div class="hub-cell-rate"><strong>' + esc(r.value) + '</strong> <span class="hub-sub">' + esc(r.label) + "</span></div>"; }).join("")
          : "") +
        "</td>" + cell(tenorText(o)) + cell(fmtMoney(o.minimum_subscription_ngn)) + cell(shortRatingText(o), ratingSummary(o)) +
        (when.value === NOT_PUBLISHED ? cell(when.value) : "<td>" + esc(when.value) + (o.time_limited ? "" : '<span class="hub-sub">latest data</span>') + "</td>") + "<td>" + badges(o) + "</td></tr>";
    }).join("");
    return '<div class="hub-table-wrap"><table class="hub-table"><caption class="sr-only">' + esc(caption || "Offers") + '</caption><thead><tr><th scope="col">Offer</th><th scope="col">Published rate</th><th scope="col">Tenor</th><th scope="col">Minimum</th><th scope="col">Rating</th><th scope="col">Closes</th><th scope="col">Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>";
  }

  // ---------------------------------------------------------------- data system: snapshot tiles, grouped offers, view toggle, filter panel (pure)
  function rateNum(v) { return Number(v); }
  // The figure a homepage tile shows for one instrument type: the highest
  // published rate of the rate kind most of its rows publish (a coupon only
  // when nothing else is published). Shown as published, with its own label.
  function typeFigure(offers) {
    var kinds = {};
    offers.forEach(function (o) {
      (o.rates || []).forEach(function (r) {
        if (missing(r.value_pct) || isNaN(rateNum(r.value_pct))) return;
        var k = kinds[r.label] = kinds[r.label] || { label: r.label, type: r.type, rows: [], offers: {} };
        k.rows.push({ value_pct: r.value_pct, offer: o });
        k.offers[o.slug] = true;
      });
    });
    var list = Object.keys(kinds).map(function (k) { return kinds[k]; });
    if (!list.length) return null;
    list.sort(function (a, b) {
      return (Object.keys(b.offers).length - Object.keys(a.offers).length) || ((a.type === "Coupon") - (b.type === "Coupon"));
    });
    var kind = list[0], top = kind.rows.reduce(function (a, r) { return !a || rateNum(r.value_pct) > rateNum(a.value_pct) ? r : a; }, null);
    return { label: kind.label, value_pct: top.value_pct, offer: top.offer, is_test_data: !!top.offer.is_test_data };
  }
  function figureWords(label) {
    // "Stop rate (discount rate, % a year)" -> "highest published stop rate (discount rate, % a year)"
    var l = String(label).replace(/^published\s+/i, "");
    return "Highest published " + l.charAt(0).toLowerCase() + l.slice(1);
  }
  function snapshot(offers, schema) {
    var types = (schema && schema.types) || [], order = types.map(function (t) { return t.key; }), by = {};
    offers.forEach(function (o) { (by[o.instrument_type] = by[o.instrument_type] || []).push(o); });
    return Object.keys(by).sort(function (a, b) { return order.indexOf(a) - order.indexOf(b); }).map(function (key) {
      var t = types.filter(function (x) { return x.key === key; })[0] || { plural: by[key][0].instrument_type_label || key };
      return { key: key, label: t.plural, count: by[key].length, figure: typeFigure(by[key]) };
    });
  }
  function snapshotTile(t, base) {
    var fig = t.figure;
    return '<li class="wl-snap wl-i-' + esc(t.key) + '"><a class="wl-snap-link" href="' + esc((base || "") + "offers/?instrument=" + encodeURIComponent(t.key)) + '">' +
      '<span class="wl-snap-head"><span class="wl-snap-icon">' + C().icon(t.key) + '</span><span class="wl-snap-k">' + esc(t.label) + "</span></span>" +
      '<span class="wl-snap-count"><strong>' + t.count + "</strong> " + (t.count === 1 ? "offer" : "offers") + "</span>" +
      (fig ? '<span class="wl-snap-v">' + esc(fmtPercent(fig.value_pct)) + '</span><span class="wl-snap-d">' + esc(figureWords(fig.label)) + "</span>" + (fig.is_test_data ? badge("TEST DATA", "is-test") : "") : "") +
      '<span class="wl-snap-go" aria-hidden="true">See these offers →</span></a></li>';
  }
  function snapshotTiles(offers, schema, base) {
    var tiles = snapshot(offers || [], schema);
    if (!tiles.length) return "";
    return '<ul class="wl-snaps" aria-label="Open offers by instrument">' + tiles.map(function (t) { return snapshotTile(t, base); }).join("") + "</ul>";
  }

  // Offers grouped by instrument, in the order they first appear (nearest closing first).
  function groupOffers(offers, schema) {
    var types = (schema && schema.types) || [], out = [], at = {};
    offers.forEach(function (o) {
      if (!(o.instrument_type in at)) {
        var t = types.filter(function (x) { return x.key === o.instrument_type; })[0];
        at[o.instrument_type] = out.length;
        out.push({ key: o.instrument_type, label: t ? t.plural : (o.instrument_type_label || o.instrument_type), offers: [] });
      }
      out[at[o.instrument_type]].offers.push(o);
    });
    return out;
  }
  var GROUP_OPEN_MAX = 10;
  // Each group is a collapsible section with its count. Small groups start
  // open; a long one (more than 10 rows) starts folded, unless it is the only one.
  function groupedList(offers, schema, view, base) {
    var groups = groupOffers(offers, schema);
    return groups.map(function (g) {
      var open = groups.length === 1 || g.offers.length <= GROUP_OPEN_MAX;
      var body = view === "table" ? '<div class="wl-table-view">' + table(g.offers, base, g.label) + "</div>" : '<div class="hub-cards wl-cards-view">' + g.offers.map(function (o) { return card(o, base); }).join("") + "</div>";
      return '<details class="wl-group wl-i-' + esc(g.key) + '" data-group="' + esc(g.key) + '"' + (open ? " open" : "") + '><summary><span class="wl-group-icon">' + C().icon(g.key) + '</span><span class="wl-group-k">' + esc(g.label) +
        '</span><span class="wl-group-n">' + g.offers.length + '<span class="sr-only">' + (g.offers.length === 1 ? " offer" : " offers") + "</span></span></summary>" + body + "</details>";
    }).join("");
  }
  function viewToggle(view) {
    return '<div class="wl-toggle" role="group" aria-label="Show offers as">' + [["cards", "Cards"], ["table", "Table"]].map(function (v) {
      return '<button type="button" data-view="' + v[0] + '" aria-pressed="' + String(view === v[0]) + '">' + v[1] + "</button>";
    }).join("") + "</div>";
  }
  // One Filter button (phones) that opens a panel holding every filter.
  function activeFilters(state, labels) {
    return Object.keys(state).filter(function (k) { return k !== "view" && state[k]; }).map(function (k) { return (labels[k] && labels[k][state[k]]) || state[k]; });
  }
  function filterButton(n) {
    return '<button type="button" class="btn btn-outline wl-filter-btn" id="filter-toggle" aria-expanded="false" aria-controls="offer-filters">Filter' + (n ? ' <span class="wl-filter-n">' + n + '<span class="sr-only"> on</span></span>' : "") + "</button>";
  }

  var pure = { NOT_PUBLISHED: NOT_PUBLISHED, esc: esc, fmtDate: fmtDate, fmtMoney: fmtMoney, fmtPercent: fmtPercent,
    fmtValue: fmtValue, ratingText: ratingText, rateSummary: rateSummary, ratingSummary: ratingSummary,
    offerTitle: offerTitle, whenText: whenText, tenorText: tenorText, fmtMoneyShort: fmtMoneyShort, cardFacts: cardFacts,
    detailRows: detailRows, figureSources: figureSources, isMoneyMarket: isMoneyMarket, shortRating: shortRatingText, card: card, chips: chips, bigRate: bigRate, badges: badges,
    rateText: rateText, cell: cell, table: table, snapshot: snapshot, snapshotTiles: snapshotTiles, typeFigure: typeFigure, groupOffers: groupOffers, groupedList: groupedList,
    viewToggle: viewToggle, filterButton: filterButton, activeFilters: activeFilters,
    buyShort: buyShort, buyPanel: buyPanel, connectHtml: connectHtml, routesPanel: routesPanel, demandHtml: demandHtml, goHref: goHref };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }

  // ---------------------------------------------------------------- API (public: no password)
  var API = (root.WATERLINE_API_BASE || "http://localhost:8001").replace(/\/$/, "");
  var doc = root.document;

  // An error from the API (401 included) is shown on the page as a message;
  // the public pages never ask for a password.
  function api(path, opts) {
    opts = opts || {};
    var headers = Object.assign({}, opts.headers || {});
    if (opts.body && typeof opts.body !== "string") { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.body); }
    return fetch(API + path, Object.assign({}, opts, { headers: headers })).then(function (r) {
      var type = r.headers.get("content-type") || "";
      var body = type.indexOf("json") >= 0 ? r.json() : r.text();
      return body.then(function (data) {
        if (!r.ok) { var err = new Error(detail(data)); err.status = r.status; err.data = data; throw err; }
        return data;
      });
    });
  }
  function detail(data) {
    if (data && typeof data.detail === "string") return data.detail;
    if (data && data.detail && data.detail.message) return data.detail.message;
    if (data && Array.isArray(data.detail)) return data.detail.map(function (d) { return d.msg; }).join("; ");
    return "Something went wrong. Please try again.";
  }

  // ---------------------------------------------------------------- rendering (visual-first: big rate, equal chips)
  var shortRating = shortRatingText;
  function list(el, offers, base, empty) {
    if (!offers.length) { el.innerHTML = '<p class="hub-empty">' + esc(empty) + "</p>"; return; }
    el.innerHTML = '<div class="hub-cards">' + offers.map(function (o) { return card(o, base); }).join("") + "</div>" + table(offers, base);
  }
  function fail(el, err) { el.innerHTML = '<p class="hub-error" role="alert">' + esc(err.message || "Could not load the tracker.") + "</p>"; }
  // Show a section only when its chart has data; otherwise it stays hidden (never an empty chart).
  function fill(sectionId, html) {
    var sec = doc.getElementById(sectionId);
    if (!sec) return false;
    var slot = sec.querySelector("[data-chart]");
    if (!html) { sec.hidden = true; slot.innerHTML = ""; return false; }
    slot.innerHTML = html;
    sec.hidden = false;
    return true;
  }

  // Charts are drawn at their container's width so text stays at its real size on phones.
  function chartWidth() {
    var wrap = doc.querySelector("main .wrap");
    return Math.max(320, Math.min(640, ((wrap && wrap.clientWidth) || 640) - 34));
  }
  function tile(t) {
    var value = t.value_ngn != null ? fmtMoney(t.value_ngn) : t.value_pct != null ? fmtPercent(t.value_pct) : String(t.value);
    var sub = (t.rate_type ? t.rate_type + " · " : "") + t.date_label + " " + fmtDate(t.date);
    return '<li class="hub-tile"><span class="hub-tile-k">' + esc(t.label) + '</span><span class="hub-tile-v">' + esc(value) + '</span><span class="hub-tile-d">' + esc(sub) +
      "</span>" + (t.is_test_data ? badge("TEST DATA", "is-test") : "") + "</li>";
  }
  function headline(el, tiles) {
    if (!el) return;
    if (!tiles || !tiles.length) { el.hidden = true; return; }
    el.innerHTML = '<ul class="hub-tiles" aria-label="Headline figures">' + tiles.map(tile).join("") + "</ul>";
    el.hidden = false;
  }
  function closingTimeline(el, offers, base, empty) {
    if (!offers.length) { el.innerHTML = '<p class="hub-empty">' + esc(empty) + "</p>"; return; }
    el.innerHTML = '<ol class="hub-closing">' + offers.map(function (o) {
      return '<li><time class="hub-closing-date" datetime="' + esc(o.closing_date) + '">' + esc(fmtDate(o.closing_date)) + "</time>" + card(o, base) + "</li>";
    }).join("") + "</ol>";
  }

  // ---------------------------------------------------------------- pages
  var pages = {};

  pages.home = function () {
    var el = doc.getElementById("closing-soon-list");
    api("/hub/public/closing-soon").then(function (d) {
      closingTimeline(el, d.offers, "", "No approved offers are open right now.");
    }).catch(function (e) { fail(el, e); });
    // Snapshot tiles: one per instrument type, each a link to Offers filtered to that type.
    Promise.all([api("/hub/public/offers"), api("/hub/public/schema")]).then(function (res) {
      fill("snapshot-section", snapshotTiles(res[0].offers, res[1], ""));
    }).catch(function () { fill("snapshot-section", ""); });
    api("/hub/public/trends").then(function (t) {
      headline(doc.getElementById("headline"), t.headline);
      fill("yield-section", C().yieldByTenor ? C().yieldByTenor(t.yield_by_tenor, { id: "chart-yield", width: chartWidth(), reference: tbillReference(t.tbill_stop_rates) }) : "");
      fill("mix-section", C().instrumentMix ? C().instrumentMix(t.instrument_mix, { id: "chart-mix", width: chartWidth() }) : "");
    }).catch(function () { /* charts are extras: the page still works without them */ });
    signupForm(doc.getElementById("join-form"));
    investQuestion();
    var f = new URLSearchParams(root.location.search).get("f");
    if (f) {
      api("/hub/public/config").then(function (cfg) {
        if (!cfg.features.forwarding) return;
        api("/hub/public/forward/" + encodeURIComponent(f) + "/visit", { method: "POST" }).catch(function () {});
      });
    }
  };

  // The waterline on rate charts: the latest published 364-day T-bill stop rate.
  function tbillReference(series) {
    var s = (series || []).filter(function (x) { return x && x.tenor_days === 364 && x.points && x.points.length; })[0];
    if (!s) return null;
    var p = s.points.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; })[s.points.length - 1];
    return { label: "364-day T-bill stop rate", short: "364-day stop rate", value_pct: p.value_pct, date: p.date, rate_type: "Discount rate", tenor_days: 364 };
  }
  pages.trends = function () {
    var empty = doc.getElementById("trends-empty");
    api("/hub/public/trends").then(function (t) {
      var fy = t.fund_yields || {}, rows = fy.rows || [];
      var any = [
        // One auction: three stat tiles. Two or more: the tiles (with the change) and a line chart.
        fill("tbill-section", C().tbillView(t.tbill_stop_rates, { id: "chart-tbill", width: chartWidth() })),
        fill("savings-section", C().savingsView(t.savings_bond_coupons, { id: "chart-savings", width: chartWidth() })),
        fill("funds-section", C().fundYields(fy, { id: "chart-funds", limit: 10, base: "../" })),
        fill("strip-section", C().rangeStrip(rows, { id: "chart-strip", width: chartWidth(), title: "All " + rows.length + " funds on the level",
          desc: "Each fund is a dot. The water line is their median. SEC week ended " + C().fmtDate(fy.valuation_date) + "." }))
      ].some(Boolean);
      empty.hidden = any;
    }).catch(function (e) { empty.hidden = false; fail(empty, e); });
  };

  var MINIMUMS = [["100000", "≤ ₦100k"], ["1000000", "≤ ₦1m"], ["5000000", "≤ ₦5m"], ["25000000", "≤ ₦25m"], ["100000000", "≤ ₦100m"]];
  function addDays(iso, n) { var d = new Date(iso + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
  function chipGroup(key, label, options, current) {
    return '<div class="hub-fgroup" role="group" aria-label="' + esc(label) + '"><span class="hub-fgroup-k" aria-hidden="true">' + esc(label) + '</span><div class="hub-fchips">' +
      options.map(function (o) {
        return '<button type="button" class="hub-fchip" data-k="' + esc(key) + '" data-v="' + esc(o[0]) + '" aria-pressed="' + String((current || "") === o[0]) + '">' + esc(o[1]) + "</button>";
      }).join("") + "</div></div>";
  }
  pages.offers = function () {
    var el = doc.getElementById("offers-list"), box = doc.getElementById("offer-filters"), bar = doc.getElementById("offer-bar");
    var state = {}, params = new URLSearchParams(root.location.search), today = null, schema = null, last = [], labels = {};
    ["instrument", "tenor", "max_minimum", "closing_within"].forEach(function (k) { if (params.get(k)) state[k] = params.get(k); });
    var wide = root.matchMedia && root.matchMedia("(min-width: 900px)").matches;
    var view = params.get("view") === "table" || params.get("view") === "cards" ? params.get("view") : (wide ? "table" : "cards");
    Promise.all([api("/hub/public/schema"), api("/hub/public/config")]).then(function (res) {
      schema = res[0];
      var cfg = res[1];
      today = cfg.today_lagos;
      var groups = {
        instrument: [["", "All"]].concat(schema.types.map(function (t) { return [t.key, t.plural]; })),
        tenor: [["", "Any"]].concat(Object.keys(cfg.tenor_bands).map(function (k) { return [k, cfg.tenor_bands[k]]; })),
        max_minimum: [["", "Any"]].concat(MINIMUMS),
        closing_within: [["", "Any time"], ["7", "Within 7 days"], ["30", "Within 30 days"]]
      };
      Object.keys(groups).forEach(function (k) { labels[k] = {}; groups[k].forEach(function (o) { labels[k][o[0]] = o[1]; }); });
      function drawBar() {
        var on = activeFilters(state, labels), open = !box.hidden || wide;
        bar.innerHTML = filterButton(on.length) + '<span class="wl-filter-on">' + esc(on.length ? on.join(" · ") : "All offers") + "</span>" + viewToggle(view);
        var t = doc.getElementById("filter-toggle");
        if (t) t.setAttribute("aria-expanded", String(open));
      }
      function draw() {
        box.innerHTML = chipGroup("instrument", "Instrument", groups.instrument, state.instrument) +
          chipGroup("tenor", "Tenor", groups.tenor, state.tenor) +
          chipGroup("max_minimum", "Minimum", groups.max_minimum, state.max_minimum) +
          chipGroup("closing_within", "Closes", groups.closing_within, state.closing_within) +
          '<div class="wl-panel-actions"><button type="button" class="btn btn-outline" data-clear>Clear filters</button><button type="button" class="btn btn-primary" data-done>Show offers</button></div>';
        drawBar();
      }
      // Phones: the panel starts closed behind the Filter button. Wider screens: always open.
      box.hidden = !wide;
      box.addEventListener("click", function (e) {
        if (e.target.closest("[data-done]")) { box.hidden = !wide ? true : box.hidden; drawBar(); var t = doc.getElementById("filter-toggle"); if (t) t.focus(); return; }
        if (e.target.closest("[data-clear]")) { state = {}; draw(); load(); return; }
        var b = e.target.closest(".hub-fchip"); if (!b) return;
        var k = b.getAttribute("data-k"), v = b.getAttribute("data-v");
        if (v) state[k] = v; else delete state[k];
        draw();
        var again = box.querySelector('.hub-fchip[data-k="' + k + '"][data-v="' + v + '"]');
        if (again) again.focus();
        load();
      });
      bar.addEventListener("click", function (e) {
        if (e.target.closest("#filter-toggle")) { box.hidden = !box.hidden; drawBar(); if (!box.hidden) { var f = box.querySelector(".hub-fchip"); if (f) f.focus(); } return; }
        var v = e.target.closest("[data-view]"); if (!v) return;
        view = v.getAttribute("data-view");
        drawBar();
        render();
        syncUrl();
      });
      draw();
      load();
    }).catch(function (e) { fail(el, e); });
    function syncUrl() {
      var shown = new URLSearchParams();
      Object.keys(state).forEach(function (k) { shown.set(k, state[k]); });
      if (params.get("view") || view !== (wide ? "table" : "cards")) shown.set("view", view);
      root.history.replaceState(null, "", shown.toString() ? "?" + shown.toString() : root.location.pathname);
    }
    function render() {
      if (!last.length) { el.innerHTML = '<p class="hub-empty">No approved offers match these filters.</p>'; return; }
      el.innerHTML = groupedList(last, schema, view, "../");
    }
    function load() {
      var q = new URLSearchParams();
      Object.keys(state).forEach(function (k) {
        if (k === "closing_within") q.set("closing_by", addDays(today, Number(state[k])));
        else q.set(k, state[k]);
      });
      el.setAttribute("aria-busy", "true");
      api("/hub/public/offers?" + q.toString()).then(function (d) {
        last = d.offers;
        render();
        doc.getElementById("offers-count").textContent = d.offers.length + (d.offers.length === 1 ? " row" : " rows");
        syncUrl();
      }).catch(function (e) { fail(el, e); }).then(function () { el.removeAttribute("aria-busy"); });
    }
  };

  pages.archive = function () {
    var el = doc.getElementById("archive-list");
    api("/hub/public/archive").then(function (d) { list(el, d.offers, "../", "No closed offers yet."); }).catch(function (e) { fail(el, e); });
  };

  function fact(label, value, title, wide) {
    return '<div class="hub-fact' + (wide ? " is-wide" : "") + '"' + (title ? ' title="' + esc(title) + '"' : "") + "><span>" + esc(label) + "</span><strong>" + esc(value) + "</strong></div>";
  }
  function hostOf(url) { try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return url; } }

  pages.offer = function () {
    var el = doc.getElementById("offer-detail");
    var slug = new URLSearchParams(root.location.search).get("o");
    if (!slug) { el.innerHTML = '<p class="hub-error">No offer was chosen. <a href="../offers/">See all offers</a>.</p>'; return; }
    Promise.all([api("/hub/public/offers/" + encodeURIComponent(slug)), api("/hub/public/schema")]).then(function (res) {
      var o = res[0], type = res[1].types.filter(function (t) { return t.key === o.instrument_type; })[0];
      doc.title = offerTitle(o) + ": " + o.instrument_label + " | Waterline";
      var rows = detailRows(o, type);
      var facts = cardFacts(o, { long: true }).map(function (x) { return fact(x.label, x.value, x.title, x.wide); }).join("");
      var source = o.source_url
        ? '<a class="hub-source" href="' + esc(o.source_url) + '" rel="nofollow noopener">' + C().icon("commercial_paper", "hub-icon hub-icon-sm") + '<span><span class="hub-source-k">Source</span><strong>' +
          esc(hostOf(o.source_url)) + '</strong><span class="hub-sub">Checked ' + esc(fmtDate(o.source_checked_on)) + "</span></span></a>"
        : "";
      el.innerHTML = '<div class="hub-detail-head"><span class="hub-card-icon hub-card-icon-lg">' + C().icon(o.instrument_type) + '</span><div><p class="hub-type">' + esc(o.instrument_label) +
        "</p><h1>" + esc(offerTitle(o)) + "</h1><p>" + badges(o) + "</p></div></div>" +
        (o.is_test_data ? '<p class="hub-test-note">TEST DATA: for testing only, not a real open offer.</p>' : "") +
        bigRate(o, "hub-rate-lg") + summaryHtml(o, "hub-detail-summary") + (facts ? '<div class="hub-facts-grid">' + facts + "</div>" : "") + (C().offerTimeline ? C().offerTimeline(o) : "") + source + buyPanel(o, API, sessionId()) + demandHtml(o, demandAnswered(o)) +
        '<details class="hub-more"><summary>All published fields</summary><dl class="hub-dl">' +
        rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") +
        (o.source_url ? '<dt>Source</dt><dd><a href="' + esc(o.source_url) + '" rel="nofollow noopener">' + esc(o.source_url) + "</a></dd>" : "") +
        figureSources(o, type).map(function (x) {
          return "<dt>Source: " + esc(x[0]) + "</dt><dd>" + (x[1] ? '<a href="' + esc(x[1]) + '" rel="nofollow noopener">' + esc(hostOf(x[1])) + "</a>" : "") +
            (x[2] ? (x[1] ? " " : "") + '<span class="hub-sub">' + esc(x[2]) + "</span>" : "") + "</dd>";
        }).join("") +
        (o.source_checked_on ? "<dt>Date checked</dt><dd>" + esc(fmtDate(o.source_checked_on)) + "</dd>" : "") + "</dl></details>";
      demandForm(o);
      connectForm(o);
    }).catch(function (e) { fail(el, e); });
  };

  // Cloudflare Turnstile, loaded only when the API gives a site key (the
  // same keys as the Collections forms). Without one the form still has the
  // honeypot and the server-side limits.
  var tsLoad = null;
  function turnstile(siteKey, slot) {
    var w = { id: null, token: function () { return ""; }, reset: function () {} };
    if (!siteKey || !slot) return w;
    if (!tsLoad) tsLoad = new Promise(function (resolve, reject) {
      var s = doc.createElement("script");
      s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      s.async = true; s.onload = function () { resolve(root.turnstile); }; s.onerror = reject;
      doc.head.appendChild(s);
    });
    tsLoad.then(function (t) { w.id = t.render(slot, { sitekey: siteKey }); }).catch(function () {});
    w.token = function () { return w.id !== null && root.turnstile ? (root.turnstile.getResponse(w.id) || "") : ""; };
    w.reset = function () { if (w.id !== null && root.turnstile) root.turnstile.reset(w.id); };
    return w;
  }
  // A random id for this browser tab (sessionStorage), sent with route
  // clicks and answers; the API stores only a hash of it. No cookie.
  var memo = {};
  function store(k, v) {
    try { if (v === undefined) return root.sessionStorage.getItem(k); root.sessionStorage.setItem(k, v); } catch (e) { if (v === undefined) return memo[k] || null; memo[k] = v; }
    return v;
  }
  function sessionId() {
    var v = store("wl-hub-session");
    if (!v || !/^[A-Za-z0-9_-]{16,64}$/.test(v)) {
      var b = new Uint8Array(16);
      root.crypto.getRandomValues(b);
      v = Array.prototype.map.call(b, function (x) { return ("0" + x.toString(16)).slice(-2); }).join("");
      store("wl-hub-session", v);
    }
    return v;
  }
  function demandAnswered(o) { return !!store("wl-hub-demand:" + o.slug); }
  function demandForm(o) {
    var form = doc.getElementById("demand-form");
    if (!form || !o.demand) return;
    var ts = null, status = form.querySelector(".hub-status"), el = form.elements;
    el.email.addEventListener("input", function () {
      if (!ts && el.email.value.trim()) ts = turnstile(o.demand.turnstile_site_key, doc.getElementById("demand-turnstile"));
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var a = el.amount_range.value, t = el.timing.value, r = el.preferred_route.value, email = el.email.value.trim();
      if (!a || !t || !r) { status.textContent = "Tap one answer to each question."; return; }
      if (email && !el.consent.checked) { status.textContent = "Tick the box to agree, or leave the email empty."; return; }
      status.textContent = "Sending…";
      api("/hub/public/demand", { method: "POST", body: { offer_slug: o.slug, amount_range: a, timing: t, preferred_route: r,
        email: email || null, consent: el.consent.checked, session: sessionId(), website: el.website.value, turnstile_token: ts ? ts.token() : null } })
        .then(function (d) {
          store("wl-hub-demand:" + o.slug, "1");
          if (!d.connect) o.connect = null;
          var sec = doc.getElementById("demand");
          sec.outerHTML = demandHtml(o, true);
          connectForm(o);
        }).catch(function (err) { status.textContent = err.message; if (ts) ts.reset(); });
    });
  }
  function investQuestion() {
    var box = doc.getElementById("invest-q"), status = doc.getElementById("invest-q-status");
    if (!box) return;
    function done(answer, message) {
      Array.prototype.forEach.call(box.querySelectorAll("[data-answer]"), function (b) {
        b.disabled = true;
        b.setAttribute("aria-pressed", String(b.getAttribute("data-answer") === answer));
      });
      status.textContent = message || "Thank you for answering.";
    }
    var prev = store("wl-hub-invest");
    if (prev) { done(prev); return; }
    box.addEventListener("click", function (e) {
      var b = e.target.closest("[data-answer]");
      if (!b || b.disabled) return;
      var answer = b.getAttribute("data-answer");
      status.textContent = "Sending…";
      api("/hub/public/invest-question", { method: "POST", body: { answer: answer, session: sessionId(), website: "" } })
        .then(function (d) { store("wl-hub-invest", answer); done(answer, d.message); })
        .catch(function (err) { status.textContent = err.message; });
    });
  }
  function connectForm(o) {
    var btn = doc.getElementById("connect-open"), form = doc.getElementById("connect-form");
    if (!btn || !form || !o.connect) return;
    var ts = null, status = form.querySelector(".hub-status");
    btn.addEventListener("click", function () {
      form.hidden = !form.hidden;
      btn.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) {
        if (!ts) ts = turnstile(o.connect.turnstile_site_key, doc.getElementById("connect-turnstile"));
        form.elements.name.focus();
      }
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var el = form.elements;
      if (!el.name.value.trim() || !el.email.value.trim()) { status.textContent = "Enter your name and email."; return; }
      if (!el.consent.checked) { status.textContent = "Tick the box to agree before we pass on your details."; return; }
      var body = { offer_slug: o.slug, partner_id: o.connect.partner.id, name: el.name.value, email: el.email.value,
        phone: el.phone.value || null, amount_range: el.amount_range.value || null, consent: el.consent.checked,
        website: el.website.value, turnstile_token: ts ? ts.token() : null };
      status.textContent = "Sending…";
      api("/hub/public/intro-requests", { method: "POST", body: body }).then(function (d) {
        form.reset();
        status.textContent = d.message + (d.preview_note ? " " + d.preview_note : "");
        if (ts) ts.reset();
      }).catch(function (err) { status.textContent = err.message; if (ts) ts.reset(); });
    });
  }

  pages.confirm = function () {
    var el = doc.getElementById("confirm-result");
    var t = new URLSearchParams(root.location.search).get("t");
    if (!t) { el.textContent = "This confirmation link is incomplete."; return; }
    api("/hub/public/confirm", { method: "POST", body: { token: t } }).then(function (d) {
      el.innerHTML = esc(d.message) + ' You can <a href="../preferences/?t=' + encodeURIComponent(d.manage_token) + '">change your alerts or unsubscribe</a> at any time.';
    }).catch(function (e) { el.textContent = e.message; });
  };

  pages.preferences = function () {
    var el = doc.getElementById("prefs");
    var t = new URLSearchParams(root.location.search).get("t");
    if (!t) { el.textContent = "This link is incomplete."; return; }
    Promise.all([api("/hub/public/preferences?t=" + encodeURIComponent(t)), api("/hub/public/config"), api("/hub/public/schema")]).then(function (res) {
      var p = res[0], cfg = res[1], schema = res[2];
      if (p.status === "unsubscribed") { el.innerHTML = "<p>You are unsubscribed. No more emails will be sent to " + esc(p.email) + ".</p>"; return; }
      var html = "<p>Signed up as " + esc(p.email) + ".</p>";
      if (p.alerts_available) {
        html += '<form id="alert-form" class="hub-form"><fieldset><legend>Alerts (optional)</legend>' + alertChoices(schema, cfg, p) +
          '<label class="hub-check"><input type="checkbox" name="alert_consent"' + (p.alert_consent ? " checked" : "") + "> Send me alerts about new offers that match these choices.</label></fieldset>" +
          '<button class="btn btn-primary" type="submit">Save alert choices</button> <p class="hub-status" role="status"></p></form>';
      }
      html += '<form id="unsub-form" class="hub-form"><button class="btn btn-outline" type="submit">Unsubscribe from all Waterline emails</button><p class="hub-status" role="status"></p></form>';
      el.innerHTML = html;
      var af = doc.getElementById("alert-form");
      if (af) af.addEventListener("submit", function (e) {
        e.preventDefault();
        api("/hub/public/preferences", { method: "POST", body: { token: t, alert_consent: af.elements.alert_consent.checked,
          alert_instruments: checked(af, "alert_instruments"), alert_tenor_bands: checked(af, "alert_tenor_bands") } })
          .then(function (d) { af.querySelector(".hub-status").textContent = d.message; })
          .catch(function (err) { af.querySelector(".hub-status").textContent = err.message; });
      });
      var uf = doc.getElementById("unsub-form");
      uf.addEventListener("submit", function (e) {
        e.preventDefault();
        api("/hub/public/unsubscribe", { method: "POST", body: { token: t } }).then(function (d) { el.innerHTML = "<p>" + esc(d.message) + "</p>"; })
          .catch(function (err) { uf.querySelector(".hub-status").textContent = err.message; });
      });
    }).catch(function (e) { el.textContent = e.message; });
  };

  pages.missing = function () {
    var form = doc.getElementById("missing-form");
    var status = doc.getElementById("missing-status");
    api("/hub/public/schema").then(function (schema) {
      var sel = form.elements.instrument_type;
      schema.types.forEach(function (t) { sel.insertAdjacentHTML("beforeend", '<option value="' + esc(t.key) + '">' + esc(t.label) + "</option>"); });
      function draw() {
        var type = schema.types.filter(function (t) { return t.key === sel.value; })[0];
        doc.getElementById("missing-fields").innerHTML = type ? fieldInputs(type, {}, schema.rating_owners) : "";
        doc.getElementById("missing-name-label").textContent = type ? type.name_label : "Issuer";
      }
      sel.addEventListener("change", draw);
      draw();
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var type = schema.types.filter(function (t) { return t.key === sel.value; })[0];
        var body = { instrument_type: sel.value, name: form.elements.name.value, series: form.elements.series.value,
          tranche: form.elements.tranche.value, opening_date: form.elements.opening_date.value, closing_date: form.elements.closing_date.value,
          source_url: form.elements.source_url.value, website: form.elements.website.value, fields: readFields(form, type) };
        status.textContent = "Sending…";
        api("/hub/public/submissions", { method: "POST", body: body }).then(function (d) { form.reset(); draw(); status.textContent = d.message; })
          .catch(function (err) { status.textContent = err.message; });
      });
    }).catch(function (e) { status.textContent = e.message; });
  };

  // ---------------------------------------------------------------- forms shared with admin
  function checked(form, name) {
    return Array.prototype.slice.call(form.querySelectorAll('input[name="' + name + '"]:checked')).map(function (i) { return i.value; });
  }
  function alertChoices(schema, cfg, p) {
    p = p || {};
    var inst = schema.types.map(function (t) {
      return '<label class="hub-check"><input type="checkbox" name="alert_instruments" value="' + esc(t.key) + '"' +
        ((p.alert_instruments || []).indexOf(t.key) >= 0 ? " checked" : "") + "> " + esc(t.plural) + "</label>";
    }).join("");
    var bands = Object.keys(cfg.tenor_bands).map(function (k) {
      return '<label class="hub-check"><input type="checkbox" name="alert_tenor_bands" value="' + esc(k) + '"' +
        ((p.alert_tenor_bands || []).indexOf(k) >= 0 ? " checked" : "") + "> " + esc(cfg.tenor_bands[k]) + "</label>";
    }).join("");
    return '<p class="hub-sub">Instruments</p><div class="hub-checks">' + inst + '</div><p class="hub-sub">Tenor</p><div class="hub-checks">' + bands + "</div>";
  }
  function fid(key) { return "f-" + key; }
  function fieldInputs(type, values, owners, opts) {
    values = values || {};
    opts = opts || {};
    return type.fields.map(function (f) {
      var v = values[f.key], id = fid(f.key), note = f.optional_note ? '<span class="hub-sub">' + esc(f.optional_note) + "</span>" : "";
      if (f.type === "bool") {
        return '<label class="hub-check"><input type="checkbox" id="' + id + '" data-field="' + f.key + '"' + (v ? " checked" : "") + "> " + esc(f.label) + "</label>";
      }
      var input;
      if (f.type === "choice") {
        input = '<select id="' + id + '" data-field="' + f.key + '"><option value="">' + NOT_PUBLISHED + "</option>" +
          f.choices.map(function (c) { return "<option" + (String(v) === String(c) ? " selected" : "") + ">" + esc(c) + "</option>"; }).join("") + "</select>";
      } else if (f.type === "longtext" || f.type === "names") {
        var text = f.type === "names" ? (v || []).join("\n") : (v || "");
        input = '<textarea id="' + id + '" data-field="' + f.key + '" rows="2"' + (f.type === "names" ? ' placeholder="One name per line"' : "") + ">" + esc(text) + "</textarea>";
      } else if (f.type === "sources") {
        if (!opts.admin) return ""; // set by the factsheet import; not on the public form
        input = '<textarea id="' + id + '" data-field="' + f.key + '" rows="3" spellcheck="false">' + esc(missing(v) ? "" : JSON.stringify(v, null, 1)) + "</textarea>";
      } else if (f.type === "ratings") {
        return '<fieldset class="hub-ratings" data-field="ratings"><legend>' + esc(f.label) + ' <span class="hub-sub">List every rating</span></legend>' +
          (v && v.length ? v : [{}]).map(function (r) { return ratingRow(r, owners); }).join("") +
          '<button type="button" class="btn btn-outline" data-add-rating>Add another rating</button></fieldset>';
      } else {
        var t = { date: "date", int: "number", url: "url", money: "text", percent: "text", decimal: "text" }[f.type] || "text";
        var hint = { money: "Full number in naira, for example 5000000", percent: "Number only, for example 22.0001" }[f.type];
        input = '<input id="' + id + '" data-field="' + f.key + '" type="' + t + '"' + (t === "text" && (f.type === "money" || f.type === "percent" || f.type === "decimal") ? ' inputmode="decimal"' : "") +
          (hint ? ' placeholder="' + esc(hint) + '"' : "") + ' value="' + esc(missing(v) ? "" : v) + '">';
      }
      return '<div class="hub-field"><label for="' + id + '">' + esc(f.label) + "</label>" + input + note + "</div>";
    }).join("");
  }
  function ratingRow(r, owners) {
    owners = owners || OWNERS;
    return '<div class="hub-rating"><input aria-label="Rating agency" placeholder="Agency" data-r="agency" value="' + esc(r.agency || "") + '">' +
      '<input aria-label="Rating grade" placeholder="Grade" data-r="grade" value="' + esc(r.grade || "") + '">' +
      '<input aria-label="Rating expiry" type="date" data-r="expiry" value="' + esc(r.expiry || "") + '">' +
      '<select aria-label="Whose rating" data-r="belongs_to">' + Object.keys(owners).map(function (k) {
        return '<option value="' + k + '"' + ((r.belongs_to || "issuer") === k ? " selected" : "") + ">" + esc(owners[k]) + "</option>";
      }).join("") + "</select></div>";
  }
  function readFields(form, type) {
    var out = {};
    if (!type) return out;
    type.fields.forEach(function (f) {
      if (f.type === "ratings") {
        var rows = form.querySelectorAll(".hub-rating");
        var list = [];
        Array.prototype.forEach.call(rows, function (row) {
          var r = {};
          Array.prototype.forEach.call(row.querySelectorAll("[data-r]"), function (i) { r[i.getAttribute("data-r")] = i.value || null; });
          if (r.agency || r.grade || r.expiry || r.belongs_to !== "issuer") list.push(r);
        });
        if (list.length) out.ratings = list;
        return;
      }
      var el = form.querySelector('[data-field="' + f.key + '"]');
      if (!el) return;
      if (f.type === "bool") { if (el.checked) out[f.key] = true; return; }
      if (f.type === "sources") { var raw = el.value.trim(); if (raw) out[f.key] = raw; return; }
      var v = el.value.trim();
      if (!v) return;
      out[f.key] = f.type === "names" ? v.split("\n").map(function (s) { return s.trim(); }).filter(Boolean) : v;
    });
    return out;
  }
  doc.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-add-rating]");
    if (b) b.insertAdjacentHTML("beforebegin", ratingRow({}));
  });

  function signupForm(form) {
    if (!form) return;
    var status = form.querySelector(".hub-status");
    Promise.all([api("/hub/public/config"), api("/hub/public/schema")]).then(function (res) {
      var cfg = res[0], schema = res[1];
      var sel = form.elements.investor_type;
      Object.keys(cfg.investor_types).forEach(function (k) { sel.insertAdjacentHTML("beforeend", '<option value="' + k + '">' + esc(cfg.investor_types[k]) + "</option>"); });
      var size = form.elements.investment_size;
      Object.keys(cfg.size_bands).forEach(function (k) { size.insertAdjacentHTML("beforeend", '<option value="' + k + '">' + esc(cfg.size_bands[k]) + "</option>"); });
      var ten = form.elements.preferred_tenor;
      cfg.preferred_tenor_bands.forEach(function (k) { ten.insertAdjacentHTML("beforeend", '<option value="' + k + '">' + esc(cfg.tenor_bands[k]) + "</option>"); });
      var org = doc.getElementById("org-field");
      sel.addEventListener("change", function () { org.hidden = !sel.value || sel.value === "individual"; });
      if (cfg.features.alerts) {
        var box = doc.getElementById("alert-fields");
        box.hidden = false;
        box.querySelector(".hub-alert-choices").innerHTML = alertChoices(schema, cfg);
      }
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var body = { name: form.elements.name.value, email: form.elements.email.value, investor_type: sel.value,
          organisation_role: org.hidden ? null : form.elements.organisation_role.value, investment_size: size.value,
          preferred_tenor: ten.value || null, weekly_consent: form.elements.weekly_consent.checked,
          alert_consent: !!(form.elements.alert_consent && form.elements.alert_consent.checked && cfg.features.alerts),
          alert_instruments: checked(form, "alert_instruments"), alert_tenor_bands: checked(form, "alert_tenor_bands"),
          forward_code: new URLSearchParams(root.location.search).get("f"), website: form.elements.website.value };
        status.textContent = "Sending…";
        api("/hub/public/signup", { method: "POST", body: body }).then(function (d) {
          form.reset();
          org.hidden = true;
          status.textContent = d.message + (d.preview_note ? " " + d.preview_note : "");
        }).catch(function (err) { status.textContent = err.message; });
      });
    }).catch(function (e) { status.textContent = e.message; });
  }

  function navToggle() {
    var t = doc.getElementById("nav-toggle"), n = doc.getElementById("nav-links");
    if (!t || !n) return;
    t.addEventListener("click", function () { var o = n.classList.toggle("open"); t.setAttribute("aria-expanded", String(o)); });
  }
  function lendersLinks() {
    // Before a release the former homepage is still at /, so point there.
    var meta = doc.querySelector('meta[name="wl-lenders-path"]');
    var path = root.location.pathname.indexOf("/hub/") === 0 ? "/" : (meta ? meta.content : "/lenders/");
    Array.prototype.forEach.call(doc.querySelectorAll("[data-lenders-link]"), function (a) { a.href = path; });
  }

  root.WLHub = {
    api: api, esc: esc, fmt: pure, fieldInputs: fieldInputs, readFields: readFields, ratingRow: ratingRow, badges: badges, chip: chip,
    offerTitle: offerTitle,
    init: function (page) { navToggle(); lendersLinks(); if (pages[page]) pages[page](); }
  };
})(typeof window !== "undefined" ? window : globalThis);
