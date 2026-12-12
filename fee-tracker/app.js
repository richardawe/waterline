/* Waterline School Fee Tracker: the page.
 *
 * Everything is held in memory (S), saved on this computer through FeeDB on
 * each change, and summarised by FeeLogic.computeAll. Nothing is sent to a
 * server: the only ways data leaves the computer are files the bursar
 * downloads or saves, and wa.me links the bursar opens.
 *
 * The same file runs on waterline.ng/fee-tracker/ and inside the downloaded
 * single-file copy (Waterline-School-Fee-Tracker.html, opened as file://).
 * In the copy, links to the website point at https://waterline.ng and the
 * download / install buttons are hidden.
 */
(function () {
  'use strict';
  var L = window.FeeLogic, DB = window.FeeDB;
  var WATERLINE_WA = '2349113104482';
  var LOCAL = location.protocol === 'file:';            // the downloaded offline copy
  var SITE = LOCAL ? 'https://waterline.ng' : '';         // links to the website (plain links, never fetched)
  var OFFLINE_FILE = 'Waterline-School-Fee-Tracker.html';
  var STARTER_PACK = 'Waterline-School-Fee-Tracker-Starter-Pack.zip';
  // Save to a real file (Chrome and Edge only). The handle lasts while the page is open.
  var CAN_SAVE_FILE = typeof window.showSaveFilePicker === 'function' && typeof window.showOpenFilePicker === 'function';
  var fileHandle = null, fileSaveTimer = null;
  if (LOCAL) document.documentElement.classList.add('ft-local');
  var S = { school: {}, classes: [], levies: [], students: [], payments: [], meta: {} };
  var C = { rows: {}, totals: { counts: {} } };
  var today = L.todayISO();
  var tab = 'overview';
  var F = { cls: '', status: '', q: '', payQ: '', payMethod: '', payTerm: '', defCls: '', defQ: '', defSort: 'balance' };
  var ticked = {};
  var bc = null;
  try { if ('BroadcastChannel' in window) bc = new BroadcastChannel('wl-fee-tracker'); } catch (e) { bc = null; }

  /* ------------------------------------------------------------ helpers */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  var N = L.formatNaira;
  function money(kobo) { return kobo ? L.plainAmount(kobo) : ''; }
  var toastTimer;
  function toast(msg) {
    var el = $('#ft-toast');
    if (!el) { el = document.createElement('div'); el.id = 'ft-toast'; el.className = 'toast'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
    el.textContent = msg; el.classList.remove('hidden');
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { el.classList.add('hidden'); }, 3500);
  }
  function fail(e) { console.error(e); toast('Could not save on this computer. ' + ((e && e.message) || '')); }
  function byName(a, b) { return String(a.name || '').localeCompare(String(b.name || '')); }
  function student(id) { for (var i = 0; i < S.students.length; i++) if (S.students[i].id === id) return S.students[i]; return null; }
  function payment(id) { for (var i = 0; i < S.payments.length; i++) if (S.payments[i].id === id) return S.payments[i]; return null; }
  function active() { return S.students.filter(function (s) { return !s.archived; }); }
  function slug(s) { return String(s || 'school').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'school'; }
  function download(name, text, type) {
    var blob = new Blob([text], { type: type || 'text/csv;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  function pill(text, cls) { return '<span class="pill ' + (cls || '') + '">' + esc(text) + '</span>'; }
  var STATUS_CLS = { 'Paid': 'green', 'Part-paid': 'blue', 'Unpaid': 'amber' };
  var PROMISE_PILL = { broken: ['Promise broken', 'red'], due: ['Promise due today', 'amber'], pending: ['Promised', 'blue'], kept: ['Promise kept', 'green'] };
  function statusPills(r) {
    var out = pill(r.status, STATUS_CLS[r.status]);
    if (r.overdue) out += pill('Overdue', 'red');
    return out;
  }
  function promisePill(r, s) {
    var p = PROMISE_PILL[r.promise];
    if (!p) return '';
    return pill(p[0] + (s.promise && r.promise !== 'kept' ? ' · ' + L.formatDate(s.promise.date) : ''), p[1]);
  }
  function classOptions(selected, withAll) {
    var names = S.classes.map(function (c) { return c.name; });
    active().forEach(function (s) { if (s.className && !L.findClass(S.classes, s.className) && names.indexOf(s.className) === -1) names.push(s.className); });
    return (withAll ? '<option value="">All classes</option>' : '') + names.map(function (n) {
      return '<option' + (n === selected ? ' selected' : '') + '>' + esc(n) + '</option>';
    }).join('');
  }
  function inClass(s, cls) {
    if (!cls) return true;
    return L.classKey(s.className) === L.classKey(cls);
  }
  function matches(s, q) {
    if (!q) return true;
    q = q.toLowerCase();
    return [s.name, s.admissionNo, s.parentName, s.parentPhone, s.className].some(function (v) { return String(v || '').toLowerCase().indexOf(q) !== -1; });
  }
  function sumRows(list) {
    var t = { expected: 0, collected: 0, outstanding: 0, defaulters: 0, defaultersOwe: 0, students: list.length, counts: { 'Paid': 0, 'Part-paid': 0, 'Unpaid': 0, 'Overdue': 0 } };
    list.forEach(function (s) {
      var r = C.rows[s.id]; if (!r) return;
      t.expected += r.expected; t.collected += r.paid; t.outstanding += Math.max(0, r.balance);
      t.counts[r.status]++;
      if (r.overdue) { t.defaulters++; t.defaultersOwe += r.balance; t.counts.Overdue++; }
    });
    return t;
  }

  /* ------------------------------------------------------------ saving */
  function recompute() { today = L.todayISO(); C = L.computeAll(S, today); }
  function changed() { recompute(); render(); if (bc) bc.postMessage('changed'); queueFileSave(); }
  function saveKV(keys) {
    return DB.write(keys.map(function (k) { return { store: 'kv', key: k, put: S[k] }; }));
  }
  function saveStudents(list) { return DB.write(list.map(function (s) { return { store: 'students', put: s }; })); }

  function load() {
    return DB.loadAll().then(function (d) {
      S.school = d.kv.school || null;
      S.classes = d.kv.classes || null;
      S.levies = d.kv.levies || [];
      S.meta = d.kv.meta || {};
      S.students = d.students || [];
      S.payments = d.payments || [];
      var first = false;
      if (!S.school) { first = true; S.school = { termId: L.uid(), termLabel: '', dueDate: '', siblingDiscountPercent: 0, receiptPrefix: 'RCT', nextReceipt: 1, bank: {} }; }
      if (!S.classes) { first = true; S.classes = L.defaultClasses(); }
      S.school.bank = S.school.bank || {};
      recompute();
      if (first) return saveKV(['school', 'classes', 'levies']).catch(function () {});
    });
  }

  /* ------------------------------------------------------------ banners + status */
  function renderStatus() {
    var el = $('#ft-status');
    if (!el) return;
    if (DB.isMemoryOnly()) { el.textContent = 'Not saving: private window'; el.className = 'ft-status off'; return; }
    el.textContent = navigator.onLine ? 'Saved on this computer' : 'Offline · still saving on this computer';
    el.className = 'ft-status' + (navigator.onLine ? '' : ' off');
  }
  function renderBanners() {
    var out = [];
    if (DB.isMemoryOnly()) out.push('<div class="banner bad">This browser is not letting the tracker save (often a private or incognito window). Anything you enter will be lost when you close the tab. Open the page in a normal window.</div>');
    var n = active().length;
    if (n && tab !== 'help') {
      var last = S.meta.lastBackupAt;
      var days = last ? Math.floor((Date.now() - new Date(last).getTime()) / 86400000) : null;
      if (days == null || days >= 7) {
        out.push('<div class="banner warn">' + (days == null ? 'You have not downloaded a backup yet.' : 'Your last backup was ' + days + ' days ago.') +
          ' Your records live only in this browser. <button class="btn sm ghost" data-act="backup">Download backup</button></div>');
      }
      var noFee = S.classes.filter(function (c) { return !c.fee && active().some(function (s) { return inClass(s, c.name); }); }).map(function (c) { return c.name; });
      var unknown = [];
      active().forEach(function (s) { if (!L.findClass(S.classes, s.className) && unknown.indexOf(s.className) === -1) unknown.push(s.className); });
      if (noFee.length || unknown.length) {
        out.push('<div class="banner info">' + (noFee.length ? 'No fee set yet for ' + esc(noFee.join(', ')) + '. ' : '') +
          (unknown.length ? 'Not in your fee schedule: ' + esc(unknown.join(', ')) + '. ' : '') +
          '<a href="#setup">Set fees in Setup</a></div>');
      }
    }
    $('#ft-banners').innerHTML = out.join('');
  }

  /* ------------------------------------------------------------ tabs */
  var TABS = ['overview', 'students', 'payments', 'defaulters', 'setup', 'help'];
  function setTab(t, focus) {
    if (TABS.indexOf(t) === -1) t = 'overview';
    tab = t;
    $$('.subnav a').forEach(function (a) {
      var on = a.dataset.tab === t;
      a.classList.toggle('on', on); a.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on && a.parentNode.scrollWidth > a.parentNode.clientWidth) a.parentNode.scrollLeft = a.offsetLeft - 16;
    });
    TABS.forEach(function (k) { $('#panel-' + k).hidden = k !== t; });
    $('.menu').classList.remove('open');
    render();
    if (focus) window.scrollTo(0, 0);
  }
  function go(t) { if (location.hash === '#' + t) setTab(t, true); else location.hash = t; }
  function render() {
    renderStatus(); renderBanners();
    var setupDone = !!S.school.name;
    $('#intro').classList.toggle('hidden', !(tab === 'help' || !setupDone || !active().length));
    if (tab === 'overview') renderOverview();
    else if (tab === 'students') renderStudents();
    else if (tab === 'payments') renderPayments();
    else if (tab === 'defaulters') renderDefaulters();
    else if (tab === 'setup') renderSetup();
  }

  /* ------------------------------------------------------------ overview */
  function renderOverview() {
    var el = $('#panel-overview');
    if (!S.school.name || !active().length) {
      el.innerHTML = '<div class="card"><h2>Get started in three steps</h2><ol class="ft-steps">' +
        '<li' + (S.school.name ? ' class="muted"' : '') + '><b>Add your school details</b>, bank account and this term&#39;s fees by class. <a href="#setup">Open Setup</a></li>' +
        '<li><b>Add your students</b>, by typing them in or importing your Excel or CSV list. Include arrears from past terms.</li>' +
        '<li><b>Record payments</b> as they come in, and print receipts.</li></ol>' +
        '<div class="row-btns"><a class="btn" href="#setup">' + (S.school.name ? 'Check your fees' : 'Set up your school') + '</a>' +
        '<button class="btn ghost" data-act="add-student">Add a student</button><button class="btn ghost" data-act="import">Import from Excel or CSV</button>' +
        '<button class="btn ghost" data-act="restore-pick">Restore a backup</button></div></div>';
      return;
    }
    var list = active().filter(function (s) { return inClass(s, F.cls); });
    var t = sumRows(list);
    var pct = t.expected ? Math.min(100, Math.round(t.collected * 100 / t.expected)) : 0;
    var rows = L.classBreakdown({ classes: S.classes, students: active() }, C);
    el.innerHTML =
      '<div class="ft-head"><div><h2>' + esc(S.school.termLabel || 'This term') + '</h2><div class="muted small">' + esc(S.school.name) +
        (S.school.dueDate ? ' · fees due ' + esc(L.formatDate(S.school.dueDate)) : ' · <a href="#setup">set a due date</a>') + '</div></div>' +
        '<label class="sr" for="ov-cls">Class</label><select id="ov-cls" data-filter="cls" style="width:auto">' + classOptions(F.cls, true) + '</select></div>' +
      '<div class="stats">' +
        '<div class="stat"><b>' + N(t.expected) + '</b><span>Expected</span><span class="sub">' + t.students + ' students, including arrears</span></div>' +
        '<div class="stat green"><b>' + N(t.collected) + '</b><span>Collected</span><span class="sub">' + pct + '% of expected</span></div>' +
        '<div class="stat"><b>' + N(t.outstanding) + '</b><span>Outstanding</span><span class="sub">' + (t.counts.Unpaid + t.counts['Part-paid']) + ' students still owe</span></div>' +
        '<div class="stat red"><b>' + t.defaulters + '</b><span>Defaulters</span><span class="sub">' + N(t.defaultersOwe) + ' overdue</span></div>' +
      '</div>' +
      '<div class="tank" style="--level:' + pct + '%" role="img" aria-label="' + pct + '% of expected fees collected"><span class="tank-label">Collected so far</span><span class="tank-value">' + pct + '%</span><div class="water"></div></div>' +
      '<div class="chips">' + ['Paid', 'Part-paid', 'Unpaid', 'Overdue'].map(function (k) {
        return '<button class="chip" data-act="show-status" data-status="' + k + '">' + k + ' ' + pill(t.counts[k], k === 'Overdue' ? 'red' : STATUS_CLS[k]) + '</button>';
      }).join('') + '</div>' +
      '<div class="card"><h3>By class</h3><div class="table-wrap"><table class="cards"><thead><tr><th>Class</th><th class="num">Students</th><th class="num">Expected</th><th class="num">Collected</th><th class="num">Outstanding</th><th class="num">Defaulters</th></tr></thead><tbody>' +
      rows.filter(function (g) { return !F.cls || L.classKey(g.name) === L.classKey(F.cls); }).map(function (g) {
        return '<tr class="clickable" data-act="show-class" data-cls="' + esc(g.name) + '"><td class="first">' + esc(g.name) + '</td><td class="num" data-label="Students">' + g.students +
          '</td><td class="num" data-label="Expected">' + N(g.expected) + '</td><td class="num" data-label="Collected">' + N(g.collected) +
          '</td><td class="num" data-label="Outstanding">' + N(g.outstanding) + '</td><td class="num" data-label="Defaulters">' + (g.defaulters ? pill(g.defaulters, 'red') : '0') + '</td></tr>';
      }).join('') +
      (F.cls ? '' : '<tr class="ft-total"><td class="first">All classes</td><td class="num" data-label="Students">' + t.students + '</td><td class="num" data-label="Expected">' + N(t.expected) +
        '</td><td class="num" data-label="Collected">' + N(t.collected) + '</td><td class="num" data-label="Outstanding">' + N(t.outstanding) + '</td><td class="num" data-label="Defaulters">' + t.defaulters + '</td></tr>') +
      '</tbody></table></div></div>';
  }

  /* ------------------------------------------------------------ students */
  function renderStudents() {
    var el = $('#panel-students');
    var list = active().filter(function (s) {
      var r = C.rows[s.id];
      if (!inClass(s, F.cls) || !matches(s, F.q)) return false;
      if (F.status === 'Overdue') return r.overdue;
      return !F.status || r.status === F.status;
    }).sort(function (a, b) {
      var ia = S.classes.indexOf(L.findClass(S.classes, a.className)), ib = S.classes.indexOf(L.findClass(S.classes, b.className));
      if (ia === -1) ia = 1e6; if (ib === -1) ib = 1e6;
      return ia - ib || byName(a, b);
    });
    var shown = list.slice(0, 500);
    el.innerHTML =
      '<div class="ft-head"><h2>Students <span class="muted small">(' + list.length + ')</span></h2><div class="row-btns">' +
        '<button class="btn" data-act="add-student">Add student</button><button class="btn ghost" data-act="import">Import Excel or CSV</button></div></div>' +
      '<div class="ft-tools"><label class="sr" for="st-q">Search</label><input type="search" id="st-q" data-filter="q" placeholder="Search name, admission no, parent or phone" value="' + esc(F.q) + '">' +
        '<label class="sr" for="st-cls">Class</label><select id="st-cls" data-filter="cls">' + classOptions(F.cls, true) + '</select>' +
        '<label class="sr" for="st-status">Status</label><select id="st-status" data-filter="status">' + ['', 'Paid', 'Part-paid', 'Unpaid', 'Overdue'].map(function (k) {
          return '<option value="' + k + '"' + (F.status === k ? ' selected' : '') + '>' + (k || 'All statuses') + '</option>';
        }).join('') + '</select></div>' +
      (list.length ? '<div class="card" style="padding:6px 12px"><div class="table-wrap"><table class="cards"><thead><tr><th>Student</th><th>Class</th><th class="num">Expected</th><th class="num">Paid</th><th class="num">Balance</th><th>Status</th><th></th></tr></thead><tbody>' +
        shown.map(function (s) {
          var r = C.rows[s.id];
          return '<tr class="clickable" data-act="open-student" data-id="' + s.id + '"><td class="first">' + esc(s.name) +
            '<span class="sub">' + esc([s.admissionNo, s.parentName].filter(Boolean).join(' · ')) + '</span></td>' +
            '<td data-label="Class">' + esc(s.className) + '</td><td class="num" data-label="Expected">' + N(r.expected) + '</td><td class="num" data-label="Paid">' + N(r.paid) +
            '</td><td class="num" data-label="Balance"><b>' + N(r.balance) + '</b></td><td data-label="Status">' + statusPills(r) + '</td>' +
            '<td class="acts"><button class="btn sm" data-act="pay" data-id="' + s.id + '">Payment</button></td></tr>';
        }).join('') + '</tbody></table></div>' +
        (list.length > shown.length ? '<p class="small muted">Showing the first ' + shown.length + '. Search or pick a class to narrow the list.</p>' : '') + '</div>'
        : '<div class="card empty">' + (active().length ? 'No students match.' : 'No students yet.<br><button class="btn" data-act="add-student">Add a student</button> <button class="btn ghost" data-act="import">Import from Excel or CSV</button>') + '</div>');
  }

  function openStudent(id) {
    var s = student(id); if (!s) return;
    var r = C.rows[s.id];
    var lines = '<tr><td>Tuition (' + esc(s.className) + (r.knownClass ? '' : ', not in your fee schedule') + ')</td><td>' + N(r.tuition) + '</td></tr>' +
      r.levies.map(function (l) { return '<tr><td>' + esc(l.name) + '</td><td>' + N(l.amount) + '</td></tr>'; }).join('') +
      (r.siblingDiscount ? '<tr><td>Sibling discount</td><td>-' + N(r.siblingDiscount) + '</td></tr>' : '') +
      (r.discount ? '<tr><td>Discount or scholarship</td><td>-' + N(r.discount) + '</td></tr>' : '') +
      (r.arrears ? '<tr><td>Arrears from earlier terms</td><td>' + N(r.arrears) + '</td></tr>' : '') +
      (r.credit ? '<tr><td>Credit from last term</td><td>-' + N(r.credit) + '</td></tr>' : '') +
      '<tr class="t"><td>Expected this term</td><td>' + N(r.expected) + '</td></tr><tr><td>Paid this term</td><td>' + N(r.paid) + '</td></tr>' +
      '<tr class="t"><td>Balance</td><td>' + N(r.balance) + '</td></tr>';
    var phone = L.normalisePhone(s.parentPhone);
    var pays = r.payments.slice().sort(function (a, b) { return a.date < b.date ? 1 : -1; });
    var html = '<h2 id="dlg-title">' + esc(s.name) + '</h2>' +
      '<p class="muted small">' + esc([s.className, s.admissionNo, s.parentName, phone ? L.displayPhone(phone) : s.parentPhone].filter(Boolean).join(' · ')) + '</p>' +
      '<p>' + statusPills(r) + ' ' + promisePill(r, s) + '</p>' +
      '<table class="breakdown">' + lines + '</table>' +
      '<div class="row-btns"><button class="btn" data-act="pay" data-id="' + s.id + '">Record payment</button>' +
        (r.balance > 0 && phone ? '<button class="btn wa" data-act="remind" data-id="' + s.id + '">WhatsApp reminder</button>' : '') +
        '<button class="btn ghost" data-act="clearance" data-id="' + s.id + '">Exam clearance pass</button>' +
        '<button class="btn ghost" data-act="edit-student" data-id="' + s.id + '">Edit details</button></div>' +
      (s.lastReminder ? '<p class="small muted" style="margin-top:8px">Last WhatsApp reminder opened ' + esc(L.formatDate(s.lastReminder)) + '.</p>' : '') +
      (r.balance > 0 || s.promise ? '<div class="ft-sec"><h3>Promise to pay</h3>' +
        (s.promise ? '<p>' + promisePill(r, s) + (s.promise.amount ? ' ' + N(s.promise.amount) : '') + ' by ' + esc(L.formatDate(s.promise.date)) +
          (s.promise.note ? '<br><span class="small muted">' + esc(s.promise.note) + '</span>' : '') + '</p>' : '<p class="small muted">No promise recorded.</p>') +
        '<button class="btn ghost sm" data-act="promise" data-id="' + s.id + '">' + (s.promise ? 'Change promise' : 'Record a promise') + '</button></div>' : '') +
      '<div class="ft-sec"><h3>Payments this term</h3>' + (pays.length ? '<table><tbody>' + pays.map(function (p) {
        return '<tr><td>' + esc(L.formatDate(p.date)) + '<span class="sub">' + esc([L.METHOD_LABEL[p.method] || p.method, p.reference, p.senderName].filter(Boolean).join(' · ')) + '</span></td>' +
          '<td class="num">' + N(p.amount) + '<span class="sub">' + esc(p.receiptNo || '') + '</span></td>' +
          '<td class="acts"><button class="btn ghost sm" data-act="receipt" data-id="' + p.id + '">Receipt</button><button class="btn ghost sm" data-act="del-payment" data-id="' + p.id + '" aria-label="Delete payment">Delete</button></td></tr>';
      }).join('') + '</tbody></table>' : '<p class="small muted">None yet.</p>') + '</div>' +
      (s.notes ? '<div class="ft-sec"><h3>Notes</h3><p class="msg">' + esc(s.notes) + '</p></div>' : '');
    openDialog(html);
  }

  function studentForm(id) {
    var s = id ? student(id) : { className: F.cls || (S.classes[0] && S.classes[0].name) || '', optionalLevyIds: [] };
    var optional = S.levies.filter(function (l) { return l.optional; });
    var html = '<h2 id="dlg-title">' + (id ? 'Edit student' : 'Add a student') + '</h2><form id="st-form" novalidate>' +
      '<div class="grid2"><div class="field"><label for="f-name">Student name</label><input type="text" id="f-name" name="name" required value="' + esc(s.name) + '" autocomplete="off"></div>' +
      '<div class="field"><label for="f-adm">Admission no</label><input type="text" id="f-adm" name="admissionNo" value="' + esc(s.admissionNo) + '" autocomplete="off"></div></div>' +
      '<div class="grid2"><div class="field"><label for="f-cls">Class</label><select id="f-cls" name="className">' + classOptions(s.className) + '</select></div>' +
      '<div class="field"><label for="f-fam">Family code</label><input type="text" id="f-fam" name="familyCode" value="' + esc(s.familyCode) + '"><div class="hint">Optional. Brothers and sisters with the same parent phone are linked anyway.</div></div></div>' +
      '<div class="grid2"><div class="field"><label for="f-pn">Parent or guardian name</label><input type="text" id="f-pn" name="parentName" value="' + esc(s.parentName) + '"></div>' +
      '<div class="field"><label for="f-pp">Parent phone (WhatsApp)</label><input type="tel" id="f-pp" name="parentPhone" value="' + esc(s.parentPhone ? (L.displayPhone(L.normalisePhone(s.parentPhone)) || s.parentPhone) : '') + '" placeholder="0803 123 4567"></div></div>' +
      '<div class="field"><label for="f-pe">Parent email</label><input type="email" id="f-pe" name="parentEmail" value="' + esc(s.parentEmail) + '"></div>' +
      '<div class="grid2"><div class="field"><label for="f-arr">Arrears from earlier terms (₦)</label><input type="text" inputmode="decimal" id="f-arr" name="arrears" value="' + money(s.arrears) + '" placeholder="0"></div>' +
      '<div class="field"><label for="f-disc">Discount or scholarship each term (₦)</label><input type="text" inputmode="decimal" id="f-disc" name="discount" value="' + money(s.discount) + '" placeholder="0"></div></div>' +
      (optional.length ? '<fieldset class="field" style="border:0;padding:0;margin:0 0 14px"><legend style="font-weight:600;font-size:.9rem;margin-bottom:6px">Optional levies</legend>' + optional.map(function (l) {
        return '<label class="check"><input type="checkbox" name="levy" value="' + esc(l.id) + '"' + ((s.optionalLevyIds || []).indexOf(l.id) !== -1 ? ' checked' : '') + '>' + esc(l.name) + ' (' + N(l.amount) + ')</label>';
      }).join('') + '</fieldset>' : '') +
      '<div class="field"><label for="f-notes">Notes</label><textarea id="f-notes" name="notes" rows="2">' + esc(s.notes) + '</textarea></div>' +
      '<div id="f-err" class="err" role="alert"></div>' +
      '<div class="row-btns"><button class="btn" type="submit">' + (id ? 'Save changes' : 'Add student') + '</button>' +
      (id ? '<button class="btn ghost" type="button" data-act="del-student" data-id="' + id + '">Delete student</button>' : '<button class="btn ghost" type="submit" data-another="1">Add and add another</button>') +
      '</div></form>';
    openDialog(html);
    $('#f-name').focus();
    $('#st-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var f = e.target, another = e.submitter && e.submitter.dataset.another;
      var name = f.name.value.trim().replace(/\s+/g, ' ');
      var arrears = L.parseAmount(f.arrears.value), discount = L.parseAmount(f.discount.value);
      var rawPhone = f.parentPhone.value.trim(), phone = L.normalisePhone(rawPhone);
      var err = !name ? 'Enter the student’s name.' : isNaN(arrears) ? 'Arrears must be an amount, like 25000.' :
        isNaN(discount) ? 'Discount must be an amount, like 10000.' : rawPhone && !phone ? 'That phone number does not look right. Use a format like 0803 123 4567.' : '';
      var adm = f.admissionNo.value.trim();
      if (!err && adm && S.students.some(function (o) { return o.id !== id && String(o.admissionNo || '').toLowerCase() === adm.toLowerCase(); })) err = 'Another student already has admission no ' + adm + '.';
      if (err) { $('#f-err').textContent = err; return; }
      var rec = Object.assign({}, id ? student(id) : { id: L.uid(), createdAt: new Date().toISOString(), promise: null }, {
        name: name, admissionNo: adm, className: f.className.value, familyCode: f.familyCode.value.trim(),
        parentName: f.parentName.value.trim(), parentPhone: phone, parentEmail: f.parentEmail.value.trim(),
        arrears: arrears || 0, discount: discount || 0, notes: f.notes.value.trim(),
        optionalLevyIds: $$('input[name=levy]:checked', f).map(function (c) { return c.value; })
      });
      saveStudents([rec]).then(function () {
        if (id) S.students = S.students.map(function (o) { return o.id === id ? rec : o; }); else S.students.push(rec);
        changed();
        toast(id ? 'Saved' : name + ' added');
        if (S.students.length === 1) DB.persist();
        if (another) studentForm(null); else if (id) openStudent(id); else closeDialog();
      }, fail);
    });
  }

  function deleteStudent(id) {
    var s = student(id), n = S.payments.filter(function (p) { return p.studentId === id; }).length;
    if (!confirm('Delete ' + s.name + (n ? ' and their ' + n + ' payment record' + (n > 1 ? 's' : '') : '') + '? This cannot be undone unless you restore a backup.')) return;
    var ops = [{ store: 'students', del: id }].concat(S.payments.filter(function (p) { return p.studentId === id; }).map(function (p) { return { store: 'payments', del: p.id }; }));
    DB.write(ops).then(function () {
      S.students = S.students.filter(function (o) { return o.id !== id; });
      S.payments = S.payments.filter(function (p) { return p.studentId !== id; });
      closeDialog(); changed(); toast('Student deleted');
    }, fail);
  }

  /* ------------------------------------------------------------ payments */
  function paymentForm(studentId) {
    var list = active().slice().sort(byName);
    if (!list.length) { toast('Add a student first'); return; }
    var s = studentId ? student(studentId) : null, r = s ? C.rows[s.id] : null;
    var html = '<h2 id="dlg-title">Record a payment</h2><form id="pay-form" novalidate>' +
      (s ? '<p><b>' + esc(s.name) + '</b> · ' + esc(s.className) + '<br><span class="muted small">Balance ' + N(r.balance) + '</span></p><input type="hidden" name="studentId" value="' + s.id + '">' :
        '<div class="field"><label for="p-st">Student</label><select id="p-st" name="studentId"><option value="">Choose a student</option>' + list.map(function (o) {
          return '<option value="' + o.id + '">' + esc(o.name + ' · ' + o.className + ' · owes ' + N(C.rows[o.id].balance)) + '</option>';
        }).join('') + '</select></div>') +
      '<div class="grid2"><div class="field"><label for="p-amt">Amount (₦)</label><input type="text" inputmode="decimal" id="p-amt" name="amount" required placeholder="' + (r && r.balance > 0 ? L.plainAmount(r.balance) : '') + '"></div>' +
      '<div class="field"><label for="p-date">Date paid</label><input type="date" id="p-date" name="date" value="' + today + '" max="' + today + '"></div></div>' +
      '<fieldset style="border:0;padding:0;margin:0"><legend class="sr">Method</legend><div class="method">' +
        ['cash', 'transfer', 'pos'].map(function (m, i) { return '<label><input type="radio" name="method" value="' + m + '"' + (i === 1 ? ' checked' : '') + '>' + L.METHOD_LABEL[m] + '</label>'; }).join('') +
      '</div></fieldset>' +
      '<div class="grid2" id="p-ref-row"><div class="field"><label for="p-ref">Reference / session ID</label><input type="text" id="p-ref" name="reference" autocomplete="off"></div>' +
      '<div class="field" id="p-sender-f"><label for="p-sender">Sender name (as on the alert)</label><input type="text" id="p-sender" name="senderName" autocomplete="off"></div></div>' +
      '<div class="field"><label for="p-note">Note</label><input type="text" id="p-note" name="note" autocomplete="off"></div>' +
      '<div id="p-err" class="err" role="alert"></div>' +
      '<div class="row-btns"><button class="btn" type="submit">Save payment</button><button class="btn ghost" type="submit" data-print="1">Save and print receipt</button></div></form>';
    openDialog(html);
    var form = $('#pay-form');
    function methodUI() {
      var m = form.method.value;
      $('#p-ref-row').classList.toggle('hidden', m === 'cash');
      $('#p-sender-f').classList.toggle('hidden', m !== 'transfer');
    }
    $$('input[name=method]', form).forEach(function (i) { i.addEventListener('change', methodUI); });
    methodUI();
    (s ? $('#p-amt') : $('#p-st')).focus();
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var sid = form.studentId.value, amount = L.parseAmount(form.amount.value), date = form.date.value || today, m = form.method.value;
      var err = !sid ? 'Choose the student.' : !amount || isNaN(amount) ? 'Enter the amount paid, like 50000.' : !L.isISODate(date) ? 'Enter the date paid.' : date > today ? 'The date cannot be in the future.' : '';
      if (err) { $('#p-err').textContent = err; return; }
      var bal = C.rows[sid].balance;
      if (amount > Math.max(0, bal) && !confirm('This is more than the balance of ' + N(Math.max(0, bal)) + '. The extra will show as a credit. Save anyway?')) return;
      var p = {
        id: L.uid(), studentId: sid, amount: amount, date: date, method: m, termId: S.school.termId,
        reference: m === 'cash' ? '' : form.reference.value.trim(), senderName: m === 'transfer' ? form.senderName.value.trim() : '',
        note: form.note.value.trim(), receiptNo: L.receiptNo(S.school.receiptPrefix, S.school.nextReceipt || 1), createdAt: new Date().toISOString()
      };
      S.school.nextReceipt = (S.school.nextReceipt || 1) + 1;
      DB.write([{ store: 'payments', put: p }, { store: 'kv', key: 'school', put: S.school }]).then(function () {
        S.payments.push(p); changed();
        toast(N(amount) + ' recorded · ' + p.receiptNo);
        if (e.submitter && e.submitter.dataset.print) printReceipt(p.id);
        openStudent(sid);
      }, function (er) { S.school.nextReceipt--; fail(er); });
    });
  }

  function deletePayment(id) {
    var p = payment(id); if (!p) return;
    if (!confirm('Delete this payment of ' + N(p.amount) + ' (' + (p.receiptNo || '') + ')? Do this only if it was entered by mistake.')) return;
    DB.write([{ store: 'payments', del: id }]).then(function () {
      S.payments = S.payments.filter(function (x) { return x.id !== id; });
      changed(); toast('Payment deleted');
      if ($('#dlg').open && student(p.studentId)) openStudent(p.studentId);
    }, fail);
  }

  function renderPayments() {
    var el = $('#panel-payments');
    var terms = [{ id: S.school.termId, label: (S.school.termLabel || 'This term') }].concat((S.school.previousTerms || []).slice().reverse());
    var termId = F.payTerm || S.school.termId;
    var byId = {}; S.students.forEach(function (s) { byId[s.id] = s; });
    var all = S.payments.filter(function (p) { return p.termId === termId; });
    var list = all.filter(function (p) {
      var s = byId[p.studentId] || {};
      if (F.payMethod && p.method !== F.payMethod) return false;
      if (!F.payQ) return true;
      var q = F.payQ.toLowerCase();
      return [s.name, s.admissionNo, p.reference, p.senderName, p.receiptNo].some(function (v) { return String(v || '').toLowerCase().indexOf(q) !== -1; });
    }).sort(function (a, b) { return (b.date + (b.createdAt || '')).localeCompare(a.date + (a.createdAt || '')); });
    var totals = { cash: 0, transfer: 0, pos: 0, other: 0 }, total = 0;
    all.forEach(function (p) { totals[p.method] = (totals[p.method] || 0) + p.amount; total += p.amount; });
    el.innerHTML =
      '<div class="ft-head"><h2>Payments</h2><div class="row-btns"><button class="btn" data-act="pay">Record payment</button><button class="btn ghost" data-act="csv-payments">Download payments (CSV)</button></div></div>' +
      '<div class="stats"><div class="stat green"><b>' + N(total) + '</b><span>Received' + (termId === S.school.termId ? ' this term' : '') + '</span></div>' +
        '<div class="stat"><b>' + N(totals.cash) + '</b><span>Cash</span></div><div class="stat"><b>' + N(totals.transfer) + '</b><span>Bank transfer</span></div>' +
        '<div class="stat"><b>' + N(totals.pos) + '</b><span>POS</span></div></div>' +
      '<div class="ft-tools"><label class="sr" for="py-q">Search</label><input type="search" id="py-q" data-filter="payQ" placeholder="Search student, reference, sender or receipt no" value="' + esc(F.payQ) + '">' +
        '<label class="sr" for="py-m">Method</label><select id="py-m" data-filter="payMethod"><option value="">All methods</option>' + ['cash', 'transfer', 'pos', 'other'].map(function (m) {
          return '<option value="' + m + '"' + (F.payMethod === m ? ' selected' : '') + '>' + L.METHOD_LABEL[m] + '</option>';
        }).join('') + '</select>' +
        (terms.length > 1 ? '<label class="sr" for="py-t">Term</label><select id="py-t" data-filter="payTerm">' + terms.map(function (t) {
          return '<option value="' + esc(t.id) + '"' + (t.id === termId ? ' selected' : '') + '>' + esc(t.label || 'Earlier term') + '</option>';
        }).join('') + '</select>' : '') + '</div>' +
      (list.length ? '<div class="card" style="padding:6px 12px"><div class="table-wrap"><table class="cards"><thead><tr><th>Date</th><th>Student</th><th class="num">Amount</th><th>Method</th><th></th></tr></thead><tbody>' +
        list.slice(0, 500).map(function (p) {
          var s = byId[p.studentId] || { name: '(deleted student)' };
          return '<tr><td class="first">' + esc(L.formatDate(p.date)) + '<span class="sub">' + esc(p.receiptNo || '') + '</span></td>' +
            '<td data-label="Student">' + esc(s.name) + (s.className ? ' <span class="sub">' + esc(s.className) + '</span>' : '') + '</td>' +
            '<td class="num" data-label="Amount"><b>' + N(p.amount) + '</b></td>' +
            '<td data-label="Method">' + esc(L.METHOD_LABEL[p.method] || p.method) + '<span class="sub">' + esc([p.reference, p.senderName].filter(Boolean).join(' · ')) + '</span></td>' +
            '<td class="acts"><button class="btn ghost sm" data-act="receipt" data-id="' + p.id + '">Receipt</button>' +
            '<button class="btn ghost sm" data-act="del-payment" data-id="' + p.id + '">Delete</button></td></tr>';
        }).join('') + '</tbody></table></div></div>'
        : '<div class="card empty">No payments ' + (all.length ? 'match.' : 'recorded yet.') + '</div>');
  }

  /* ------------------------------------------------------------ defaulters */
  function renderDefaulters() {
    var el = $('#panel-defaulters');
    var list = active().filter(function (s) { return C.rows[s.id].overdue && inClass(s, F.defCls) && matches(s, F.defQ); });
    var sorts = {
      balance: function (a, b) { return C.rows[b.id].balance - C.rows[a.id].balance; },
      promise: function (a, b) {
        var order = { broken: 0, due: 1, pending: 2, '': 3, kept: 4 };
        return (order[C.rows[a.id].promise] - order[C.rows[b.id].promise]) || ((a.promise && a.promise.date) || '9').localeCompare((b.promise && b.promise.date) || '9');
      },
      name: byName
    };
    list.sort(sorts[F.defSort] || sorts.balance);
    Object.keys(ticked).forEach(function (id) { if (!student(id) || !C.rows[id] || !C.rows[id].overdue) delete ticked[id]; });
    var nTicked = Object.keys(ticked).length;
    var owed = list.reduce(function (t, s) { return t + C.rows[s.id].balance; }, 0);
    var broken = list.filter(function (s) { return C.rows[s.id].promise === 'broken'; }).length;
    el.innerHTML =
      '<div class="ft-head"><div><h2>Defaulters <span class="muted small">(' + list.length + ')</span></h2><div class="muted small">' + N(owed) + ' overdue' +
        (broken ? ' · ' + broken + ' broken promise' + (broken > 1 ? 's' : '') : '') + '</div></div></div>' +
      (!S.school.dueDate ? '<div class="banner info">Set the date this term’s fees are due in <a href="#setup">Setup</a>. Until then, only students with unpaid arrears from earlier terms show here.</div>' : '') +
      '<p class="small muted">Students past the due date (' + esc(S.school.dueDate ? L.formatDate(S.school.dueDate) : 'not set') + ') who still owe, and students with unpaid arrears from earlier terms. Reminders open in WhatsApp on this computer or phone, from your own number, so you can read and change them before sending.</p>' +
      '<div class="ft-tools"><label class="sr" for="df-q">Search</label><input type="search" id="df-q" data-filter="defQ" placeholder="Search" value="' + esc(F.defQ) + '">' +
        '<label class="sr" for="df-cls">Class</label><select id="df-cls" data-filter="defCls">' + classOptions(F.defCls, true) + '</select>' +
        '<label class="sr" for="df-sort">Sort</label><select id="df-sort" data-filter="defSort">' + [['balance', 'Largest balance first'], ['promise', 'Broken promises first'], ['name', 'Name']].map(function (o) {
          return '<option value="' + o[0] + '"' + (F.defSort === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
        }).join('') + '</select></div>' +
      (list.length ? '<div class="card" style="padding:6px 12px"><div class="table-wrap"><table class="cards"><thead><tr><th><input type="checkbox" id="df-all" aria-label="Tick all"' + (nTicked && nTicked === list.length ? ' checked' : '') + '></th><th>Student</th><th class="num">Balance</th><th>Promise</th><th></th></tr></thead><tbody>' +
        list.map(function (s) {
          var r = C.rows[s.id], phone = L.normalisePhone(s.parentPhone);
          return '<tr class="' + (r.promise === 'broken' ? 'broken' : '') + '"><td data-label="Tick"><input type="checkbox" data-tick="' + s.id + '"' + (ticked[s.id] ? ' checked' : '') + ' aria-label="Tick ' + esc(s.name) + '"></td>' +
            '<td class="first"><a href="#" data-act="open-student" data-id="' + s.id + '">' + esc(s.name) + '</a><span class="sub">' + esc([s.className, s.parentName, phone ? L.displayPhone(phone) : 'no phone'].filter(Boolean).join(' · ')) + '</span>' +
              (s.lastReminder ? '<span class="sub">Reminder opened ' + esc(L.formatDate(s.lastReminder)) + '</span>' : '') + '</td>' +
            '<td class="num" data-label="Balance"><b>' + N(r.balance) + '</b>' + (r.arrears ? '<span class="sub">incl. ' + N(r.arrears) + ' arrears</span>' : '') + '</td>' +
            '<td data-label="Promise">' + (promisePill(r, s) || '<span class="muted small">None</span>') + '</td>' +
            '<td class="acts">' + (phone ? '<button class="btn wa sm" data-act="remind" data-id="' + s.id + '">WhatsApp</button>' : '') +
              '<button class="btn ghost sm" data-act="promise" data-id="' + s.id + '">Promise</button><button class="btn ghost sm" data-act="pay" data-id="' + s.id + '">Payment</button></td></tr>';
        }).join('') + '</tbody></table></div></div>'
        : '<div class="card empty">' + (active().length ? 'Nobody is overdue. Well done.' : 'No students yet.') + '</div>') +
      '<div class="ft-quiet"><h3>Optional: help with long-overdue balances</h3>' +
        '<p>Tick the parents above you would like Waterline Collections to follow up. We prepare a file with only those accounts; nothing leaves this computer unless you upload it yourself. Waterline Collections sends polite WhatsApp reminders in your school’s name and parents pay straight into your account. ₦0 upfront; 20% only on money collected.</p>' +
        '<div class="row-btns"><button class="btn ghost sm" data-act="handoff"' + (nTicked ? '' : ' disabled') + '>Prepare file for Waterline Collections' + (nTicked ? ' (' + nTicked + ' ticked)' : '') + '</button>' +
        '<a class="btn ghost sm" href="' + SITE + '/collections/schools/" target="_blank" rel="noopener">How it works</a></div></div>';
    var all = $('#df-all');
    if (all) all.addEventListener('change', function () {
      list.forEach(function (s) { if (all.checked) ticked[s.id] = true; else delete ticked[s.id]; });
      renderDefaulters();
    });
  }

  function tickUI() {
    var n = Object.keys(ticked).length, btn = $('#panel-defaulters [data-act=handoff]'), all = $('#df-all');
    var boxes = $$('#panel-defaulters [data-tick]');
    if (btn) { btn.disabled = !n; btn.textContent = 'Prepare file for Waterline Collections' + (n ? ' (' + n + ' ticked)' : ''); }
    if (all) all.checked = boxes.length > 0 && boxes.every(function (b) { return b.checked; });
  }

  function remind(id) {
    var s = student(id), r = C.rows[id];
    var link = L.waLink(s.parentPhone, L.reminderText(S.school, s, r));
    if (!link) { toast('No usable phone number for this parent'); return; }
    if (!S.school.bank || !S.school.bank.accountNumber) {
      if (!confirm('Your bank details are not set up yet, so the reminder will not say where to pay. Open it anyway?')) return;
    }
    window.open(link, '_blank', 'noopener');
    s.lastReminder = today;
    saveStudents([s]).then(function () { render(); }, fail);
  }

  function promiseForm(id) {
    var s = student(id), p = s.promise || {};
    var html = '<h2 id="dlg-title">Promise to pay</h2><p><b>' + esc(s.name) + '</b> · balance ' + N(C.rows[id].balance) + '</p>' +
      '<form id="pr-form" novalidate><div class="grid2"><div class="field"><label for="pr-date">Will pay by</label><input type="date" id="pr-date" name="date" value="' + esc(p.date || '') + '" required></div>' +
      '<div class="field"><label for="pr-amt">Amount promised (₦)</label><input type="text" inputmode="decimal" id="pr-amt" name="amount" value="' + money(p.amount) + '" placeholder="Leave blank for the full balance"></div></div>' +
      '<div class="field"><label for="pr-note">Note</label><input type="text" id="pr-note" name="note" value="' + esc(p.note || '') + '" placeholder="e.g. Called the office, will pay after salary"></div>' +
      '<div id="pr-err" class="err" role="alert"></div>' +
      '<div class="row-btns"><button class="btn" type="submit">Save promise</button>' + (s.promise ? '<button class="btn ghost" type="button" id="pr-clear">Remove promise</button>' : '') + '</div></form>';
    openDialog(html);
    var form = $('#pr-form');
    function save(promise) {
      s.promise = promise;
      saveStudents([s]).then(function () { changed(); toast(promise ? 'Promise saved' : 'Promise removed'); openStudent(id); }, fail);
    }
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var amt = L.parseAmount(form.amount.value);
      if (!L.isISODate(form.date.value)) { $('#pr-err').textContent = 'Choose the date they said they would pay by.'; return; }
      if (form.date.value < today && !(s.promise && s.promise.date === form.date.value)) { $('#pr-err').textContent = 'Choose today or a later date.'; return; }
      if (isNaN(amt)) { $('#pr-err').textContent = 'Amount must be a number, like 50000.'; return; }
      save({ date: form.date.value, amount: amt || null, note: form.note.value.trim(), madeOn: (s.promise && s.promise.date === form.date.value && s.promise.madeOn) || today });
    });
    if ($('#pr-clear')) $('#pr-clear').addEventListener('click', function () { save(null); });
  }

  function handoff() {
    var ids = Object.keys(ticked);
    var h = L.handoffRows(S, C, ids);
    var msg = L.handoffMessage(S.school, h.count, h.total);
    var html = '<h2 id="dlg-title">Hand over to Waterline Collections</h2>' +
      (h.count ? '<p><b>' + h.count + '</b> account' + (h.count > 1 ? 's' : '') + ' totalling <b>' + N(h.total) + '</b> ready.</p>' : '<p>None of the ticked accounts can go in the file yet.</p>') +
      (h.skipped.length ? '<div class="banner warn">Left out:<ul class="ft-issues">' + h.skipped.map(function (x) { return '<li>' + esc(x.student.name) + ': ' + esc(x.reason) + '</li>'; }).join('') + '</ul>Add the missing details and try again.</div>' : '') +
      '<ol class="ft-steps"><li><b>Download the file.</b> It holds only the parents you ticked: name, phone, email, admission no, the child’s first name, the balance and the due date.' +
        '<div class="row-btns" style="margin-top:6px"><button class="btn" data-act="handoff-file"' + (h.count ? '' : ' disabled') + '>Download file (CSV)</button></div></li>' +
      '<li><b>Create a free account</b> for your school. <a href="' + SITE + '/collections/signup/?segment=school" target="_blank" rel="noopener">Sign up for Waterline Collections</a> (or <a href="' + SITE + '/collections/login/" target="_blank" rel="noopener">log in</a>).</li>' +
      '<li><b>Upload the file</b> on the Upload page. It is already in the right format, and every row is checked before any message is sent.</li></ol>' +
      '<p class="small muted">₦0 upfront. Waterline’s fee is 20% of what is recovered, and only when it is collected. <a href="' + SITE + '/collections/recovery-cost/" target="_blank" rel="noopener">How the fee works</a></p>' +
      '<div class="ft-sec"><p class="small">Prefer to talk first? This WhatsApp message shares only the number of accounts and the total, not names or phone numbers.</p>' +
      '<a class="btn wa sm" href="https://wa.me/' + WATERLINE_WA + '?text=' + encodeURIComponent(msg) + '" target="_blank" rel="noopener">Message Waterline on WhatsApp</a></div>';
    openDialog(html);
  }
  function handoffFile() {
    var h = L.handoffRows(S, C, Object.keys(ticked));
    download('waterline-collections-upload-' + slug(S.school.name) + '-' + today + '.csv', L.toCSV(h.rows));
    toast('File downloaded. Upload it in Waterline Collections.');
  }

  /* ------------------------------------------------------------ setup */
  function renderSetup() {
    var el = $('#panel-setup'), sc = S.school, b = sc.bank || {};
    var groupOpts = function (sel) {
      return ['all'].concat(L.GROUPS).map(function (g) { return '<option value="' + g + '"' + (sel === g ? ' selected' : '') + '>' + (g === 'all' ? 'All classes' : g + ' only') + '</option>'; }).join('');
    };
    el.innerHTML =
      '<form id="school-form" class="card" novalidate><h2>School details</h2>' +
        '<div class="ft-grid"><div class="field"><label for="s-name">School name</label><input type="text" id="s-name" name="name" required value="' + esc(sc.name) + '"></div>' +
        '<div class="field"><label for="s-bursar">Bursar’s name</label><input type="text" id="s-bursar" name="bursarName" value="' + esc(sc.bursarName) + '" placeholder="Shown on receipts and reminders"></div>' +
        '<div class="field"><label for="s-addr">Address</label><input type="text" id="s-addr" name="address" value="' + esc(sc.address) + '"></div>' +
        '<div class="field"><label for="s-phone">School phone</label><input type="tel" id="s-phone" name="phone" value="' + esc(sc.phone) + '"></div></div>' +
        '<h3>Bank account for fees</h3><div class="ft-grid"><div class="field"><label for="s-bank">Bank</label><input type="text" id="s-bank" name="bankName" value="' + esc(b.bankName) + '"></div>' +
        '<div class="field"><label for="s-accname">Account name</label><input type="text" id="s-accname" name="accountName" value="' + esc(b.accountName) + '"></div>' +
        '<div class="field"><label for="s-accno">Account number</label><input type="text" inputmode="numeric" id="s-accno" name="accountNumber" value="' + esc(b.accountNumber) + '" maxlength="10"></div></div>' +
        '<h3>This term</h3><div class="ft-grid"><div class="field"><label for="s-term">Term</label><input type="text" id="s-term" name="termLabel" value="' + esc(sc.termLabel) + '" placeholder="e.g. Second Term 2026/2027"></div>' +
        '<div class="field"><label for="s-due">Fees due by</label><input type="date" id="s-due" name="dueDate" value="' + esc(sc.dueDate) + '"><div class="hint">After this date, anyone who still owes shows as overdue.</div></div>' +
        '<div class="field"><label for="s-sib">Sibling discount (%)</label><input type="number" id="s-sib" name="siblingDiscountPercent" min="0" max="100" step="1" value="' + esc(sc.siblingDiscountPercent || 0) + '"><div class="hint">Off tuition for the second child onwards. The child with the highest fee pays in full.</div></div>' +
        '<div class="field"><label for="s-rp">Receipt number prefix</label><input type="text" id="s-rp" name="receiptPrefix" value="' + esc(sc.receiptPrefix || 'RCT') + '" maxlength="8"><div class="hint">Next receipt: ' + esc(L.receiptNo(sc.receiptPrefix, sc.nextReceipt || 1)) + '</div></div></div>' +
        '<div id="s-err" class="err" role="alert"></div><button class="btn" type="submit">Save school details</button></form>' +

      '<form id="fees-form" class="card" novalidate><h2>Fee schedule</h2><p class="small muted">Tuition per class for one term. Leave a class at 0 if you do not have it, or remove it.</p>' +
        '<div class="table-wrap"><table class="ft-sched"><thead><tr><th>Class</th><th>Tuition (₦)</th><th></th></tr></thead><tbody id="fees-rows">' +
        S.classes.map(function (c) { return feeRow(c); }).join('') + '</tbody></table></div>' +
        '<div class="row-btns" style="margin-top:10px"><button class="btn ghost sm" type="button" data-act="add-class">Add a class</button></div>' +
        '<h3 style="margin-top:18px">Levies and extra charges</h3><p class="small muted">For example PTA, development, uniform, books, bus or lesson. Optional levies are charged only to students you tick on their record.</p>' +
        '<div class="table-wrap"><table class="ft-sched"><thead><tr><th>Levy</th><th>Amount (₦)</th><th>Applies to</th><th class="chk">Optional</th><th></th></tr></thead><tbody id="levy-rows">' +
        S.levies.map(function (l) { return levyRow(l, groupOpts); }).join('') + '</tbody></table></div>' +
        '<div class="row-btns" style="margin-top:10px"><button class="btn ghost sm" type="button" data-act="add-levy">Add a levy</button></div>' +
        '<div id="fees-err" class="err" role="alert"></div><div class="row-btns" style="margin-top:14px"><button class="btn" type="submit">Save fees</button></div></form>' +

      '<div class="card"><h2>Backup and restore</h2><p class="small muted">Your records live only in this browser on this computer. Download a backup at least once a week and keep a copy somewhere safe, such as a flash drive or your email.' +
        (S.meta.lastBackupAt ? ' Last backup: ' + esc(new Date(S.meta.lastBackupAt).toLocaleString('en-GB')) + '.' : '') + '</p>' +
        '<div class="row-btns"><button class="btn" data-act="backup">Download backup</button><button class="btn ghost" data-act="restore-pick">Restore from a backup</button></div>' +
        fileSaveSection() +
        '<h3 style="margin-top:16px">Spreadsheets</h3><div class="row-btns"><button class="btn ghost" data-act="import">Import students (Excel or CSV)</button>' +
        '<button class="btn ghost" data-act="template">Download import template</button><button class="btn ghost" data-act="csv-students">Download students and balances (CSV)</button>' +
        '<button class="btn ghost" data-act="csv-payments">Download payments (CSV)</button></div>' +
        '<input type="file" id="restore-file" accept=".json,application/json" class="hidden"></div>' +

      getCopySection() +

      '<form id="term-form" class="card" novalidate><h2>Start a new term</h2><p class="small muted">Every unpaid balance moves into arrears for the new term, overpayments become credit, and promises are cleared. Payments from this term stay in your records. We download a backup first.</p>' +
        '<div class="ft-grid"><div class="field"><label for="t-label">New term</label><input type="text" id="t-label" name="label" required placeholder="e.g. Third Term 2026/2027"></div>' +
        '<div class="field"><label for="t-due">Fees due by</label><input type="date" id="t-due" name="dueDate"></div></div>' +
        '<div id="t-err" class="err" role="alert"></div><button class="btn ghost" type="submit">Start new term</button></form>' +

      '<div class="card"><h2>Remove everything from this computer</h2><p class="small muted">Deletes every student, payment and setting saved by the fee tracker in this browser. Download a backup first if you may need them.</p>' +
        '<button class="btn danger" data-act="erase">Erase all fee tracker data</button></div>';

    $('#school-form').addEventListener('submit', saveSchool);
    $('#fees-form').addEventListener('submit', saveFees);
    $('#term-form').addEventListener('submit', newTerm);
    $('#restore-file').addEventListener('change', restorePicked);
  }
  /* Save the records to a real .json file the bursar chooses (Chrome and Edge). Once a file is
   * chosen, every change is written to it again while the page stays open. The file is the
   * same format as a downloaded backup, so "Restore from a backup" reads it too. */
  function fileSaveSection() {
    if (!CAN_SAVE_FILE) return '';
    return '<h3 style="margin-top:16px">Save to a file on this computer</h3><p class="small muted">Choose a file in Documents or on your Desktop. ' +
      'While the tracker is open, every change is saved to that file too, so it is always up to date. Open it here on any computer to carry on.</p>' +
      (fileHandle ? '<div class="banner ok small" id="ft-file-on">Saving every change to <b>' + esc(fileHandle.name) + '</b>' +
        (S.meta.lastFileSaveAt ? ' · last saved ' + esc(new Date(S.meta.lastFileSaveAt).toLocaleTimeString('en-GB')) : '') + '</div>' : '') +
      '<div class="row-btns"><button class="btn ghost" data-act="file-save">' + (fileHandle ? 'Save to the file now' : 'Save records to a file on this computer') + '</button>' +
      '<button class="btn ghost" data-act="file-open">Open saved file</button>' +
      (fileHandle ? '<button class="btn ghost" data-act="file-save-as">Save to a different file</button>' : '') + '</div>';
  }
  /* The website only: get the tracker as a file to keep (it works without internet). */
  function getCopySection() {
    if (LOCAL) {
      return '<div class="card"><h2>This is your offline copy</h2><p class="small muted">It works without internet. Your records are kept by this browser for this file, so keep the file in one place, ' +
        'such as your Documents folder, and open it with the same browser each time. Download a backup before you move the file or change browser, then restore it there.</p></div>';
    }
    return '<div class="card" data-hosted><h2>Keep a copy on your computer</h2><p class="small muted">Download the tracker as a single file. Double-click it to open it in your browser, ' +
      'with or without internet. The starter pack adds an Excel template for your student list and a printable quick-start guide.</p>' +
      '<div class="row-btns"><a class="btn" href="/fee-tracker/' + OFFLINE_FILE + '" download="' + OFFLINE_FILE + '" data-get="html">Download offline copy</a>' +
      '<a class="btn ghost" href="/fee-tracker/' + STARTER_PACK + '" download="' + STARTER_PACK + '" data-get="zip">Download starter pack (.zip)</a></div></div>';
  }
  function backupName() { return 'fee-tracker-backup-' + slug(S.school.name) + '-' + today + '.json'; }
  function writeFile(handle) {
    var text = JSON.stringify(L.makeBackup(S), null, 1);
    return handle.createWritable().then(function (w) { return w.write(text).then(function () { return w.close(); }); }).then(function () {
      S.meta.lastBackupAt = S.meta.lastFileSaveAt = new Date().toISOString();
      return saveKV(['meta']);
    });
  }
  function fileSave(pickNew) {
    var pick = (fileHandle && !pickNew) ? Promise.resolve(fileHandle) : window.showSaveFilePicker({
      suggestedName: 'fee-tracker-records-' + slug(S.school.name) + '.json',
      types: [{ description: 'Fee tracker records', accept: { 'application/json': ['.json'] } }]
    });
    return pick.then(function (h) { fileHandle = h; return writeFile(h); })
      .then(function () { render(); toast('Saved to ' + fileHandle.name); }, function (e) { if (!e || e.name !== 'AbortError') fail(e); });
  }
  function queueFileSave() {
    if (!fileHandle) return;
    clearTimeout(fileSaveTimer);
    fileSaveTimer = setTimeout(function () {
      writeFile(fileHandle).then(function () {
        var on = $('#ft-file-on'); if (on) on.innerHTML = 'Saving every change to <b>' + esc(fileHandle.name) + '</b> · last saved ' + esc(new Date().toLocaleTimeString('en-GB'));
      }, function (e) { fileHandle = null; render(); fail(new Error('The records file could not be updated' + (e && e.message ? ': ' + e.message : '') + '. Choose it again in Setup.')); });
    }, 800);
  }
  function fileOpen() {
    var handle;
    window.showOpenFilePicker({ types: [{ description: 'Fee tracker records', accept: { 'application/json': ['.json'] } }] })
      .then(function (hs) { handle = hs[0]; return handle.getFile(); })
      .then(function (file) { return file.text(); })
      .then(function (text) {
        return restoreText(text).then(function (ok) {
          if (!ok || !handle.requestPermission) return;
          // keep saving to the file just opened, if the browser allows writing to it
          return handle.requestPermission({ mode: 'readwrite' }).then(function (p) { if (p === 'granted') { fileHandle = handle; render(); } }, function () {});
        });
      }, function (e) { if (!e || e.name !== 'AbortError') fail(e); });
  }
  function feeRow(c) {
    return '<tr data-class-id="' + esc(c.id) + '"><td><label class="sr">Class name</label><input type="text" name="cname" value="' + esc(c.name) + '"></td>' +
      '<td><label class="sr">Tuition</label><input type="text" inputmode="decimal" name="cfee" value="' + money(c.fee) + '" placeholder="0"></td>' +
      '<td><button class="btn ghost sm" type="button" data-act="del-row" aria-label="Remove class">Remove</button></td></tr>';
  }
  function levyRow(l, groupOpts) {
    groupOpts = groupOpts || function (sel) {
      return ['all'].concat(L.GROUPS).map(function (g) { return '<option value="' + g + '"' + (sel === g ? ' selected' : '') + '>' + (g === 'all' ? 'All classes' : g + ' only') + '</option>'; }).join('');
    };
    return '<tr data-levy-id="' + esc(l.id) + '"><td><label class="sr">Levy name</label><input type="text" name="lname" value="' + esc(l.name) + '" placeholder="e.g. PTA levy"></td>' +
      '<td><label class="sr">Amount</label><input type="text" inputmode="decimal" name="lamt" value="' + money(l.amount) + '" placeholder="0"></td>' +
      '<td><label class="sr">Applies to</label><select name="lgroup">' + groupOpts(l.group || 'all') + '</select></td>' +
      '<td class="chk"><label class="sr">Optional</label><input type="checkbox" name="lopt"' + (l.optional ? ' checked' : '') + '></td>' +
      '<td><button class="btn ghost sm" type="button" data-act="del-row" aria-label="Remove levy">Remove</button></td></tr>';
  }

  function saveSchool(e) {
    e.preventDefault();
    var f = e.target, sc = S.school;
    var name = f.name.value.trim(), acc = f.accountNumber.value.replace(/\s/g, '');
    var sib = Number(f.siblingDiscountPercent.value || 0);
    var err = !name ? 'Enter your school’s name.' : acc && !/^\d{10}$/.test(acc) ? 'Nigerian account numbers have 10 digits.' :
      !(sib >= 0 && sib <= 100) ? 'Sibling discount must be between 0 and 100.' : '';
    if (err) { $('#s-err').textContent = err; return; }
    Object.assign(sc, {
      name: name, bursarName: f.bursarName.value.trim(), address: f.address.value.trim(), phone: f.phone.value.trim(),
      termLabel: f.termLabel.value.trim(), dueDate: f.dueDate.value, siblingDiscountPercent: sib,
      receiptPrefix: (f.receiptPrefix.value.trim() || 'RCT').replace(/[^A-Za-z0-9/]/g, '').slice(0, 8) || 'RCT',
      bank: { bankName: f.bankName.value.trim(), accountName: f.accountName.value.trim(), accountNumber: acc }
    });
    saveKV(['school']).then(function () { changed(); toast('School details saved'); }, fail);
  }

  function saveFees(e) {
    e.preventDefault();
    var err = '', classes = [], levies = [], renamed = [];
    $$('#fees-rows tr').forEach(function (tr) {
      var name = tr.querySelector('[name=cname]').value.trim(), fee = L.parseAmount(tr.querySelector('[name=cfee]').value);
      if (!name) return;
      if (isNaN(fee)) err = err || 'The fee for ' + name + ' is not an amount.';
      if (classes.some(function (c) { return L.classKey(c.name) === L.classKey(name); })) err = err || name + ' is listed twice.';
      var id = tr.dataset.classId, old = S.classes.filter(function (c) { return c.id === id; })[0];
      if (old && L.classKey(old.name) !== L.classKey(name)) renamed.push([old.name, name]);
      classes.push({ id: id, name: name, fee: fee || 0 });
    });
    $$('#levy-rows tr').forEach(function (tr) {
      var name = tr.querySelector('[name=lname]').value.trim(), amt = L.parseAmount(tr.querySelector('[name=lamt]').value);
      if (!name) return;
      if (isNaN(amt)) err = err || 'The amount for ' + name + ' is not an amount.';
      levies.push({ id: tr.dataset.levyId, name: name, amount: amt || 0, group: tr.querySelector('[name=lgroup]').value, optional: tr.querySelector('[name=lopt]').checked });
    });
    if (err) { $('#fees-err').textContent = err; return; }
    // A renamed class keeps its students.
    var moved = [];
    renamed.forEach(function (pair) {
      S.students.forEach(function (s) { if (L.classKey(s.className) === L.classKey(pair[0])) { s.className = pair[1]; moved.push(s); } });
    });
    S.classes = classes; S.levies = levies;
    var ops = [{ store: 'kv', key: 'classes', put: classes }, { store: 'kv', key: 'levies', put: levies }]
      .concat(moved.map(function (s) { return { store: 'students', put: s }; }));
    DB.write(ops).then(function () { changed(); toast('Fees saved'); }, fail);
  }

  function backup() {
    var data = L.makeBackup(S);
    download(backupName(), JSON.stringify(data, null, 1), 'application/json');
    S.meta.lastBackupAt = new Date().toISOString();
    return saveKV(['meta']).then(function () { render(); toast('Backup downloaded. Keep it somewhere safe.'); }, fail);
  }

  function restorePicked(e) {
    var file = e.target.files[0]; e.target.value = '';
    if (!file) return;
    file.text().then(restoreText);
  }
  /* -> Promise<true if restored> */
  function restoreText(text) {
    return Promise.resolve().then(function () {
      var obj; try { obj = JSON.parse(text); } catch (er) { obj = null; }
      var v = L.validateBackup(obj);
      if (!v.ok) { alert(v.error); return false; }
      var msg = 'Restore the backup' + (v.summary.exportedAt ? ' from ' + new Date(v.summary.exportedAt).toLocaleString('en-GB') : '') + ' (' + v.summary.students + ' students, ' + v.summary.payments + ' payments)?' +
        (active().length ? '\n\nThis replaces the ' + active().length + ' students and ' + S.payments.length + ' payments on this computer now.' : '');
      if (!confirm(msg)) return false;
      var d = v.data;
      d.school.bank = d.school.bank || {};
      return DB.replaceAll({ kv: { school: d.school, classes: d.classes, levies: d.levies, meta: { lastBackupAt: S.meta.lastBackupAt || null, restoredAt: new Date().toISOString() } }, students: d.students, payments: d.payments })
        .then(function () { return load(); })
        .then(function () { ticked = {}; render(); toast('Backup restored'); return true; }, function (er) { fail(er); return false; });
    });
  }

  function newTerm(e) {
    e.preventDefault();
    var f = e.target, label = f.label.value.trim();
    if (!label) { $('#t-err').textContent = 'Enter the new term’s name.'; return; }
    var owing = active().filter(function (s) { return C.rows[s.id].balance > 0; }).length;
    if (!confirm('Start ' + label + '?\n\n' + owing + ' student' + (owing === 1 ? '' : 's') + ' with a balance will carry it forward as arrears. We will download a backup first.')) return;
    backup().then(function () {
      var next = L.startNewTerm(S, { label: label, dueDate: f.dueDate.value }, today);
      S.school = next.school; S.students = next.students;
      return DB.write([{ store: 'kv', key: 'school', put: S.school }].concat(S.students.map(function (s) { return { store: 'students', put: s }; })));
    }).then(function () { F.payTerm = ''; changed(); toast(label + ' started'); go('overview'); }, fail);
  }

  function erase() {
    var typed = prompt('This deletes every student, payment and setting in the fee tracker on this computer.\n\nType ERASE to confirm.');
    if (typed == null) return;
    if (typed.trim().toUpperCase() !== 'ERASE') { toast('Nothing was deleted'); return; }
    DB.replaceAll({ kv: {}, students: [], payments: [] }).then(function () { return load(); }).then(function () { ticked = {}; render(); toast('All fee tracker data erased from this computer'); }, fail);
  }

  /* ------------------------------------------------------------ import */
  function importDialog() {
    var html = '<h2 id="dlg-title">Import students</h2>' +
      '<p class="small">Use an Excel (.xlsx) or CSV file with one row per student. Columns we read: <b>Student name</b> and <b>Class</b> (needed), plus Admission no, Parent name, Parent phone, Parent email, Family code, Arrears brought forward, Discount and Amount paid this term. Other columns are ignored.</p>' +
      '<div class="row-btns"><button class="btn ghost sm" data-act="template">Download the template</button></div>' +
      '<div class="field" style="margin-top:12px"><label for="imp-file">Choose your file</label><input type="file" id="imp-file" accept=".xlsx,.csv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"></div>' +
      '<div id="imp-out"></div>';
    openDialog(html);
    $('#imp-file').addEventListener('change', function (e) {
      var file = e.target.files[0]; if (!file) return;
      var out = $('#imp-out'); out.innerHTML = '<p class="muted">Reading…</p>';
      var name = file.name.toLowerCase();
      var p;
      if (/\.xls$/.test(name)) p = Promise.reject(new Error('This is an old Excel file (.xls). In Excel choose File > Save As > Excel Workbook (.xlsx) or CSV, then import that.'));
      else if (/\.xlsx$/.test(name)) p = file.arrayBuffer().then(L.readXlsx);
      else p = file.text().then(L.parseCSV);
      p.then(function (rows) { previewImport(L.importRows(rows, { classes: S.classes, students: S.students, today: today })); },
        function (er) { out.innerHTML = '<div class="banner bad">' + esc(er.message || 'We could not read that file.') + '</div>'; });
    });
  }
  function previewImport(res) {
    var out = $('#imp-out');
    var html = '<div class="banner ' + (res.students.length ? 'ok' : 'bad') + '"><b>' + res.students.length + '</b> of ' + res.total + ' rows ready to import.' +
      (res.payments.length ? ' ' + res.payments.length + ' include an amount already paid this term.' : '') + '</div>';
    if (res.newClasses.length) html += '<div class="banner info">Not in your fee schedule yet: <b>' + esc(res.newClasses.join(', ')) + '</b>. We will add ' + (res.newClasses.length > 1 ? 'them' : 'it') + ' with a fee of ₦0 for you to fill in.</div>';
    if (res.errors.length) html += '<p><b>Rows we will skip (' + res.errors.length + ')</b></p><ul class="ft-issues">' + res.errors.map(function (x) { return '<li>Row ' + x.row + ': ' + esc(x.message) + '</li>'; }).join('') + '</ul>';
    if (res.warnings.length) html += '<p><b>Check these (' + res.warnings.length + ')</b></p><ul class="ft-issues">' + res.warnings.map(function (x) { return '<li>Row ' + x.row + ': ' + esc(x.message) + '</li>'; }).join('') + '</ul>';
    if (res.students.length) {
      html += '<div class="ft-preview"><table><thead><tr><th>Name</th><th>Class</th><th>Parent</th><th>Phone</th><th class="num">Arrears</th></tr></thead><tbody>' +
        res.students.slice(0, 20).map(function (s) {
          return '<tr><td>' + esc(s.name) + '</td><td>' + esc(s.className) + '</td><td>' + esc(s.parentName) + '</td><td>' + esc(L.displayPhone(L.normalisePhone(s.parentPhone)) || s.parentPhone) + '</td><td class="num">' + (s.arrears ? N(s.arrears) : '') + '</td></tr>';
        }).join('') + '</tbody></table></div>' +
        '<div class="row-btns"><button class="btn" id="imp-go">Import ' + res.students.length + ' student' + (res.students.length > 1 ? 's' : '') + '</button></div>';
    }
    out.innerHTML = html;
    if ($('#imp-go')) $('#imp-go').addEventListener('click', function () {
      var newClasses = res.newClasses.map(function (n) { return { id: L.uid(), name: n, fee: 0 }; });
      var pays = res.payments.map(function (p) {
        var x = Object.assign({}, p, { termId: S.school.termId, receiptNo: '', createdAt: new Date().toISOString() });
        return x;
      });
      var classes = S.classes.concat(newClasses);
      var ops = res.students.map(function (s) { return { store: 'students', put: s }; })
        .concat(pays.map(function (p) { return { store: 'payments', put: p }; }));
      if (newClasses.length) ops.push({ store: 'kv', key: 'classes', put: classes });
      DB.write(ops).then(function () {
        S.classes = classes; S.students = S.students.concat(res.students); S.payments = S.payments.concat(pays);
        DB.persist();
        closeDialog(); changed();
        toast(res.students.length + ' students imported');
        go(newClasses.length ? 'setup' : 'students');
      }, fail);
    });
  }
  function template() {
    download('fee-tracker-import-template.csv', L.toCSV([L.TEMPLATE_HEADERS,
      ['Ada Okafor', 'BFS/2024/001', 'Primary 3', 'Mrs Chioma Okafor', '0803 123 4567', '', 'OKAFOR', '25000', '', '50000'],
      ['Tunde Okafor', 'BFS/2022/014', 'JSS 2', 'Mrs Chioma Okafor', '0803 123 4567', '', 'OKAFOR', '', '', ''],
      ['Musa Bello', 'BFS/2023/101', 'SSS 1', 'Alhaji Bello', '0805 123 4567', 'bello@example.com', '', '', '10000', '']]));
  }

  /* ------------------------------------------------------------ printing */
  function printDoc(html) {
    var area = $('#print-area');
    area.innerHTML = html;
    setTimeout(function () { window.print(); }, 50);
  }
  function docHead(title) {
    var sc = S.school;
    return '<div class="doc-head"><div><div class="doc-school">' + esc(sc.name || 'School') + '</div><div>' + esc([sc.address, sc.phone].filter(Boolean).join(' · ')) + '</div></div>' +
      '<div class="doc-title">' + esc(title) + '</div></div>';
  }
  function printReceipt(pid) {
    var p = payment(pid); if (!p) return;
    var s = student(p.studentId) || { name: '(deleted student)' };
    var r = C.rows[s.id];
    var bal = '';
    if (r && p.termId === S.school.termId) {
      // balance straight after this payment, counting earlier payments only
      var upTo = r.payments.filter(function (x) { return (x.date + (x.createdAt || '')) <= (p.date + (p.createdAt || '')); })
        .reduce(function (t, x) { return t + x.amount; }, 0);
      bal = '<tr><td>Total paid this term</td><td>' + N(upTo) + '</td></tr><tr><td>Balance after this payment</td><td><b>' + N(r.expected - upTo) + '</b></td></tr>';
    }
    var termLabel = p.termId === S.school.termId ? S.school.termLabel : ((S.school.previousTerms || []).filter(function (t) { return t.id === p.termId; })[0] || {}).label;
    printDoc('<div class="doc">' + docHead('Fee receipt') +
      '<table><tr><td>Receipt no</td><td><b>' + esc(p.receiptNo || '—') + '</b></td></tr><tr><td>Date</td><td>' + esc(L.formatDate(p.date)) + '</td></tr>' +
      '<tr><td>Received from</td><td>' + esc(p.senderName || s.parentName || '') + '</td></tr>' +
      '<tr><td>Student</td><td>' + esc(s.name) + (s.admissionNo ? ' (' + esc(s.admissionNo) + ')' : '') + '</td></tr><tr><td>Class</td><td>' + esc(s.className || '') + '</td></tr>' +
      (termLabel ? '<tr><td>Term</td><td>' + esc(termLabel) + '</td></tr>' : '') +
      '<tr><td>Paid by</td><td>' + esc([L.METHOD_LABEL[p.method] || p.method, p.reference].filter(Boolean).join(' · ')) + '</td></tr></table>' +
      '<div class="doc-amount">' + N(p.amount, { always2dp: true }) + '</div><div class="doc-words">' + esc(L.amountInWords(p.amount)) + '</div>' +
      '<table>' + bal + '</table>' +
      '<div class="doc-sign"><span>' + esc(S.school.bursarName ? S.school.bursarName + ', Bursar' : 'Bursar') + '</span><span>School stamp</span></div>' +
      '<div class="doc-foot">Thank you. Please keep this receipt.</div></div>');
  }
  function printClearance(id) {
    var s = student(id), r = C.rows[id];
    if (r.balance > 0 && !confirm(s.name + ' still owes ' + N(r.balance) + '. Issue an exam clearance pass anyway?')) return;
    var code = L.clearanceCode(s.id, S.school.termId);
    printDoc('<div class="doc">' + docHead('Exam clearance pass') +
      '<table><tr><td>Student</td><td><b>' + esc(s.name) + '</b></td></tr>' + (s.admissionNo ? '<tr><td>Admission no</td><td>' + esc(s.admissionNo) + '</td></tr>' : '') +
      '<tr><td>Class</td><td>' + esc(s.className) + '</td></tr><tr><td>Term</td><td>' + esc(S.school.termLabel || '') + '</td></tr>' +
      '<tr><td>Fees</td><td>' + (r.balance <= 0 ? 'Paid in full' : 'Cleared by the bursar') + '</td></tr><tr><td>Issued</td><td>' + esc(L.formatDate(today)) + '</td></tr>' +
      '<tr><td>Pass code</td><td class="doc-code">' + esc(code) + '</td></tr></table>' +
      '<div class="doc-cleared">CLEARED FOR EXAMINATIONS</div>' +
      '<div class="doc-sign"><span>Bursar</span><span>Principal / Head teacher</span></div>' +
      '<div class="doc-foot">Valid for ' + esc(S.school.termLabel || 'this term') + ' only. The pass code can be checked with the bursary.</div></div>');
  }

  /* ------------------------------------------------------------ dialog */
  function openDialog(html) {
    var d = $('#dlg');
    $('#dlg-body').innerHTML = html;
    if (!d.open) { if (d.showModal) d.showModal(); else d.setAttribute('open', ''); }
    d.scrollTop = 0;
  }
  function closeDialog() { var d = $('#dlg'); if (d.open) d.close ? d.close() : d.removeAttribute('open'); }

  /* ------------------------------------------------------------ events */
  var ACTIONS = {
    'add-student': function () { studentForm(null); },
    'edit-student': function (el) { studentForm(el.dataset.id); },
    'del-student': function (el) { deleteStudent(el.dataset.id); },
    'open-student': function (el) { openStudent(el.dataset.id); },
    'pay': function (el) { paymentForm(el.dataset.id || null); },
    'del-payment': function (el) { deletePayment(el.dataset.id); },
    'receipt': function (el) { printReceipt(el.dataset.id); },
    'clearance': function (el) { printClearance(el.dataset.id); },
    'remind': function (el) { remind(el.dataset.id); },
    'promise': function (el) { promiseForm(el.dataset.id); },
    'handoff': handoff,
    'handoff-file': handoffFile,
    'import': importDialog,
    'template': template,
    'backup': function () { backup(); },
    'file-save': function () { fileSave(false); },
    'file-save-as': function () { fileSave(true); },
    'file-open': fileOpen,
    // switch tab synchronously so the file picker still counts as a user click
    'restore-pick': function () { if (location.hash !== '#setup') history.replaceState(null, '', '#setup'); setTab('setup', true); $('#restore-file').click(); },
    'csv-students': function () { download('fee-tracker-students-' + slug(S.school.name) + '-' + today + '.csv', L.studentsCSV(S, C)); },
    'csv-payments': function () { download('fee-tracker-payments-' + slug(S.school.name) + '-' + today + '.csv', L.paymentsCSV(S)); },
    'erase': erase,
    'show-status': function (el) { F.status = el.dataset.status; go('students'); },
    'show-class': function (el) { F.cls = el.dataset.cls; F.status = ''; go('students'); },
    'add-class': function () { $('#fees-rows').insertAdjacentHTML('beforeend', feeRow({ id: L.uid(), name: '', fee: 0 })); $('#fees-rows tr:last-child input').focus(); },
    'add-levy': function () { $('#levy-rows').insertAdjacentHTML('beforeend', levyRow({ id: L.uid(), name: '', amount: 0, group: 'all' })); $('#levy-rows tr:last-child input').focus(); },
    'del-row': function (el) {
      var tr = el.closest('tr'), name = (tr.querySelector('[name=cname]') || {}).value;
      if (name && active().some(function (s) { return inClass(s, name); }) && !confirm('Some students are in ' + name + '. Remove the class anyway? They will show as not in your fee schedule.')) return;
      tr.remove();
    }
  };
  document.addEventListener('click', function (e) {
    var el = e.target.closest('[data-act]');
    if (!el || el.disabled) return;
    if (e.target.closest('input[type=checkbox]')) return;
    var fn = ACTIONS[el.dataset.act];
    if (!fn) return;
    // a button inside a clickable row should not also open the row
    if (el.tagName === 'TR' && e.target.closest('button,a,input')) return;
    e.preventDefault();
    fn(el, e);
  });
  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t.dataset.tick) { if (t.checked) ticked[t.dataset.tick] = true; else delete ticked[t.dataset.tick]; tickUI(); return; }
    if (t.dataset.filter && t.tagName === 'SELECT') { F[t.dataset.filter] = t.value; render(); }
  });
  var qTimer;
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (!t.dataset.filter || t.tagName !== 'INPUT') return;
    clearTimeout(qTimer);
    qTimer = setTimeout(function () {
      F[t.dataset.filter] = t.value;
      var id = t.id, pos = t.selectionStart;
      render();
      var again = document.getElementById(id);
      if (again) { again.focus(); try { again.setSelectionRange(pos, pos); } catch (er) {} }
    }, 180);
  });
  window.addEventListener('hashchange', function () { setTab(location.hash.slice(1), true); });
  window.addEventListener('online', renderStatus);
  window.addEventListener('offline', renderStatus);
  window.addEventListener('afterprint', function () { $('#print-area').innerHTML = ''; });
  var mb = $('.menu-btn');
  mb.addEventListener('click', function () { var m = $('.menu'); m.classList.toggle('open'); mb.setAttribute('aria-expanded', m.classList.contains('open')); });
  if (bc) bc.onmessage = function () { load().then(render); };
  // keep "today" right if the page stays open past midnight
  setInterval(function () { if (L.todayISO() !== today) { recompute(); render(); } }, 60000);

  /* ------------------------------------------------------------ start */
  load().then(function () {
    var want = location.hash.slice(1);
    setTab(want || (S.school.name ? 'overview' : 'setup'));
    if (active().length) DB.persist();
  });

  if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
    window.addEventListener('load', function () { navigator.serviceWorker.register('/fee-tracker/sw.js', { scope: '/fee-tracker/' }).catch(function () {}); });
  }
})();
