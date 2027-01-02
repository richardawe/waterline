/* Waterline investment hub (phase 1 preview). Shared by every hub page.
 *
 * Information only: this file never renders a payment, reservation or
 * "invest" action, and shows "Not published" for any missing figure.
 * API calls carry the preview password (X-Hub-Preview); the page asks for
 * it when the API answers 401. See docs/investment-hub.md.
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
  function fmtPercent(v) { return missing(v) ? NOT_PUBLISHED : String(v) + "%"; }
  function ratingText(r) {
    var what = [r.agency, r.grade].filter(function (x) { return !missing(x); }).join(" ") || NOT_PUBLISHED;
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
  function tenorText(o) { return missing(o.tenor_days) ? NOT_PUBLISHED : o.tenor_days + " days"; }

  var pure = { NOT_PUBLISHED: NOT_PUBLISHED, esc: esc, fmtDate: fmtDate, fmtMoney: fmtMoney, fmtPercent: fmtPercent,
    fmtValue: fmtValue, ratingText: ratingText, rateSummary: rateSummary, ratingSummary: ratingSummary,
    offerTitle: offerTitle, whenText: whenText, tenorText: tenorText };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }

  // ---------------------------------------------------------------- API and the preview password
  var API = (root.WATERLINE_API_BASE || "http://localhost:8001").replace(/\/$/, "");
  var KEY = "wl-hub-preview";
  var doc = root.document;

  function previewPassword() { try { return root.sessionStorage.getItem(KEY) || ""; } catch (e) { return ""; } }
  var gate = null; // one prompt at a time, shared by calls made in parallel
  function askPassword(message) {
    if (gate) return gate;
    gate = new Promise(function (resolve) {
      var box = doc.createElement("div");
      box.className = "hub-gate";
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-labelledby", "hub-gate-title");
      box.innerHTML = '<form class="hub-gate-card"><h2 id="hub-gate-title">Password preview</h2>' +
        "<p>This is a private preview of the new Waterline. Enter the preview password to continue.</p>" +
        (message ? '<p class="hub-error" role="alert">' + esc(message) + "</p>" : "") +
        '<label for="hub-gate-pw">Preview password</label><input id="hub-gate-pw" type="password" autocomplete="current-password" required>' +
        '<button class="btn btn-primary" type="submit">Continue</button></form>';
      doc.body.appendChild(box);
      var input = box.querySelector("input");
      input.focus();
      box.querySelector("form").addEventListener("submit", function (e) {
        e.preventDefault();
        try { root.sessionStorage.setItem(KEY, input.value); } catch (err) { /* private mode */ }
        box.remove();
        gate = null;
        resolve();
      });
    });
    return gate;
  }
  function api(path, opts, retried) {
    opts = opts || {};
    var headers = Object.assign({ "X-Hub-Preview": previewPassword() }, opts.headers || {});
    if (opts.body && typeof opts.body !== "string") { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.body); }
    return fetch(API + path, Object.assign({}, opts, { headers: headers })).then(function (r) {
      if (r.status === 401 && !opts.noGate) {
        return askPassword(retried ? "That password did not work. Try again." : "").then(function () { return api(path, opts, true); });
      }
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
  var C = root.WLCharts || { icon: function () { return ""; } };
  function badge(text, cls) { return '<span class="hub-badge ' + (cls || "") + '">' + esc(text) + "</span>"; }
  function badges(o) {
    var out = badge(o.status, o.status === "Open" ? "is-open" : "");
    if (o.is_test_data) out += badge("TEST DATA", "is-test");
    if (o.out_of_date) out += badge("Out of date", "is-warn");
    if (o.expired_ratings && o.expired_ratings.length) out += badge("Rating expired", "is-warn");
    return out;
  }
  function detailHref(o, base) { return (base || "") + "offer/?o=" + encodeURIComponent(o.slug); }
  function shortRating(o) {
    var rs = (o.fields && o.fields.ratings) || [];
    if (!rs.length) return NOT_PUBLISHED;
    return rs.map(function (r) {
      var what = [r.agency, r.grade].filter(function (x) { return !missing(x); }).join(" ") || NOT_PUBLISHED;
      return what + (r.belongs_to && r.belongs_to !== "issuer" ? " (" + OWNERS[r.belongs_to].replace(" rating", "") + ")" : "");
    }).join(" · ");
  }
  function chip(label, value, title) {
    var miss = value === NOT_PUBLISHED;
    return '<span class="hub-chip' + (miss ? " is-missing" : "") + '"' + (title ? ' title="' + esc(title) + '"' : "") + '><span class="hub-chip-k">' + esc(label) +
      '</span><span class="hub-chip-v">' + esc(value) + "</span></span>";
  }
  function chips(o) {
    var when = whenText(o);
    return '<div class="hub-chips">' + chip("Tenor", tenorText(o)) + chip("Minimum", fmtMoney(o.minimum_subscription_ngn)) +
      chip("Rating", shortRating(o), ratingSummary(o)) + chip(o.time_limited ? "Closes" : "Latest data", when.value) + "</div>";
  }
  function bigRate(o, cls) {
    var rates = rateSummary(o), first = rates[0];
    var more = rates.slice(1).map(function (r) { return '<span class="hub-rate-more">' + esc(r.label) + " <strong>" + esc(r.value) + "</strong></span>"; }).join("");
    return '<div class="hub-rate ' + (cls || "") + '"><span class="hub-rate-v' + (first.value === NOT_PUBLISHED ? " is-missing" : "") + '">' + esc(first.value) +
      '</span><span class="hub-rate-k">' + esc(first.label) + "</span>" + more + "</div>";
  }
  function card(o, base) {
    return '<article class="hub-card"><div class="hub-card-head"><span class="hub-card-icon">' + C.icon(o.instrument_type) + '</span><div class="hub-card-title"><p class="hub-type">' +
      esc(o.instrument_label) + '</p><h3><a href="' + esc(detailHref(o, base)) + '">' + esc(offerTitle(o)) + "</a></h3></div></div>" +
      '<div class="hub-card-badges">' + badges(o) + "</div>" + bigRate(o) + chips(o) + "</article>";
  }
  function table(offers, base) {
    var rows = offers.map(function (o) {
      var when = whenText(o), rates = rateSummary(o);
      return '<tr><th scope="row"><span class="hub-cell-offer">' + C.icon(o.instrument_type, "hub-icon hub-icon-sm") + '<span><a href="' + esc(detailHref(o, base)) + '">' + esc(offerTitle(o)) +
        '</a><span class="hub-sub">' + esc(o.instrument_label) + "</span></span></span></th><td>" +
        rates.map(function (r) { return '<div class="hub-cell-rate"><strong>' + esc(r.value) + '</strong> <span class="hub-sub">' + esc(r.label) + "</span></div>"; }).join("") +
        "</td><td>" + esc(tenorText(o)) + "</td><td>" + esc(fmtMoney(o.minimum_subscription_ngn)) + '</td><td title="' + esc(ratingSummary(o)) + '">' + esc(shortRating(o)) + "</td><td>" +
        esc(when.value) + (o.time_limited ? "" : '<span class="hub-sub">latest data</span>') + "</td><td>" + badges(o) + "</td></tr>";
    }).join("");
    return '<div class="hub-table-wrap"><table class="hub-table"><caption class="sr-only">Offers</caption><thead><tr><th scope="col">Offer</th><th scope="col">Published rate</th><th scope="col">Tenor</th><th scope="col">Minimum</th><th scope="col">Rating</th><th scope="col">Closes</th><th scope="col">Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>";
  }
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
    api("/hub/public/trends").then(function (t) {
      headline(doc.getElementById("headline"), t.headline);
      fill("yield-section", C.yieldByTenor ? C.yieldByTenor(t.yield_by_tenor, { id: "chart-yield", width: chartWidth() }) : "");
      fill("mix-section", C.instrumentMix ? C.instrumentMix(t.instrument_mix, { id: "chart-mix", width: chartWidth() }) : "");
    }).catch(function () { /* charts are extras: the page still works without them */ });
    signupForm(doc.getElementById("join-form"));
    var f = new URLSearchParams(root.location.search).get("f");
    if (f) {
      api("/hub/public/config").then(function (cfg) {
        if (!cfg.features.forwarding) return;
        api("/hub/public/forward/" + encodeURIComponent(f) + "/visit", { method: "POST" }).catch(function () {});
      });
    }
  };

  pages.trends = function () {
    var empty = doc.getElementById("trends-empty");
    api("/hub/public/trends").then(function (t) {
      var any = [
        fill("tbill-section", C.stopRates(t.tbill_stop_rates, { id: "chart-tbill", width: chartWidth() })),
        fill("savings-section", C.savingsCoupons(t.savings_bond_coupons, { id: "chart-savings", width: chartWidth() })),
        fill("funds-section", C.fundYields(t.fund_yields, { id: "chart-funds", width: chartWidth() }))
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
    var el = doc.getElementById("offers-list"), box = doc.getElementById("offer-filters");
    var state = {}, params = new URLSearchParams(root.location.search), today = null;
    ["instrument", "tenor", "max_minimum", "closing_within"].forEach(function (k) { if (params.get(k)) state[k] = params.get(k); });
    Promise.all([api("/hub/public/schema"), api("/hub/public/config")]).then(function (res) {
      var schema = res[0], cfg = res[1];
      today = cfg.today_lagos;
      function draw() {
        box.innerHTML = chipGroup("instrument", "Instrument", [["", "All"]].concat(schema.types.map(function (t) { return [t.key, t.plural]; })), state.instrument) +
          chipGroup("tenor", "Tenor", [["", "Any"]].concat(Object.keys(cfg.tenor_bands).map(function (k) { return [k, cfg.tenor_bands[k]]; })), state.tenor) +
          chipGroup("max_minimum", "Minimum", [["", "Any"]].concat(MINIMUMS), state.max_minimum) +
          chipGroup("closing_within", "Closes", [["", "Any time"], ["7", "Within 7 days"], ["30", "Within 30 days"]], state.closing_within);
      }
      box.addEventListener("click", function (e) {
        var b = e.target.closest(".hub-fchip"); if (!b) return;
        var k = b.getAttribute("data-k"), v = b.getAttribute("data-v");
        if (v) state[k] = v; else delete state[k];
        draw();
        var again = box.querySelector('.hub-fchip[data-k="' + k + '"][data-v="' + v + '"]');
        if (again) again.focus();
        load();
      });
      draw();
      load();
    }).catch(function (e) { fail(el, e); });
    function load() {
      var q = new URLSearchParams(), shown = new URLSearchParams();
      Object.keys(state).forEach(function (k) {
        shown.set(k, state[k]);
        if (k === "closing_within") q.set("closing_by", addDays(today, Number(state[k])));
        else q.set(k, state[k]);
      });
      el.setAttribute("aria-busy", "true");
      api("/hub/public/offers?" + q.toString()).then(function (d) {
        list(el, d.offers, "../", "No approved offers match these filters.");
        doc.getElementById("offers-count").textContent = d.offers.length + (d.offers.length === 1 ? " row" : " rows");
        root.history.replaceState(null, "", shown.toString() ? "?" + shown.toString() : root.location.pathname);
      }).catch(function (e) { fail(el, e); }).then(function () { el.removeAttribute("aria-busy"); });
    }
  };

  pages.archive = function () {
    var el = doc.getElementById("archive-list");
    api("/hub/public/archive").then(function (d) { list(el, d.offers, "../", "No closed offers yet."); }).catch(function (e) { fail(el, e); });
  };

  function fact(label, value, title) {
    return '<div class="hub-fact' + (value === NOT_PUBLISHED ? " is-missing" : "") + '"' + (title ? ' title="' + esc(title) + '"' : "") + "><span>" + esc(label) + "</span><strong>" + esc(value) + "</strong></div>";
  }
  function hostOf(url) { try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return url; } }

  pages.offer = function () {
    var el = doc.getElementById("offer-detail");
    var slug = new URLSearchParams(root.location.search).get("o");
    if (!slug) { el.innerHTML = '<p class="hub-error">No offer was chosen. <a href="../offers/">See all offers</a>.</p>'; return; }
    Promise.all([api("/hub/public/offers/" + encodeURIComponent(slug)), api("/hub/public/schema")]).then(function (res) {
      var o = res[0], type = res[1].types.filter(function (t) { return t.key === o.instrument_type; })[0];
      doc.title = offerTitle(o) + ": " + o.instrument_label + " | Waterline";
      var f = o.fields || {}, when = whenText(o);
      var rows = [[o.name_label, o.name]];
      if (type.series_label) rows.push([type.series_label, missing(o.series) ? NOT_PUBLISHED : o.series]);
      if (type.tranche_label) rows.push([type.tranche_label, missing(o.tranche) ? NOT_PUBLISHED : o.tranche]);
      if (o.time_limited || o.opening_date || o.closing_date) {
        rows.push(["Opening date (Lagos)", fmtDate(o.opening_date)], ["Closing date (Lagos)", fmtDate(o.closing_date)]);
      }
      type.fields.forEach(function (fl) {
        if (fl.key === "is_listed" && !type.can_be_listed) return;
        rows.push([fl.label, fmtValue(fl, f[fl.key])]);
      });
      if (!o.time_limited) rows.push(["Date of latest data", fmtDate(o.data_date)]);
      var facts = fact("Tenor", tenorText(o)) + fact("Minimum subscription", fmtMoney(o.minimum_subscription_ngn)) +
        fact("Rating", shortRating(o), ratingSummary(o)) + fact(when.label, when.value);
      if ("offer_size_ngn" in (type.fields.reduce(function (a, x) { a[x.key] = 1; return a; }, {}))) facts += fact("Offer size", fmtMoney(f.offer_size_ngn));
      var source = o.source_url
        ? '<a class="hub-source" href="' + esc(o.source_url) + '" rel="nofollow noopener">' + C.icon("commercial_paper", "hub-icon hub-icon-sm") + '<span><span class="hub-source-k">Source</span><strong>' +
          esc(hostOf(o.source_url)) + '</strong><span class="hub-sub">Checked ' + esc(fmtDate(o.source_checked_on)) + "</span></span></a>"
        : '<div class="hub-source is-missing"><span><span class="hub-source-k">Source</span><strong>' + NOT_PUBLISHED + "</strong></span></div>";
      el.innerHTML = '<div class="hub-detail-head"><span class="hub-card-icon hub-card-icon-lg">' + C.icon(o.instrument_type) + '</span><div><p class="hub-type">' + esc(o.instrument_label) +
        "</p><h1>" + esc(offerTitle(o)) + "</h1><p>" + badges(o) + "</p></div></div>" +
        (o.is_test_data ? '<p class="hub-test-note">TEST DATA: for testing only, not a real open offer.</p>' : "") +
        bigRate(o, "hub-rate-lg") + '<div class="hub-facts-grid">' + facts + "</div>" + (C.offerTimeline ? C.offerTimeline(o) : "") + source +
        '<details class="hub-more"><summary>All published fields</summary><dl class="hub-dl">' +
        rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") +
        "<dt>Source</dt><dd>" + (o.source_url ? '<a href="' + esc(o.source_url) + '" rel="nofollow noopener">' + esc(o.source_url) + "</a>" : NOT_PUBLISHED) +
        "</dd><dt>Date checked</dt><dd>" + esc(fmtDate(o.source_checked_on)) + "</dd></dl></details>";
    }).catch(function (e) { fail(el, e); });
  };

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
  function fieldInputs(type, values, owners) {
    values = values || {};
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
    offerTitle: offerTitle, previewKey: KEY,
    init: function (page) { navToggle(); lendersLinks(); if (pages[page]) pages[page](); }
  };
})(typeof window !== "undefined" ? window : globalThis);
