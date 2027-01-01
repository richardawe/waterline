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

  // ---------------------------------------------------------------- rendering
  function badge(text, cls) { return '<span class="hub-badge ' + (cls || "") + '">' + esc(text) + "</span>"; }
  function badges(o) {
    var out = badge(o.status, o.status === "Open" ? "is-open" : "");
    if (o.is_test_data) out += badge("TEST DATA", "is-test");
    if (o.out_of_date) out += badge("Out of date", "is-warn");
    if (o.expired_ratings && o.expired_ratings.length) out += badge("Rating expired", "is-warn");
    return out;
  }
  function detailHref(o, base) { return (base || "") + "offer/?o=" + encodeURIComponent(o.slug); }

  function card(o, base) {
    var when = whenText(o);
    var rates = rateSummary(o).map(function (r) {
      return '<div class="hub-fact"><span>' + esc(r.label) + "</span><strong>" + esc(r.value) + "</strong></div>";
    }).join("");
    return '<article class="hub-card"><div class="hub-card-head"><div><p class="hub-type">' + esc(o.instrument_label) +
      '</p><h3><a href="' + esc(detailHref(o, base)) + '">' + esc(offerTitle(o)) + "</a></h3></div><div>" + badges(o) + "</div></div>" +
      '<div class="hub-facts">' + rates +
      '<div class="hub-fact"><span>Rating</span><strong>' + esc(ratingSummary(o)) + "</strong></div>" +
      '<div class="hub-fact"><span>Minimum subscription</span><strong>' + esc(fmtMoney(o.minimum_subscription_ngn)) + "</strong></div>" +
      '<div class="hub-fact"><span>' + esc(when.label) + "</span><strong>" + esc(when.value) + "</strong></div>" +
      '<div class="hub-fact"><span>Tenor</span><strong>' + esc(tenorText(o)) + "</strong></div></div></article>";
  }
  function table(offers, base) {
    var rows = offers.map(function (o) {
      var when = whenText(o);
      return "<tr><th scope=\"row\"><a href=\"" + esc(detailHref(o, base)) + "\">" + esc(offerTitle(o)) + "</a><div class=\"hub-sub\">" +
        esc(o.instrument_label) + "</div></th><td>" + rateSummary(o).map(function (r) { return '<div><span class="hub-sub">' + esc(r.label) + "</span> " + esc(r.value) + "</div>"; }).join("") +
        "</td><td>" + esc(ratingSummary(o)) + "</td><td>" + esc(fmtMoney(o.minimum_subscription_ngn)) + "</td><td>" +
        esc(when.value) + (o.time_limited ? "" : '<div class="hub-sub">latest data</div>') + "</td><td>" + esc(tenorText(o)) + "</td><td>" + badges(o) + "</td></tr>";
    }).join("");
    return '<div class="hub-table-wrap"><table class="hub-table"><caption class="sr-only">Offers</caption><thead><tr><th scope="col">Offer</th><th scope="col">Published rate</th><th scope="col">Rating</th><th scope="col">Minimum</th><th scope="col">Closes</th><th scope="col">Tenor</th><th scope="col">Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>";
  }
  function list(el, offers, base, empty) {
    if (!offers.length) { el.innerHTML = '<p class="hub-empty">' + esc(empty) + "</p>"; return; }
    el.innerHTML = '<div class="hub-cards">' + offers.map(function (o) { return card(o, base); }).join("") + "</div>" + table(offers, base);
  }
  function fail(el, err) { el.innerHTML = '<p class="hub-error" role="alert">' + esc(err.message || "Could not load the tracker.") + "</p>"; }

  // ---------------------------------------------------------------- pages
  var pages = {};

  pages.home = function () {
    var el = doc.getElementById("closing-soon-list");
    api("/hub/public/closing-soon").then(function (d) {
      list(el, d.offers, "", "No approved offers are open right now. Closed offers are in the archive.");
    }).catch(function (e) { fail(el, e); });
    signupForm(doc.getElementById("join-form"));
    var f = new URLSearchParams(root.location.search).get("f");
    if (f) {
      api("/hub/public/config").then(function (cfg) {
        if (!cfg.features.forwarding) return;
        api("/hub/public/forward/" + encodeURIComponent(f) + "/visit", { method: "POST" }).catch(function () {});
      });
    }
  };

  pages.offers = function () {
    var el = doc.getElementById("offers-list");
    var form = doc.getElementById("offer-filters");
    Promise.all([api("/hub/public/schema"), api("/hub/public/config")]).then(function (res) {
      var sel = form.querySelector("[name=instrument]");
      res[0].types.forEach(function (t) { sel.insertAdjacentHTML("beforeend", '<option value="' + esc(t.key) + '">' + esc(t.plural) + "</option>"); });
      var ten = form.querySelector("[name=tenor]");
      Object.keys(res[1].tenor_bands).forEach(function (k) { ten.insertAdjacentHTML("beforeend", '<option value="' + esc(k) + '">' + esc(res[1].tenor_bands[k]) + "</option>"); });
      var params = new URLSearchParams(root.location.search);
      ["instrument", "tenor", "max_minimum", "closing_by"].forEach(function (k) { if (params.get(k)) form.elements[k].value = params.get(k); });
      load();
    }).catch(function (e) { fail(el, e); });
    function load() {
      var q = new URLSearchParams();
      ["instrument", "tenor", "max_minimum", "closing_by"].forEach(function (k) { if (form.elements[k].value) q.set(k, form.elements[k].value); });
      el.setAttribute("aria-busy", "true");
      api("/hub/public/offers?" + q.toString()).then(function (d) {
        list(el, d.offers, "../", "No approved offers match these filters.");
        doc.getElementById("offers-count").textContent = d.offers.length + (d.offers.length === 1 ? " row" : " rows");
        root.history.replaceState(null, "", "?" + q.toString());
      }).catch(function (e) { fail(el, e); }).then(function () { el.removeAttribute("aria-busy"); });
    }
    form.addEventListener("submit", function (e) { e.preventDefault(); load(); });
    form.addEventListener("reset", function () { setTimeout(load, 0); });
  };

  pages.archive = function () {
    var el = doc.getElementById("archive-list");
    api("/hub/public/archive").then(function (d) { list(el, d.offers, "../", "No closed offers yet."); }).catch(function (e) { fail(el, e); });
  };

  pages.offer = function () {
    var el = doc.getElementById("offer-detail");
    var slug = new URLSearchParams(root.location.search).get("o");
    if (!slug) { el.innerHTML = '<p class="hub-error">No offer was chosen. <a href="../offers/">See all offers</a>.</p>'; return; }
    Promise.all([api("/hub/public/offers/" + encodeURIComponent(slug)), api("/hub/public/schema")]).then(function (res) {
      var o = res[0], type = res[1].types.filter(function (t) { return t.key === o.instrument_type; })[0];
      doc.title = offerTitle(o) + ": " + o.instrument_label + " | Waterline";
      var rows = [[o.name_label, o.name]];
      if (type.series_label) rows.push([type.series_label, missing(o.series) ? NOT_PUBLISHED : o.series]);
      if (type.tranche_label) rows.push([type.tranche_label, missing(o.tranche) ? NOT_PUBLISHED : o.tranche]);
      if (o.time_limited || o.opening_date || o.closing_date) {
        rows.push(["Opening date (Lagos)", fmtDate(o.opening_date)], ["Closing date (Lagos)", fmtDate(o.closing_date)]);
      }
      type.fields.forEach(function (f) {
        if (f.key === "is_listed" && !type.can_be_listed) return;
        rows.push([f.label, fmtValue(f, o.fields[f.key])]);
      });
      if (!o.time_limited) rows.push(["Date of latest data", fmtDate(o.data_date)]);
      var src = o.source_url ? '<a href="' + esc(o.source_url) + '" rel="nofollow noopener">' + esc(o.source_url) + "</a>" : NOT_PUBLISHED;
      el.innerHTML = '<p class="hub-type">' + esc(o.instrument_label) + "</p><h1>" + esc(offerTitle(o)) + "</h1><p>" + badges(o) + "</p>" +
        (o.is_test_data ? '<p class="hub-test-note">TEST DATA: this row is for testing only and is not a real open offer.</p>' : "") +
        '<dl class="hub-dl">' + rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") +
        "<dt>Source</dt><dd>" + src + "</dd><dt>Date checked</dt><dd>" + esc(fmtDate(o.source_checked_on)) + "</dd></dl>";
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
    api: api, esc: esc, fmt: pure, fieldInputs: fieldInputs, readFields: readFields, ratingRow: ratingRow, badges: badges,
    offerTitle: offerTitle, previewKey: KEY,
    init: function (page) { navToggle(); lendersLinks(); if (pages[page]) pages[page](); }
  };
})(typeof window !== "undefined" ? window : globalThis);
