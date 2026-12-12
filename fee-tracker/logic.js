/* Waterline School Fee Tracker: pure logic (no DOM, no storage).
 *
 * Everything here is a plain function of its inputs so it can run in the
 * browser and under `node --test` (backend/tests/js/fee_tracker_logic.test.mjs).
 * Money is always whole kobo (integers) to avoid floating-point drift;
 * dates are ISO strings (YYYY-MM-DD) compared as strings.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.FeeLogic = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var BACKUP_APP = 'waterline-fee-tracker';
  var BACKUP_VERSION = 1;

  /* ------------------------------------------------------------ ids, dates */
  function uid() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
    return 'id-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
  }

  function todayISO(now) {
    // Lagos time, so "today" matches the school's day wherever the laptop clock is set.
    try {
      return new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Lagos' }).format(now || new Date());
    } catch (e) {
      return (now || new Date()).toISOString().slice(0, 10);
    }
  }

  function isISODate(v) { return typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v); }

  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function formatDate(iso) {
    if (!isISODate(iso)) return '';
    var p = iso.split('-');
    return parseInt(p[2], 10) + ' ' + MONTHS[parseInt(p[1], 10) - 1] + ' ' + p[0];
  }
  function ddmmyyyy(iso) {
    if (!isISODate(iso)) return '';
    var p = iso.split('-');
    return p[2] + '/' + p[1] + '/' + p[0];
  }

  /* Accepts 2026-01-15, 15/01/2026, 15-01-2026 and Excel serial numbers. */
  function parseDate(v) {
    if (v == null) return '';
    var s = String(v).trim();
    if (!s) return '';
    if (isISODate(s)) return s;
    var m = s.match(/^(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4})$/);
    if (m) {
      var d = +m[1], mo = +m[2];
      if (d >= 1 && d <= 31 && mo >= 1 && mo <= 12) return m[3] + '-' + pad2(mo) + '-' + pad2(d);
      return '';
    }
    if (/^\d{5}(\.\d+)?$/.test(s)) {
      var dt = new Date(Date.UTC(1899, 11, 30) + Math.floor(+s) * 86400000);
      return dt.toISOString().slice(0, 10);
    }
    return '';
  }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  /* ------------------------------------------------------------ money */
  /* "₦150,000", "N 150000.50", "150000", 150000 -> kobo. NaN when unreadable,
   * null when blank. Negative amounts are refused. */
  function parseAmount(v) {
    if (v == null) return null;
    if (typeof v === 'number') return isFinite(v) && v >= 0 ? Math.round(v * 100) : NaN;
    var s = String(v).trim();
    if (!s) return null;
    s = s.replace(/^(ngn|naira|₦|n)\s*/i, '').replace(/[,\s]/g, '');
    if (s === '' || s === '-') return null;
    if (!/^\d+(\.\d{1,2})?$/.test(s)) return NaN;
    return Math.round(parseFloat(s) * 100);
  }

  function formatNaira(kobo, opts) {
    kobo = Math.round(Number(kobo || 0));
    var neg = kobo < 0;
    kobo = Math.abs(kobo);
    var whole = Math.floor(kobo / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    var k = kobo % 100;
    var out = '₦' + whole + (k ? '.' + pad2(k) : '');
    if (opts && opts.always2dp && !k) out += '.00';
    return (neg ? '-' : '') + out;
  }

  /* Plain number for CSV files and the Collections upload: 150000 or 95000.50 */
  function plainAmount(kobo) {
    kobo = Math.round(Number(kobo || 0));
    var whole = Math.floor(kobo / 100), k = kobo % 100;
    return k ? whole + '.' + pad2(k) : String(whole);
  }

  var ONES = ['', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven',
    'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'];
  var TENS = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];
  function words999(n) {
    var out = [];
    if (n >= 100) { out.push(ONES[Math.floor(n / 100)] + ' hundred'); n %= 100; if (n) out.push('and'); }
    if (n >= 20) out.push(TENS[Math.floor(n / 10)] + (n % 10 ? '-' + ONES[n % 10] : ''));
    else if (n) out.push(ONES[n]);
    return out.join(' ');
  }
  function numberToWords(n) {
    n = Math.floor(n);
    if (n === 0) return 'zero';
    var scales = ['', ' thousand', ' million', ' billion'];
    var parts = [], i = 0, last = n % 1000;
    while (n > 0 && i < scales.length) {
      var chunk = n % 1000;
      if (chunk) parts.unshift(words999(chunk) + scales[i]);
      n = Math.floor(n / 1000); i++;
    }
    // British usage: "one thousand and fifty", "two million, three hundred thousand"
    if (parts.length > 1 && last > 0 && last < 100) return parts.slice(0, -1).join(', ') + ' and ' + parts[parts.length - 1];
    return parts.join(', ');
  }
  function amountInWords(kobo) {
    kobo = Math.round(Number(kobo || 0));
    var naira = Math.floor(kobo / 100), k = kobo % 100;
    var s = numberToWords(naira) + ' naira';
    if (k) s += ', ' + numberToWords(k) + ' kobo';
    s += ' only';
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  /* ------------------------------------------------------------ phones */
  /* Returns digits in international form (2348031234567) or '' if unusable. */
  function normalisePhone(v) {
    if (v == null) return '';
    var raw = String(v).trim();
    if (!raw) return '';
    var plus = raw.charAt(0) === '+';
    var d = raw.replace(/\D/g, '');
    if (/^234[789]\d{9}$/.test(d)) return d;
    if (/^0[789]\d{9}$/.test(d)) return '234' + d.slice(1);
    if (/^[789]\d{9}$/.test(d)) return '234' + d; // Excel dropped the leading 0
    if (/^2340[789]\d{9}$/.test(d)) return '234' + d.slice(4);
    if (plus && d.length >= 8 && d.length <= 15 && d.slice(0, 3) !== '234') return d; // foreign number
    return '';
  }
  function displayPhone(intl) {
    if (!intl) return '';
    if (/^234\d{10}$/.test(intl)) return '0' + intl.slice(3, 6) + ' ' + intl.slice(6, 9) + ' ' + intl.slice(9);
    return '+' + intl;
  }

  /* ------------------------------------------------------------ classes and levies */
  var DEFAULT_CLASSES = ['Creche', 'Nursery 1', 'Nursery 2', 'Primary 1', 'Primary 2', 'Primary 3', 'Primary 4',
    'Primary 5', 'Primary 6', 'JSS 1', 'JSS 2', 'JSS 3', 'SSS 1', 'SSS 2', 'SSS 3'];
  var GROUPS = ['Nursery', 'Primary', 'JSS', 'SSS', 'Other'];

  /* "JSS1", "Jss 1", "J.S.S. 1" -> "jss1"; "SS 2" -> "sss2"; "Pry 3" -> "primary3" */
  function classKey(name) {
    var s = String(name || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    s = s.replace(/^(pry|pri|prim|basic)(\d)/, 'primary$2')
      .replace(/^(nur|nurs)(\d)/, 'nursery$2')
      .replace(/^js(\d)/, 'jss$1')
      .replace(/^(ss|sec|senior)(\d)/, 'sss$2')
      .replace(/^(year|yr)(\d)/, 'year$2');
    return s;
  }
  function classGroup(name) {
    var k = classKey(name);
    if (/^(creche|nursery|kg|kindergarten|reception|pre|playgroup|toddler)/.test(k)) return 'Nursery';
    if (/^(primary|grade|year[1-6]$)/.test(k)) return 'Primary';
    if (/^jss/.test(k)) return 'JSS';
    if (/^sss/.test(k)) return 'SSS';
    return 'Other';
  }
  function defaultClasses() {
    return DEFAULT_CLASSES.map(function (n) { return { id: uid(), name: n, fee: 0 }; });
  }
  function findClass(classes, name) {
    var k = classKey(name);
    for (var i = 0; i < classes.length; i++) if (classKey(classes[i].name) === k) return classes[i];
    return null;
  }
  function levyApplies(levy, student) {
    if (levy.group && levy.group !== 'all' && levy.group !== classGroup(student.className)) return false;
    if (levy.optional) return (student.optionalLevyIds || []).indexOf(levy.id) !== -1;
    return true;
  }

  /* ------------------------------------------------------------ balances */
  function familyKey(student) {
    var code = String(student.familyCode || '').trim().toLowerCase();
    if (code) return 'code:' + code;
    var p = normalisePhone(student.parentPhone);
    return p ? 'phone:' + p : '';
  }

  function termPayments(payments, termId) {
    return payments.filter(function (p) { return p.termId === termId; });
  }

  /* Promise-to-pay state for one student. kept / broken / due / pending / ''. */
  function promiseState(promise, payments, balance, today) {
    if (!promise || !isISODate(promise.date)) return '';
    var since = promise.madeOn || '0000-00-00';
    var paidSince = 0;
    payments.forEach(function (p) { if ((p.date || '') >= since) paidSince += p.amount; });
    var target = promise.amount > 0 ? promise.amount : null;
    if (balance <= 0 || (target != null && paidSince >= target)) return 'kept';
    if (today > promise.date) return 'broken';
    if (today === promise.date) return 'due';
    return 'pending';
  }

  /* The whole term at once: per-student summaries and totals.
   * state = {school, classes, levies, students, payments}, today = 'YYYY-MM-DD' */
  function computeAll(state, today) {
    var school = state.school || {};
    var termId = school.termId || '';
    var dueDate = isISODate(school.dueDate) ? school.dueDate : '';
    var classes = state.classes || [];
    var levies = state.levies || [];
    var students = (state.students || []).filter(function (s) { return !s.archived; });
    var sibPct = Math.max(0, Math.min(100, Number(school.siblingDiscountPercent || 0)));
    var pays = termPayments(state.payments || [], termId);
    var byStudent = {};
    pays.forEach(function (p) { (byStudent[p.studentId] = byStudent[p.studentId] || []).push(p); });

    var base = {};
    students.forEach(function (s) {
      var cls = findClass(classes, s.className);
      base[s.id] = { tuition: cls ? Math.round(cls.fee || 0) : 0, knownClass: !!cls };
    });

    // Sibling discount: in each family the child with the highest tuition pays
    // in full; every other child gets the percentage off tuition (not levies).
    var families = {};
    students.forEach(function (s) {
      var k = familyKey(s);
      if (k) (families[k] = families[k] || []).push(s);
    });
    var sibling = {};
    Object.keys(families).forEach(function (k) {
      var kids = families[k];
      if (kids.length < 2 || !sibPct) return;
      kids.slice().sort(function (a, b) {
        return (base[b.id].tuition - base[a.id].tuition) || String(a.createdAt || '').localeCompare(String(b.createdAt || '')) || String(a.id).localeCompare(String(b.id));
      }).forEach(function (s, i) {
        if (i > 0) sibling[s.id] = Math.round(base[s.id].tuition * sibPct / 100);
      });
    });

    var rows = {}, totals = { expected: 0, collected: 0, outstanding: 0, defaulters: 0, students: students.length, overpaid: 0,
      counts: { 'Paid': 0, 'Part-paid': 0, 'Unpaid': 0, 'Overdue': 0 } };
    students.forEach(function (s) {
      var tuition = base[s.id].tuition;
      var leviesTotal = 0, levyLines = [];
      levies.forEach(function (l) {
        if (levyApplies(l, s)) { leviesTotal += Math.round(l.amount || 0); levyLines.push({ name: l.name, amount: Math.round(l.amount || 0) }); }
      });
      var sib = sibling[s.id] || 0;
      var disc = Math.max(0, Math.round(s.discount || 0));
      var termFees = Math.max(0, tuition + leviesTotal - sib - disc);
      var arrears = Math.max(0, Math.round(s.arrears || 0));
      var credit = Math.max(0, Math.round(s.credit || 0)); // overpaid last term
      var expected = termFees + arrears - credit;
      var mine = byStudent[s.id] || [];
      var paid = mine.reduce(function (t, p) { return t + p.amount; }, 0);
      var balance = expected - paid;
      var status = balance <= 0 ? 'Paid' : (paid > 0 ? 'Part-paid' : 'Unpaid');
      // Overdue: past the term's due date with money still owed, or old arrears not yet cleared.
      var overdue = balance > 0 && ((dueDate && today > dueDate) || (arrears > 0 && paid < arrears));
      var pState = balance > 0 || s.promise ? promiseState(s.promise, mine, balance, today) : '';
      rows[s.id] = {
        tuition: tuition, knownClass: base[s.id].knownClass, levies: levyLines, leviesTotal: leviesTotal,
        siblingDiscount: sib, discount: disc, termFees: termFees, arrears: arrears, credit: credit, expected: expected,
        paid: paid, balance: balance, status: status, overdue: overdue, promise: pState, payments: mine
      };
      totals.expected += expected;
      totals.collected += paid;
      totals.outstanding += Math.max(0, balance);
      if (balance < 0) totals.overpaid += -balance;
      totals.counts[status]++;
      if (overdue) { totals.defaulters++; totals.counts.Overdue++; }
    });
    return { rows: rows, totals: totals };
  }

  /* Totals grouped by class, in fee-schedule order (unknown classes last). */
  function classBreakdown(state, computed) {
    var order = (state.classes || []).map(function (c) { return c.name; });
    var groups = {};
    (state.students || []).forEach(function (s) {
      var r = computed.rows[s.id];
      if (!r) return;
      var cls = findClass(state.classes || [], s.className);
      var name = cls ? cls.name : (s.className || 'No class');
      var g = groups[name] || (groups[name] = { name: name, students: 0, expected: 0, collected: 0, outstanding: 0, defaulters: 0 });
      g.students++; g.expected += r.expected; g.collected += r.paid; g.outstanding += Math.max(0, r.balance);
      if (r.overdue) g.defaulters++;
    });
    return Object.keys(groups).map(function (k) { return groups[k]; }).sort(function (a, b) {
      var ia = order.indexOf(a.name), ib = order.indexOf(b.name);
      if (ia === -1) ia = 1e6; if (ib === -1) ib = 1e6;
      return ia - ib || a.name.localeCompare(b.name);
    });
  }

  /* New term: every unpaid balance becomes arrears brought forward, an
   * overpayment becomes a credit against the new term, and promises clear. */
  function startNewTerm(state, newTerm, today) {
    var computed = computeAll(state, today);
    var students = (state.students || []).map(function (s) {
      var r = computed.rows[s.id];
      var copy = Object.assign({}, s);
      if (r) {
        copy.arrears = Math.max(0, r.balance);
        copy.credit = r.balance < 0 ? -r.balance : 0;
      }
      copy.promise = null;
      return copy;
    });
    var school = Object.assign({}, state.school, {
      termId: uid(), termLabel: newTerm.label || '', dueDate: newTerm.dueDate || '',
      previousTerms: (state.school.previousTerms || []).concat([{ id: state.school.termId, label: state.school.termLabel }])
    });
    return { school: school, students: students };
  }

  /* ------------------------------------------------------------ WhatsApp */
  function firstName(full) {
    var s = String(full || '').trim().split(/\s+/);
    return s[0] || '';
  }
  function reminderText(school, student, row) {
    var bank = school.bank || {};
    var lines = [];
    lines.push('Good day' + (student.parentName ? ' ' + student.parentName.trim() : '') + ',');
    lines.push('');
    lines.push('This is a gentle reminder from ' + (school.name || 'the school') + ' about ' +
      (student.name ? student.name.trim() + "'s" : 'your child\'s') + ' school fees' +
      (school.termLabel ? ' for ' + school.termLabel : '') + '. The balance now is ' + formatNaira(row.balance) + '.');
    if (student.promise && isISODate(student.promise.date) && row.promise !== 'kept') {
      lines.push('');
      lines.push('Thank you for letting us know you planned to pay by ' + formatDate(student.promise.date) + '.');
    }
    if (bank.accountNumber) {
      lines.push('');
      lines.push('You can pay by bank transfer to:');
      if (bank.bankName) lines.push(bank.bankName);
      if (bank.accountName) lines.push(bank.accountName);
      lines.push(bank.accountNumber);
      lines.push('');
      lines.push('Please use ' + (student.name ? student.name.trim() : 'your child\'s name') + ' as the payment reference.');
    }
    lines.push('');
    lines.push('If you have already paid, please send us the receipt so we can update our records. Thank you.');
    lines.push('');
    lines.push((school.bursarName ? school.bursarName + ', ' : '') + (school.name ? school.name + ' ' : '') + 'Bursary');
    return lines.join('\n');
  }
  function waLink(phone, text) {
    var p = normalisePhone(phone);
    if (!p) return '';
    return 'https://wa.me/' + p + '?text=' + encodeURIComponent(text);
  }

  /* ------------------------------------------------------------ CSV */
  function detectDelimiter(text) {
    var first = text.split(/\r?\n/, 1)[0] || '';
    var best = ',', n = -1;
    [',', ';', '\t'].forEach(function (d) {
      var c = first.split(d).length - 1;
      if (c > n) { n = c; best = d; }
    });
    return best;
  }
  function parseCSV(text) {
    text = String(text || '').replace(/^﻿/, '');
    var delim = detectDelimiter(text);
    var rows = [], row = [], field = '', q = false, i = 0, c;
    for (; i < text.length; i++) {
      c = text.charAt(i);
      if (q) {
        if (c === '"') { if (text.charAt(i + 1) === '"') { field += '"'; i++; } else q = false; }
        else field += c;
      } else if (c === '"' && field === '') q = true;
      else if (c === delim) { row.push(field); field = ''; }
      else if (c === '\n' || c === '\r') {
        if (c === '\r' && text.charAt(i + 1) === '\n') i++;
        row.push(field); rows.push(row); row = []; field = '';
      } else field += c;
    }
    if (field !== '' || row.length) { row.push(field); rows.push(row); }
    return rows.filter(function (r) { return r.some(function (v) { return String(v).trim() !== ''; }); });
  }
  function csvCell(v) {
    if (v == null) return '';
    if (typeof v === 'number') return String(v);
    var s = String(v);
    // Stop spreadsheet apps running a cell as a formula (plain numbers such as
    // -500 or +2348031234567 are left alone: they cannot run anything).
    if (/^[=+\-@\t\r]/.test(s) && !/^[+-]?\d+(\.\d+)?$/.test(s)) s = "'" + s;
    return /[",\r\n;]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function toCSV(rows) {
    return '﻿' + rows.map(function (r) { return r.map(csvCell).join(','); }).join('\r\n') + '\r\n';
  }

  /* ------------------------------------------------------------ XLSX (read only, first sheet) */
  function u16(b, o) { return b[o] | (b[o + 1] << 8); }
  function u32(b, o) { return (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0; }

  function inflateRaw(bytes) {
    if (typeof DecompressionStream === 'undefined') {
      return Promise.reject(new Error('This browser cannot open Excel files. Save the sheet as CSV and import that instead.'));
    }
    var ds = new DecompressionStream('deflate-raw');
    var stream = new Blob([bytes]).stream().pipeThrough(ds);
    return new Response(stream).arrayBuffer().then(function (ab) { return new Uint8Array(ab); });
  }

  function unzip(buffer) {
    var b = new Uint8Array(buffer);
    var eocd = -1;
    for (var i = b.length - 22; i >= Math.max(0, b.length - 65557); i--) {
      if (u32(b, i) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error('This does not look like an Excel (.xlsx) file.');
    var count = u16(b, eocd + 10), off = u32(b, eocd + 16), entries = {};
    for (var n = 0; n < count; n++) {
      if (u32(b, off) !== 0x02014b50) throw new Error('This Excel file looks damaged.');
      var method = u16(b, off + 10), csize = u32(b, off + 20);
      var nlen = u16(b, off + 28), xlen = u16(b, off + 30), clen = u16(b, off + 32), local = u32(b, off + 42);
      var name = new TextDecoder().decode(b.subarray(off + 46, off + 46 + nlen));
      var dataStart = local + 30 + u16(b, local + 26) + u16(b, local + 28);
      entries[name] = { method: method, data: b.subarray(dataStart, dataStart + csize) };
      off += 46 + nlen + xlen + clen;
    }
    return {
      names: Object.keys(entries),
      read: function (name) {
        var e = entries[name];
        if (!e) return Promise.resolve(null);
        var p = e.method === 0 ? Promise.resolve(e.data) : e.method === 8 ? inflateRaw(e.data) :
          Promise.reject(new Error('This Excel file uses compression we cannot read. Save it as CSV instead.'));
        return p.then(function (bytes) { return new TextDecoder().decode(bytes); });
      }
    };
  }

  function xmlUnescape(s) {
    return s.replace(/&(lt|gt|quot|apos|amp|#(\d+)|#x([0-9a-fA-F]+));/g, function (m, n, d, h) {
      if (d) return String.fromCodePoint(+d);
      if (h) return String.fromCodePoint(parseInt(h, 16));
      return { lt: '<', gt: '>', quot: '"', apos: "'", amp: '&' }[n];
    });
  }
  function textOf(xml) {
    var out = '', re = /<(?:\w+:)?t(?:\s[^>]*)?>([\s\S]*?)<\/(?:\w+:)?t>/g, m;
    while ((m = re.exec(xml))) out += xmlUnescape(m[1]);
    return out;
  }
  function colIndex(ref) {
    var letters = ref.replace(/\d+$/, ''), n = 0;
    for (var i = 0; i < letters.length; i++) n = n * 26 + (letters.charCodeAt(i) - 64);
    return n - 1;
  }
  function attr(tag, name) {
    var m = tag.match(new RegExp('\\s' + name + '="([^"]*)"'));
    return m ? xmlUnescape(m[1]) : null;
  }

  /* -> Promise<array of rows (arrays of strings)> */
  function readXlsx(buffer) {
    var zip;
    try { zip = unzip(buffer); } catch (e) { return Promise.reject(e); }
    var sheetPath = 'xl/worksheets/sheet1.xml';
    return Promise.all([zip.read('xl/workbook.xml'), zip.read('xl/_rels/workbook.xml.rels'), zip.read('xl/sharedStrings.xml')])
      .then(function (r) {
        var wb = r[0], rels = r[1], shared = r[2];
        if (wb && rels) {
          var sheet = wb.match(/<(?:\w+:)?sheet\b[^>]*>/);
          var rid = sheet && (attr(sheet[0], 'r:id') || attr(sheet[0], 'id'));
          if (rid) {
            var relRe = /<Relationship\b[^>]*>/g, m;
            while ((m = relRe.exec(rels))) {
              if (attr(m[0], 'Id') === rid) {
                var t = attr(m[0], 'Target');
                sheetPath = t.charAt(0) === '/' ? t.slice(1) : 'xl/' + t.replace(/^\.\//, '');
              }
            }
          }
        }
        var strings = [];
        if (shared) {
          var siRe = /<(?:\w+:)?si>([\s\S]*?)<\/(?:\w+:)?si>/g, sm;
          while ((sm = siRe.exec(shared))) strings.push(textOf(sm[1]));
        }
        return zip.read(sheetPath).then(function (xml) {
          if (!xml) throw new Error('We could not find a sheet in this Excel file.');
          var rows = [], rowRe = /<(?:\w+:)?row\b[^>]*?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?row>)/g, rm;
          while ((rm = rowRe.exec(xml))) {
            var row = [], body = rm[1] || '';
            var cRe = /<(?:\w+:)?c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/(?:\w+:)?c>)/g, cm, next = 0;
            while ((cm = cRe.exec(body))) {
              var tag = '<c' + cm[1] + '>', inner = cm[2] || '';
              var ref = attr(tag, 'r'), type = attr(tag, 't');
              var idx = ref ? colIndex(ref) : next;
              next = idx + 1;
              var vm = inner.match(/<(?:\w+:)?v>([\s\S]*?)<\/(?:\w+:)?v>/);
              var v = vm ? xmlUnescape(vm[1]) : '';
              if (type === 's') v = strings[+v] || '';
              else if (type === 'inlineStr') v = textOf(inner);
              else if (type === 'b') v = v === '1' ? 'TRUE' : 'FALSE';
              while (row.length < idx) row.push('');
              row[idx] = v;
            }
            rows.push(row);
          }
          return rows.filter(function (r) { return r.some(function (v) { return String(v).trim() !== ''; }); });
        });
      });
  }

  /* ------------------------------------------------------------ import */
  var IMPORT_FIELDS = {
    name: ['student name', 'student', 'name', 'pupil', 'pupil name', 'full name', 'child name', 'learner', 'students name', 'name of student'],
    admissionNo: ['admission no', 'admission number', 'adm no', 'admission', 'reg no', 'registration number', 'student id', 'admission_number'],
    className: ['class', 'class name', 'grade', 'form', 'level', 'current class'],
    parentName: ['parent name', 'parent', 'guardian', 'parent guardian', 'parent or guardian', 'guardian name', 'parents name', 'parent guardian name'],
    parentPhone: ['parent phone', 'phone', 'phone number', 'parent phone number', 'mobile', 'whatsapp', 'whatsapp number', 'guardian phone', 'telephone', 'gsm', 'parents phone'],
    parentEmail: ['parent email', 'email', 'email address', 'guardian email'],
    familyCode: ['family', 'family code', 'family id', 'sibling group'],
    arrears: ['arrears', 'arrears brought forward', 'brought forward', 'carried over', 'previous balance', 'old balance', 'balance b f', 'b f', 'outstanding from last term', 'arrears from last term'],
    discount: ['discount', 'scholarship', 'discount amount'],
    paid: ['amount paid', 'paid', 'paid this term', 'paid so far']
  };
  var TEMPLATE_HEADERS = ['Student name', 'Admission no', 'Class', 'Parent name', 'Parent phone', 'Parent email',
    'Family code', 'Arrears brought forward', 'Discount', 'Amount paid this term'];

  function headerKey(h) { return String(h || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(); }
  /* Second pass for headers like "Arrears from 2025/26" or "Father's WhatsApp no". */
  var HEADER_WORDS = {
    arrears: /\b(arrears|brought forward|carried (over|forward)|b f)\b/,
    parentPhone: /\b(phone|whatsapp|mobile|gsm|tel)\b/,
    parentEmail: /\bemail\b/,
    paid: /\bpaid\b/,
    discount: /\b(discount|scholarship)\b/,
    admissionNo: /\b(admission|adm|reg)\b/
  };
  function mapHeaders(header) {
    var map = {}, used = {};
    header.forEach(function (h, i) {
      var k = headerKey(h);
      Object.keys(IMPORT_FIELDS).forEach(function (f) {
        if (map[f] == null && !used[i] && IMPORT_FIELDS[f].indexOf(k) !== -1) { map[f] = i; used[i] = true; }
      });
    });
    header.forEach(function (h, i) {
      if (used[i]) return;
      var k = headerKey(h);
      Object.keys(HEADER_WORDS).forEach(function (f) {
        if (map[f] == null && !used[i] && HEADER_WORDS[f].test(k)) { map[f] = i; used[i] = true; }
      });
    });
    return map;
  }

  /* rows: array of arrays (first row = headers). existing: current students.
   * -> {students, payments, errors, warnings, newClasses, skipped} */
  function importRows(rows, ctx) {
    ctx = ctx || {};
    var classes = ctx.classes || [], existing = ctx.students || [], today = ctx.today || todayISO();
    var out = { students: [], payments: [], errors: [], warnings: [], newClasses: [], total: 0 };
    if (!rows || rows.length < 2) { out.errors.push({ row: 0, message: 'The file has no rows under the header.' }); return out; }
    var map = mapHeaders(rows[0]);
    if (map.name == null) { out.errors.push({ row: 1, message: 'We could not find a "Student name" column.' }); return out; }
    if (map.className == null) { out.errors.push({ row: 1, message: 'We could not find a "Class" column.' }); return out; }
    var seenAdm = {};
    existing.forEach(function (s) { if (s.admissionNo) seenAdm[String(s.admissionNo).trim().toLowerCase()] = 'existing'; });
    var newClassKeys = {};
    function get(r, f) { return map[f] == null ? '' : String(r[map[f]] == null ? '' : r[map[f]]).trim(); }

    for (var i = 1; i < rows.length; i++) {
      var r = rows[i], line = i + 1;
      if (!r.some(function (v) { return String(v).trim() !== ''; })) continue;
      out.total++;
      var name = get(r, 'name').replace(/\s+/g, ' ');
      var cls = get(r, 'className');
      if (!name) { out.errors.push({ row: line, message: 'Student name is empty.' }); continue; }
      if (!cls) { out.errors.push({ row: line, message: name + ': class is empty.' }); continue; }
      var adm = get(r, 'admissionNo');
      if (adm) {
        var ak = adm.toLowerCase();
        if (seenAdm[ak]) {
          out.errors.push({ row: line, message: name + ': admission no ' + adm + (seenAdm[ak] === 'existing' ? ' is already in your list.' : ' appears twice in this file.') });
          continue;
        }
        seenAdm[ak] = 'file';
      }
      var arrears = parseAmount(get(r, 'arrears'));
      var discount = parseAmount(get(r, 'discount'));
      var paid = parseAmount(get(r, 'paid'));
      if (isNaN(arrears) || isNaN(discount) || isNaN(paid)) {
        out.errors.push({ row: line, message: name + ': an amount is not a number we can read.' });
        continue;
      }
      var known = findClass(classes, cls);
      if (!known) {
        var ck = classKey(cls);
        if (!newClassKeys[ck]) { newClassKeys[ck] = true; out.newClasses.push(cls); }
      }
      var rawPhone = get(r, 'parentPhone');
      var phone = normalisePhone(rawPhone);
      if (!rawPhone) out.warnings.push({ row: line, message: name + ': no parent phone, so WhatsApp reminders will not work.' });
      else if (!phone) out.warnings.push({ row: line, message: name + ': phone "' + rawPhone + '" does not look like a Nigerian mobile number.' });
      var id = uid();
      out.students.push({
        id: id, name: name, admissionNo: adm, className: known ? known.name : cls,
        parentName: get(r, 'parentName'), parentPhone: phone || rawPhone, parentEmail: get(r, 'parentEmail'),
        familyCode: get(r, 'familyCode'), arrears: arrears || 0, discount: discount || 0, credit: 0,
        optionalLevyIds: [], promise: null, notes: '', createdAt: new Date().toISOString()
      });
      if (paid) out.payments.push({ id: uid(), studentId: id, amount: paid, date: today, method: 'other', note: 'Paid before using the tracker (imported)' });
    }
    return out;
  }

  /* ------------------------------------------------------------ exports */
  function studentsCSV(state, computed) {
    var rows = [TEMPLATE_HEADERS.concat(['Term fees', 'Expected', 'Paid this term', 'Balance', 'Status', 'Overdue', 'Promise date'])];
    (state.students || []).filter(function (s) { return !s.archived; }).forEach(function (s) {
      var r = computed.rows[s.id];
      rows.push([s.name, s.admissionNo || '', s.className, s.parentName || '', displayPhone(normalisePhone(s.parentPhone)) || s.parentPhone || '',
        s.parentEmail || '', s.familyCode || '', plainAmount(s.arrears), plainAmount(s.discount), '',
        plainAmount(r.termFees), plainAmount(r.expected), plainAmount(r.paid), plainAmount(r.balance), r.status, r.overdue ? 'Yes' : 'No',
        s.promise && s.promise.date ? s.promise.date : '']);
    });
    return toCSV(rows);
  }
  var METHOD_LABEL = { cash: 'Cash', transfer: 'Bank transfer', pos: 'POS', other: 'Other' };
  function paymentsCSV(state) {
    var byId = {};
    (state.students || []).forEach(function (s) { byId[s.id] = s; });
    var terms = {};
    ((state.school && state.school.previousTerms) || []).forEach(function (t) { terms[t.id] = t.label; });
    if (state.school) terms[state.school.termId] = state.school.termLabel;
    var rows = [['Date', 'Receipt no', 'Student name', 'Admission no', 'Class', 'Amount', 'Method', 'Reference', 'Sender name', 'Term', 'Note']];
    (state.payments || []).slice().sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; }).forEach(function (p) {
      var s = byId[p.studentId] || {};
      rows.push([p.date, p.receiptNo || '', s.name || '(deleted student)', s.admissionNo || '', s.className || '', plainAmount(p.amount),
        METHOD_LABEL[p.method] || p.method, p.reference || '', p.senderName || '', terms[p.termId] || '', p.note || '']);
    });
    return toCSV(rows);
  }

  /* The file a bursar can upload, unchanged, in Waterline Collections (school
   * upload columns in backend/app/collections/segments.py). Only ticked,
   * owing students with a usable phone go in; the rest are reported back. */
  var HANDOFF_HEADERS = ['debtor_name', 'phone', 'email', 'description', 'admission_number', 'dependant_first_name', 'amount_owed', 'due_date'];
  function handoffRows(state, computed, ids) {
    var school = state.school || {};
    var desc = ('School fees' + (school.termLabel ? ' – ' + school.termLabel : '')).slice(0, 300);
    var rows = [HANDOFF_HEADERS], skipped = [], total = 0, count = 0;
    (state.students || []).forEach(function (s) {
      if (ids.indexOf(s.id) === -1) return;
      var r = computed.rows[s.id];
      if (!r || r.balance <= 0) { skipped.push({ student: s, reason: 'nothing owed' }); return; }
      var phone = normalisePhone(s.parentPhone);
      if (!phone) { skipped.push({ student: s, reason: 'no usable parent phone' }); return; }
      if (phone.slice(0, 3) !== '234') { skipped.push({ student: s, reason: 'not a Nigerian mobile number' }); return; }
      if (!s.parentName) { skipped.push({ student: s, reason: 'no parent name' }); return; }
      var desc2 = r.arrears > 0 && r.termFees > 0 ? desc + ' (includes ' + formatNaira(r.arrears) + ' from earlier terms)' : desc;
      var email = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(s.parentEmail || '').trim()) ? String(s.parentEmail).trim() : '';
      rows.push([s.parentName.trim().slice(0, 160), '+' + phone, email, desc2.slice(0, 300), (s.admissionNo || '').slice(0, 60),
        firstName(s.name).slice(0, 40), plainAmount(r.balance), ddmmyyyy(school.dueDate)]);
      total += r.balance; count++;
    });
    return { rows: rows, skipped: skipped, total: total, count: count };
  }
  /* Message to Waterline: counts and totals only, never parents' or children's details. */
  function handoffMessage(school, count, total) {
    return 'Hello Waterline Collections, I use the free School Fee Tracker at ' + (school.name || 'our school') + '. ' +
      'We have ' + count + ' overdue ' + (count === 1 ? 'account' : 'accounts') + ' totalling ' + formatNaira(total) +
      ' and would like help recovering them. I have the upload file ready.';
  }

  /* ------------------------------------------------------------ backup */
  function makeBackup(state, now) {
    return {
      app: BACKUP_APP, version: BACKUP_VERSION, exportedAt: (now || new Date()).toISOString(),
      school: state.school || {}, classes: state.classes || [], levies: state.levies || [],
      students: state.students || [], payments: state.payments || []
    };
  }
  function validateBackup(obj) {
    if (!obj || typeof obj !== 'object') return { ok: false, error: 'This file is not a fee tracker backup.' };
    if (obj.app !== BACKUP_APP) return { ok: false, error: 'This file is not a Waterline fee tracker backup.' };
    if (typeof obj.version !== 'number' || obj.version > BACKUP_VERSION) return { ok: false, error: 'This backup was made by a newer version. Reload the page and try again.' };
    var lists = ['classes', 'levies', 'students', 'payments'];
    for (var i = 0; i < lists.length; i++) {
      if (!Array.isArray(obj[lists[i]])) return { ok: false, error: 'The backup is missing its ' + lists[i] + ' list.' };
    }
    var ids = {};
    for (var j = 0; j < obj.students.length; j++) {
      var s = obj.students[j];
      if (!s || typeof s.id !== 'string' || typeof s.name !== 'string') return { ok: false, error: 'A student in the backup has no id or name.' };
      ids[s.id] = true;
    }
    for (var k = 0; k < obj.payments.length; k++) {
      var p = obj.payments[k];
      if (!p || typeof p.id !== 'string' || !Number.isInteger(p.amount) || p.amount <= 0) return { ok: false, error: 'A payment in the backup has a bad amount.' };
    }
    return {
      ok: true,
      data: { school: obj.school || {}, classes: obj.classes, levies: obj.levies, students: obj.students, payments: obj.payments },
      summary: { students: obj.students.length, payments: obj.payments.length, exportedAt: obj.exportedAt || '' }
    };
  }

  /* ------------------------------------------------------------ receipts */
  function receiptNo(prefix, n) {
    return (prefix || 'RCT') + '-' + String(n).padStart(5, '0');
  }
  /* Short code printed on a clearance pass so a copied pass can be checked
   * against the tracker (same student + term + balance cleared -> same code). */
  function clearanceCode(studentId, termId) {
    var h = 0x811c9dc5, s = String(studentId) + '|' + String(termId);
    for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    var alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789', out = '';
    for (var j = 0; j < 6; j++) { out += alphabet[h % 32]; h = Math.floor(h / 32); }
    return out;
  }

  return {
    uid: uid, todayISO: todayISO, isISODate: isISODate, formatDate: formatDate, ddmmyyyy: ddmmyyyy, parseDate: parseDate,
    parseAmount: parseAmount, formatNaira: formatNaira, plainAmount: plainAmount, amountInWords: amountInWords, numberToWords: numberToWords,
    normalisePhone: normalisePhone, displayPhone: displayPhone,
    DEFAULT_CLASSES: DEFAULT_CLASSES, GROUPS: GROUPS, classKey: classKey, classGroup: classGroup, defaultClasses: defaultClasses,
    findClass: findClass, levyApplies: levyApplies, familyKey: familyKey,
    computeAll: computeAll, classBreakdown: classBreakdown, promiseState: promiseState, startNewTerm: startNewTerm,
    firstName: firstName, reminderText: reminderText, waLink: waLink,
    parseCSV: parseCSV, toCSV: toCSV, csvCell: csvCell, readXlsx: readXlsx, unzip: unzip,
    IMPORT_FIELDS: IMPORT_FIELDS, TEMPLATE_HEADERS: TEMPLATE_HEADERS, mapHeaders: mapHeaders, importRows: importRows,
    studentsCSV: studentsCSV, paymentsCSV: paymentsCSV, METHOD_LABEL: METHOD_LABEL,
    HANDOFF_HEADERS: HANDOFF_HEADERS, handoffRows: handoffRows, handoffMessage: handoffMessage,
    BACKUP_APP: BACKUP_APP, BACKUP_VERSION: BACKUP_VERSION, makeBackup: makeBackup, validateBackup: validateBackup,
    receiptNo: receiptNo, clearanceCode: clearanceCode
  };
});
