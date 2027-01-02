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
  function pct(v) { return v == null || v === "" ? NOT_PUBLISHED : String(v) + "%"; }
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
    var dmin = Math.min.apply(null, days), dmax = Math.max.apply(null, days);
    var lo = Math.log(Math.max(1, dmin * 0.7)), hi = Math.log(dmax * 1.4);
    var ys = yScale(Math.min.apply(null, vals), Math.max.apply(null, vals), false, 4);
    function x(d) { return L + (Math.log(d) - lo) / (hi - lo) * (W - L - R); }
    function y(v) { return T + (1 - (v - ys.lo) / (ys.hi - ys.lo)) * (H - T - B); }
    var s = svgOpen(id, W, H, "Published rate by tenor");
    ys.ticks.forEach(function (t) {
      s += '<line class="hub-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + r1(y(t)) + '" y2="' + r1(y(t)) + '"/><text class="hub-axis" x="' + (L - 6) + '" y="' + r1(y(t) + 4) + '" text-anchor="end">' + t + "%</text>";
    });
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
    var leg = legend(types.map(function (t) { return { key: swatch(RATE_STYLE[t].shape, RATE_STYLE[t].color), label: t }; }));
    var table = dataTable("Published rate by tenor", ["Offer", "Instrument", "Tenor (days)", "Rate type", "Published rate"],
      points.map(function (p) { return [p.title + (p.is_test_data ? " (TEST DATA)" : ""), p.instrument_label, p.tenor_days, p.rate_type, pct(p.value_pct)]; }));
    return figure(id, opts.title || "Published rate by tenor", opts.desc || "Each dot is one open row; the shape shows its rate type.",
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
    s += '<text class="hub-axis" x="' + L + '" y="' + (H - 10) + '">' + esc(fmtDate(first)) + '</text><text class="hub-axis" x="' + (W - R) + '" y="' + (H - 10) + '" text-anchor="end">' + esc(fmtDate(last)) + "</text>";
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
      ends.push({ y: y(num(lastP.value_pct)), text: ser.label + " " + pct(lastP.value_pct) });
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

  // ------------------------------------------------------------- money market fund yields, latest SEC week (ranked bars)
  function fundYields(data, opts) {
    var rows = (data && data.rows || []).filter(function (r) { return r && r.value_pct != null; });
    if (!rows.length) return "";
    opts = opts || {};
    var id = opts.id || nextId("mmf"), W = opts.width || 640, rowH = 34, L = 8, R = 60, T = 4;
    var H = T + rows.length * rowH + 4;
    var max = Math.max.apply(null, rows.map(function (r) { return num(r.value_pct); }));
    var xs = yScale(0, max, true, 4);
    function x(v) { return L + v / xs.hi * (W - L - R); }
    var s = svgOpen(id, W, H, "Money market fund published yields");
    rows.forEach(function (r, i) {
      var y0 = T + i * rowH, label = r.name + ": published yield or return " + pct(r.value_pct) + (r.period ? " (" + r.period + ")" : "") + (r.is_test_data ? " (TEST DATA)" : "");
      s += '<text class="hub-barlabel" x="' + L + '" y="' + (y0 + 11) + '">' + esc(r.name) + "</text>";
      s += '<path class="hub-mark" d="' + barPath(x(0), y0 + 16, x(num(r.value_pct)), 12) + '" fill="var(--viz-1)" aria-label="' + esc(label) + '"' + tipAttrs(label) + '/>';
      s += '<text class="hub-caplabel" x="' + r1(x(num(r.value_pct)) + 6) + '" y="' + (y0 + 26) + '">' + esc(pct(r.value_pct)) + "</text>";
    });
    s += "</svg>";
    var table = dataTable("Money market fund published yields", ["Fund", "Fund manager", "Published yield or return", "Period it covers"],
      rows.map(function (r) { return [r.name + (r.is_test_data ? " (TEST DATA)" : ""), r.fund_manager || NOT_PUBLISHED, pct(r.value_pct), r.period || NOT_PUBLISHED]; }));
    return figure(id, opts.title || "Money market fund yields", opts.desc || ("Published figures, SEC week ended " + fmtDate(data.valuation_date) + "."),
      s, table, rows.some(function (r) { return r.is_test_data; }));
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
    fundYields: fundYields, offerTimeline: offerTimeline, RATE_STYLE: RATE_STYLE, ICON_TYPES: Object.keys(ICON_PATHS) };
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
  doc.addEventListener("keydown", function (e) { if (e.key === "Escape") Array.prototype.forEach.call(doc.querySelectorAll(".hub-tip"), function (t) { t.hidden = true; }); });
})(typeof window !== "undefined" ? window : globalThis);
