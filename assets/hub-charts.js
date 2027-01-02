/* Waterline investment hub: charts, icons and small visuals (phase 1b).
 *
 * Plain inline SVG, no library. Every builder is a pure function that
 * returns an HTML string, and returns "" when there is no data, so the page
 * leaves the chart out instead of drawing it empty. Each chart is a
 * <figure> with a title, a one-line description, focusable marks with their
 * own labels, and a data table behind "Show the data" as its text
 * alternative. Rates keep their own type (yield, discount rate, profit rate,
 * coupon); figures are shown as published and nothing is estimated.
 *
 * Colours come from CSS variables in assets/hub.css (--viz-1 ... --viz-6),
 * checked with the colour validator: the scatter uses three hues plus a
 * neutral, each with its own marker shape.
 */
(function (root) {
  "use strict";

  var NOT_PUBLISHED = "Not published";
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var uid = 0;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtDate(iso) {
    if (!iso) return NOT_PUBLISHED;
    var p = String(iso).split("-");
    return (p[2] ? Number(p[2]) + " " : "") + MONTHS[Number(p[1]) - 1] + " " + p[0];
  }
  function fmtMonth(ym) { var p = String(ym).split("-"); return MONTHS[Number(p[1]) - 1] + " " + p[0]; }
  // One number format (docs/design-system.md, "Data system"): a rate shows
  // exactly 2 decimal places, rounded half up on the published decimal
  // ("17.7200" -> 17.72%, "13.905" -> 13.91%, "22" -> 22.00%). Display only:
  // the stored and API value is unchanged, and sorting and sums use it.
  // hub.js has the same rule (rateText); a test keeps the two identical.
  function decParts(v) {
    var m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(v).trim());
    return m ? { neg: m[1] === "-", i: m[2].replace(/^0+(?=\d)/, ""), f: m[3] || "" } : null;
  }
  function rateText(v) {
    var p = decParts(v);
    if (!p) return String(v);
    var f = p.f + "000", h = Number(p.i + f.slice(0, 2)) + (f.charAt(2) >= "5" ? 1 : 0);
    var s = String(h);
    while (s.length < 3) s = "0" + s;
    return (p.neg && h ? "-" : "") + s.slice(0, -2) + "." + s.slice(-2);
  }
  function pct(v) { return v == null || v === "" ? NOT_PUBLISHED : rateText(v) + "%"; }
  // Exact decimal arithmetic on published strings (no floating-point noise).
  function scaled(v, n) { var p = decParts(v); var f = p.f; while (f.length < n) f += "0"; return (p.neg ? -1 : 1) * Number(p.i + f); }
  function unscale(int, n) {
    var neg = int < 0, s = String(Math.abs(int));
    while (s.length <= n) s = "0" + s;
    return (neg ? "-" : "") + (n ? s.slice(0, -n) + "." + s.slice(-n) : s);
  }
  // Change between two published figures, in percentage points: {dir, text}.
  function rateChange(now, before) {
    if (!decParts(now) || !decParts(before)) return null;
    var n = Math.max(decParts(now).f.length, decParts(before).f.length), d = scaled(now, n) - scaled(before, n);
    return { dir: d > 0 ? "up" : d < 0 ? "down" : "same", text: rateText(unscale(Math.abs(d), n)) };
  }
  // Median of published figures. With an even count it is the midpoint of
  // the two middle figures, worked out exactly.
  function median(values) {
    var v = values.filter(function (x) { return decParts(x); }).slice().sort(function (a, b) { return num(a) - num(b); });
    if (!v.length) return null;
    var m = Math.floor(v.length / 2);
    if (v.length % 2) return String(v[m]);
    var n = Math.max(decParts(v[m - 1]).f.length, decParts(v[m]).f.length), sum = scaled(v[m - 1], n) + scaled(v[m], n);
    return sum % 2 === 0 ? unscale(sum / 2, n) : unscale(sum * 5, n + 1);
  }
  function num(v) { return Number(v); }
  function r1(n) { return Math.round(n * 10) / 10; }
  function nextId(prefix) { uid += 1; return prefix + "-" + uid; }

  // ------------------------------------------------------------- instrument icons (decorative: the label is always beside them)
  var ICON_PATHS = {
    commercial_paper: '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/>',
    treasury_bill: '<path d="M3 9l9-5 9 5M5 9v9M9.5 9v9M14.5 9v9M19 9v9M3 20h18"/>',
    fgn_bond: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="16" cy="12" r="2.5"/><path d="M6 10h6M6 14h4"/>',
    fgn_savings_bond: '<ellipse cx="12" cy="7" rx="7" ry="3"/><path d="M5 7v5c0 1.7 3.1 3 7 3s7-1.3 7-3V7M5 12v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5"/>',
    sukuk: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 12h8M12 8v8"/>',
    green_bond: '<path d="M5 19c0-8 5-13 14-14-1 9-6 14-14 14z"/><path d="M5 19l7-7"/>',
    corporate_bond: '<path d="M4 21V5l8-2v18M12 8h8v13M7 8h2M7 12h2M7 16h2M15 12h2M15 16h2M2 21h20"/>',
    state_bond: '<path d="M12 21s-6-5.5-6-11a6 6 0 0 1 12 0c0 5.5-6 11-6 11z"/><circle cx="12" cy="10" r="2"/>',
    fund: '<path d="M12 3v9h9a9 9 0 1 1-9-9z"/><path d="M15 3.5A9 9 0 0 1 20.5 9H15z"/>',
    reit: '<path d="M3 11l9-7 9 7M5 10v10h14V10M10 20v-5h4v5"/>',
    crowdfunding: '<circle cx="8" cy="8" r="3"/><circle cx="16" cy="8" r="3"/><path d="M2 20c0-3.3 2.7-6 6-6s6 2.7 6 6M12 20c0-3.3 1.8-6 4-6s6 2.7 6 6"/>'
  };
  function icon(type, cls) {
    var p = ICON_PATHS[type] || ICON_PATHS.commercial_paper;
    return '<svg class="' + (cls || "hub-icon") + '" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">' + p + "</svg>";
  }

  // ------------------------------------------------------------- shared pieces
  var RATE_STYLE = {
    "Yield": { color: "var(--viz-1)", shape: "circle" },
    "Discount rate": { color: "var(--viz-2)", shape: "square" },
    "Profit rate": { color: "var(--viz-3)", shape: "diamond" },
    "Coupon": { color: "var(--viz-neutral)", shape: "triangle" }
  };
  function marker(shape, x, y, r, color) {
    var ring = ' fill="' + color + '" stroke="var(--surface)" stroke-width="2"';
    if (shape === "square") return '<rect x="' + r1(x - r) + '" y="' + r1(y - r) + '" width="' + 2 * r + '" height="' + 2 * r + '" rx="1.5"' + ring + "/>";
    if (shape === "diamond") return '<path d="M' + r1(x) + " " + r1(y - r - 1) + "L" + r1(x + r + 1) + " " + r1(y) + "L" + r1(x) + " " + r1(y + r + 1) + "L" + r1(x - r - 1) + " " + r1(y) + 'Z"' + ring + "/>";
    if (shape === "triangle") return '<path d="M' + r1(x) + " " + r1(y - r - 1) + "L" + r1(x + r + 1) + " " + r1(y + r) + "L" + r1(x - r - 1) + " " + r1(y + r) + 'Z"' + ring + "/>";
    return '<circle cx="' + r1(x) + '" cy="' + r1(y) + '" r="' + r + '"' + ring + "/>";
  }
  function swatch(shape, color) {
    return '<svg class="hub-key" viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" focusable="false">' + marker(shape, 7, 7, 4.5, color) + "</svg>";
  }
  function lineKey(color) {
    return '<svg class="hub-key" viewBox="0 0 16 14" width="16" height="14" aria-hidden="true" focusable="false"><path d="M1 7h14" stroke="' + color + '" stroke-width="2" stroke-linecap="round"/></svg>';
  }
  function rectKey(color) {
    return '<svg class="hub-key" viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" focusable="false"><rect x="1" y="1" width="12" height="12" rx="3" fill="' + color + '"/></svg>';
  }
  function legend(items) {
    return '<ul class="hub-legend">' + items.map(function (i) { return "<li>" + i.key + "<span>" + esc(i.label) + "</span></li>"; }).join("") + "</ul>";
  }
  function dataTable(caption, head, rows) {
    return '<details class="hub-more hub-data"><summary>Show the data</summary><div class="hub-table-scroll"><table class="hub-table"><caption class="sr-only">' + esc(caption) +
      "</caption><thead><tr>" + head.map(function (h) { return '<th scope="col">' + esc(h) + "</th>"; }).join("") + "</tr></thead><tbody>" +
      rows.map(function (r) { return "<tr>" + r.map(function (c, i) { return i === 0 ? '<th scope="row">' + esc(c) + "</th>" : "<td>" + esc(c) + "</td>"; }).join("") + "</tr>"; }).join("") +
      "</tbody></table></div></details>";
  }
  function testNote(any) { return any ? '<span class="hub-badge is-test">TEST DATA</span>' : ""; }
  function figure(id, title, desc, svg, extra, test) {
    return '<figure class="hub-chart" id="' + id + '"><figcaption><strong id="' + id + '-t">' + esc(title) + "</strong> " + testNote(test) +
      '<span class="hub-sub" id="' + id + '-d">' + esc(desc) + "</span></figcaption>" +
      '<div class="hub-chart-plot">' + svg + '<div class="hub-tip" role="tooltip" hidden></div></div>' + extra + "</figure>";
  }
  function svgOpen(id, w, h, label) {
    // role="group": its marks are focusable and carry their own labels.
    return '<svg class="hub-svg" viewBox="0 0 ' + w + " " + h + '" role="group" aria-labelledby="' + id + '-t" aria-describedby="' + id + '-d" preserveAspectRatio="xMidYMid meet"><title>' + esc(label) + "</title>";
  }
  function niceStep(span, target) {
    var raw = span / Math.max(1, target), mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    var n = raw / mag;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
  }
  function yScale(min, max, fromZero, ticks) {
    var lo = fromZero ? 0 : min, hi = max;
    if (hi === lo) { hi = lo + 1; if (!fromZero) lo = Math.max(0, lo - 1); }
    var step = niceStep(hi - lo, ticks || 4);
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    if (!fromZero && hi - max < step / 4) hi += step;
    var t = [];
    for (var v = lo; v <= hi + step / 1000; v += step) t.push(Math.round(v * 1000) / 1000);
    return { lo: lo, hi: hi, ticks: t };
  }
  function tipAttrs(text) { return ' role="img" data-tip="' + esc(text) + '" tabindex="0"'; }
  function tenorLabel(d) {
    if (d < 365) return d + "d";
    var y = d / 365;
    return (Math.abs(y - Math.round(y)) < 0.05 ? Math.round(y) : r1(y)) + "y";
  }

  // ------------------------------------------------------------- yield by tenor (scatter, log tenor axis)
  function yieldByTenor(points, opts) {
    points = (points || []).filter(function (p) { return p && p.tenor_days > 0 && p.value_pct != null && RATE_STYLE[p.rate_type]; });
    if (!points.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("yt"), base = opts.base || "";
    var W = opts.width || 640, H = W < 500 ? 260 : 300, L = 44, R = 16, T = 14, B = 40;
    var days = points.map(function (p) { return p.tenor_days; }), vals = points.map(function (p) { return num(p.value_pct); });
    // The waterline: a published market reference (docs/design-system.md), drawn across the plot and labelled.
    var ref = opts.reference && decParts(opts.reference.value_pct) ? opts.reference : null;
    if (ref) vals = vals.concat([num(ref.value_pct)]);
    var dmin = Math.min.apply(null, days), dmax = Math.max.apply(null, days);
    var lo = Math.log(Math.max(1, dmin * 0.7)), hi = Math.log(dmax * 1.4);
    var ys = yScale(Math.min.apply(null, vals), Math.max.apply(null, vals), false, 4);
    function x(d) { return L + (Math.log(d) - lo) / (hi - lo) * (W - L - R); }
    function y(v) { return T + (1 - (v - ys.lo) / (ys.hi - ys.lo)) * (H - T - B); }
    var s = svgOpen(id, W, H, "Published rate by tenor");
    ys.ticks.forEach(function (t) {
      s += '<line class="hub-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + r1(y(t)) + '" y2="' + r1(y(t)) + '"/><text class="hub-axis" x="' + (L - 6) + '" y="' + r1(y(t) + 4) + '" text-anchor="end">' + t + "%</text>";
    });
    if (ref) s += waterline(L, W - R, y(num(ref.value_pct)), H - B, refLabel(ref), "start");
    [30, 91, 182, 364, 730, 1825, 3650, 7300].filter(function (d) { return Math.log(d) >= lo && Math.log(d) <= hi; }).forEach(function (d) {
      s += '<text class="hub-axis" x="' + r1(x(d)) + '" y="' + (H - B + 18) + '" text-anchor="middle">' + tenorLabel(d) + "</text>";
    });
    s += '<text class="hub-axis" x="' + ((L + W - R) / 2) + '" y="' + (H - 4) + '" text-anchor="middle">Tenor (log scale)</text>';
    points.forEach(function (p) {
      var st = RATE_STYLE[p.rate_type], cx = x(p.tenor_days), cy = y(num(p.value_pct));
      var label = p.title + ": " + p.rate_type + " " + pct(p.value_pct) + ", " + p.tenor_days + " days" + (p.is_test_data ? " (TEST DATA)" : "");
      s += '<a class="hub-mark" href="' + esc(base + "offer/?o=" + encodeURIComponent(p.slug)) + '" aria-label="' + esc(label) + '" data-tip="' + esc(label) + '">' +
        '<circle class="hub-hit" cx="' + r1(cx) + '" cy="' + r1(cy) + '" r="12"/>' + marker(st.shape, cx, cy, 5, st.color) + "</a>";
    });
    s += "</svg>";
    var types = [];
    points.forEach(function (p) { if (types.indexOf(p.rate_type) < 0) types.push(p.rate_type); });
    var leg = legend(types.map(function (t) { return { key: swatch(RATE_STYLE[t].shape, RATE_STYLE[t].color), label: t }; })
      .concat(ref ? [{ key: waterKey(), label: refLabel(ref) }] : []));
    var rows = points.map(function (p) { return [p.title + (p.is_test_data ? " (TEST DATA)" : ""), p.instrument_label, p.tenor_days, p.rate_type, pct(p.value_pct)]; });
    if (ref) rows.push(["Waterline: " + ref.label, "Reference", ref.tenor_days || "", ref.rate_type || "", pct(ref.value_pct)]);
    var table = dataTable("Published rate by tenor", ["Offer", "Instrument", "Tenor (days)", "Rate type", "Published rate"], rows);
    return figure(id, opts.title || "Published rate by tenor", opts.desc || ("Each dot is one open row; the shape shows its rate type." + (ref ? " The water line is the " + ref.label + "." : "")),
      s, leg + table, points.some(function (p) { return p.is_test_data; }));
  }

  // ------------------------------------------------------------- instrument mix (tall segmented bar)
  var MIX_COLORS = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)", "var(--viz-4)", "var(--viz-5)", "var(--viz-6)"];
  var MIX_ORDER = ["commercial_paper", "treasury_bill", "fgn", "other_bonds", "funds", "crowdfunding"];
  function instrumentMix(groups, opts) {
    groups = (groups || []).filter(function (g) { return g && g.count > 0; });
    if (!groups.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("mix"), W = opts.width || 640, H = 28, gap = 2;
    var total = groups.reduce(function (a, g) { return a + g.count; }, 0);
    var avail = W - gap * (groups.length - 1), xpos = 0;
    var s = svgOpen(id, W, H, "Open rows by instrument");
    groups.forEach(function (g) {
      var w = Math.max(2, avail * g.count / total), color = MIX_COLORS[Math.max(0, MIX_ORDER.indexOf(g.key))];
      var share = Math.round(g.count / total * 100);
      var label = g.label + ": " + g.count + (g.count === 1 ? " row" : " rows") + " (" + share + "%)";
      s += '<rect class="hub-mark" x="' + r1(xpos) + '" y="0" width="' + r1(w) + '" height="' + H + '" rx="4" fill="' + color + '" aria-label="' + esc(label) + '"' + tipAttrs(label) + "/>";
      xpos += w + gap;
    });
    s += "</svg>";
    var leg = legend(groups.map(function (g) { return { key: rectKey(MIX_COLORS[Math.max(0, MIX_ORDER.indexOf(g.key))]), label: g.label + " · " + g.count }; }));
    var table = dataTable("Open rows by instrument", ["Instrument", "Rows", "Share"],
      groups.map(function (g) { return [g.label, g.count, Math.round(g.count / total * 100) + "%"]; }));
    return figure(id, opts.title || "Instrument mix", opts.desc || (total + " open rows, by instrument."), s, leg + table,
      groups.some(function (g) { return g.is_test_data; }));
  }

  // ------------------------------------------------------------- T-bill stop rates over time (lines)
  var LINE_COLORS = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)"];
  function dayNum(iso) { var p = String(iso).split("-"); return Date.UTC(+p[0], +p[1] - 1, +p[2]) / 864e5; }
  function stopRates(series, opts) {
    series = (series || []).filter(function (s) { return s && s.points && s.points.length; }).slice(0, 3);
    if (!series.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("tb"), W = opts.width || 640, H = 280, L = 44, R = W < 500 ? 84 : 96, T = 14, B = 34;
    var all = [];
    series.forEach(function (s) { s.points.forEach(function (p) { all.push(p); }); });
    var ds = all.map(function (p) { return dayNum(p.date); }), vs = all.map(function (p) { return num(p.value_pct); });
    var d0 = Math.min.apply(null, ds), d1 = Math.max.apply(null, ds);
    if (d1 === d0) { d0 -= 7; d1 += 7; }
    var ys = yScale(Math.min.apply(null, vs), Math.max.apply(null, vs), false, 4);
    function x(d) { return L + (d - d0) / (d1 - d0) * (W - L - R); }
    function y(v) { return T + (1 - (v - ys.lo) / (ys.hi - ys.lo)) * (H - T - B); }
    var s = svgOpen(id, W, H, "Treasury bill stop rates by tenor");
    ys.ticks.forEach(function (t) {
      s += '<line class="hub-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + r1(y(t)) + '" y2="' + r1(y(t)) + '"/><text class="hub-axis" x="' + (L - 6) + '" y="' + r1(y(t) + 4) + '" text-anchor="end">' + t + "%</text>";
    });
    var first = all.reduce(function (a, p) { return a && a < p.date ? a : p.date; }, null), last = all.reduce(function (a, p) { return a && a > p.date ? a : p.date; }, null);
    // A date is printed once: one auction gets one centred date, never the same date at both ends.
    if (first === last) s += '<text class="hub-axis" x="' + r1((L + W - R) / 2) + '" y="' + (H - 10) + '" text-anchor="middle">' + esc(fmtDate(first)) + "</text>";
    else s += '<text class="hub-axis" x="' + L + '" y="' + (H - 10) + '">' + esc(fmtDate(first)) + '</text><text class="hub-axis" x="' + (W - R) + '" y="' + (H - 10) + '" text-anchor="end">' + esc(fmtDate(last)) + "</text>";
    var ends = [];
    series.forEach(function (ser, i) {
      var c = LINE_COLORS[i], pts = ser.points;
      if (pts.length > 1) {
        s += '<path class="hub-line" d="' + pts.map(function (p, j) { return (j ? "L" : "M") + r1(x(dayNum(p.date))) + " " + r1(y(num(p.value_pct))); }).join("") + '" stroke="' + c + '"/>';
      }
      pts.forEach(function (p, j) {
        var cx = x(dayNum(p.date)), cy = y(num(p.value_pct)), isEnd = j === pts.length - 1;
        var label = ser.label + ", auction " + fmtDate(p.date) + ": stop rate " + pct(p.value_pct) + (p.is_test_data ? " (TEST DATA)" : "");
        s += '<g class="hub-mark" aria-label="' + esc(label) + '"' + tipAttrs(label) + '><circle class="hub-hit" cx="' + r1(cx) + '" cy="' + r1(cy) + '" r="10"/>' +
          (isEnd || pts.length === 1 ? marker("circle", cx, cy, 4, c) : '<circle cx="' + r1(cx) + '" cy="' + r1(cy) + '" r="2.5" fill="' + c + '"/>') + "</g>";
      });
      var lastP = pts[pts.length - 1];
      // Short end labels ("364d 17.72%") so they stay inside the chart at 390 px.
      ends.push({ y: y(num(lastP.value_pct)), text: (ser.tenor_days ? ser.tenor_days + "d" : ser.label) + " " + pct(lastP.value_pct) });
    });
    // Direct end labels only when they sit well apart; the legend carries identity either way.
    var sorted = ends.map(function (e) { return e.y; }).sort(function (a, b) { return a - b; });
    var apart = sorted.every(function (v, i) { return i === 0 || v - sorted[i - 1] >= 14; });
    if (apart) ends.forEach(function (e) { s += '<text class="hub-endlabel" x="' + (W - R + 8) + '" y="' + r1(e.y + 4) + '">' + esc(e.text) + "</text>"; });
    s += "</svg>";
    var leg = legend(series.map(function (ser, i) { return { key: lineKey(LINE_COLORS[i]), label: ser.label }; }));
    var rows = [];
    series.forEach(function (ser) { ser.points.forEach(function (p) { rows.push([fmtDate(p.date), ser.label, pct(p.value_pct) + (p.is_test_data ? " (TEST DATA)" : "")]); }); });
    var table = dataTable("Treasury bill stop rates", ["Auction date", "Tenor", "Stop rate (discount rate)"], rows);
    return figure(id, opts.title || "T-bill stop rates by tenor", opts.desc || "Stop rate (a discount rate) at each primary auction.",
      s, leg + table, all.some(function (p) { return p.is_test_data; }));
  }

  // ------------------------------------------------------------- rounded data-end bars (square at the baseline)
  function colPath(x, yTop, w, yBase) {
    var r = Math.min(4, w / 2, (yBase - yTop));
    return "M" + r1(x) + " " + r1(yBase) + "V" + r1(yTop + r) + "Q" + r1(x) + " " + r1(yTop) + " " + r1(x + r) + " " + r1(yTop) +
      "H" + r1(x + w - r) + "Q" + r1(x + w) + " " + r1(yTop) + " " + r1(x + w) + " " + r1(yTop + r) + "V" + r1(yBase) + "Z";
  }
  function barPath(xBase, y, xEnd, h) {
    var r = Math.min(4, h / 2, (xEnd - xBase));
    return "M" + r1(xBase) + " " + r1(y) + "H" + r1(xEnd - r) + "Q" + r1(xEnd) + " " + r1(y) + " " + r1(xEnd) + " " + r1(y + r) +
      "V" + r1(y + h - r) + "Q" + r1(xEnd) + " " + r1(y + h) + " " + r1(xEnd - r) + " " + r1(y + h) + "H" + r1(xBase) + "Z";
  }

  // ------------------------------------------------------------- FGN Savings Bond coupons by month (grouped columns)
  function savingsCoupons(months, opts) {
    months = (months || []).filter(function (m) { return m && m.values && Object.keys(m.values).length; });
    if (!months.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("sb"), W = opts.width || 640, H = 260, L = 44, R = 12, T = 22, B = 34;
    var keys = ["2y", "3y"], colors = { "2y": "var(--viz-1)", "3y": "var(--viz-3)" }, names = { "2y": "2-year", "3y": "3-year" };
    var vals = [];
    months.forEach(function (m) { keys.forEach(function (k) { if (m.values[k] != null) vals.push(num(m.values[k])); }); });
    var ys = yScale(0, Math.max.apply(null, vals), true, 4);
    function y(v) { return T + (1 - v / ys.hi) * (H - T - B); }
    var band = (W - L - R) / months.length, bw = Math.min(24, (band - 10) / 2);
    var s = svgOpen(id, W, H, "FGN Savings Bond coupons by month");
    ys.ticks.forEach(function (t) {
      s += '<line class="hub-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + r1(y(t)) + '" y2="' + r1(y(t)) + '"/><text class="hub-axis" x="' + (L - 6) + '" y="' + r1(y(t) + 4) + '" text-anchor="end">' + t + "%</text>";
    });
    months.forEach(function (m, i) {
      var cx = L + band * i + band / 2, start = cx - bw - 1;
      keys.forEach(function (k, j) {
        if (m.values[k] == null) return;
        var v = num(m.values[k]), x0 = start + j * (bw + 2);
        var label = names[k] + " coupon, " + fmtMonth(m.month) + ": " + pct(m.values[k]) + (m.is_test_data ? " (TEST DATA)" : "");
        s += '<path class="hub-mark" d="' + colPath(x0, y(v), bw, y(0)) + '" fill="' + colors[k] + '" aria-label="' + esc(label) + '"' + tipAttrs(label) + '/>';
        if (i === months.length - 1) s += '<text class="hub-caplabel" x="' + r1(x0 + bw / 2) + '" y="' + r1(y(v) - 6) + '" text-anchor="middle">' + esc(m.values[k]) + "</text>";
      });
      if (months.length <= 6 || i % 2 === (months.length - 1) % 2) {
        s += '<text class="hub-axis" x="' + r1(cx) + '" y="' + (H - 12) + '" text-anchor="middle">' + esc(fmtMonth(m.month).replace(/ (\d{2})(\d{2})$/, " $2")) + "</text>";
      }
    });
    s += "</svg>";
    var present = keys.filter(function (k) { return months.some(function (m) { return m.values[k] != null; }); });
    var leg = present.length > 1 ? legend(present.map(function (k) { return { key: rectKey(colors[k]), label: names[k] }; })) : "";
    var table = dataTable("FGN Savings Bond coupons", ["Offer month", "2-year coupon", "3-year coupon"],
      months.map(function (m) { return [fmtMonth(m.month) + (m.is_test_data ? " (TEST DATA)" : ""), pct(m.values["2y"]), pct(m.values["3y"])]; }));
    return figure(id, opts.title || "FGN Savings Bond coupons", opts.desc || "Coupon (% a year) for each monthly offer.", s, leg + table,
      months.some(function (m) { return m.is_test_data; }));
  }

  // ------------------------------------------------------------- money market fund yields, latest SEC week (ranked bars, top 10 + See all)
  // HTML bars (not SVG) so each name wraps at 390 px instead of running off
  // the screen. Bars start at zero. The first `limit` rows show; the rest sit
  // behind one "See all" button in the same list (nothing is dropped).
  function byValueDesc(rows) {
    return rows.map(function (r, i) { return [r, i]; }).sort(function (a, b) { return num(b[0].value_pct) - num(a[0].value_pct) || a[1] - b[1]; })
      .map(function (x) { return x[0]; });
  }
  function fundYields(data, opts) {
    var rows = byValueDesc((data && data.rows || []).filter(function (r) { return r && decParts(r.value_pct); }));
    if (!rows.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("mmf"), limit = opts.limit || 10, base = opts.base || "";
    var max = Math.max.apply(null, rows.map(function (r) { return num(r.value_pct); }));
    var xs = yScale(0, max, true, 4);
    var items = rows.map(function (r, i) {
      var w = Math.max(1, num(r.value_pct) / xs.hi * 100);
      var label = r.name + ": published yield or return " + pct(r.value_pct) + (r.is_test_data ? " (TEST DATA)" : "");
      var name = r.slug ? '<a href="' + esc(base + "offer/?o=" + encodeURIComponent(r.slug)) + '">' + esc(r.name) + "</a>" : esc(r.name);
      return '<li class="wl-bar"' + (i >= limit ? " hidden data-extra" : "") + ' title="' + esc(label) + '"><span class="wl-bar-rank" aria-hidden="true">' + (i + 1) + '</span><span class="wl-bar-name">' + name +
        (r.is_test_data ? ' <span class="hub-badge is-test">TEST DATA</span>' : "") + '</span><span class="wl-bar-track" aria-hidden="true"><span class="wl-bar-fill" style="width:' + r1(w) + '%"></span></span><span class="wl-bar-v">' + esc(pct(r.value_pct)) + "</span></li>";
    }).join("");
    var more = rows.length > limit
      ? '<button type="button" class="wl-seeall" data-see-all="' + id + '-list" aria-expanded="false" aria-controls="' + id + '-list" data-more="See all ' + rows.length + ' funds" data-less="Show the ' + limit + ' highest only">See all ' + rows.length + " funds</button>"
      : "";
    var list = '<ol class="wl-bars" id="' + id + '-list">' + items + "</ol>" + more;
    var table = dataTable("Money market fund published yields", ["Fund", "Fund manager", "Published yield or return", "Period it covers"],
      rows.map(function (r) { return [r.name + (r.is_test_data ? " (TEST DATA)" : ""), r.fund_manager || NOT_PUBLISHED, pct(r.value_pct), r.period || NOT_PUBLISHED]; }));
    var shown = Math.min(limit, rows.length);
    return '<figure class="hub-chart wl-data" id="' + id + '"><figcaption><strong id="' + id + '-t">' + esc(opts.title || (rows.length > limit ? "The " + shown + " highest published figures" : "Published figures")) + "</strong> " +
      testNote(rows.some(function (r) { return r.is_test_data; })) + '<span class="hub-sub" id="' + id + '-d">' +
      esc(opts.desc || ("Highest first, of " + rows.length + " funds, SEC week ended " + fmtDate(data.valuation_date) + ". Bars start at 0%.")) + "</span></figcaption>" + list + table + "</figure>";
  }

  // ------------------------------------------------------------- the waterline (the signature mark)
  // A horizontal level across the plot at a published (or exactly derived)
  // reference, with water below it. Always labelled with what it is.
  function refLabel(ref) { return ref.label + " " + pct(ref.value_pct) + (ref.date ? " (" + fmtDate(ref.date) + ")" : ""); }
  function waterline(x0, x1, yv, yBottom, label, anchor) {
    var out = '<g class="wl-waterline"><rect class="wl-water" x="' + r1(x0) + '" y="' + r1(yv) + '" width="' + r1(x1 - x0) + '" height="' + r1(Math.max(0, yBottom - yv)) + '"/>' +
      '<path class="wl-water-edge" d="M' + r1(x0) + " " + r1(yv) + "H" + r1(x1) + '"/>';
    if (label) out += '<text class="wl-water-label" x="' + r1(anchor === "end" ? x1 - 4 : x0 + 4) + '" y="' + r1(yv - 6) + '" text-anchor="' + (anchor === "end" ? "end" : "start") + '">' + esc(label) + "</text>";
    return out + "</g>";
  }
  function waterKey() {
    return '<svg class="hub-key" viewBox="0 0 16 14" width="16" height="14" aria-hidden="true" focusable="false"><rect x="1" y="7" width="14" height="6" class="wl-water"/><path d="M1 7h14" class="wl-water-edge"/></svg>';
  }

  // ------------------------------------------------------------- sparkline (once history builds: 2 or more points)
  function sparkline(points, opts) {
    points = (points || []).filter(function (p) { return p && decParts(p.value_pct); });
    if (points.length < 2) return "";
    opts = opts || {};
    var W = opts.width || 96, H = opts.height || 28, P = 4;
    var vs = points.map(function (p) { return num(p.value_pct); }), lo = Math.min.apply(null, vs), hi = Math.max.apply(null, vs);
    if (hi === lo) { hi += 0.5; lo -= 0.5; }
    function x(i) { return P + i / (points.length - 1) * (W - 2 * P); }
    function y(v) { return P + (1 - (v - lo) / (hi - lo)) * (H - 2 * P); }
    var d = points.map(function (p, i) { return (i ? "L" : "M") + r1(x(i)) + " " + r1(y(num(p.value_pct))); }).join("");
    var last = points.length - 1;
    return '<svg class="wl-spark" viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" aria-hidden="true" focusable="false"><path d="' + d + '"/><circle cx="' + r1(x(last)) + '" cy="' + r1(y(vs[last])) + '" r="3"/></svg>';
  }

  // ------------------------------------------------------------- stat tiles (with the change since the last figure)
  // items: [{label, value_pct, rate_type, date, date_label, previous: {value_pct, date} | null, points, href}]
  // A change shows only when an earlier published figure exists; with none,
  // the tile shows the figure alone. No previous value is ever made up.
  function changeLine(it) {
    if (!it.previous || !decParts(it.previous.value_pct)) return "";
    var c = rateChange(it.value_pct, it.previous.value_pct);
    if (!c) return "";
    var arrow = { up: "▲", down: "▼", same: "●" }[c.dir], word = { up: "Up", down: "Down", same: "No change" }[c.dir];
    return '<span class="wl-stat-change is-' + c.dir + '"><span aria-hidden="true">' + arrow + "</span> " + word + (c.dir === "same" ? "" : " " + c.text + " pts") +
      " since " + esc(fmtDate(it.previous.date)) + "</span>";
  }
  function statTile(it) {
    var inner = '<span class="wl-stat-k">' + esc(it.label) + '</span><span class="wl-stat-v">' + esc(pct(it.value_pct)) + "</span>" +
      '<span class="wl-stat-d">' + esc([it.rate_type, (it.date_label ? it.date_label + " " : "") + fmtDate(it.date)].filter(Boolean).join(" · ")) + "</span>" +
      changeLine(it) + sparkline(it.points) + (it.is_test_data ? '<span class="hub-badge is-test">TEST DATA</span>' : "");
    return '<li class="wl-stat">' + (it.href ? '<a class="wl-stat-link" href="' + esc(it.href) + '">' + inner + "</a>" : inner) + "</li>";
  }
  function statTiles(items, opts) {
    items = (items || []).filter(function (it) { return it && decParts(it.value_pct); });
    if (!items.length) return "";
    opts = opts || {};
    return '<ul class="wl-stats"' + (opts.label ? ' aria-label="' + esc(opts.label) + '"' : "") + ">" + items.map(statTile).join("") + "</ul>";
  }

  // ------------------------------------------------------------- T-bill stop rates: tiles at one auction, a line chart from two
  function auctionDates(series) {
    var d = [];
    (series || []).forEach(function (s) { (s && s.points || []).forEach(function (p) { if (d.indexOf(p.date) < 0) d.push(p.date); }); });
    return d.sort();
  }
  function seriesTiles(series, dateLabel) {
    return series.map(function (ser) {
      var pts = ser.points.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; }), last = pts[pts.length - 1], prev = pts.length > 1 ? pts[pts.length - 2] : null;
      return { label: ser.label, value_pct: last.value_pct, rate_type: ser.rate_type, date: last.date, date_label: dateLabel,
        previous: prev ? { value_pct: prev.value_pct, date: prev.date } : null, points: pts, is_test_data: !!last.is_test_data };
    });
  }
  function tbillView(series, opts) {
    series = (series || []).filter(function (s) { return s && s.points && s.points.length; }).slice(0, 3);
    if (!series.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("tbv"), dates = auctionDates(series);
    var tiles = statTiles(seriesTiles(series, "Auction"), { label: "Latest T-bill stop rates" });
    if (dates.length >= 2) return tiles + stopRates(series, opts);
    var rows = series.map(function (ser) { var p = ser.points[0]; return [fmtDate(p.date), ser.label, pct(p.value_pct) + (p.is_test_data ? " (TEST DATA)" : "")]; });
    return '<figure class="hub-chart wl-data wl-one-point" id="' + id + '"><figcaption><strong id="' + id + '-t">T-bill stop rates, auction ' + esc(fmtDate(dates[0])) + "</strong> " +
      testNote(series.some(function (s) { return s.points[0].is_test_data; })) + '<span class="hub-sub" id="' + id + '-d">One auction so far: a line chart appears from the second auction.</span></figcaption>' +
      tiles + dataTable("Treasury bill stop rates", ["Auction date", "Tenor", "Stop rate (discount rate)"], rows) + "</figure>";
  }

  // ------------------------------------------------------------- FGN Savings Bond coupons: tiles for one month, columns from two
  function savingsView(months, opts) {
    months = (months || []).filter(function (m) { return m && m.values && Object.keys(m.values).length; });
    if (!months.length) return "";
    if (months.length >= 2) return savingsCoupons(months, opts);
    opts = opts || {};
    var id = opts.id || nextId("sbv"), m = months[0], names = { "2y": "2-year coupon", "3y": "3-year coupon" };
    var items = ["2y", "3y"].filter(function (k) { return m.values[k] != null; }).map(function (k) {
      return { label: names[k], value_pct: m.values[k], rate_type: "% a year", date: null, previous: null, is_test_data: !!m.is_test_data };
    });
    var tiles = '<ul class="wl-stats" aria-label="FGN Savings Bond coupons">' + items.map(function (it) {
      return '<li class="wl-stat"><span class="wl-stat-k">' + esc(it.label) + '</span><span class="wl-stat-v">' + esc(pct(it.value_pct)) + '</span><span class="wl-stat-d">% a year · ' + esc(fmtMonth(m.month)) + " offer</span></li>";
    }).join("") + "</ul>";
    return '<figure class="hub-chart wl-data wl-one-point" id="' + id + '"><figcaption><strong id="' + id + '-t">FGN Savings Bond coupons, ' + esc(fmtMonth(m.month)) + "</strong> " + testNote(m.is_test_data) +
      '<span class="hub-sub" id="' + id + '-d">One monthly offer so far: a column chart appears from the second.</span></figcaption>' + tiles +
      dataTable("FGN Savings Bond coupons", ["Offer month", "2-year coupon", "3-year coupon"], [[fmtMonth(m.month), pct(m.values["2y"]), pct(m.values["3y"])]]) + "</figure>";
  }

  // ------------------------------------------------------------- range strip on the level (low, median, high; each item a dot)
  // Value runs up the page like a depth gauge, so it fits a phone: the
  // waterline is the reference (default: the median of the figures shown),
  // dots above it are filled, dots at or below it are rings (shape, not
  // colour alone). A search box finds an item on the strip.
  function stripSearch(rows, q, ref) {
    q = String(q || "").trim().toLowerCase();
    if (!q) return { matches: [], text: "" };
    var m = rows.filter(function (r) { return String(r.name).toLowerCase().indexOf(q) >= 0; });
    function where(r) {
      if (!ref) return "";
      var c = rateChange(r.value_pct, ref.value_pct);
      return c ? (c.dir === "up" ? ", above the " : c.dir === "down" ? ", below the " : ", on the ") + ref.short + " (" + pct(ref.value_pct) + ")" : "";
    }
    if (!m.length) return { matches: [], text: "No fund matches “" + q + "”." };
    if (m.length === 1) return { matches: m, text: m[0].name + ": " + pct(m[0].value_pct) + where(m[0]) + "." };
    return { matches: m, text: m.length + " funds match: " + m.slice(0, 3).map(function (r) { return r.name + " " + pct(r.value_pct); }).join("; ") + (m.length > 3 ? "; and " + (m.length - 3) + " more." : ".") };
  }
  function rangeStrip(rows, opts) {
    rows = (rows || []).filter(function (r) { return r && decParts(r.value_pct); });
    if (!rows.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("strip"), W = opts.width || 640, H = W < 500 ? 340 : 360, L = 44, R = W < 500 ? 104 : 120, T = 22, B = 14;
    var vals = rows.map(function (r) { return r.value_pct; }), sorted = byValueDesc(rows);
    var high = sorted[0], low = sorted[sorted.length - 1], mid = median(vals);
    var ref = opts.reference || { label: "Median of the " + rows.length + " figures", short: "median", value_pct: mid };
    if (!ref.short) ref.short = ref.label;
    var ys = yScale(num(low.value_pct), num(high.value_pct), false, 5);
    function y(v) { return T + (1 - (v - ys.lo) / (ys.hi - ys.lo)) * (H - T - B); }
    var s = '<svg class="hub-svg wl-strip" viewBox="0 0 ' + W + " " + H + '" role="img" aria-labelledby="' + id + '-t ' + id + '-d" preserveAspectRatio="xMidYMid meet">';
    ys.ticks.forEach(function (t) {
      s += '<line class="hub-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + r1(y(t)) + '" y2="' + r1(y(t)) + '"/><text class="hub-axis" x="' + (L - 6) + '" y="' + r1(y(t) + 4) + '" text-anchor="end">' + t + "%</text>";
    });
    s += waterline(L, W - R, y(num(ref.value_pct)), H - B, "", "start");
    // A simple swarm: dots at the same level spread out from the centre, 11 px apart.
    var cx = (L + W - R) / 2, bins = {}, gap = 11;
    rows.forEach(function (r) {
      var yy = y(num(r.value_pct)), key = Math.round(yy / gap), k = bins[key] = (bins[key] || 0) + 1;
      var dx = k === 1 ? 0 : (k % 2 ? 1 : -1) * Math.floor(k / 2) * gap, above = rateChange(r.value_pct, ref.value_pct).dir === "up";
      var tip = r.name + ": " + pct(r.value_pct) + (r.is_test_data ? " (TEST DATA)" : "");
      s += '<g class="wl-dot' + (above ? " is-above" : "") + '" data-name="' + esc(r.name) + '" data-v="' + esc(r.value_pct) + '" data-tip="' + esc(tip) + '"><circle class="hub-hit" cx="' + r1(cx + dx) + '" cy="' + r1(yy) + '" r="7"/>' +
        '<circle class="wl-dot-m" cx="' + r1(cx + dx) + '" cy="' + r1(yy) + '" r="4.5"/></g>';
    });
    // Low, median (or the reference) and high, labelled on the right; labels nudged apart so they never overlap.
    var marks = [{ k: "High", v: high.value_pct }, { k: ref.short === "median" ? "Median" : ref.short, v: ref.value_pct, water: true }, { k: "Low", v: low.value_pct }]
      .map(function (m) { return { k: m.k, v: m.v, water: m.water, y: y(num(m.v)), ty: y(num(m.v)) }; });
    for (var i = 1; i < marks.length; i++) if (marks[i].ty - marks[i - 1].ty < 16) marks[i].ty = marks[i - 1].ty + 16;
    marks.forEach(function (m) {
      s += '<path class="wl-strip-tick' + (m.water ? " is-water" : "") + '" d="M' + r1(W - R + 2) + " " + r1(m.y) + "H" + r1(W - R + 10) + '"/><text class="wl-strip-label' + (m.water ? " is-water" : "") + '" x="' + r1(W - R + 14) + '" y="' + r1(m.ty + 4) + '">' +
        esc(m.k + " " + pct(m.v)) + "</text>";
    });
    s += "</svg>";
    var leg = '<ul class="hub-legend"><li><svg class="hub-key" viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" focusable="false"><circle cx="7" cy="7" r="4.5" class="wl-dot-m wl-key-above"/></svg><span>Above the ' + esc(ref.short) + "</span></li>" +
      '<li><svg class="hub-key" viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" focusable="false"><circle cx="7" cy="7" r="4.5" class="wl-dot-m wl-key-below"/></svg><span>At or below it</span></li>' +
      "<li>" + waterKey() + "<span>Water line: " + esc(ref.label) + " " + esc(pct(ref.value_pct)) + "</span></li></ul>";
    var search = '<div class="wl-search"><label for="' + id + '-q">' + esc(opts.searchLabel || "Find a fund on the strip") + '</label><input id="' + id + '-q" type="search" autocomplete="off" spellcheck="false" data-strip-search="' + id +
      '" data-ref="' + esc(ref.value_pct) + '" data-ref-short="' + esc(ref.short) + '"><p class="wl-search-out" role="status" aria-live="polite"></p></div>';
    var table = dataTable(opts.title || "Range of published figures", ["Fund", "Published figure"], sorted.map(function (r) { return [r.name + (r.is_test_data ? " (TEST DATA)" : ""), pct(r.value_pct)]; }));
    var desc = opts.desc || (rows.length + " funds, each a dot. Low " + pct(low.value_pct) + ", median " + pct(mid) + ", high " + pct(high.value_pct) + ".");
    return '<figure class="hub-chart wl-data" id="' + id + '"><figcaption><strong id="' + id + '-t">' + esc(opts.title || "Range of published figures") + "</strong> " +
      testNote(rows.some(function (r) { return r.is_test_data; })) + '<span class="hub-sub" id="' + id + '-d">' + esc(desc) + "</span></figcaption>" + search +
      '<div class="hub-chart-plot">' + s + '<div class="hub-tip" role="tooltip" hidden></div></div>' + leg + table + "</figure>";
  }

  // ------------------------------------------------------------- small multiples (one panel per series, one shared scale)
  function smallMultiples(series, opts) {
    series = (series || []).filter(function (s) { return s && s.points && s.points.filter(function (p) { return decParts(p.value_pct); }).length; });
    if (!series.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("sm");
    var panels = series.map(function (ser) {
      var pts = ser.points.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; }), last = pts[pts.length - 1];
      return '<li class="wl-sm"><span class="wl-stat-k">' + esc(ser.label) + '</span><span class="wl-sm-v">' + esc(pct(last.value_pct)) + '</span><span class="wl-stat-d">' + esc(fmtDate(last.date)) + "</span>" +
        (pts.length > 1 ? sparkline(pts, { width: 120, height: 36 }) : '<span class="wl-sm-one">One figure so far</span>') + "</li>";
    }).join("");
    var rows = [];
    series.forEach(function (ser) { ser.points.forEach(function (p) { rows.push([ser.label, fmtDate(p.date), pct(p.value_pct)]); }); });
    return '<figure class="hub-chart wl-data" id="' + id + '"><figcaption><strong id="' + id + '-t">' + esc(opts.title || "Small multiples") + '</strong> <span class="hub-sub" id="' + id + '-d">' +
      esc(opts.desc || "One panel per series; each line is drawn on its own range, so read the figure, not the height.") + '</span></figcaption><ul class="wl-sms">' + panels + "</ul>" +
      dataTable(opts.title || "Small multiples", ["Series", "Date", "Figure"], rows) + "</figure>";
  }

  // ------------------------------------------------------------- offer timeline (opens, closes, settles, matures)
  function offerTimeline(o) {
    var f = (o && o.fields) || {};
    // Only the dates that are published: a missing date is left out, not shown as "Not published".
    var steps = [["Opens", o.opening_date], ["Closes", o.closing_date], ["Settles", f.settlement_date], ["Matures", f.maturity_date]]
      .filter(function (st) { return !!st[1]; });
    if (!steps.length) return "";
    return '<ol class="hub-timeline" aria-label="Key dates (Lagos)">' + steps.map(function (st) {
      return '<li class="' + (st[1] ? "is-set" : "is-missing") + '"><span class="hub-tl-dot" aria-hidden="true"></span><span class="hub-tl-label">' + esc(st[0]) +
        '</span><strong class="hub-tl-date">' + esc(fmtDate(st[1])) + "</strong></li>";
    }).join("") + "</ol>";
  }

  var api = { icon: icon, yieldByTenor: yieldByTenor, instrumentMix: instrumentMix, stopRates: stopRates, savingsCoupons: savingsCoupons,
    fundYields: fundYields, offerTimeline: offerTimeline, RATE_STYLE: RATE_STYLE, ICON_TYPES: Object.keys(ICON_PATHS),
    // data system (docs/design-system.md)
    pct: pct, rateText: rateText, rateChange: rateChange, median: median, fmtDate: fmtDate, sparkline: sparkline, statTiles: statTiles,
    tbillView: tbillView, savingsView: savingsView, rangeStrip: rangeStrip, stripSearch: stripSearch, smallMultiples: smallMultiples,
    auctionDates: auctionDates };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  root.WLCharts = api;

  // ------------------------------------------------------------- one tooltip per chart, on hover and keyboard focus
  var doc = root.document;
  function show(mark) {
    var plot = mark.closest(".hub-chart-plot"); if (!plot) return;
    var tip = plot.querySelector(".hub-tip"), box = plot.getBoundingClientRect(), m = mark.getBoundingClientRect();
    tip.textContent = mark.getAttribute("data-tip");
    tip.hidden = false;
    var left = Math.min(Math.max(0, m.left - box.left + m.width / 2 - tip.offsetWidth / 2), box.width - tip.offsetWidth);
    tip.style.left = left + "px";
    tip.style.top = Math.max(0, m.top - box.top - tip.offsetHeight - 8) + "px";
  }
  function hide(mark) { var plot = mark.closest(".hub-chart-plot"); if (plot) plot.querySelector(".hub-tip").hidden = true; }
  ["pointerover", "focusin"].forEach(function (ev) {
    doc.addEventListener(ev, function (e) { var m = e.target.closest && e.target.closest("[data-tip]"); if (m) show(m); });
  });
  ["pointerout", "focusout"].forEach(function (ev) {
    doc.addEventListener(ev, function (e) { var m = e.target.closest && e.target.closest("[data-tip]"); if (m) hide(m); });
  });
  // "See all" on ranked bars: reveals the rest of the same list.
  doc.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-see-all]"); if (!b) return;
    var list = doc.getElementById(b.getAttribute("data-see-all")), open = b.getAttribute("aria-expanded") !== "true";
    Array.prototype.forEach.call(list.querySelectorAll("[data-extra]"), function (li) { li.hidden = !open; });
    b.setAttribute("aria-expanded", String(open));
    b.textContent = b.getAttribute(open ? "data-less" : "data-more");
  });
  // Search on a range strip: rings the matching dots and says where they sit.
  doc.addEventListener("input", function (e) {
    var q = e.target.closest && e.target.closest("[data-strip-search]"); if (!q) return;
    var fig = doc.getElementById(q.getAttribute("data-strip-search")), dots = fig.querySelectorAll(".wl-dot");
    var rows = Array.prototype.map.call(dots, function (d) { return { name: d.getAttribute("data-name"), value_pct: d.getAttribute("data-v"), el: d }; });
    var res = stripSearch(rows, q.value, { value_pct: q.getAttribute("data-ref"), short: q.getAttribute("data-ref-short") });
    rows.forEach(function (r) { r.el.classList.toggle("is-found", res.matches.indexOf(r) >= 0); });
    fig.classList.toggle("is-searching", res.matches.length > 0);
    fig.querySelector(".wl-search-out").textContent = res.text;
  });
  doc.addEventListener("keydown", function (e) { if (e.key === "Escape") Array.prototype.forEach.call(doc.querySelectorAll(".hub-tip"), function (t) { t.hidden = true; }); });
})(typeof window !== "undefined" ? window : globalThis);
