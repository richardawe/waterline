/* Waterline ops console (/collections/ops/). Separate login; a 6-digit authenticator code is needed for users set up with 2FA. */
(function () {
  var view = CL.$('#view'), esc = CL.esc, naira = CL.naira;
  var ME = null;
  // Seven areas, each with its own pages. A page marked true is listed for Admins only
  // (the page and its API check the role as well).
  var AREAS = [
    { label: 'Home', pages: [['overview', 'Today']] },
    { label: 'Leads', pages: [['leads', 'Pipeline'], ['salesdocs', 'Sales documents'], ['downloads', 'Fee tracker downloads']] },
    { label: 'Inbox', pages: [['inbox', 'Conversations']] },
    { label: 'Collection', pages: [['queue', 'Outreach queue'], ['clients', 'Clients'], ['proofs', 'Payment proofs & disputes']] },
    { label: 'Money', pages: [['invoices', 'Invoices'], ['fees', 'Fee proposals'], ['expenses', 'Expenses']] },
    { label: 'Publish', pages: [['facebook', 'Facebook posts'], ['shoutouts', 'Shoutouts']] },
    { label: 'Settings', pages: [['channels', 'Channels', true], ['templates', 'Templates'], ['segments', 'Segments'], ['config', 'Config'],
      ['team', 'Team', true], ['audit', 'Audit'], ['account', 'My account']] }
  ];
  // Pages opened from inside another page (a prospect, its letter), and the menu page they sit under.
  var PARENT = { prospects: 'leads' };  // a prospect's document pack is #prospects/<id>/pack
  // Old menu addresses (bookmarks, links in emails) and where they live now: [page, query, inbox view].
  var MOVED = {
    approvals: ['clients', 'f=Pending'], followups: ['proofs'], waitlist: ['leads', 'plist=waitlist'],
    outbox: ['inbox', '', 'sent'], replies: ['inbox', '', 'logged']
  };
  function pagesFor(area) { return area.pages.filter(function (pg) { return !pg[2] || ME.role === 'Admin'; }); }
  function areaOf(page) {
    page = PARENT[page] || page;
    for (var i = 0; i < AREAS.length; i++) {
      if (AREAS[i].pages.some(function (pg) { return pg[0] === page; })) return AREAS[i];
    }
    return AREAS[0];
  }
  var SEG_NAMES = {};

  function get(p) { return CL.api('/collections/ops' + p, { auth: 'ops' }); }
  function post(p, json) { return CL.api('/collections/ops' + p, { auth: 'ops', method: 'POST', json: json || {} }); }
  function put(p, json) { return CL.api('/collections/ops' + p, { auth: 'ops', method: 'PUT', json: json }); }
  function del(p) { return CL.api('/collections/ops' + p, { auth: 'ops', method: 'DELETE' }); }
  function fail(e) { CL.toast(e.message || String(e)); }
  function tab() { return (location.hash || '#overview').slice(1).split('/')[0]; }

  function loginForm() {
    CL.$('#shell').innerHTML = '<header class="bar"><div class="wrap bar-in"><span class="logo"><span class="logo-mark">W</span>Collections ops</span></div></header>';
    view.innerHTML = '<div class="narrow"><h1>Ops sign-in</h1><form id="ol" class="card">' +
      '<div class="field"><label for="e">Email</label><input id="e" name="email" type="email" required autocomplete="username"></div>' +
      '<div class="field"><label for="p">Password</label><input id="p" name="password" type="password" required autocomplete="current-password"></div>' +
      '<div class="field"><label for="c">Authenticator code</label><input id="c" name="code" type="text" inputmode="numeric" maxlength="6" autocomplete="one-time-code"><p class="tiny muted">Leave blank if your account was set up without an authenticator.</p></div>' +
      '<div id="m"></div><button class="btn block">Sign in</button></form></div>';
    CL.$('#ol').onsubmit = function (e) {
      e.preventDefault();
      CL.api('/collections/public/ops-login', { json: CL.formJSON(e.target) }).then(function (r) {
        CL.setToken('ops', r.token, r.persistent); start();
      }).catch(function (err) { CL.$('#m').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
    };
  }

  function shell() {
    var on = tab(), page = PARENT[on] || on, area = areaOf(on), subs = pagesFor(area);
    CL.$('#shell').innerHTML = '<header class="bar"><div class="wrap bar-in"><span class="logo"><span class="logo-mark">W</span>Collections ops</span>' +
      '<button class="menu-btn" aria-label="Menu">☰</button><nav class="menu" aria-label="Areas">' + AREAS.map(function (a) {
        return '<a href="#' + pagesFor(a)[0][0] + '" data-nav' + (a === area ? ' class="on" aria-current="true"' : '') + '>' + a.label + '</a>';
      }).join('') + '<a href="#" id="out">Sign out (' + esc(ME.name.split(' ')[0]) + ')</a></nav></div>' +
      (subs.length > 1 ? '<nav class="subnav" aria-label="' + esc(area.label) + ' pages"><div class="wrap">' + subs.map(function (pg) {
        return '<a href="#' + pg[0] + '" data-nav' + (pg[0] === page ? ' class="on" aria-current="page"' : '') + '>' + esc(pg[1]) + '</a>';
      }).join('') + '</div></nav>' : '') + '</header>';
    CL.$('.menu-btn').onclick = function () { CL.$('.menu').classList.toggle('open'); };
    // Opening a page from the menu starts it without leftover filters: a list filter left in the
    // URL (?plist=) would otherwise hide leads on other lists, including new ones.
    CL.$$('[data-nav]').forEach(function (a) {
      a.onclick = function (e) {
        e.preventDefault();
        var target = a.getAttribute('href');
        if (target === '#inbox') { INBOX_VIEW = 'needs_reply'; OUTBOX_FILTER = ''; }
        history.replaceState(null, '', location.pathname + location.hash);
        if (location.hash === target) route(); else location.hash = target;
      };
    });
    CL.$('#out').onclick = function (e) {
      e.preventDefault();
      post('/logout').finally(function () { CL.setToken('ops', null); location.reload(); });
    };
  }

  var R = {};

  R.overview = function () {
    return get('/overview').then(function (o) {
      view.innerHTML = '<h1>Today — ' + CL.date(o.today) + '</h1>' +
        (o.contact_window_enforced ? '<div class="banner ' + (o.in_contact_window ? 'ok' : 'warn') + '">' + (o.in_contact_window ? 'Inside the contact window (8am–7pm WAT, Mon–Sat).' : 'Outside the contact window — messages can\'t be marked sent right now.') + '</div>' : '') +
        '<h2>Leads</h2><div class="stats">' +
        s(o.new_prospects_today + o.new_waitlist, 'New leads', '?pst=New#leads') + s(o.new_prospects_today, 'New prospects added today', '?pst=New#leads') +
        s(o.new_waitlist, 'New waitlist sign-ups', '?pst=New&plist=waitlist#leads') +
        s(o.fee_tracker_downloads_7d, 'Fee tracker downloads (7 days)', '#downloads') + '</div>' +
        '<h2>Inbox</h2><div class="stats">' + s(o.inbox_needs_reply, 'Conversations waiting for a reply', '#inbox') + '</div>' +
        '<h2>Collection</h2><div class="stats">' +
        s(o.pending_approvals, 'Clients waiting for approval', '?f=Pending#clients') + s(o.queue_remaining, 'Messages left to send today', '#queue') +
        s(o.overdue_confirmations, 'Payment proofs waiting 5+ working days', '#proofs') + s(o.stale_disputes, 'Disputes open 10+ working days', '#proofs') +
        s(o.flagged_clients, 'Flagged clients', '?f=flagged#clients') + '</div>' +
        '<h2>Money</h2><div class="stats">' +
        s(o.draft_invoices, 'Draft invoices', '#invoices') + s(o.pending_fee_proposals, 'Fee proposals to review', '#fees') + '</div>' +
        (ME.role === 'Admin' ? '<button class="btn ghost" id="daily">Run daily jobs now</button>' : '');
      var d = CL.$('#daily');
      if (d) d.onclick = function () { post('/jobs/daily').then(function (r) { CL.toast('Done: ' + r.queue.created + ' queued'); R.overview(); }).catch(fail); };
    });
    function s(n, l, href) { return '<a class="stat" style="text-decoration:none" href="' + href + '"><b>' + n + '</b><span>' + l + '</span></a>'; }
  };

  function clientCard(c) {
    var checks = c.verification_checklist || {};
    return '<div class="card" data-client="' + c.id + '"><h2>' + esc(c.business_name) + ' ' + CL.pill(c.status) + (c.flagged_at ? ' <span class="pill red">Flagged</span>' : '') + '</h2>' +
      '<dl class="kv small"><dt>Segment</dt><dd>' + esc(SEG_NAMES[c.segment] || c.segment) + '</dd><dt>Type</dt><dd>' + esc(c.business_type) + '</dd><dt>Location</dt><dd>' + esc(c.city + ', ' + c.state) + '</dd>' +
      '<dt>Bank</dt><dd>' + esc(c.bank_name + ' · ' + c.account_number + ' · ' + c.account_name) + '</dd><dt>Signed up</dt><dd>' + CL.datetime(c.created_at) + '</dd>' +
      '<dt>Accounts</dt><dd>' + c.accounts + ' · recovered ' + naira(c.recovered) + '</dd><dt>Fee</dt><dd>' + esc(c.fee_text) + '</dd><dt>Window / cap</dt><dd>' + c.attribution_days + ' days · ' + c.upload_row_cap + ' rows</dd>' +
      Object.keys(c.profile || {}).map(function (k) { return '<dt>' + esc(k.replace(/_/g, ' ')) + '</dt><dd>' + esc(c.profile[k]) + '</dd>'; }).join('') +
      (c.flagged_reason ? '<dt>Flag</dt><dd style="color:var(--red)">' + esc(c.flagged_reason) + '</dd>' : '') +
      (c.status_reason ? '<dt>Reason</dt><dd>' + esc(c.status_reason) + '</dd>' : '') + '</dl>' +
      '<div data-users class="small muted" style="margin:8px 0"></div>' +
      (c.segment === 'school' || c.segment === 'estate' ? '<details data-shout style="margin-top:10px"><summary>Shoutouts &amp; permission</summary><div style="margin-top:10px"><div class="banner warn small">' + esc(SH_REMINDER) + '</div>' +
        '<h3 class="small" style="margin:10px 0 6px">Permission to feature them</h3><div data-consent-box><p class="small muted">Loading…</p></div>' +
        '<h3 class="small" style="margin:14px 0 6px">Shoutout history</h3><div data-shout-list><p class="small muted">Loading…</p></div>' +
        (c.status === 'Approved' ? '<a class="btn sm ghost" href="?client=' + esc(c.id) + '#shoutouts">New shoutout</a>' : '') + '</div></details>' : '') +
      '<details style="margin-top:10px"><summary>Verification checks</summary><div style="margin-top:10px"><div data-checks data-done="' + esc(JSON.stringify(checks)) + '"><p class="small muted">Loading…</p></div>' +
      '<div class="field"><label>Notes</label><textarea data-notes>' + esc(c.verification_notes || '') + '</textarea></div><button class="btn sm ghost" data-save-checks>Save checks</button></div></details>' +
      '<div class="row-btns" style="margin-top:12px">' +
      (c.status === 'Pending' || c.status === 'Suspended' || c.status === 'Rejected' ? '<button class="btn sm" data-status="Approved">Approve</button>' : '') +
      (c.status === 'Pending' ? '<button class="btn sm danger" data-status="Rejected">Reject</button>' : '') +
      (c.status === 'Approved' ? '<button class="btn sm danger" data-status="Suspended">Suspend outreach</button>' : '') +
      '<button class="btn sm ghost" data-limits>Limits &amp; fee</button>' + (c.flagged_at ? '<button class="btn sm ghost" data-unflag>Clear flag</button>' : '') +
      '<button class="btn sm ghost" data-audit>Audit CSV</button>' + (ME.role === 'Admin' ? '<button class="btn sm ghost" data-anon>Delete data…</button>' : '') + '</div></div>';
  }

  function bindClientCards(reload) {
    CL.$$('[data-client]').forEach(function (card) {
      var id = card.dataset.client;
      get('/clients/' + id).then(function (d) {
        var done = JSON.parse(CL.$('[data-checks]', card).dataset.done || '{}');
        CL.$('[data-checks]', card).innerHTML = d.checklist_items.map(function (it) {
          return '<label class="check"><input type="checkbox" data-check="' + esc(it.key) + '"' + (done[it.key] ? ' checked' : '') + '> ' + esc(it.label) + '</label>';
        }).join('');
        if (d.pending_fee_proposal) CL.$('[data-users]', card).insertAdjacentHTML('beforebegin', '<div class="banner info small">Fee proposal pending: ' + esc(d.pending_fee_proposal.text) + ' — see <a href="#fees">Fee proposals</a>.</div>');
        CL.$('[data-users]', card).innerHTML = 'Team: ' + d.users.map(function (u) { return esc(u.name + ' (' + u.role + (u.job_title ? ', ' + u.job_title : '') + ') ' + u.email + (u.phone ? ' ' + u.phone : '')); }).join(' · ') +
          (d.batches.length ? '<br>Uploads: ' + d.batches.map(function (b) { return esc(b.file_name) + ' (' + b.imported_count + (b.flagged ? ', flagged' : '') + ')'; }).join(', ') : '');
      });
      var sh = CL.$('[data-shout]', card);
      if (sh) sh.addEventListener('toggle', function once() {
        if (!sh.open) return; sh.removeEventListener('toggle', once);
        var loadHistory = function () {
          return get('/clients/' + id + '/shoutouts').then(function (h) {
            var box = CL.$('[data-shout-list]', card);
            box.innerHTML = h.shoutouts.length ? h.shoutouts.map(function (s) { return shoutoutCard(s, {}); }).join('') : '<p class="small muted">No shoutouts yet.</p>';
            bindShoutoutButtons(box, h.shoutouts, loadHistory);
          }).catch(fail);
        };
        consentBox(CL.$('[data-consent-box]', card), id, loadHistory).catch(fail);
        loadHistory();
      });
      CL.$('[data-save-checks]', card).onclick = function () {
        var cl = {}; CL.$$('[data-check]', card).forEach(function (c) { cl[c.dataset.check] = c.checked; });
        put('/clients/' + id + '/verification', { notes: CL.$('[data-notes]', card).value, checklist: cl }).then(function () { CL.toast('Checks saved'); }).catch(fail);
      };
      CL.$$('[data-status]', card).forEach(function (b) {
        b.onclick = function () {
          var st = b.dataset.status, reason = null;
          if (st !== 'Approved') { reason = prompt('Reason (sent to the client):'); if (!reason) return; }
          post('/clients/' + id + '/status', { status: st, reason: reason }).then(function () { CL.toast('Client ' + st.toLowerCase()); reload(); }).catch(fail);
        };
      });
      CL.$('[data-limits]', card).onclick = function () {
        var cap = prompt('Upload row limit:'); if (cap === null) return;
        var body = { upload_row_cap: parseInt(cap, 10) };
        if (ME.role === 'Admin') {
          var fee = prompt('Set a flat fee % (blank = unchanged; use Fee proposals for tiered schedules):'); if (fee) body.fee_schedule = { type: 'flat', percent: parseFloat(fee) };
          var days = prompt('Attribution window in days (blank = unchanged):'); if (days) body.attribution_days = parseInt(days, 10);
        }
        put('/clients/' + id + '/limits', body).then(function () { CL.toast('Saved'); reload(); }).catch(fail);
      };
      var uf = CL.$('[data-unflag]', card);
      if (uf) uf.onclick = function () { put('/clients/' + id + '/limits', { clear_flag: true }).then(reload).catch(fail); };
      CL.$('[data-audit]', card).onclick = function () { CL.download('/collections/ops/audit.csv?client_id=' + id, 'ops', 'audit-' + id.slice(0, 8) + '.csv').catch(fail); };
      var an = CL.$('[data-anon]', card);
      if (an) an.onclick = function () {
        if (prompt('This anonymises every debtor record for this client and deletes their files. Type DELETE to confirm.') !== 'DELETE') return;
        post('/clients/' + id + '/anonymise').then(function (r) { CL.toast(r.anonymised + ' accounts anonymised'); }).catch(fail);
      };
    });
  }

  // Clients, with "Waiting for approval" as one of the filters (it used to be its own Approvals page).
  R.clients = function () {
    var f = CL.param('f') || '';
    return Promise.all([get('/clients' + (f === 'flagged' ? '?flagged=true' : f ? '?status=' + f : '')), f === 'Pending' ? null : get('/clients?status=Pending')]).then(function (res) {
      var rows = res[0], waiting = res[1] ? res[1].length : rows.length;
      view.innerHTML = '<h1>Clients</h1><div class="tabs">' + [['', 'All'], ['Pending', 'Waiting for approval' + (waiting ? ' (' + waiting + ')' : '')], ['Approved', 'Approved'], ['Suspended', 'Suspended'], ['Rejected', 'Rejected'], ['flagged', 'Flagged']].map(function (t) {
        return '<button data-f="' + t[0] + '"' + (t[0] === f ? ' class="on"' : '') + '>' + t[1] + '</button>';
      }).join('') + '</div>' +
        '<form id="find" class="row-btns" style="margin-bottom:14px"><input type="search" name="q" placeholder="Find a debtor by reference (WL-…) or phone" style="max-width:360px" aria-label="Find a debtor"><button class="btn ghost">Find</button></form><div id="found"></div>' +
        (f === 'Pending' ? '<p class="muted">Call the business, confirm it exists, check the bank account name matches, and confirm the contact person. Nothing is sent for a client until you approve.</p>' : '') +
        (rows.length ? rows.map(clientCard).join('') : '<div class="card"><p class="muted">' + (f === 'Pending' ? 'No clients waiting.' : 'None.') + '</p></div>');
      CL.$$('[data-f]').forEach(function (b) { b.onclick = function () { history.replaceState(null, '', '?f=' + b.dataset.f + '#clients'); R.clients(); }; });
      CL.$('#find').onsubmit = function (e) {
        e.preventDefault();
        get('/accounts/search?q=' + encodeURIComponent(e.target.q.value)).then(function (list) {
          CL.$('#found').innerHTML = '<div class="card">' + (list.length ? list.map(function (a) {
            return '<div class="list-item" data-acc="' + a.id + '"><b>' + esc(a.debtor_name) + '</b> <span class="mono small">' + esc(a.reference_code) + '</span> · ' + esc(a.client_name) + ' · ' + naira(a.balance) + ' ' + CL.pill(a.status) +
              (a.opted_out ? ' <span class="pill red">Opted out</span>' : '') + '<div class="row-btns" style="margin-top:6px">' +
              (a.last_sent_item_id ? '<button class="btn sm ghost" data-reply-item="' + a.last_sent_item_id + '">Log a reply</button>' : '') +
              '<button class="btn sm ghost" data-reissue>Reissue link</button></div></div>';
          }).join('') : '<p class="muted">No match.</p>') + '</div>';
          bindReplyButtons();
          CL.$$('[data-reissue]').forEach(function (b) {
            b.onclick = function () {
              if (!confirm('Revoke the current link and issue a new one?')) return;
              post('/accounts/' + b.closest('[data-acc]').dataset.acc + '/reissue-link').then(function (r) { prompt('New link (the old one no longer works):', r.link); }).catch(fail);
            };
          });
        }).catch(fail);
      };
      bindClientCards(R.clients);
    });
  };

  var REPLY_CATS = ['Promised to pay', 'Already paid', 'Disputes amount', 'Asks for plan', 'Asks to stop', 'Other'];
  function bindReplyButtons(reload) {
    CL.$$('[data-reply-item]').forEach(function (b) {
      b.onclick = function () {
        var cat = prompt('Reply category — type the number:\n' + REPLY_CATS.map(function (c, i) { return (i + 1) + '. ' + c; }).join('\n'));
        var c = REPLY_CATS[parseInt(cat, 10) - 1]; if (!c) return;
        var note = prompt('What did they say? (optional)') || null;
        post('/queue/' + b.dataset.replyItem + '/reply', { category: c, note: note }).then(function () {
          CL.toast(c === 'Asks to stop' ? 'Opted out' : (c === 'Disputes amount' || c === 'Already paid') ? 'Reply logged — dispute opened' : 'Reply logged');
          if (reload) reload();
        }).catch(fail);
      };
    });
  }

  R.queue = function () {
    var day = CL.param('day') || '';
    return get('/queue' + (day ? '?day=' + day : '')).then(function (q) {
      var queued = q.items.filter(function (i) { return i.status === 'Queued'; });
      var done = q.items.filter(function (i) { return i.status !== 'Queued'; });
      var ready = queued.filter(function (i) { return i.wa_ready; });
      view.innerHTML = '<h1>Outreach queue — ' + CL.date(q.date) + '</h1>' +
        (q.whatsapp_connected ? '<p class="small muted">WhatsApp is connected: “Send on WhatsApp” sends straight from the portal. A message whose template WhatsApp hasn\'t approved yet can\'t go on WhatsApp: send it by SMS or skip it.</p>' : '<p class="small muted">WhatsApp isn\'t connected yet, so messages can only go by SMS for now.</p>') +
        (q.contact_window_enforced ? '<div class="banner ' + (q.in_contact_window ? 'ok' : 'warn') + '">' + (q.in_contact_window ? 'Inside the contact window.' : 'Outside 8am–7pm WAT Mon–Sat (or a public holiday). Sending is blocked.') + '</div>' : '') +
        '<p class="muted small">An SMS goes from the Waterline phone (“Open SMS”), so mark it sent afterwards. WhatsApp sends are recorded for you.</p>' +
        '<div class="row-btns" style="margin-bottom:14px"><button class="btn ghost" id="build">Build / refresh today\'s queue</button>' +
        (ready.length ? '<button class="btn wa" id="sendall">Send all ' + ready.length + ' on WhatsApp</button>' : '') + '<span class="small muted" style="align-self:center">' + queued.length + ' to send · ' + done.length + ' done</span></div>' +
        (queued.length ? queued.map(function (i) {
          return '<div class="card" data-item="' + i.id + '"><h3>' + esc(i.debtor_name) + ' <span class="small muted">' + esc(i.phone) + '</span></h3>' +
            '<p class="small muted">' + esc(i.client_name) + ' · ' + esc(i.reference_code) + ' · ' + esc(i.template_key.replace(/_/g, ' ').toLowerCase()) + (i.has_email ? ' · has email' : '') + '</p>' +
            '<div class="msg">' + esc(i.rendered_text) + '</div>' +
            (i.wa_ready ? '<div class="row-btns" style="margin-top:10px"><button class="btn wa" data-wa-send>Send on WhatsApp</button>' + (i.links ? '<a class="btn ghost" href="' + esc(i.links.sms) + '">Open SMS</a>' : '') + '</div>' +
              '<div class="row-btns" style="margin-top:8px"><button class="btn sm" data-sent="SMS">Mark sent (SMS)</button>'
            : '<div class="banner warn small" style="margin-top:10px">' + esc(i.wa_blocked || 'This message can\'t go on WhatsApp yet.') + '</div>' +
              (i.links ? '<div class="row-btns" style="margin-top:10px"><a class="btn ghost" href="' + esc(i.links.sms) + '">Open SMS</a></div>' : '') +
              '<div class="row-btns" style="margin-top:8px"><button class="btn sm" data-sent="SMS">Mark sent (SMS)</button>') +
            '<select data-skip-reason style="max-width:170px;min-height:34px" aria-label="Skip reason">' + q.skip_reasons.map(function (r) { return '<option>' + esc(r) + '</option>'; }).join('') + '</select><button class="btn sm ghost" data-skip>Skip' + (i.has_email ? ' (email instead)' : '') + '</button></div></div>';
        }).join('') : '<div class="card"><p class="muted">Nothing left to send.</p></div>') +
        (done.length ? '<div class="card"><h2>Done today</h2>' + done.map(function (i) {
          return '<div class="list-item">' + CL.pill(i.status) + ' <b>' + esc(i.debtor_name) + '</b> <span class="small muted">' + esc(i.client_name) + (i.channel ? ' · ' + i.channel : '') + (i.wa_status ? ' ' + waPill(i.wa_status, i.wa_error) : '') + (i.skip_reason ? ' · ' + esc(i.skip_reason) : '') + (i.reply_category ? ' · replied: ' + esc(i.reply_category) : '') + '</span>' +
            (i.status === 'Sent' ? ' <button class="btn sm ghost" data-reply-item="' + i.id + '">Log reply</button>' : '') + '</div>';
        }).join('') + '</div>' : '');
      CL.$('#build').onclick = function () { post('/queue/build').then(function (r) { CL.toast(r.reason || (r.created + ' added')); R.queue(); }).catch(fail); };
      CL.$$('[data-item]').forEach(function (card) {
        var id = card.dataset.item;
        var ws = CL.$('[data-wa-send]', card);
        if (ws) ws.onclick = function () {
          ws.disabled = true;
          waSend(id).then(function () { card.remove(); CL.toast('Sent on WhatsApp'); }).catch(function (e) { fail(e); R.queue(); });
        };
        CL.$$('[data-sent]', card).forEach(function (b) {
          b.onclick = function () { post('/queue/' + id + '/sent', { channel: b.dataset.sent }).then(function () { card.remove(); CL.toast('Marked sent'); }).catch(function (e) { fail(e); R.queue(); }); };
        });
        CL.$('[data-skip]', card).onclick = function () {
          var reason = CL.$('[data-skip-reason]', card).value, note = reason === 'Other' ? prompt('What happened?') : null;
          post('/queue/' + id + '/skip', { reason: reason, note: note }).then(function (r) { card.remove(); CL.toast(r.channel === 'Email' ? 'Sent by email instead' : 'Skipped'); }).catch(fail);
        };
      });
      var all = CL.$('#sendall');
      if (all) all.onclick = function () {
        all.disabled = true;
        var ids = ready.map(function (i) { return i.id; }), sent = 0;
        (function next() {
          if (!ids.length) { CL.toast(sent + ' sent on WhatsApp'); return R.queue(); }
          var id = ids.shift();
          all.textContent = 'Sending… ' + (sent + 1) + ' of ' + ready.length;
          waSend(id).then(function () { sent++; var c = CL.$('[data-item="' + id + '"]'); if (c) c.remove(); next(); })
            .catch(function (e) { CL.toast('Stopped after ' + sent + ': ' + (e.message || e)); R.queue(); });
        })();
      };
      bindReplyButtons(R.queue);
    });
  };


  // Payment proofs waiting on the client, and disputes (was "Follow-ups").
  R.proofs = function () {
    return get('/follow-ups').then(function (f) {
      function list(rows, fn) { return rows.length ? rows.map(fn).join('') : '<p class="muted">None.</p>'; }
      view.innerHTML = '<h1>Payment proofs &amp; disputes</h1><p class="muted">Payment proofs debtors sent that clients haven\'t confirmed yet, proofs clients rejected, and disputes that have been open too long. Chase the client or the debtor about each one.</p>' +
        '<div class="card"><h2>Proofs waiting 5+ working days for client confirmation</h2>' + list(f.overdue_confirmations, function (p) {
          return '<div class="list-item">' + esc(p.client_name) + ' · <span class="mono small">' + esc(p.reference_code) + '</span> · ' + naira(p.amount_claimed) + ' · submitted ' + CL.date(p.created_at) + '</div>';
        }) + '</div>' +
        '<div class="card"><h2>Disputes open 10+ working days</h2>' + list(f.stale_disputes, function (d) {
          return '<div class="list-item">' + esc(d.client_name) + ' · <span class="mono small">' + esc(d.reference_code) + '</span> · ' + esc(d.type) + ' · opened ' + CL.date(d.created_at) + '</div>';
        }) + '</div>' +
        '<div class="card"><h2>Proofs rejected by clients (14 days)</h2>' + list(f.recent_rejections, function (p) {
          return '<div class="list-item">' + esc(p.client_name) + ' · <span class="mono small">' + esc(p.reference_code) + '</span> · ' + naira(p.amount_claimed) + ' · ' + esc(p.reject_reason || '') + '</div>';
        }) + '</div>';
    });
  };

  R.invoices = function () {
    return get('/invoices').then(function (rows) {
      var last = new Date(); last.setDate(1); last.setMonth(last.getMonth() - 1);
      view.innerHTML = '<h1>Invoices</h1><div class="card"><h2>Draft invoices for a month</h2><p class="small muted">Runs automatically on the 1st for the previous month. Re-running adds any new eligible confirmations to existing drafts.</p>' +
        '<div class="row-btns"><input type="month" id="mon" value="' + last.toISOString().slice(0, 7) + '" style="max-width:200px" aria-label="Month"><button class="btn ghost" id="draft">Draft</button></div></div>' +
        '<div class="card table-wrap"><table><thead><tr><th>Invoice</th><th>Client</th><th>Month</th><th class="right">Recovered</th><th class="right">Fee</th><th>Status</th><th></th></tr></thead><tbody>' +
        (rows.length ? rows.map(function (i) {
          return '<tr><td class="mono small"><a href="#" data-view="' + i.id + '">' + esc(i.number) + '</a></td><td>' + esc(i.client_name) + '</td><td>' + CL.date(i.period_start).slice(3) + '</td><td class="right">' + naira(i.total_confirmed) + '</td><td class="right">' + naira(i.fee_amount) + '</td><td>' + CL.pill(i.status) + '</td><td class="nowrap">' +
            (i.status === 'Draft' ? '<button class="btn sm" data-issue="' + i.id + '">Issue</button>' : '') + (i.status === 'Issued' || i.status === 'Overdue' ? '<button class="btn sm ghost" data-paid="' + i.id + '">Mark paid</button>' : '') + '</td></tr>' +
            '<tr class="hidden" id="iv-' + i.id + '"><td colspan="7"></td></tr>';
        }).join('') : '<tr><td colspan="7" class="muted">No invoices yet.</td></tr>') + '</tbody></table></div>';
      CL.$('#draft').onclick = function () { post('/invoices/draft', { month: CL.$('#mon').value + '-01' }).then(function (r) { CL.toast(r.length + ' draft(s) updated'); R.invoices(); }).catch(fail); };
      CL.$$('[data-issue]').forEach(function (b) { b.onclick = function () { if (confirm('Issue this invoice and email the client?')) post('/invoices/' + b.dataset.issue + '/issue').then(R.invoices).catch(fail); }; });
      CL.$$('[data-paid]').forEach(function (b) { b.onclick = function () { if (confirm('Mark as paid?')) post('/invoices/' + b.dataset.paid + '/paid').then(R.invoices).catch(fail); }; });
      CL.$$('[data-view]').forEach(function (a) {
        a.onclick = function (e) {
          e.preventDefault();
          var row = CL.$('#iv-' + a.dataset.view);
          get('/invoices/' + a.dataset.view).then(function (inv) {
            row.firstChild.innerHTML = '<table><tbody>' + inv.lines.map(function (l) {
              return '<tr><td class="mono small">' + esc(l.reference_code) + '</td><td>' + esc(l.debtor_name) + '</td><td>' + CL.date(l.paid_on) + '</td><td class="right">' + naira(l.amount) + '</td><td class="right">' + naira(l.fee) + '</td></tr>';
            }).join('') + '</tbody></table>';
            row.classList.toggle('hidden');
          }).catch(fail);
        };
      });
    });
  };

  R.templates = function () {
    var seg = CL.param('seg') || 'school';
    return get('/templates?segment=' + encodeURIComponent(seg)).then(function (rows) {
      var admin = ME.role === 'Admin';
      var active = rows.filter(function (t) { return t.is_active; });
      view.innerHTML = '<h1>Message templates</h1><div class="tabs">' + Object.keys(SEG_NAMES).map(function (k) {
        return '<button data-seg="' + esc(k) + '"' + (k === seg ? ' class="on"' : '') + '>' + esc(SEG_NAMES[k]) + '</button>';
      }).join('') + '</div><p class="muted">Placeholders: {{debtor_first_name}}, {{client_name}}, {{description}}, {{balance}}, {{link}}, {{discount_line}}, {{instalment_amount}}, {{due_date}}. Every template must include {{client_name}}, “via Waterline”, {{link}} and “Reply STOP to stop messages.” Threats, police/court/arrest, blacklisting, shaming and third-party disclosure are blocked everywhere; each segment blocks more (e.g. exams for schools, eviction for estates).</p>' +
        active.map(function (t) {
          var history = rows.filter(function (h) { return h.key === t.key && h.language === t.language && !h.is_active; });
          return '<div class="card" data-key="' + esc(t.key) + '"><h2>' + esc(t.key) + ' <span class="small muted">v' + t.version + ' · ' + esc(t.language) + '</span></h2>' +
            (admin ? '<textarea data-body style="min-height:120px">' + esc(t.body) + '</textarea><button class="btn sm" data-save style="margin-top:8px">Save as new version</button>' : '<div class="msg">' + esc(t.body) + '</div>') +
            (history.length ? '<details style="margin-top:10px"><summary>Earlier versions</summary>' + history.map(function (h) { return '<p class="small"><b>v' + h.version + '</b> ' + esc(h.body) + '</p>'; }).join('') + '</details>' : '') + '</div>';
        }).join('');
      CL.$$('[data-seg]').forEach(function (b) { b.onclick = function () { history.replaceState(null, '', '?seg=' + b.dataset.seg + '#templates'); R.templates(); }; });
      CL.$$('[data-save]').forEach(function (b) {
        b.onclick = function () {
          var card = b.closest('[data-key]');
          post('/templates/' + seg + '/' + card.dataset.key, { body: CL.$('[data-body]', card).value, language: 'en' }).then(function (r) { CL.toast('Saved v' + r.version); R.templates(); }).catch(fail);
        };
      });
    });
  };

  var STATUS_TEXT = { live: 'Live — open for sign-up', waitlist: 'Coming soon — waitlist only', hidden: 'Hidden' };
  R.segments = function () {
    return get('/segments').then(function (rows) {
      var admin = ME.role === 'Admin';
      view.innerHTML = '<h1>Segments</h1><p class="muted">Switch a segment on when you\'re ready to take sign-ups from it. Status controls the landing page and new sign-ups only — existing clients of a segment keep working. Conduct rules can be made stricter here, never looser than the baseline.</p>' +
        (admin ? '' : '<div class="banner info">Only Waterline Admin can change segments.</div>') +
        rows.map(function (g) {
          var p = g.policy;
          return '<div class="card" data-segkey="' + esc(g.key) + '"><h2>' + esc(g.name) + ' ' + '<span class="pill ' + ({ live: 'green', waitlist: 'amber', hidden: '' }[g.status]) + '">' + esc(STATUS_TEXT[g.status]) + '</span>' + '</h2>' +
            '<p class="small muted">' + esc(g.tagline) + '</p>' +
            '<dl class="kv small"><dt>Client types</dt><dd>' + esc(g.client_types.join(', ')) + '</dd>' +
            '<dt>Clients / waitlist</dt><dd>' + g.clients + (g.clients === 1 ? ' client · ' : ' clients · ') + g.waitlist_new + ' new on the waitlist</dd>' +
            '<dt>Upload columns</dt><dd>' + esc(g.columns.map(function (c) { return c.name + (c.required ? '*' : ''); }).join(', ')) + '</dd>' +
            '<dt>Default fee</dt><dd>' + esc(g.default_fee_text) + '</dd>' +
            '<dt>Contact rules</dt><dd>' + esc(p.contact_start + '–' + p.contact_end + ' WAT, days ' + p.contact_weekdays.map(function (d) { return 'MTWTFS'[d]; }).join('') +
              ' · max ' + p.max_per_7_days + '/7 days · sequence days ' + p.sequence_days.join(', ') + ' then every ' + p.repeat_every_days + ' · stop after ' + p.max_unanswered + ' unanswered') + '</dd>' +
            (g.requires_policy_review ? '<dt>Policy review</dt><dd>' + (g.policy_reviewed_at ? 'Confirmed ' + CL.date(g.policy_reviewed_at) : '<span style="color:var(--red)">Needed before going live</span>') + '</dd>' : '') + '</dl>' +
            (admin ? '<div class="row-btns" style="margin-top:12px">' +
              ['live', 'waitlist', 'hidden'].filter(function (st) { return st !== g.status; }).map(function (st) {
                return '<button class="btn sm' + (st === 'live' ? '' : ' ghost') + '" data-set="' + st + '">' + { live: 'Switch on (live)', waitlist: 'Move to waitlist', hidden: 'Hide' }[st] + '</button>';
              }).join('') +
              (g.requires_policy_review && !g.policy_reviewed_at ? '<button class="btn sm ghost" data-review>Confirm policy reviewed by counsel</button>' : '') + '</div>' +
              '<details style="margin-top:12px"><summary>Tighten conduct rules or change the default fee</summary><div style="margin-top:10px">' +
              '<div class="field"><label>Policy overrides (JSON — stricter only)</label><textarea data-policy style="min-height:70px">' + esc(JSON.stringify(g.policy_overrides)) + '</textarea>' +
              '<div class="hint">e.g. {"contact_start": "09:00", "max_per_7_days": 1}. Baseline: ' + esc(JSON.stringify(g.base_policy)) + '</div></div>' +
              '<div class="field"><label>Default fee for new clients (JSON)</label><textarea data-fee style="min-height:70px">' + esc(JSON.stringify(g.default_fee)) + '</textarea>' +
              '<div class="hint">{"type": "flat", "percent": 20} or {"type": "tiered_by_age", "tiers": [{"max_days": 90, "percent": 15}, {"max_days": null, "percent": 25}]}</div></div>' +
              '<button class="btn sm" data-save-seg>Save</button></div></details>' : '') + '</div>';
        }).join('');
      CL.$$('[data-segkey]').forEach(function (card) {
        var key = card.dataset.segkey;
        var send = function (body, msg) { put('/segments/' + key, body).then(function () { CL.toast(msg); R.segments(); }).catch(fail); };
        CL.$$('[data-set]', card).forEach(function (b) {
          b.onclick = function () {
            if (b.dataset.set === 'live' && !confirm('Open ' + SEG_NAMES[key] + ' for sign-up and show it as live on the landing page?')) return;
            send({ status: b.dataset.set }, 'Segment updated');
          };
        });
        var rv = CL.$('[data-review]', card);
        if (rv) rv.onclick = function () {
          if (confirm('Confirm that counsel has reviewed this segment\'s conduct policy and message templates?')) send({ confirm_policy_review: true }, 'Review recorded');
        };
        var sv = CL.$('[data-save-seg]', card);
        if (sv) sv.onclick = function () {
          var pol, fee;
          try { pol = JSON.parse(CL.$('[data-policy]', card).value || '{}'); fee = JSON.parse(CL.$('[data-fee]', card).value); } catch (e) { CL.toast('That isn\'t valid JSON'); return; }
          send({ policy_overrides: pol, default_fee_schedule: fee }, 'Saved');
        };
      });
    });
  };

  R.fees = function () {
    var st = CL.param('fs') || 'Pending';
    return get('/fee-proposals?status=' + st).then(function (rows) {
      var admin = ME.role === 'Admin';
      view.innerHTML = '<h1>Fee proposals</h1><div class="tabs">' + ['Pending', 'All'].map(function (x) {
        return '<button data-fs="' + x + '"' + (x === st ? ' class="on"' : '') + '>' + x + '</button>';
      }).join('') + '</div>' + (admin ? '' : '<div class="banner info">Only Waterline Admin can approve fees.</div>') +
        (rows.length ? rows.map(function (p) {
          return '<div class="card" data-prop="' + p.id + '"><h3>' + esc(p.client_name) + ' <span class="small muted">' + esc(SEG_NAMES[p.segment] || p.segment) + '</span> ' + CL.pill(p.status) + '</h3>' +
            '<dl class="kv small"><dt>Proposed</dt><dd>' + esc(p.text) + '</dd><dt>Current</dt><dd>' + esc(p.current_text) + '</dd><dt>Sent</dt><dd>' + CL.datetime(p.created_at) + '</dd>' +
            (p.note ? '<dt>Their note</dt><dd>' + esc(p.note) + '</dd>' : '') + (p.decision_note ? '<dt>Decision note</dt><dd>' + esc(p.decision_note) + '</dd>' : '') + '</dl>' +
            (admin && p.status === 'Pending' ? '<div class="field" style="margin-top:10px"><label>Note to the client (optional)</label><input type="text" data-note maxlength="1000"></div>' +
              '<div class="row-btns"><button class="btn sm" data-decide="1">Approve</button><button class="btn sm danger" data-decide="0">Reject</button></div>' : '') + '</div>';
        }).join('') : '<div class="card"><p class="muted">No proposals.</p></div>');
      CL.$$('[data-fs]').forEach(function (b) { b.onclick = function () { history.replaceState(null, '', '?fs=' + b.dataset.fs + '#fees'); R.fees(); }; });
      CL.$$('[data-decide]').forEach(function (b) {
        b.onclick = function () {
          var card = b.closest('[data-prop]'), approve = b.dataset.decide === '1';
          if (!confirm(approve ? 'Approve this fee? It applies to payments the client confirms from now on.' : 'Reject this proposal?')) return;
          post('/fee-proposals/' + card.dataset.prop + '/decide', { approve: approve, note: CL.$('[data-note]', card).value || null })
            .then(function () { CL.toast(approve ? 'Approved' : 'Rejected'); R.fees(); }).catch(fail);
        };
      });
    });
  };

  /* ------------------------------------------------------------ leads: prospects + waitlist in one pipeline */
  var P_STATUS_CLASS = { New: '', Contacted: 'blue', Replied: 'amber', Interested: 'green', 'Signed up': 'green', 'Not interested': '', 'Do not contact': 'red', Invited: 'green' };
  var FIT_CLASS = { High: 'green', Medium: 'amber', Low: '' };
  var W_STATUSES = ['New', 'Contacted', 'Invited'];
  var WAITLIST = 'waitlist';  // the list filter value for website waitlist sign-ups
  function ppill(s) { return '<span class="pill ' + (P_STATUS_CLASS[s] || '') + '">' + esc(s) + '</span>'; }

  // Prospects (organisations we found) and waitlist sign-ups (organisations that came to us from a
  // segment that isn't live yet), newest first, filtered by status and list.
  R.leads = function () {
    var st = CL.param('pst') || '', list = CL.param('plist') || '', sort = CL.param('psort') || '';
    var wantProspects = list !== WAITLIST && st !== 'Invited';
    var wantWaitlist = !list || list === WAITLIST;
    var qs = [st ? 'status=' + encodeURIComponent(st) : '', list && list !== WAITLIST ? 'list_id=' + encodeURIComponent(list) : '', sort ? 'sort=' + encodeURIComponent(sort) : ''].filter(Boolean).join('&');
    return Promise.all([
      get(wantProspects ? '/prospects?' + qs : '/prospects?status=__none__'),  // lists and statuses either way
      wantWaitlist ? get('/waitlist') : Promise.resolve([])
    ]).then(function (res) {
      var d = res[0], lists = {};
      d.lists.forEach(function (l) { lists[l.id] = l; });
      var rows = d.prospects.map(function (p) { return { kind: 'prospect', at: p.created_at, status: p.status, p: p }; });
      res[1].forEach(function (w) { if (!st || w.status === st) rows.push({ kind: 'waitlist', at: w.created_at, status: w.status, w: w }); });
      if (sort !== 'fit') rows.sort(function (a, b) { return String(b.at || '').localeCompare(String(a.at || '')); });
      else rows.sort(function (a, b) { return (a.kind === 'waitlist') - (b.kind === 'waitlist'); });  // prospects come back fit-ordered; sign-ups after
      var counts = {}; rows.forEach(function (r) { counts[r.status] = (counts[r.status] || 0) + 1; });
      var statuses = d.statuses.slice(); if (wantWaitlist) statuses.push('Invited');
      var cur = lists[list];
      view.innerHTML = '<div class="bar-in" style="min-height:0;margin-bottom:12px"><h1 style="margin:0">Leads</h1><div class="row-btns"><button class="btn sm ghost" id="pdig">Send today\'s digest</button><a class="btn sm" href="#prospects/new">Add prospect</a></div></div><div id="pdigm"></div>' +
        '<p class="muted small">Organisations we\'d like as clients: prospects we found (schools, estates and others) and waitlist sign-ups from segments that aren\'t live yet. ' +
        'Email and WhatsApp to prospects both go out from the portal: email with replies to the Collections inbox, WhatsApp as an approved template (or typed text within 24 hours of their last WhatsApp message). Every message carries our company details and a way to opt out. ' +
        'When you switch a segment on (Settings → Segments), contact its waitlist sign-ups to sign up.</p>' +
        '<div class="row-btns" style="margin-bottom:10px"><select id="plist" aria-label="List" style="max-width:360px;min-height:36px"><option value="">All leads</option>' +
        '<option value="' + WAITLIST + '"' + (list === WAITLIST ? ' selected' : '') + '>Waitlist sign-ups (from the website)</option>' +
        '<option value="none"' + (list === 'none' ? ' selected' : '') + '>No list (added by hand)</option>' +
        d.lists.map(function (l) { return '<option value="' + esc(l.id) + '"' + (l.id === list ? ' selected' : '') + '>' + esc(l.name) + '</option>'; }).join('') + '</select>' +
        '<select id="psort" aria-label="Sort" style="max-width:220px;min-height:36px"><option value="">Newest first</option><option value="fit"' + (sort === 'fit' ? ' selected' : '') + '>Best fit first</option></select></div>' +
        (cur && cur.description ? '<details class="card" style="padding:12px 16px"><summary class="small"><b>About this list</b></summary><p class="small" style="margin:8px 0 0">' + esc(cur.description) + '</p></details>' : '') +
        '<div class="tabs">' + [''].concat(statuses).map(function (x) {
          return '<button data-pst="' + esc(x) + '"' + (x === st ? ' class="on"' : '') + '>' + esc(x || 'All') + (x && !st && counts[x] ? ' (' + counts[x] + ')' : '') + '</button>';
        }).join('') + '</div>' +
        '<div class="card table-wrap"><table><thead><tr><th>Organisation</th><th>Fit</th><th>Contact</th><th>Reach</th><th>Status</th><th>Last contact</th></tr></thead><tbody>' +
        (rows.length ? rows.map(function (r) { return r.kind === 'prospect' ? prospectRow(r.p, lists) : waitlistRow(r.w); }).join('')
          : '<tr><td colspan="6" class="muted">No leads here.</td></tr>') + '</tbody></table></div>';
      var go = function (k, v) { var u = new URLSearchParams(location.search); v ? u.set(k, v) : u.delete(k); history.replaceState(null, '', '?' + u.toString() + location.hash); R.leads(); };
      CL.$('#pdig').onclick = sendDigest;
      CL.$('#plist').onchange = function () { go('plist', this.value); };
      CL.$('#psort').onchange = function () { go('psort', this.value); };
      CL.$$('[data-pst]').forEach(function (b) { b.onclick = function () { go('pst', b.dataset.pst); }; });
      CL.$$('[data-ws]').forEach(function (sel) {
        sel.onchange = function () { post('/waitlist/' + sel.closest('[data-w]').dataset.w + '/status', { status: sel.value }).then(function () { CL.toast('Saved'); }).catch(fail); };
      });
    });
  };

  function prospectRow(p, lists) {
    var source = p.list_id && lists[p.list_id] ? lists[p.list_id].name : 'No list';
    return '<tr><td><a href="#prospects/' + p.id + '"><b>' + esc(p.org_name) + '</b></a><div class="tiny muted">' + esc(SEG_NAMES[p.segment] || p.segment) + (p.city ? ' · ' + esc(p.city) : '') + ' · added ' + CL.date(p.created_at) + '</div>' +
      '<div class="tiny muted">Prospect · ' + esc(source) + '</div></td>' +
      '<td>' + (p.fit ? '<span class="pill ' + FIT_CLASS[p.fit] + '">' + esc(p.fit) + '</span>' : '') + '</td>' +
      '<td class="small">' + (p.contact_name ? esc(p.contact_name) + (p.contact_role ? '<div class="tiny muted">' + esc(p.contact_role) + '</div>' : '') + (p.contact_confirmed ? '' : '<div class="tiny muted">not confirmed</div>') : '<span class="muted">—</span>') + '</td>' +
      '<td class="small">' + [p.email ? 'Email' : '', p.whatsapp ? 'WhatsApp' : ''].filter(Boolean).join(' · ') + (!p.email && !p.whatsapp ? '<span class="muted">' + (p.address ? 'Visit / post' : 'Find a contact') + '</span>' : '') + '</td>' +
      '<td>' + ppill(p.status) + (p.unanswered ? '<div class="tiny muted">' + p.unanswered + ' unanswered</div>' : '') + '</td>' +
      '<td class="small nowrap">' + (p.last_contacted_at ? CL.date(p.last_contacted_at) : '<span class="muted">Never</span>') + (p.next_follow_up ? '<div class="tiny muted">follow up ' + CL.date(p.next_follow_up) + '</div>' : '') + '</td></tr>';
  }

  function waitlistRow(w) {
    return '<tr data-w="' + w.id + '"><td><b>' + esc(w.business_name) + '</b><div class="tiny muted">' + esc(SEG_NAMES[w.segment] || w.segment) + (w.business_type ? ' · ' + esc(w.business_type) : '') + ' · signed up ' + CL.date(w.created_at) + '</div>' +
      '<div class="tiny muted">Waitlist sign-up</div>' + (w.note ? '<div class="small">' + esc(w.note) + '</div>' : '') + '</td><td></td>' +
      '<td class="small">' + esc(w.contact_name) + '<br><a href="mailto:' + esc(w.email) + '">' + esc(w.email) + '</a>' + (w.phone ? '<br>' + esc(w.phone) : '') + '</td>' +
      '<td class="small">Email' + (w.phone ? ' · Phone' : '') + '</td>' +
      '<td><select data-ws style="min-height:34px" aria-label="Status of ' + esc(w.business_name) + '">' + W_STATUSES.map(function (x) {
        return '<option' + (x === w.status ? ' selected' : '') + '>' + x + '</option>';
      }).join('') + '</select></td><td class="small"><span class="muted">—</span></td></tr>';
  }

  R.prospects = function () {
    var id = (location.hash.split('/')[1] || '');
    if (id === 'new') return prospectForm(null);
    if (id && location.hash.split('/')[2] === 'letter') return proposalLetter(id);
    if (id && location.hash.split('/')[2] === 'pack') return documentPack(id);
    if (id) return prospectDetail(id);
    history.replaceState(null, '', location.pathname + location.search + '#leads');  // the old list address
    return R.leads();
  };

  // Daily leads digest: today's New prospects to the team numbers in Config, on WhatsApp.
  function sendDigest() {
    var btn = CL.$('#pdig'), box = CL.$('#pdigm');
    var show = function (cls, html) { box.innerHTML = '<div class="banner ' + cls + '">' + html + '</div>'; };
    btn.disabled = true;
    get('/leads-digest').then(function (d) {
      if (!d.recipients) { btn.disabled = false; return show('info', 'No digest recipients yet. ' + (ME.role === 'Admin' ? 'Add team numbers under <a href="#config">Config</a> → leads digest recipients.' : 'An Admin adds team numbers under Config.')); }
      if (!d.leads.length) { btn.disabled = false; return show('info', 'No new prospects were added today, so there\'s nothing to send.'); }
      if (d.template_status !== 'APPROVED') { btn.disabled = false; return show('info', 'WhatsApp hasn\'t approved the leads digest template yet (' + esc(d.template_status.toLowerCase().replace(/_/g, ' ')) + '). ' + (ME.role === 'Admin' ? 'Submit it under <a href="#channels">Channels</a>.' : 'An Admin submits it under Channels.')); }
      var resend = false;
      if (d.already_sent >= d.recipients) {
        if (!confirm('Today\'s digest already went to all ' + d.recipients + ' recipient(s). Send it again?')) { btn.disabled = false; return; }
        resend = true;
      } else if (!confirm('Send ' + d.leads.length + ' new prospect(s) to ' + (d.recipients - d.already_sent) + ' team number(s) on WhatsApp?\n\n' + d.text)) { btn.disabled = false; return; }
      return post('/leads-digest/send', { resend: resend }).then(function (r) {
        btn.disabled = false;
        show(r.failed.length ? 'bad' : 'ok', 'Digest of ' + r.leads + ' prospect(s) sent to ' + r.sent.length + ' number(s)' +
          (r.skipped.length ? ', ' + r.skipped.length + ' already had it today' : '') +
          (r.failed.length ? '. Not sent: ' + r.failed.map(function (f) { return esc(f.to) + ' (' + esc(f.error) + ')'; }).join('; ') : '') + '. See Inbox → <a href="#outbox">Sent log</a>.');
      });
    }).catch(function (err) { btn.disabled = false; show('bad', esc(err.message)); });
  }

  // Proposal letter: pre-filled for this organisation, every part but the letterhead editable,
  // then Word (.docx from the server) or Print / Save as PDF (the browser's print dialog).
  var LETTER_FIELDS = ['date', 'recipient', 'subject', 'body', 'signoff'];
  var LETTER_HEADINGS = /^(How it works|How we behave|Fees|Next steps)$/;

  function proposalLetter(id) {
    return get('/prospects/' + id + '/letter').then(function (d) {
      var p = d.prospect, key = 'cl-letter-' + id, saved = null;
      try { saved = JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { saved = null; }
      var L = Object.assign({}, d.letter, saved || {});
      var ta = function (k, label, rows) {
        return '<div class="field"><label for="lt-' + k + '">' + label + '</label><textarea id="lt-' + k + '" data-lt="' + k + '" rows="' + rows + '" style="min-height:0">' + esc(L[k] || '') + '</textarea></div>';
      };
      view.innerHTML = '<p><a href="#prospects/' + esc(id) + '">← ' + esc(p.org_name) + '</a></p>' +
        '<div class="bar-in" style="min-height:0;margin-bottom:8px"><h1 style="margin:0">Proposal letter</h1><div class="row-btns">' +
        '<button class="btn sm" id="lt-word">Download Word</button><button class="btn sm ghost" id="lt-print">Print / Save as PDF</button></div></div>' +
        '<p class="muted small">Filled in for ' + esc(p.org_name) + '. Edit anything below except the letterhead. Your edits are kept on this device until you start again. ' +
        'Blank lines separate paragraphs. For a PDF, choose Print, then “Save as PDF” (on iPhone: Print, then Share → Save to Files).' +
        (saved ? ' <button class="btn sm ghost" id="lt-reset" style="margin-left:4px">Start again</button>' : '') + '</p>' +
        '<div class="card letter-edit"><div class="letter-head">' + d.letter.letterhead.map(function (l, i) { return i ? '<div class="tiny muted">' + esc(l) + '</div>' : '<div class="letter-brand">' + esc(l) + '</div>'; }).join('') + '</div>' +
        '<div class="field"><label for="lt-date">Date</label><input id="lt-date" data-lt="date" type="text" value="' + esc(L.date || '') + '"></div>' +
        ta('recipient', 'To', 5) +
        '<div class="field"><label for="lt-subject">Subject</label><input id="lt-subject" data-lt="subject" type="text" value="' + esc(L.subject || '') + '"></div>' +
        ta('body', 'Letter', 28) + ta('signoff', 'Signed', 4) + '</div>';

      function read() { var o = {}; LETTER_FIELDS.forEach(function (k) { o[k] = CL.$('[data-lt="' + k + '"]').value; }); return o; }
      CL.$$('[data-lt]').forEach(function (el) {
        el.oninput = function () { try { localStorage.setItem(key, JSON.stringify(read())); } catch (e) { /* private mode */ } };
      });
      var rs = CL.$('#lt-reset');
      if (rs) rs.onclick = function () { if (!confirm('Throw away your edits and start from the pre-filled letter?')) return; try { localStorage.removeItem(key); } catch (e) { /* ignore */ } proposalLetter(id); };

      CL.$('#lt-word').onclick = function () {
        var b = this; CL.busy(b, true, 'Preparing…');
        CL.api('/collections/ops/prospects/' + id + '/letter.docx', { auth: 'ops', method: 'POST', json: read(), raw: true })
          .then(function (r) {
            var slug = p.org_name.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'prospect';
            var now = new Date(), day = now.getFullYear() + '-' + ('0' + (now.getMonth() + 1)).slice(-2) + '-' + ('0' + now.getDate()).slice(-2);
            return r.blob().then(function (blob) {
              var a = document.createElement('a');
              a.href = URL.createObjectURL(blob); a.download = 'Waterline-proposal-' + slug + '-' + day + '.docx';
              document.body.appendChild(a); a.click();
              setTimeout(function () { URL.revokeObjectURL(a.href); document.body.removeChild(a); }, 1000);
            });
          }).then(function () { CL.busy(b, false); CL.toast('Downloaded. Saved in the prospect\'s history.'); })
          .catch(function (e) { CL.busy(b, false); fail(e); });
      };

      CL.$('#lt-print').onclick = function () {
        var l = read();
        if (!l.body.trim()) { CL.toast('The letter is empty.'); return; }
        var blocks = function (text, headings) {
          return text.trim().split(/\n\s*\n/).map(function (c) {
            return '<p>' + c.split('\n').map(function (line) { return headings && LETTER_HEADINGS.test(line.trim()) ? '<b>' + esc(line) + '</b>' : esc(line); }).join('<br>') + '</p>';
          }).join('');
        };
        var el = document.getElementById('letter-print');
        if (!el) { el = document.createElement('div'); el.id = 'letter-print'; document.body.appendChild(el); }
        el.innerHTML = '<div class="lp-head"><div class="lp-brand">' + esc(d.letter.letterhead[0]) + '</div>' + d.letter.letterhead.slice(1).map(function (x) { return '<div>' + esc(x) + '</div>'; }).join('') + '</div>' +
          '<p>' + esc(l.date) + '</p>' + (l.recipient.trim() ? blocks(l.recipient) : '') + (l.subject.trim() ? '<p><b>' + esc(l.subject) + '</b></p>' : '') +
          blocks(l.body, true) + (l.signoff.trim() ? '<p class="lp-sign">' + esc(l.signoff.trim()).replace(/\n/g, '<br>') + '</p>' : '');
        post('/prospects/' + id + '/letter/printed', l).catch(function () { /* printing still works */ });
        var title = document.title; document.title = 'Waterline proposal - ' + p.org_name;
        window.print();
        setTimeout(function () { document.title = title; }, 1000);
      };
    });
  }

  // ---------------------------------------------------------------- sales documents
  // Designed document packs (introduction, how it works, pricing, anonymised sample report), one per
  // segment, stored in the repo and filled with the organisation's name and the segment's fee.
  function packFrame() {
    return '<iframe class="pack-frame" id="pk-frame" title="Document pack preview" style="width:100%;height:78vh;border:1px solid var(--border);border-radius:12px;background:#dfe6e3"></iframe>';
  }
  function printFrame(title) {
    var f = CL.$('#pk-frame'), old = document.title;
    if (!f || !f.contentWindow) return;
    document.title = title; f.contentWindow.focus(); f.contentWindow.print();
    setTimeout(function () { document.title = old; }, 1000);
  }

  R.salesdocs = function () {
    return get('/sales-docs').then(function (d) {
      view.innerHTML = '<h1>Sales documents</h1><p class="muted small">Designed packs we send to prospects: a one-page introduction, how it works, pricing at the segment\'s success fee, and an anonymised sample report (made-up references and figures, no real debtors). ' +
        'The wording and design live in the repo; each organisation\'s copy is filled with its name and the current fee from Segments. To send one, open a prospect: <b>Document pack</b> previews theirs and gives you a private link, and the email and WhatsApp boxes can attach it.</p>' +
        d.packs.map(function (k) {
          var st = TPL_STATUS[k.wa_template.status] || [k.wa_template.status, ''];
          return '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">' + esc(k.name) + ' pack</h2>' +
            '<div class="row-btns"><button class="btn sm ghost" data-pv="' + esc(k.segment) + '">Preview</button><button class="btn sm ghost" data-pdf="' + esc(k.segment) + '">Sample PDF</button></div></div>' +
            '<p class="small">' + k.pages.map(esc).join(' · ') + '</p><p class="small muted">Fee shown: ' + esc(k.fee_text) + ' · segment ' + esc(k.segment_status) +
            ' · WhatsApp template <span class="mono tiny">' + esc(k.wa_template.name) + '</span> <span class="pill ' + st[1] + '">' + esc(st[0]) + '</span></p>' +
            '<div data-pvbox="' + esc(k.segment) + '"></div></div>';
        }).join('');
      CL.$$('[data-pv]').forEach(function (b) {
        b.onclick = function () {
          var seg = b.dataset.pv, box = CL.$('[data-pvbox="' + seg + '"]');
          CL.$$('[data-pvbox]').forEach(function (x) { if (x !== box) x.innerHTML = ''; });
          if (box.innerHTML) { box.innerHTML = ''; return; }
          get('/sales-docs/' + seg + '/preview').then(function (r) {
            box.innerHTML = '<p class="tiny muted">Shown with a placeholder name. <button class="btn sm ghost" id="pk-print">Print / Save as PDF</button></p>' + packFrame();
            CL.$('#pk-frame').srcdoc = r.html;
            CL.$('#pk-print').onclick = function () { printFrame(r.title); };
          }).catch(fail);
        };
      });
      CL.$$('[data-pdf]').forEach(function (b) {
        b.onclick = function () { CL.download('/collections/ops/sales-docs/' + b.dataset.pdf + '/pack.pdf', 'ops', 'Waterline-Collections-sample-' + b.dataset.pdf + '.pdf').catch(fail); };
      });
    });
  };

  function documentPack(id) {
    return get('/prospects/' + id + '/pack').then(function (d) {
      var p = d.prospect;
      view.innerHTML = '<p><a href="#prospects/' + esc(id) + '">← ' + esc(p.org_name) + '</a></p>' +
        '<div class="bar-in" style="min-height:0;margin-bottom:8px"><h1 style="margin:0">Document pack</h1><div class="row-btns">' +
        '<button class="btn sm" id="pk-print">Print / Save as PDF</button><button class="btn sm ghost" id="pk-pdf">Download PDF</button></div></div>' +
        '<p class="muted small">Filled in for ' + esc(p.org_name) + ' with the ' + esc(d.fee_text) + ' fee: ' + d.pages.map(esc).join(' · ') + '. ' +
        'Print / Save as PDF uses your browser, like the proposal letter. Download PDF is the file that\'s attached to emails and WhatsApp. Both are noted in History.</p>' +
        '<div class="card" id="pk-link"></div>' + packFrame();
      CL.$('#pk-frame').srcdoc = d.html;
      function linkCard(url) {
        CL.$('#pk-link').innerHTML = '<h2>Private link</h2>' + (url
          ? '<p class="small muted">Anyone with this link can see ' + esc(p.org_name) + '\'s pack (it isn\'t listed or searchable). ' + (p.pack_viewed_at ? 'Last opened ' + CL.datetime(p.pack_viewed_at) + '.' : 'Not opened yet.') + '</p>' +
            '<div class="copy-row"><span class="mono small" id="pk-url" style="word-break:break-all">' + esc(url) + '</span><span class="row-btns"><button class="btn sm ghost" id="pk-copy">Copy</button><a class="btn sm ghost" href="' + esc(url) + '" target="_blank" rel="noopener">Open</a><button class="btn sm ghost" id="pk-off">Turn off</button></span></div>'
          : '<p class="small muted">No link yet. Make one to share by hand, or tick “Add the pack link” when you email or WhatsApp them.</p><button class="btn sm" id="pk-make">Make the link</button>');
        if (CL.$('#pk-make')) CL.$('#pk-make').onclick = function () { post('/prospects/' + id + '/pack/link').then(function (r) { linkCard(r.url); }).catch(fail); };
        if (CL.$('#pk-copy')) CL.$('#pk-copy').onclick = function () { (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).then(function () { CL.toast('Copied'); }).catch(function () { CL.toast('Select the link and copy it'); }); };
        if (CL.$('#pk-off')) CL.$('#pk-off').onclick = function () {
          if (!confirm('Turn this link off? It stops working straight away. A new link (a different address) can be made later.')) return;
          del('/prospects/' + id + '/pack/link').then(function () { p.pack_viewed_at = null; linkCard(null); CL.toast('Link turned off'); }).catch(fail);
        };
      }
      linkCard(p.pack_url);
      CL.$('#pk-print').onclick = function () {
        post('/prospects/' + id + '/pack/printed').catch(function () { /* printing still works */ });
        printFrame(d.title);
      };
      CL.$('#pk-pdf').onclick = function () {
        var b = this; CL.busy(b, true, 'Preparing…');
        CL.download('/collections/ops/prospects/' + id + '/pack.pdf', 'ops', d.filename)
          .then(function () { CL.busy(b, false); CL.toast('Downloaded. Noted in the prospect\'s history.'); })
          .catch(function (e) { CL.busy(b, false); fail(e); });
      };
    });
  }

  var P_FIELDS = [['org_name', 'Organisation', 'text', true], ['org_type', 'What they are', 'text'], ['city', 'City', 'text'], ['address', 'Address', 'text'],
    ['contact_name', 'Contact name (as published)', 'text'], ['contact_role', 'Their role', 'text'], ['email', 'Official email', 'email'],
    ['phone', 'Phone (mobile, for WhatsApp)', 'tel'], ['phone_note', 'Phone note', 'text'], ['fit_note', 'Why they fit', 'text'], ['source', 'Source', 'text'],
    ['next_follow_up', 'Next follow-up', 'date']];

  function prospectFields(p, statuses) {
    p = p || { segment: 'school', status: 'New' };
    return '<div class="grid2">' +
      '<div class="field"><label for="pf-segment">Segment</label><select id="pf-segment" name="segment">' + Object.keys(SEG_NAMES).map(function (k) {
        return '<option value="' + esc(k) + '"' + (k === p.segment ? ' selected' : '') + '>' + esc(SEG_NAMES[k]) + '</option>'; }).join('') + '</select></div>' +
      '<div class="field"><label for="pf-fit">Fit</label><select id="pf-fit" name="fit"><option value="">—</option>' + ['High', 'Medium', 'Low'].map(function (f) {
        return '<option' + (f === p.fit ? ' selected' : '') + '>' + f + '</option>'; }).join('') + '</select></div>' +
      P_FIELDS.map(function (f) {
        return '<div class="field"><label for="pf-' + f[0] + '">' + f[1] + '</label><input id="pf-' + f[0] + '" name="' + f[0] + '" type="' + f[2] + '"' + (f[3] ? ' required' : '') + ' value="' + esc(p[f[0]] || '') + '"></div>';
      }).join('') +
      '<div class="field"><label for="pf-status">Status</label><select id="pf-status" name="status">' + statuses.map(function (x) {
        return '<option' + (x === p.status ? ' selected' : '') + '>' + esc(x) + '</option>'; }).join('') + '</select></div></div>' +
      '<label class="check"><input type="checkbox" name="contact_confirmed"' + (p.contact_confirmed ? ' checked' : '') + '> I\'ve confirmed this person still holds the role. Greet them by name.</label>' +
      '<div class="field"><label for="pf-notes">Notes</label><textarea id="pf-notes" name="notes" style="min-height:70px">' + esc(p.notes || '') + '</textarea></div>';
  }

  function readProspect(form, listId) {
    var body = {};
    P_FIELDS.forEach(function (f) { body[f[0]] = form.elements[f[0]].value.trim() || null; });
    body.segment = form.elements.segment.value; body.fit = form.elements.fit.value || null; body.status = form.elements.status.value;
    body.notes = form.elements.notes.value.trim() || null; body.contact_confirmed = form.elements.contact_confirmed.checked; body.list_id = listId || null;
    return body;
  }

  function prospectForm() {
    return get('/prospects?status=__none__').then(function (d) {
      view.innerHTML = '<p><a href="#leads">← Leads</a></p><h1>Add prospect</h1>' +
        '<form class="card" id="pf"><p class="small muted" style="margin-top:0">Only an organisation\'s official, published contacts. No personal emails or numbers.</p>' +
        '<div class="field"><label for="pf-list">List</label><select id="pf-list"><option value="">No list</option>' + d.lists.map(function (l) { return '<option value="' + esc(l.id) + '">' + esc(l.name) + '</option>'; }).join('') + '</select></div>' +
        prospectFields(null, d.statuses) + '<div id="pf-msg"></div><button class="btn">Add prospect</button></form>';
      CL.$('#pf').onsubmit = function (e) {
        e.preventDefault();
        post('/prospects', readProspect(e.target, CL.$('#pf-list').value)).then(function (p) { location.hash = '#prospects/' + p.id; })
          .catch(function (err) { CL.$('#pf-msg').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
    });
  }

  function prospectDetail(id) {
    return Promise.all([get('/prospects/' + id), get('/prospects?status=__none__')]).then(function (res) {
      var d = res[0], p = d.prospect, dr = d.drafts, statuses = res[1].statuses;
      var tpl = 'intro', channel = p.email ? 'Email' : 'WhatsApp', attach = false, withLink = false;
      var aiDraft = null;  // what "Draft with AI" put in the box; Send stays off until the operator changes it
      view.innerHTML = '<div class="bar-in" style="min-height:0"><a href="#leads">← Leads</a><span class="row-btns">' + (p.pack_available ? '<a class="btn sm ghost" href="#prospects/' + esc(id) + '/pack">Document pack</a>' : '') + '<a class="btn sm ghost" href="#prospects/' + esc(id) + '/letter">Proposal letter</a></span></div>' +
        '<h1 style="margin-bottom:4px">' + esc(p.org_name) + '</h1><p class="muted" style="margin-top:0">' + esc(p.org_type || SEG_NAMES[p.segment] || '') + (p.city ? ' · ' + esc(p.city) : '') + ' · ' + ppill(p.status) +
        (p.fit ? ' <span class="pill ' + FIT_CLASS[p.fit] + '">' + esc(p.fit) + ' fit</span>' : '') + '</p>' +
        '<div class="card"><h2>Reach them</h2>' +
        '<p class="small">' + (p.email ? '✉︎ <a href="mailto:' + esc(p.email) + '">' + esc(p.email) + '</a> · ' : '') + (p.phone ? '☎︎ <a href="tel:' + esc(p.phone) + '">' + esc(p.phone) + '</a>' + (p.phone_note ? ' (' + esc(p.phone_note) + ')' : '') : '') +
        (p.address ? ' · ' + esc(p.address) : '') + (p.contact_name ? '<br>' + esc(p.contact_name) + (p.contact_role ? ', ' + esc(p.contact_role) : '') + (p.contact_confirmed ? '' : ' <span class="tiny muted">(not confirmed, so messages greet the role)</span>') : '') + '</p>' +
        '<div class="tabs" id="tpl">' + [['intro', 'First message'], ['follow_up', 'Follow-up'], ['custom', 'Blank']].map(function (t) { return '<button data-tpl="' + t[0] + '"' + (t[0] === tpl ? ' class="on"' : '') + '>' + t[1] + '</button>'; }).join('') + '</div>' +
        '<div class="tabs" id="chan">' + ['Email', 'WhatsApp'].map(function (c) { return '<button data-chan="' + c + '"' + (c === channel ? ' class="on"' : '') + '>' + c + '</button>'; }).join('') + '</div>' +
        '<div id="compose"></div></div>' +
        '<div class="card"><h2>Log a call, reply or note</h2><form id="lg"><div class="row-btns"><select name="channel" style="max-width:150px;min-height:38px" aria-label="Type"><option value="Call">Call</option><option value="Reply">They replied</option><option value="Note">Note</option></select></div>' +
        '<textarea name="body" required style="min-height:60px;margin-top:8px" placeholder="What was said?" aria-label="Details"></textarea><button class="btn sm" style="margin-top:8px">Save</button></form></div>' +
        '<div class="card"><h2>History</h2>' + (d.touches.length ? d.touches.map(function (t) {
          return '<div class="list-item"><div class="small"><b>' + esc(t.channel) + '</b> ' + (t.wa_status ? waPill(t.wa_status) + ' ' : t.status === 'Failed' ? '<span class="pill red">Failed</span> ' : '') + '<span class="muted">' + CL.datetime(t.created_at) + (t.by ? ' · ' + esc(t.by) : '') + '</span></div>' +
            (t.subject ? '<div class="small"><b>' + esc(t.subject) + '</b></div>' : '') + (t.body ? '<details><summary class="tiny muted">Show message</summary><div class="msg small">' + esc(t.body) + '</div></details>' : '') + ((t.wa_error || t.error) ? '<div class="tiny" style="color:var(--red)">' + esc(t.wa_error || t.error) + '</div>' : '') + '</div>';
        }).join('') : '<p class="muted">Nothing yet.</p>') + '</div>' +
        '<details class="card"><summary><b>Edit details</b></summary><form id="pe" style="margin-top:12px">' + prospectFields(p, statuses) +
        '<div class="row-btns"><button class="btn">Save</button>' + (ME.role === 'Admin' ? '<button type="button" class="btn ghost" id="pdel">Delete for good</button>' : '') + '</div></form></details>';

      // WhatsApp from the portal: inside their 24-hour window the typed text goes out; otherwise only
      // the approved template for First message / Follow-up, with its fixed wording.
      function waMode() {
        var w = d.whatsapp || {};
        if (!w.connected) return { stop: 'WhatsApp isn\'t connected yet. ' + (ME.role === 'Admin' ? 'Connect it under Channels.' : 'An Admin connects it under Channels.') };
        if (w.window_until) return { free: true, note: 'They messaged us on WhatsApp in the last 24 hours, so you can edit the text (until ' + CL.datetime(w.window_until) + ').' + (attach ? ' The pack goes as a PDF with your text as its caption (1,024 characters at most).' : '') };
        if (attach) {
          var pk = w.pack;
          if (!pk) return { stop: 'There\'s no WhatsApp template for this kind of organisation yet.' };
          if (pk.status !== 'APPROVED') return { stop: 'WhatsApp hasn\'t approved the document pack template (' + pk.name + ') yet: ' + pk.status.toLowerCase().replace(/_/g, ' ') + '. ' + (ME.role === 'Admin' ? 'Submit it under Channels (it needs the app ID), then Refresh status.' : 'An Admin submits it under Channels.') };
          return { pack: true, note: 'Goes out as the approved template ' + pk.name + ', with ' + p.org_name + '\'s pack as the PDF at the top. Its wording is fixed.' };
        }
        if (tpl === 'custom') return { stop: 'A typed message can only be sent within 24 hours of their last WhatsApp message. Use First message or Follow-up, which are approved templates.' };
        var status = (w.templates || {})[tpl], name = (w.names || {})[tpl];
        if (!status) return { stop: 'There\'s no WhatsApp template for this kind of organisation yet. Email them, or wait until they message us on WhatsApp.' };
        if (status !== 'APPROVED') return { stop: 'WhatsApp hasn\'t approved the ' + (tpl === 'intro' ? 'first message' : 'follow-up') + ' template (' + name + ') yet: ' + status.toLowerCase().replace(/_/g, ' ') + '. ' + (ME.role === 'Admin' ? 'Submit it under Channels, then Refresh status.' : 'An Admin submits it under Channels.') };
        return { note: 'Goes out as the approved template ' + name + '. Its wording is fixed; to change it, wait until they reply on WhatsApp.' };
      }
      function compose() {
        var blocked = d.blocked[channel], text = tpl === 'custom' ? { subject: '', email: '', whatsapp: '' } : dr[tpl];
        var winOpen = !!(d.whatsapp || {}).window_until;
        if (channel === 'WhatsApp' && withLink && !winOpen) withLink = false;
        var foot = channel === 'Email' ? dr.footer.email : dr.footer.whatsapp;
        aiDraft = null;
        var html = blocked ? '<div class="banner warn">' + esc(blocked) + '</div>' : '';
        var wm = channel === 'WhatsApp' ? waMode() : {};
        if (channel === 'Email') {
          html += '<div class="field"><label for="c-subj">Subject</label><input id="c-subj" type="text" value="' + esc(text.subject) + '"></div>' +
            '<div class="field"><label for="c-body">Message</label><textarea id="c-body" style="min-height:300px">' + esc(text.email) + '</textarea></div>';
        } else {
          if (!blocked && wm.stop) html += '<div class="banner warn">' + esc(wm.stop) + '</div>';
          if (wm.note) html += '<p class="small muted">' + esc(wm.note) + '</p>';
          var waText = attach && !winOpen && dr.pack ? dr.pack.whatsapp : text.whatsapp;  // outside the window the pack template's own wording
          html += '<div class="field"><label for="c-body">Message</label><textarea id="c-body" style="min-height:150px"' + (wm.free ? '' : ' readonly') + '>' + esc(waText) + '</textarea></div>';
        }
        if (p.pack_available) {
          var linkOff = channel === 'WhatsApp' && !winOpen;
          html += '<div class="pack-opts" style="margin:4px 0 8px"><label class="check"><input type="checkbox" id="c-attach"' + (attach ? ' checked' : '') + '> Attach the document pack (PDF)</label>' +
            '<label class="check"><input type="checkbox" id="c-link"' + (withLink ? ' checked' : '') + (linkOff ? ' disabled' : '') + '> Add the pack link' + (linkOff ? ' <span class="tiny muted">(only in typed WhatsApp text, within 24 hours of their last message)</span>' : '') + '</label>' +
            (withLink ? '<p class="tiny muted" style="margin:2px 0 0">Added after your text: “A short guide for ' + esc(p.org_name) + ' (how it works, pricing and a sample report): ' + esc(p.pack_url || 'their private link, made when you send') + '”</p>' : '') +
            ' <a class="tiny" href="#prospects/' + esc(id) + '/pack">Preview the pack</a></div>';
        }
        html += '<p class="tiny muted" style="margin:-4px 0 4px">Added automatically at the end:</p><div class="msg tiny">' + esc(foot.trim()) + '</div>' +
          '<div id="c-aim"></div><div class="row-btns" style="margin-top:12px">' + (channel === 'Email'
            ? '<button class="btn" id="c-send"' + (blocked ? ' disabled' : '') + '>Send email</button>'
            : '<button class="btn wa" id="c-wa"' + (blocked || wm.stop ? ' disabled' : '') + '>Send on WhatsApp</button>') +
          (!blocked && (channel === 'Email' || wm.free) ? '<button type="button" class="btn ghost" id="c-ai">Draft with AI</button>' : '') + '</div>';
        CL.$('#compose').innerHTML = html;
        aiButton();
        if (CL.$('#c-attach')) CL.$('#c-attach').onchange = function () { attach = this.checked; compose(); };
        if (CL.$('#c-link')) CL.$('#c-link').onchange = function () { withLink = this.checked; compose(); };
        var body = CL.$('#c-body');
        if (channel === 'Email') {
          CL.$('#c-send').onclick = function () {
            var b = this; if (!confirm('Send this email to ' + p.email + (attach ? ' with the document pack attached' : '') + '?')) return;
            CL.busy(b, true, 'Sending…');
            post('/prospects/' + id + '/email', { subject: CL.$('#c-subj').value, body: body.value, template_key: tpl, attach_pack: attach, include_link: withLink, ai_assisted: !!aiDraft })
              .then(function () { CL.toast('Email sent'); prospectDetail(id); }).catch(function (e) { CL.busy(b, false); fail(e); prospectDetail(id); });
          };
        } else {
          CL.$('#c-wa').onclick = function () {
            var b = this; if (!confirm('Send this on WhatsApp to ' + p.whatsapp + (attach ? ' with the document pack' : '') + '?')) return;
            CL.busy(b, true, 'Sending…');
            post('/prospects/' + id + '/whatsapp', { body: body.value, template_key: tpl, attach_pack: attach, include_link: withLink, ai_assisted: !!aiDraft })
              .then(function () { CL.toast('Sent on WhatsApp'); prospectDetail(id); }).catch(function (e) { CL.busy(b, false); fail(e); prospectDetail(id); });
          };
        }
      }
      // "Draft with AI": a first draft from a free model, written from the organisation's name, city, segment
      // and fit note only. It goes into the box above and nothing is sent: Send stays off until the operator
      // has changed the draft. If the AI isn't available the box is left exactly as it was.
      function aiButton() {
        var ai = CL.$('#c-ai'); if (!ai) return;
        var body = CL.$('#c-body'), subj = CL.$('#c-subj'), send = CL.$('#c-send') || CL.$('#c-wa'), was = send.disabled;
        var msg = function (kind, text) { CL.$('#c-aim').innerHTML = text ? '<div class="banner ' + kind + '">' + esc(text) + '</div>' : ''; };
        var edited = function () { return !aiDraft || body.value !== aiDraft.body || (subj && subj.value !== aiDraft.subject); };
        var lock = function () { send.disabled = was || !edited(); };
        body.addEventListener('input', lock); if (subj) subj.addEventListener('input', lock);
        ai.onclick = function () {
          var kind = attach ? 'cover' : tpl;
          if (body.value.trim() && !confirm('Replace the text in the box with an AI draft? You can still edit it before sending.')) return;
          CL.busy(ai, true, 'Drafting…'); msg('', '');
          post('/prospects/' + id + '/ai-draft', { channel: channel, kind: kind }).then(function (r) {
            CL.busy(ai, false);
            body.value = r.body;
            if (subj && r.subject) subj.value = r.subject;
            aiDraft = { body: body.value, subject: subj ? subj.value : null };
            lock();
            msg('info', 'AI draft' + (kind === 'cover' ? ' of a cover note for the pack' : '') + '. Read it, fix anything wrong and make it yours: Send stays off until you change it. Our footer is still added at the end.');
          }).catch(function (e) { CL.busy(ai, false); msg('bad', e.message || String(e)); });
        };
      }
      CL.$$('[data-tpl]').forEach(function (b) { b.onclick = function () { tpl = b.dataset.tpl; CL.$$('[data-tpl]').forEach(function (x) { x.classList.toggle('on', x === b); }); compose(); }; });
      CL.$$('[data-chan]').forEach(function (b) { b.onclick = function () { channel = b.dataset.chan; CL.$$('[data-chan]').forEach(function (x) { x.classList.toggle('on', x === b); }); compose(); }; });
      compose();
      CL.$('#lg').onsubmit = function (e) {
        e.preventDefault();
        post('/prospects/' + id + '/log', CL.formJSON(e.target)).then(function () { CL.toast('Saved'); prospectDetail(id); }).catch(fail);
      };
      CL.$('#pe').onsubmit = function (e) {
        e.preventDefault();
        put('/prospects/' + id, readProspect(e.target, p.list_id)).then(function () { CL.toast('Saved'); prospectDetail(id); }).catch(fail);
      };
      if (CL.$('#pdel')) CL.$('#pdel').onclick = function () {
        if (!confirm('Delete ' + p.org_name + ' and its history for good? To just stop contact, set the status to "Do not contact".')) return;
        del('/prospects/' + id).then(function () { location.hash = '#leads'; }).catch(fail);
      };
    });
  }

  // ---------------------------------------------------------------- Facebook Page posts
  var FB_PILL = { 'Draft': '', 'Pending approval': 'amber', 'Rejected': 'red', 'Scheduled': 'amber', 'Published': 'green', 'Failed': 'red', 'Cancelled': '' };

  function renderFacebookChannel() {
    var box = CL.$('#fbcard');
    return get('/channels/facebook').then(function (f) {
      box.innerHTML = '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">Facebook Page' + (f.page_name ? ' · ' + esc(f.page_name) : '') + '</h2>' +
        '<span class="pill ' + (f.connected ? 'green' : 'red') + '">' + (f.connected ? 'Connected' : 'Not connected') + '</span></div>' +
        '<p class="small muted">Lets the team post to the Page from the Facebook tab. In Meta Business Settings, give a system user access to the Page, then generate a token for the app with <b>pages_manage_posts</b> and <b>pages_read_engagement</b>, and paste it here. The Page ID is under the Page\'s About → Page transparency.</p>' +
        (f.page_link ? '<p class="small"><a href="' + esc(f.page_link) + '" target="_blank" rel="noopener">Open the Page on Facebook</a></p>' : '') +
        '<form id="fbf"><div class="field"><label for="fbp">Page ID</label><input id="fbp" name="page_id" type="text" inputmode="numeric" value="' + esc(f.page_id) + '"></div>' +
        '<div class="field"><label for="fbt">Page access token</label><input id="fbt" name="access_token" type="password" autocomplete="off" placeholder="' + (f.has_token ? 'Saved. Leave blank to keep it.' : 'Paste the token from Meta') + '"></div>' +
        '<div class="field"><label for="fbs">App secret (for Page messages)</label><input id="fbs" name="app_secret" type="password" autocomplete="off" placeholder="' + (f.has_app_secret ? 'Saved. Leave blank to keep it.' : 'App settings → Basic → App secret') + '"></div>' +
        '<div id="fbm"></div><button class="btn">Save and check</button></form>' +
        '<h3 style="margin-top:18px">Page messages (Messenger)</h3>' +
        '<p class="small muted">Messages people send the Page appear in the Inbox next to WhatsApp and email, and someone in ops can reply from there. We never message anyone who hasn\'t written to the Page first. Replies go within 24 hours of their last message; from 24 hours to 7 days only a personal reply with Messenger\'s human agent tag (no promotion). The token needs <b>pages_messaging</b> and <b>pages_manage_metadata</b> too, and replies after 24 hours need Meta\'s Human Agent permission (App Review).</p>' +
        '<p class="small">In the Meta app\'s Messenger → Webhooks, use this callback URL and verify token, and subscribe to <span class="mono">messages</span>, <span class="mono">messaging_postbacks</span>, <span class="mono">message_deliveries</span> and <span class="mono">message_reads</span>:</p>' +
        '<div class="field"><label>Callback URL</label><input type="text" readonly value="' + esc(f.messenger_webhook_url || '') + '"></div>' +
        '<div class="field"><label>Verify token</label><input type="text" readonly class="mono" value="' + esc(f.verify_token || '') + '"></div>' +
        '<p class="small">' + (f.messenger_subscribed_at ? 'Page subscribed to messages ' + CL.datetime(f.messenger_subscribed_at) + '. ' : 'The Page isn\'t subscribed to messages yet. ') +
        (f.messenger_last_webhook_at ? 'Last event from Facebook ' + CL.datetime(f.messenger_last_webhook_at) + '.' : 'No events from Facebook yet.') + '</p>' +
        '<div id="fbsm"></div><button type="button" class="btn ghost" id="fbsub"' + (f.messenger_ready ? '' : ' disabled title="Connect the Page and save the app secret first"') + '>' + (f.messenger_subscribed_at ? 'Subscribe the Page again' : 'Subscribe the Page to messages') + '</button></div>';
      CL.$('#fbsub').onclick = function () {
        var b = CL.$('#fbsub'); CL.busy(b, true, 'Subscribing…');
        post('/channels/facebook/messenger/subscribe').then(function () {
          renderFacebookChannel().then(function () { CL.$('#fbsm').innerHTML = '<div class="banner ok">The Page is subscribed. New messages will appear in the Inbox.</div>'; });
        }).catch(function (err) { CL.busy(b, false); CL.$('#fbsm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
      CL.$('#fbf').onsubmit = function (ev) {
        ev.preventDefault();
        var body = CL.formJSON(ev.target); if (!body.access_token) delete body.access_token; if (!body.app_secret) delete body.app_secret;
        var b = CL.$('#fbf button'); CL.busy(b, true, 'Checking…');
        put('/channels/facebook', body).then(function (r) {
          renderFacebookChannel().then(function () {
            CL.$('#fbm').innerHTML = r.check_error ? '<div class="banner bad">Saved, but Facebook said: ' + esc(r.check_error) + '</div>'
              : (r.connected ? '<div class="banner ok">Saved. Facebook confirmed the Page' + (r.page_name ? ' “' + esc(r.page_name) + '”' : '') + '.' + (r.note ? ' ' + esc(r.note) : '') + '</div>' : '<div class="banner info">Saved.</div>');
          });
        }).catch(function (err) { CL.busy(b, false); CL.$('#fbm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
    }).catch(fail);
  }

  function fbWhen(iso) {
    // ISO (UTC) → "YYYY-MM-DDTHH:MM" in Lagos time (UTC+1, no daylight saving) for the datetime input.
    if (!iso) return '';
    var d = new Date(new Date(iso).getTime() + 3600 * 1000);
    return d.toISOString().slice(0, 16);
  }

  R.facebook = function () {
    return get('/facebook/posts').then(function (d) {
      var editing = null, aiDraft = null;  // aiDraft: the text "Draft with AI" put in the post box
      var pending = d.posts.filter(function (p) { return p.status === 'Pending approval'; }).length;
      view.innerHTML = '<div class="bar-in" style="min-height:0;margin-bottom:8px"><h1 style="margin:0">Facebook</h1>' +
        (d.page.page_link ? '<a class="btn sm ghost" href="' + esc(d.page.page_link) + '" target="_blank" rel="noopener">Open the Page</a>' : '') + '</div>' +
        (d.connected ? '' : '<div class="banner info">The Facebook Page isn\'t connected yet. ' + (ME.role === 'Admin' ? 'Connect it under <a href="#channels">Channels</a>.' : 'An Admin connects it under Channels.') + ' You can still write drafts.</div>') +
        '<p class="muted small">' + (d.need_approval ? (ME.role === 'Admin' ? 'Ops send posts to an Admin for approval; you can publish directly.' : 'Posts go to an Admin for approval before they\'re published.') : 'Anyone in ops can publish.') +
        ' Never name, picture or identify anyone who owes money: posts with a debtor\'s name or phone number are refused, but images can\'t be checked, so check them yourself.</p>' +
        '<div class="card" id="fbc"></div>' +
        '<h2>Posts' + (pending && ME.role === 'Admin' ? ' <span class="pill amber">' + pending + ' to approve</span>' : '') + '</h2><div id="fbl"></div>';

      function composer(p) {
        editing = p || null;
        p = p || { message: '', link: '', scheduled_for: null };
        var known = Object.keys(d.links).filter(function (k) { return d.links[k] === p.link; })[0];
        var linkSel = p.link ? (known || 'custom') : '';
        var verb = d.can_publish ? '' : 'approval';
        aiDraft = null;
        CL.$('#fbc').innerHTML = '<h2 style="margin-top:0">' + (editing ? 'Edit post' : 'New post') + '</h2><form id="fbx">' +
          '<div class="field"><label for="fx-sc">Shout-out to a client (optional)</label><div class="row-btns"><select id="fx-sc" style="max-width:320px;min-height:38px"><option value="">Loading clients…</option></select>' +
          '<button type="button" class="btn sm ghost" id="fx-ai" disabled>Draft with AI</button></div>' +
          '<p class="tiny muted">A free AI model drafts a thank-you post from the client\'s name, city and segment only. Only name a client publicly with their permission. Nothing is posted until you edit it and click ' + (d.can_publish ? 'Publish' : 'Send for approval') + '.</p><div id="fx-aim"></div></div>' +
          '<div class="field"><label for="fx-m">Post</label><textarea id="fx-m" name="message" rows="6" style="min-height:0" maxlength="5000" required>' + esc(p.message) + '</textarea><p class="tiny muted" id="fx-n"></p></div>' +
          '<div class="field"><label for="fx-ls">Link</label><select id="fx-ls"><option value="">No link</option>' +
          Object.keys(d.links).map(function (k) { return '<option value="' + esc(k) + '"' + (k === linkSel ? ' selected' : '') + '>' + esc(k) + '</option>'; }).join('') +
          '<option value="custom"' + (linkSel === 'custom' ? ' selected' : '') + '>Another web address…</option></select>' +
          '<input id="fx-l" type="url" placeholder="https://" style="margin-top:6px;' + (linkSel === 'custom' ? '' : 'display:none') + '" value="' + esc(linkSel === 'custom' ? p.link : '') + '"></div>' +
          '<div class="field"><label for="fx-i">Image (optional, JPG or PNG, 5 MB max)</label>' +
          (editing && editing.has_image ? '<div id="fx-cur"><img src="' + esc(editing.image_url) + '" alt="" style="max-width:220px;border-radius:8px;display:block;margin-bottom:6px"><label class="check"><input type="checkbox" name="remove_image"> Remove this image</label></div>' : '') +
          '<input id="fx-i" name="image" type="file" accept="image/jpeg,image/png"><img id="fx-pv" alt="" style="max-width:220px;border-radius:8px;display:none;margin-top:6px"></div>' +
          '<div class="field"><label>When</label><div class="row-btns"><label class="check"><input type="radio" name="when" value="now"' + (p.scheduled_for ? '' : ' checked') + '> Now</label>' +
          '<label class="check"><input type="radio" name="when" value="later"' + (p.scheduled_for ? ' checked' : '') + '> Schedule</label>' +
          '<input id="fx-t" type="datetime-local" style="max-width:240px;' + (p.scheduled_for ? '' : 'display:none') + '" value="' + esc(fbWhen(p.scheduled_for)) + '"></div><p class="tiny muted">Lagos time. Between 10 minutes and 30 days from now. Facebook publishes it at that time.</p></div>' +
          '<div id="fx-msg"></div><div class="row-btns">' +
          (d.can_publish ? '<button type="button" class="btn" data-go="publish" id="fx-pub">Publish now</button>' : '<button type="button" class="btn" data-go="submit">Send for approval</button>') +
          '<button type="button" class="btn ghost" data-go="draft">Save draft</button>' + (editing ? '<button type="button" class="btn ghost" id="fx-x">Cancel editing</button>' : '') + '</div></form>';
        var form = CL.$('#fbx'), m = CL.$('#fx-m');
        // Publish / Send for approval stay off after an AI draft until the text has been changed.
        var lockGo = function () {
          var off = !!aiDraft && m.value === aiDraft;
          CL.$$('[data-go="publish"],[data-go="submit"]', form).forEach(function (b) { b.disabled = off; });
        };
        var count = function () { CL.$('#fx-n').textContent = m.value.length + ' / 5000'; lockGo(); }; count(); m.oninput = count;
        var aiMsg = function (kind, text) { CL.$('#fx-aim').innerHTML = text ? '<div class="banner ' + kind + '">' + esc(text) + '</div>' : ''; };
        get('/facebook/shoutout-clients').then(function (sc) {
          var sel = CL.$('#fx-sc'); if (!sel) return;
          sel.innerHTML = sc.clients.length ? '<option value="">Pick a client…</option>' + sc.clients.map(function (c) {
            return '<option value="' + esc(c.id) + '">' + esc(c.name) + (c.city ? ' · ' + esc(c.city) : '') + '</option>';
          }).join('') : '<option value="">No approved clients yet</option>';
          sel.onchange = function () { CL.$('#fx-ai').disabled = !sel.value; };
        }).catch(function () { var sel = CL.$('#fx-sc'); if (sel) sel.innerHTML = '<option value="">Couldn\'t load clients</option>'; });
        CL.$('#fx-ai').onclick = function () {
          var b = this, cid = CL.$('#fx-sc').value; if (!cid) return;
          if (m.value.trim() && !confirm('Replace the post text with an AI draft? You can still edit it.')) return;
          CL.busy(b, true, 'Drafting…'); aiMsg('', '');
          post('/facebook/ai-shoutout', { client_id: cid }).then(function (r) {
            CL.busy(b, false);
            m.value = r.body; aiDraft = m.value; count();
            aiMsg('info', 'AI draft. Check every word (no debts, nobody who owes money), make it yours, and make sure the client is happy to be named. Publishing stays off until you change it.');
          }).catch(function (e) { CL.busy(b, false); aiMsg('bad', e.message || String(e)); });
        };
        CL.$('#fx-ls').onchange = function () { CL.$('#fx-l').style.display = this.value === 'custom' ? '' : 'none'; };
        var label = function () {
          var later = form.elements.when.value === 'later';
          CL.$('#fx-t').style.display = later ? '' : 'none';
          var pb = CL.$('#fx-pub'); if (pb) pb.textContent = later ? 'Schedule' : 'Publish now';
        };
        CL.$$('input[name="when"]', form).forEach(function (r) { r.onchange = label; }); label();
        CL.$('#fx-i').onchange = function () {
          var f = this.files[0], pv = CL.$('#fx-pv');
          if (f) { pv.src = URL.createObjectURL(f); pv.style.display = 'block'; } else { pv.style.display = 'none'; }
        };
        var x = CL.$('#fx-x'); if (x) x.onclick = function () { composer(null); };
        CL.$$('[data-go]', form).forEach(function (b) {
          b.onclick = function () {
            var go = b.dataset.go, later = form.elements.when.value === 'later';
            if (!m.value.trim()) { CL.toast('Write the post first.'); return; }
            if (later && !CL.$('#fx-t').value) { CL.toast('Pick a date and time, or choose Now.'); return; }
            if (go === 'publish' && !confirm(later ? 'Schedule this post on the Facebook Page?' : 'Publish this post on the Facebook Page now? Everyone will see it.')) return;
            var fd = new FormData();
            fd.append('message', m.value);
            if (aiDraft) fd.append('ai_assisted', 'true');
            var sel = CL.$('#fx-ls').value;
            fd.append('link', sel === 'custom' ? CL.$('#fx-l').value.trim() : (sel ? d.links[sel] : ''));
            fd.append('scheduled_for', later ? CL.$('#fx-t').value : '');
            var file = CL.$('#fx-i').files[0]; if (file) fd.append('image', file);
            var rm = form.elements.remove_image; if (rm && rm.checked) fd.append('remove_image', 'true');
            CL.busy(b, true, go === 'publish' ? 'Posting…' : 'Saving…');
            var req;
            if (editing) {
              req = CL.api('/collections/ops/facebook/posts/' + editing.id, { auth: 'ops', method: 'PUT', form: fd }).then(function (r) {
                return go === 'draft' ? r : post('/facebook/posts/' + r.id + '/' + go);
              });
            } else {
              fd.append('action', go);
              req = CL.api('/collections/ops/facebook/posts', { auth: 'ops', method: 'POST', form: fd });
            }
            req.then(function (r) {
              CL.toast({ Published: 'Published on Facebook', Scheduled: 'Scheduled', 'Pending approval': 'Sent for approval', Draft: 'Draft saved' }[r.status] || 'Saved');
              R.facebook();
            }).catch(function (err) {
              CL.busy(b, false);
              CL.$('#fx-msg').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>';
              if (err.status === 502) list();  // the failed attempt is kept as a post
            });
          };
        });
      }

      function list() {
        return get('/facebook/posts').then(function (dd) {
          d = dd;
          CL.$('#fbl').innerHTML = d.posts.length ? d.posts.map(function (p) {
            var when = p.status === 'Published' ? 'Published ' + CL.datetime(p.published_at) : (p.scheduled_for ? (p.status === 'Scheduled' ? 'Goes out ' : 'For ') + CL.datetime(p.scheduled_for) : '');
            var btns = [];
            if (p.permalink) btns.push('<a class="btn sm ghost" href="' + esc(p.permalink) + '" target="_blank" rel="noopener">View on Facebook</a>');
            if (p.can_publish) btns.push('<button class="btn sm" data-act="publish" data-id="' + p.id + '">' + (p.status === 'Pending approval' ? 'Approve and ' : '') + (p.scheduled_for ? 'schedule' : 'publish').replace(/^./, function (c) { return p.status === 'Pending approval' ? c : c.toUpperCase(); }) + '</button>');
            if (p.can_submit) btns.push('<button class="btn sm" data-act="submit" data-id="' + p.id + '">Send for approval</button>');
            if (p.can_edit) btns.push('<button class="btn sm ghost" data-act="edit" data-id="' + p.id + '">Edit</button>');
            if (p.can_reject) btns.push('<button class="btn sm ghost" data-act="reject" data-id="' + p.id + '">Reject</button>');
            if (p.can_cancel) btns.push('<button class="btn sm ghost" data-act="cancel" data-id="' + p.id + '">Cancel schedule</button>');
            if (p.can_delete) btns.push('<button class="btn sm ghost" data-act="delete" data-id="' + p.id + '">Delete</button>');
            return '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><span class="pill ' + (FB_PILL[p.status] || '') + '">' + esc(p.status) + '</span>' +
              '<span class="tiny muted">' + esc(when) + '</span></div>' +
              '<div class="msg small" style="margin-top:8px">' + esc(p.message) + '</div>' +
              (p.image_url ? '<img src="' + esc(p.image_url) + '" alt="" style="max-width:220px;border-radius:8px;display:block;margin-top:8px">' : '') +
              (p.link ? '<p class="small" style="margin:8px 0 0">🔗 <a href="' + esc(p.link) + '" target="_blank" rel="noopener">' + esc(p.link) + '</a></p>' : '') +
              '<p class="tiny muted" style="margin:8px 0 0">By ' + esc(p.created_by || '—') + (p.approved_by ? ' · approved by ' + esc(p.approved_by) : '') + (p.published_by && !p.approved_by ? ' · posted by ' + esc(p.published_by) : '') + '</p>' +
              (p.error ? '<div class="banner bad small" style="margin-top:8px">' + esc(p.error) + '</div>' : '') +
              (p.reject_reason ? '<div class="banner warn small" style="margin-top:8px">Rejected: ' + esc(p.reject_reason) + '</div>' : '') +
              (btns.length ? '<div class="row-btns" style="margin-top:10px">' + btns.join('') + '</div>' : '') + '</div>';
          }).join('') : '<p class="muted">No posts yet.</p>';
          CL.$$('[data-act]', CL.$('#fbl')).forEach(function (b) {
            b.onclick = function () {
              var id = b.dataset.id, act = b.dataset.act, p = d.posts.filter(function (x) { return x.id === id; })[0];
              var done = function (msg) { return function () { CL.toast(msg); R.facebook(); }; };
              var oops = function (err) { CL.busy(b, false); fail(err); list(); };
              if (act === 'edit') { composer(p); CL.$('#fbc').scrollIntoView({ behavior: 'smooth' }); return; }
              if (act === 'publish') {
                if (!confirm(p.scheduled_for ? 'Schedule this post on the Facebook Page?' : 'Publish this post on the Facebook Page now? Everyone will see it.')) return;
                CL.busy(b, true, 'Posting…'); post('/facebook/posts/' + id + '/publish').then(done(p.scheduled_for ? 'Scheduled' : 'Published on Facebook')).catch(oops);
              } else if (act === 'submit') {
                post('/facebook/posts/' + id + '/submit').then(done('Sent for approval')).catch(oops);
              } else if (act === 'reject') {
                var why = prompt('Why is it rejected? The writer will see this.'); if (!why) return;
                post('/facebook/posts/' + id + '/reject', { reason: why }).then(done('Rejected')).catch(oops);
              } else if (act === 'cancel') {
                if (!confirm('Cancel this scheduled post? It won\'t go out.')) return;
                post('/facebook/posts/' + id + '/cancel').then(done('Schedule cancelled')).catch(oops);
              } else if (act === 'delete') {
                if (!confirm('Delete this post from the list?')) return;
                del('/facebook/posts/' + id).then(done('Deleted')).catch(oops);
              }
            };
          });
        });
      }
      composer(null);
      return list();
    });
  };

  // ---------------------------------------------------------------- Shoutouts (schools and estates)
  var SH_PILL = { 'Draft': '', 'Approved': 'amber', 'Published': 'green', 'Failed': 'red' };
  var SH_REMINDER = 'Get the school\'s or estate\'s permission before posting a shoutout. Recording it on the client doesn\'t gate anything, so ask first every time.';

  function consentSummary(c) {
    if (!c) return '<span class="pill red">No permission on record</span>';
    var parts = [['name', c.allow_name], ['logo', c.allow_logo], ['quote', c.allow_quote], ['photo', c.allow_photo]];
    return '<span class="small">Agreed by <b>' + esc(c.consented_by) + '</b>' + (c.consented_by_role ? ' (' + esc(c.consented_by_role) + ')' : '') +
      ' on ' + CL.date(c.consented_on) + (c.how ? ' · ' + esc(c.how) : '') + '</span> ' +
      parts.map(function (p) { return '<span class="pill ' + (p[1] ? 'green' : 'red') + '">' + (p[1] ? '✓ ' : '✗ ') + p[0] + '</span>'; }).join(' ');
  }

  function reminderBanner(list) {
    return list && list.length ? '<div class="banner warn small" style="margin-top:8px">' + list.map(esc).join(' ') + '</div>' : '';
  }

  // The consent form and history, inside a box. onSaved runs after a record is added.
  function consentBox(box, clientId, onSaved) {
    return get('/clients/' + clientId + '/consent').then(function (d) {
      var today = new Date(Date.now() + 3600 * 1000).toISOString().slice(0, 10);
      box.innerHTML = '<p style="margin:0 0 6px">' + consentSummary(d.current) + '</p>' +
        (d.current && d.current.note ? '<p class="tiny muted" style="margin:0 0 6px">' + esc(d.current.note) + '</p>' : '') +
        '<details><summary class="small">' + (d.current ? 'Record a change (or a withdrawal)' : 'Record permission') + '</summary>' +
        '<div data-consent style="margin-top:8px"><div class="row-btns"><div class="field" style="flex:1;min-width:180px"><label>Who agreed</label><input type="text" name="consented_by" maxlength="160" placeholder="e.g. Mrs Funke Bello"></div>' +
        '<div class="field" style="flex:1;min-width:160px"><label>Their role</label><input type="text" name="consented_by_role" maxlength="120" placeholder="e.g. Proprietress"></div></div>' +
        '<div class="row-btns"><div class="field"><label>When</label><input name="consented_on" type="date" required max="' + today + '" value="' + today + '"></div>' +
        '<div class="field"><label>How</label><select name="how"><option value="">—</option>' + d.how_options.map(function (h) { return '<option>' + esc(h) + '</option>'; }).join('') + '</select></div></div>' +
        '<div class="field"><label>What may be used</label><div class="row-btns">' + ['name', 'logo', 'quote', 'photo'].map(function (k) {
          return '<label class="check"><input type="checkbox" name="allow_' + k + '"> ' + k.charAt(0).toUpperCase() + k.slice(1) + '</label>';
        }).join('') + '</div><p class="tiny muted">To withdraw permission, record it again with nothing ticked. The newest record is the one in force.</p></div>' +
        '<div class="field"><label>Note</label><input type="text" name="note" maxlength="2000" placeholder="e.g. Reply to our email of 3 Nov"></div>' +
        '<button type="button" class="btn sm" data-consent-save>Save record</button></div>' +
        (d.history.length > 1 ? '<p class="tiny muted" style="margin-top:8px">Earlier: ' + d.history.slice(1).map(function (h) {
          return esc(h.consented_by) + ' on ' + CL.date(h.consented_on) + ' (' + ['name', 'logo', 'quote', 'photo'].filter(function (k) { return h['allow_' + k]; }).join(', ') + (['name', 'logo', 'quote', 'photo'].some(function (k) { return h['allow_' + k]; }) ? '' : 'nothing') + ')';
        }).join(' · ') + '</p>' : '') + '</details>';
      // A div, not a form: on the Shoutouts page this box sits inside the shoutout form, and browsers drop nested forms.
      CL.$('[data-consent-save]', box).onclick = function () {
        var f = {};
        CL.$$('[name]', CL.$('[data-consent]', box)).forEach(function (el) { f[el.name] = el; });
        if (f.consented_by.value.trim().length < 2) { CL.toast('Enter who agreed.'); return; }
        if (!f.consented_on.value) { CL.toast('Enter the date they agreed.'); return; }
        var body = { consented_by: f.consented_by.value, consented_by_role: f.consented_by_role.value || null,
          consented_on: f.consented_on.value, how: f.how.value || null, note: f.note.value || null };
        ['name', 'logo', 'quote', 'photo'].forEach(function (k) { body['allow_' + k] = f['allow_' + k].checked; });
        post('/clients/' + clientId + '/consent', body).then(function () {
          CL.toast('Permission recorded'); consentBox(box, clientId, onSaved); if (onSaved) onSaved();
        }).catch(fail);
      };
    });
  }

  function shoutoutCard(s, opts) {
    var btns = [];
    if (s.facebook && s.facebook.permalink) btns.push('<a class="btn sm ghost" href="' + esc(s.facebook.permalink) + '" target="_blank" rel="noopener">View on Facebook</a>');
    if (s.can_approve) btns.push('<button class="btn sm" data-sact="approve" data-id="' + s.id + '">Approve</button>');
    if (s.can_publish) btns.push('<button class="btn sm" data-sact="publish" data-id="' + s.id + '">' + (s.status === 'Failed' ? 'Try Facebook again' : 'Publish to Facebook') + '</button>');
    if (s.can_download) btns.push('<button class="btn sm ghost" data-sact="pack" data-id="' + s.id + '">Download pack (WhatsApp)</button>');
    if (s.can_edit && opts.edit) btns.push('<button class="btn sm ghost" data-sact="edit" data-id="' + s.id + '">Edit</button>');
    if (s.can_delete) btns.push('<button class="btn sm ghost" data-sact="delete" data-id="' + s.id + '">Delete</button>');
    var when = s.status === 'Published' ? 'Published ' + CL.datetime(s.published_at) : (s.approved_at ? 'Approved ' + CL.datetime(s.approved_at) : 'Started ' + CL.datetime(s.created_at));
    return '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><span><span class="pill ' + (SH_PILL[s.status] || '') + '">' + esc(s.status) + '</span>' +
      (opts.client ? ' <b>' + esc(s.client_name) + '</b>' : '') + (s.ai_assisted ? ' <span class="pill">AI-assisted</span>' : '') + '</span><span class="tiny muted">' + esc(when) + '</span></div>' +
      '<div class="row-btns" style="margin-top:8px;align-items:flex-start">' + (s.image_url ? '<img src="' + esc(s.image_url) + '" alt="" style="width:140px;border-radius:8px">' : '<span class="tiny muted">No share image yet</span>') +
      '<div class="msg small" style="flex:1;min-width:200px">' + esc(s.caption || s.body) + '</div></div>' +
      '<p class="tiny muted" style="margin:8px 0 0">By ' + esc(s.created_by || '—') + (s.approved_by ? ' · approved by ' + esc(s.approved_by) : '') +
      (s.pack_downloaded_at ? ' · pack downloaded ' + CL.datetime(s.pack_downloaded_at) : '') + '</p>' +
      reminderBanner(s.status !== 'Published' ? s.reminders : []) +
      (s.error ? '<div class="banner bad small" style="margin-top:8px">' + esc(s.error) + '</div>' : '') +
      (btns.length ? '<div class="row-btns" style="margin-top:10px">' + btns.join('') + '</div>' : '') + '</div>';
  }

  function bindShoutoutButtons(root, rows, reload, onEdit) {
    CL.$$('[data-sact]', root).forEach(function (b) {
      b.onclick = function () {
        var id = b.dataset.id, act = b.dataset.sact, s = rows.filter(function (x) { return x.id === id; })[0];
        var oops = function (err) { CL.busy(b, false); fail(err); reload(); };
        var warn = s.reminders && s.reminders.length ? '\n\nReminder: ' + s.reminders.join(' ') : '\n\nReminder: make sure the client has given permission.';
        if (act === 'edit') { onEdit(s); return; }
        if (act === 'approve') {
          if (!confirm('Approve this shoutout exactly as it is (text, image and caption)? It isn\'t posted yet.' + warn)) return;
          post('/shoutouts/' + id + '/approve').then(function () { CL.toast('Approved'); reload(); }).catch(oops);
        } else if (act === 'publish') {
          if (!confirm('Publish this shoutout on the Facebook Page now? Everyone will see it.' + warn)) return;
          CL.busy(b, true, 'Posting…'); post('/shoutouts/' + id + '/publish').then(function () { CL.toast('Published on Facebook'); reload(); }).catch(oops);
        } else if (act === 'pack') {
          CL.download('/collections/ops/shoutouts/' + id + '/pack.zip', 'ops', 'waterline-shoutout-' + (s.client_name || 'client').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '.zip')
            .then(function () { CL.toast('Pack downloaded: post it by hand to WhatsApp Status or the Channel'); reload(); }).catch(fail);
        } else if (act === 'delete') {
          if (!confirm('Delete this shoutout?')) return;
          del('/shoutouts/' + id).then(function () { CL.toast('Deleted'); reload(); }).catch(oops);
        }
      };
    });
  }

  // Word-wraps text on the canvas; returns the y after the last line.
  function wrapText(ctx, text, x, y, maxW, lineH, maxLines) {
    var words = String(text || '').split(/\s+/), line = '', lines = [];
    words.forEach(function (w) {
      var t = line ? line + ' ' + w : w;
      if (ctx.measureText(t).width > maxW && line) { lines.push(line); line = w; } else { line = t; }
    });
    if (line) lines.push(line);
    if (maxLines && lines.length > maxLines) { lines = lines.slice(0, maxLines); lines[maxLines - 1] = lines[maxLines - 1].replace(/\s*\S*$/, '') + '…'; }
    lines.forEach(function (l, i) { ctx.fillText(l, x, y + i * lineH); });
    return y + lines.length * lineH;
  }

  function loadImg(src, cross) {
    return new Promise(function (ok) {
      if (!src) return ok(null);
      var im = new Image(); if (cross) im.crossOrigin = 'anonymous';
      im.onload = function () { ok(im); }; im.onerror = function () { ok(null); }; im.src = src;
    });
  }

  // Draws the 1080×1080 share image and resolves to a PNG blob. A logo the browser won't let us
  // export (another site without CORS) is left out, and `notes` says so.
  function drawShareImage(o) {
    var cv = document.createElement('canvas'); cv.width = 1080; cv.height = 1080;
    var ctx = cv.getContext('2d'), notes = [], F = 'Geist, "Helvetica Neue", Arial, sans-serif';
    var fontsReady = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
    return fontsReady.then(function () { return Promise.all([loadImg(o.logo, true), loadImg(o.photo, false)]); }).then(function (imgs) {
      var logo = imgs[0], photo = imgs[1];
      function paint(withLogo) {
        var g = ctx.createLinearGradient(0, 0, 1080, 1080); g.addColorStop(0, '#0f6b4f'); g.addColorStop(1, '#0a4a37');
        ctx.fillStyle = g; ctx.fillRect(0, 0, 1080, 1080);
        var top = 90;
        if (photo) {
          var h = 470, r = Math.max(1080 / photo.width, h / photo.height), w = photo.width * r, ph = photo.height * r;
          ctx.save(); ctx.beginPath(); ctx.rect(0, 0, 1080, h); ctx.clip();
          ctx.drawImage(photo, (1080 - w) / 2, (h - ph) / 2, w, ph); ctx.restore();
          top = h + 70;
        }
        ctx.fillStyle = 'rgba(255,255,255,.85)'; ctx.font = '600 30px ' + F; ctx.textBaseline = 'alphabetic';
        if (!photo) ctx.fillText(o.kicker.toUpperCase(), 80, top);
        if (withLogo && logo) {
          var lr = Math.min(160 / logo.width, 160 / logo.height), lw = logo.width * lr, lh = logo.height * lr;
          ctx.fillStyle = '#fff'; ctx.fillRect(1080 - 80 - lw - 20, photo ? 490 - lh : 50, lw + 20, lh + 20);
          ctx.drawImage(logo, 1080 - 80 - lw - 10, (photo ? 490 - lh : 50) + 10, lw, lh);
        }
        ctx.fillStyle = '#fff'; ctx.font = '700 ' + (photo ? 64 : 84) + 'px ' + F;
        var y = wrapText(ctx, o.headline, 80, top + (photo ? 10 : 110), withLogo && logo && !photo ? 720 : 920, photo ? 74 : 96, photo ? 2 : 4);
        if (o.quote) {
          ctx.font = 'italic 400 ' + (photo ? 34 : 40) + 'px ' + F; ctx.fillStyle = 'rgba(255,255,255,.92)';
          y = wrapText(ctx, '“' + o.quote + '”', 80, y + 40, 920, photo ? 44 : 52, photo ? 3 : 5);
          if (o.quoteBy) { ctx.font = '500 30px ' + F; ctx.fillStyle = 'rgba(255,255,255,.75)'; ctx.fillText('— ' + o.quoteBy, 80, y + 14); }
        }
        ctx.fillStyle = 'rgba(255,255,255,.15)'; ctx.fillRect(80, 960, 920, 2);
        ctx.fillStyle = '#fff'; ctx.font = '700 34px ' + F; ctx.fillText('Waterline Collections', 80, 1018);
        ctx.font = '400 26px ' + F; ctx.fillStyle = 'rgba(255,255,255,.8)'; ctx.textAlign = 'right'; ctx.fillText('waterline.ng/collections', 1000, 1016); ctx.textAlign = 'left';
      }
      function toBlob() { return new Promise(function (ok, no) { try { cv.toBlob(function (b) { b ? ok(b) : no(new Error('Couldn\'t make the image.')); }, 'image/png'); } catch (e) { no(e); } }); }
      if (o.logo && !logo) notes.push('The logo couldn\'t be loaded, so the image was made without it.');
      paint(true);
      return toBlob().catch(function () {
        notes.push('The browser won\'t let us use the logo from that web address, so the image was made without it.');
        paint(false); return toBlob();
      }).then(function (blob) { return { blob: blob, notes: notes, usedLogo: !!logo && notes.length === 0 }; });
    });
  }

  R.shoutouts = function () {
    return get('/shoutouts').then(function (d) {
      var editing = null, aiDraft = null, shareBlob = null, usedLogo = false, usedPhoto = false;
      var clientsById = {}; d.clients.forEach(function (c) { clientsById[c.id] = c; });
      // A shoutout whose client is no longer listed (suspended, say) can still be edited.
      d.shoutouts.forEach(function (s) {
        if (!clientsById[s.client_id]) clientsById[s.client_id] = { id: s.client_id, name: s.client_name, segment: s.segment, segment_label: SEG_NAMES[s.segment] || s.segment, consent: null, logo_url: null, hidden: true };
      });
      view.innerHTML = '<h1>Shoutouts</h1>' +
        '<div class="banner warn"><b>Permission first.</b> ' + esc(SH_REMINDER) + '</div>' +
        '<p class="muted small">Thank-you and welcome posts about school and estate clients. Pick a client, write the post (or start with AI), make the share image and caption, then a person approves it. ' +
        (d.can_approve ? 'You can approve and publish.' : 'An Admin approves and publishes.') +
        ' Publish goes to the Facebook Page; the pack (image + caption) is for posting by hand to WhatsApp Status or the WhatsApp Channel, which the WhatsApp API can\'t post to. ' +
        'Shoutouts naming anyone in our debtor records, or with any phone number other than Waterline\'s, are refused; images can\'t be checked, so check them yourself.</p>' +
        (d.connected ? '' : '<div class="banner info small">The Facebook Page isn\'t connected yet, so only the pack can be used for now.</div>') +
        '<div class="card" id="shc"></div><h2>Shoutouts</h2><div id="shl"></div>';

      function composer(s) {
        editing = s || null; aiDraft = null; shareBlob = null; usedLogo = !!(s && s.uses_logo); usedPhoto = !!(s && s.uses_photo);
        s = s || { client_id: CL.param('client') || '', body: '', headline: '', quote: '', quote_by: '', caption: '' };
        CL.$('#shc').innerHTML = '<h2 style="margin-top:0">' + (editing ? 'Edit shoutout' : 'New shoutout') + '</h2><form id="shx">' +
          '<div class="field"><label for="sh-c">1. Client</label><select id="sh-c"' + (editing ? ' disabled' : '') + ' style="max-width:360px">' +
          (d.clients.length || editing ? '<option value="">Pick a school or estate…</option>' + Object.keys(clientsById).map(function (k) { return clientsById[k]; }).filter(function (c) { return !c.hidden || c.id === s.client_id; }).map(function (c) {
            return '<option value="' + esc(c.id) + '"' + (c.id === s.client_id ? ' selected' : '') + '>' + esc(c.name) + (c.city ? ' · ' + esc(c.city) : '') + ' (' + esc(c.segment_label) + ')</option>';
          }).join('') : '<option value="">No approved school or estate clients yet</option>') + '</select><div id="sh-consent" style="margin-top:8px"></div></div>' +
          '<div class="field"><label for="sh-b">2. Post</label><div class="row-btns" style="margin-bottom:6px"><button type="button" class="btn sm ghost" id="sh-ai">Draft with AI</button>' +
          '<span class="tiny muted">Optional. A free AI model writes a first draft from the client\'s name, city and segment only.</span></div><div id="sh-aim"></div>' +
          '<textarea id="sh-b" rows="5" maxlength="2000" style="min-height:0">' + esc(s.body) + '</textarea></div>' +
          '<div class="field"><label>3. Share image and caption</label>' +
          '<div class="row-btns"><div class="field" style="flex:2;min-width:220px"><label for="sh-h" class="small">Headline on the image</label><input id="sh-h" type="text" maxlength="120" value="' + esc(s.headline || '') + '" placeholder="e.g. Welcome to Waterline, Greenfield School!"></div></div>' +
          '<div class="row-btns"><div class="field" style="flex:2;min-width:220px"><label for="sh-q" class="small">Quote (optional)</label><input id="sh-q" type="text" maxlength="400" value="' + esc(s.quote || '') + '"></div>' +
          '<div class="field" style="flex:1;min-width:160px"><label for="sh-qb" class="small">Quote by</label><input id="sh-qb" type="text" maxlength="160" value="' + esc(s.quote_by || '') + '" placeholder="e.g. The Principal"></div></div>' +
          '<div class="row-btns"><label class="check" id="sh-lgw"><input type="checkbox" id="sh-lg"' + (usedLogo ? ' checked' : '') + '> Use the client\'s logo</label>' +
          '<div class="field" style="margin:0"><label for="sh-ph" class="small">Photo (optional, JPG or PNG)</label><input id="sh-ph" type="file" accept="image/jpeg,image/png"></div></div>' +
          '<div class="row-btns" style="margin-top:8px"><button type="button" class="btn sm" id="sh-gen">Generate image and caption</button>' +
          '<label class="small" style="margin:0">or upload your own: <input id="sh-up" type="file" accept="image/jpeg,image/png"></label></div>' +
          '<div id="sh-genm"></div>' +
          '<div class="row-btns" style="margin-top:8px;align-items:flex-start"><img id="sh-pv" alt="Share image preview" style="width:240px;border-radius:8px;' + (editing && editing.image_url ? '' : 'display:none') + '" src="' + esc(editing && editing.image_url || '') + '">' +
          '<div class="field" style="flex:1;min-width:220px"><label for="sh-cap" class="small">Caption (Facebook text and WhatsApp caption)</label><textarea id="sh-cap" rows="6" maxlength="2000" style="min-height:0">' + esc(s.caption || '') + '</textarea></div></div></div>' +
          '<div id="sh-rem"></div><div id="sh-msg"></div><div class="row-btns"><button type="button" class="btn" id="sh-save">' + (editing ? 'Save changes' : 'Save draft') + '</button>' +
          (editing ? '<button type="button" class="btn ghost" id="sh-x">Cancel editing</button>' : '') + '</div>' +
          '<p class="tiny muted">Saved shoutouts appear below. ' + (editing && editing.status === 'Approved' ? 'Saving changes sends it back for approval. ' : '') + 'Nothing is posted until someone clicks Approve and then Publish or downloads the pack.</p></form>';
        var sel = CL.$('#sh-c'), body = CL.$('#sh-b');
        var current = function () { return clientsById[sel.value]; };
        var showClient = function () {
          var c = current(), box = CL.$('#sh-consent');
          CL.$('#sh-ai').disabled = !c;
          CL.$('#sh-lgw').style.display = c && c.logo_url ? '' : 'none';
          if (!c) { box.innerHTML = ''; return; }
          box.innerHTML = '<p class="small muted">Loading permission…</p>';
          consentBox(box, c.id, function () { get('/shoutouts').then(function (dd) { d = dd; dd.clients.forEach(function (x) { clientsById[x.id] = x; }); remind(); }); }).catch(fail);
          if (!CL.$('#sh-h').value) CL.$('#sh-h').value = 'Welcome to Waterline Collections, ' + c.name + '!';
          remind();
        };
        var remind = function () {
          var c = current(), consent = c && c.consent, out = [];
          if (c && !consent) out.push('No permission is on record for ' + c.name + '. Get the ' + c.segment + '\'s permission before posting.');
          if (consent) {
            if (!consent.allow_name) out.push('The permission on record doesn\'t cover using their name.');
            if (CL.$('#sh-lg').checked && !consent.allow_logo) out.push('It doesn\'t cover the logo.');
            if (CL.$('#sh-q').value.trim() && !consent.allow_quote) out.push('It doesn\'t cover quotes.');
            if ((CL.$('#sh-ph').files[0] || usedPhoto) && !consent.allow_photo) out.push('It doesn\'t cover photos.');
          }
          CL.$('#sh-rem').innerHTML = reminderBanner(out);
        };
        // Save stays off after an AI draft until the text has been changed.
        var lock = function () { CL.$('#sh-save').disabled = !!aiDraft && body.value === aiDraft; };
        sel.onchange = showClient; body.oninput = lock; CL.$('#sh-q').oninput = remind; CL.$('#sh-lg').onchange = remind; CL.$('#sh-ph').onchange = remind;
        showClient();
        CL.$('#sh-ai').onclick = function () {
          var b = this, c = current(); if (!c) return;
          if (body.value.trim() && !confirm('Replace the post text with an AI draft? You can still edit it.')) return;
          CL.busy(b, true, 'Drafting…'); CL.$('#sh-aim').innerHTML = '';
          post('/facebook/ai-shoutout', { client_id: c.id }).then(function (r) {
            CL.busy(b, false); body.value = r.body; aiDraft = body.value; lock();
            CL.$('#sh-aim').innerHTML = '<div class="banner info small">AI draft. Check every word (no debts, nobody who owes money, no phone numbers) and make it yours. Saving stays off until you change it.</div>';
          }).catch(function (e) { CL.busy(b, false); CL.$('#sh-aim').innerHTML = '<div class="banner bad small">' + esc(e.message || String(e)) + '</div>'; });
        };
        CL.$('#sh-gen').onclick = function () {
          var b = this, c = current();
          if (!c) { CL.toast('Pick a client first.'); return; }
          if (!body.value.trim()) { CL.toast('Write the post first.'); return; }
          var photoFile = CL.$('#sh-ph').files[0];
          CL.busy(b, true, 'Making…');
          drawShareImage({ kicker: c.segment === 'estate' ? 'Estate shoutout' : 'School shoutout', headline: CL.$('#sh-h').value.trim() || c.name,
            quote: CL.$('#sh-q').value.trim(), quoteBy: CL.$('#sh-qb').value.trim(),
            logo: CL.$('#sh-lg').checked && c.logo_url ? c.logo_url : null, photo: photoFile ? URL.createObjectURL(photoFile) : null
          }).then(function (r) {
            CL.busy(b, false); shareBlob = r.blob; usedLogo = r.usedLogo; usedPhoto = !!photoFile;
            var pv = CL.$('#sh-pv'); pv.src = URL.createObjectURL(r.blob); pv.style.display = 'block';
            CL.$('#sh-up').value = '';
            var cap = CL.$('#sh-cap');
            if (!cap.value.trim() || confirm('Replace the caption with one made from the post?')) cap.value = body.value.trim() + '\n\n' + (d.links[c.segment] || '');
            CL.$('#sh-genm').innerHTML = r.notes.length ? '<div class="banner info small">' + r.notes.map(esc).join(' ') + '</div>' : '';
            remind();
          }).catch(function (e) { CL.busy(b, false); fail(e); });
        };
        CL.$('#sh-up').onchange = function () {
          var f = this.files[0]; if (!f) return;
          shareBlob = f; usedLogo = false; usedPhoto = false;
          var pv = CL.$('#sh-pv'); pv.src = URL.createObjectURL(f); pv.style.display = 'block';
        };
        var x = CL.$('#sh-x'); if (x) x.onclick = function () { composer(null); };
        CL.$('#sh-save').onclick = function () {
          var b = this, c = current();
          if (!c) { CL.toast('Pick a client first.'); return; }
          if (!body.value.trim()) { CL.toast('Write the post first.'); return; }
          var fd = new FormData();
          if (!editing) fd.append('client_id', c.id);
          fd.append('body', body.value); fd.append('headline', CL.$('#sh-h').value); fd.append('quote', CL.$('#sh-q').value);
          fd.append('quote_by', CL.$('#sh-qb').value); fd.append('caption', CL.$('#sh-cap').value);
          fd.append('uses_logo', usedLogo ? 'true' : 'false'); fd.append('uses_photo', usedPhoto ? 'true' : 'false');
          if (aiDraft) fd.append('ai_assisted', 'true');
          if (shareBlob) fd.append('image', shareBlob, shareBlob.name || 'share.png');
          CL.busy(b, true, 'Saving…');
          CL.api('/collections/ops/shoutouts' + (editing ? '/' + editing.id : ''), { auth: 'ops', method: editing ? 'PUT' : 'POST', form: fd }).then(function () {
            CL.toast(editing && editing.status === 'Approved' ? 'Saved: it needs approving again' : 'Saved'); R.shoutouts();
          }).catch(function (err) { CL.busy(b, false); CL.$('#sh-msg').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
        };
      }

      function list() {
        return get('/shoutouts').then(function (dd) {
          d = dd;
          var box = CL.$('#shl');
          box.innerHTML = d.shoutouts.length ? d.shoutouts.map(function (s) { return shoutoutCard(s, { client: true, edit: true }); }).join('') : '<p class="muted">No shoutouts yet.</p>';
          bindShoutoutButtons(box, d.shoutouts, list, function (s) { composer(s); CL.$('#shc').scrollIntoView({ behavior: 'smooth' }); });
        });
      }
      composer(null);
      return list();
    });
  };

  var CFG_HINTS = {
    facebook_posts_need_approval: 'true: Ops send Facebook posts to an Admin for approval. false: Ops publish directly. Admins can always publish.',
    leads_digest_recipients: 'Team WhatsApp numbers that get the daily leads digest (Leads → Send today\'s digest). The digest is never sent to any other number. Example: ["+2348031234567"], or just the numbers, one per line. If you\'re on Meta\'s test number, each must also be on its allowed list.'
  };

  R.config = function () {
    return get('/config').then(function (cfg) {
      var admin = ME.role === 'Admin';
      view.innerHTML = '<h1>Config</h1>' + (admin ? '' : '<div class="banner info">Only Waterline Admin can change these.</div>') +
        Object.keys(cfg).map(function (k) {
          return '<div class="card" data-cfg="' + k + '"><h3>' + esc(k.replace(/_/g, ' ')) + '</h3>' + (CFG_HINTS[k] ? '<p class="small muted">' + CFG_HINTS[k] + '</p>' : '') + '<textarea data-val autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" style="min-height:' + (typeof cfg[k] === 'object' ? 120 : 48) + 'px"' + (admin ? '' : ' disabled') + '>' + esc(JSON.stringify(cfg[k], null, typeof cfg[k] === 'object' ? 1 : 0)) + '</textarea>' +
            (admin ? '<button class="btn sm" data-save style="margin-top:6px">Save</button>' : '') + '</div>';
        }).join('');
      CL.$$('[data-cfg] [data-save]').forEach(function (b) {
        b.onclick = function () {
          var card = b.closest('[data-cfg]'), val;
          // Phones (iOS especially) turn " into “ ” as you type; JSON needs straight quotes.
          var raw = CL.$('[data-val]', card).value.replace(/[\u201C\u201D\u201E\u201F\u2033]/g, '"').replace(/[\u2018\u2019\u201A\u201B\u2032]/g, "'");
          try { val = JSON.parse(raw); } catch (e) {
            if (card.dataset.cfg !== 'leads_digest_recipients') { CL.toast('That isn\'t valid JSON'); return; }
            val = raw.split(/[\n,;]+/).map(function (x) { return x.replace(/[\[\]"']/g, '').trim(); }).filter(Boolean);  // plain numbers are fine here
          }
          put('/config/' + card.dataset.cfg, { value: val }).then(function (r) {
            var v = r.value; CL.$('[data-val]', card).value = JSON.stringify(v, null, typeof v === 'object' ? 1 : 0); CL.toast('Saved');
          }).catch(fail);
        };
      });
    });
  };

  // Downloads of the free School Fee Tracker's offline copy (/fee-tracker/): the email given and the file.
  var FT_FILE = { html: 'Offline copy (.html)', zip: 'Starter pack (.zip)' };
  R.downloads = function () {
    return get('/fee-tracker-downloads').then(function (d) {
      view.innerHTML = '<h1>Fee tracker downloads</h1>' +
        '<p class="muted small">Everyone who downloaded the free School Fee Tracker from <a href="/fee-tracker/" target="_blank" rel="noopener">waterline.ng/fee-tracker</a>. ' +
        'The page asks for an email only; the tracker\'s fee records stay on the school\'s computer and never come here. They agreed to hear about tracker updates.</p>' +
        '<div class="stats"><div class="stat"><b>' + d.total + '</b><span>Downloads</span></div><div class="stat"><b>' + d.unique_emails + '</b><span>Different emails</span></div>' +
        '<div class="stat"><b>' + d.last_7_days + '</b><span>In the last 7 days</span></div><div class="stat"><b>' + d.html + ' · ' + d.zip + '</b><span>Offline copy · starter pack</span></div></div>' +
        '<div class="card table-wrap"><table><thead><tr><th>When</th><th>Email</th><th>File</th></tr></thead><tbody>' +
        (d.downloads.length ? d.downloads.map(function (r) {
          return '<tr><td class="small nowrap">' + CL.datetime(r.created_at) + '</td><td class="small"><a href="mailto:' + esc(r.email) + '">' + esc(r.email) + '</a>' +
            (r.returning ? ' <span class="pill">Downloaded before</span>' : '') + '</td><td class="small">' + esc(FT_FILE[r.file] || r.file) + '</td></tr>';
        }).join('') : '<tr><td colspan="3" class="muted">No downloads yet.</td></tr>') + '</tbody></table></div>';
    });
  };

  R.audit = function () {
    return get('/audit?limit=200').then(function (rows) {
      view.innerHTML = '<h1>Audit log</h1><div class="card"><h2>Export</h2><div class="row-btns"><input type="date" id="as" aria-label="From"><input type="date" id="ae" aria-label="To"><button class="btn ghost" id="exp">Download CSV</button></div></div>' +
        '<div class="card table-wrap"><table><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead><tbody>' +
        rows.map(function (r) {
          return '<tr><td class="small nowrap">' + CL.datetime(r.created_at) + '</td><td class="small">' + esc(r.actor_type) + '</td><td class="small mono">' + esc(r.action) + '</td><td class="small">' + esc(r.entity) + '</td><td class="tiny mono" style="max-width:380px;word-break:break-all">' + esc(r.after || '') + '</td></tr>';
        }).join('') + '</tbody></table></div>';
      CL.$('#exp').onclick = function () {
        var qs = []; if (CL.$('#as').value) qs.push('start=' + CL.$('#as').value); if (CL.$('#ae').value) qs.push('end=' + CL.$('#ae').value);
        CL.download('/collections/ops/audit.csv' + (qs.length ? '?' + qs.join('&') : ''), 'ops', 'collections-audit.csv').catch(fail);
      };
    });
  };

  function waSend(id) { return post('/queue/' + id + '/whatsapp'); }
  var WA_LABEL = { sent: ['Sent', 'green'], delivered: ['Delivered', 'blue'], read: ['Read', 'green'], failed: ['Failed', 'red'] };
  function waPill(status, error) {
    var l = WA_LABEL[(status || '').toLowerCase()] || [status, ''];
    return '<span class="pill ' + l[1] + '"' + (error ? ' title="' + esc(error) + '"' : '') + '>' + esc(l[0]) + '</span>' + (error ? ' <span class="tiny muted">' + esc(error) + '</span>' : '');
  }

  // ---------------------------------------------------------------- inbox / outbox / channels
  var INBOX_VIEW = 'needs_reply';
  function splitQuoted(body) {
    var lines = String(body || '').split('\n'), i;
    for (i = 0; i < lines.length; i++) {
      var t = lines[i].trim();
      if (t.charAt(0) === '>' || /^On .{0,200}wrote:$/i.test(t) || /^-{2,}\s*Original Message/i.test(t)) break;
    }
    var top = lines.slice(0, i).join('\n').trim();
    return top ? [top, lines.slice(i).join('\n').trim()] : [String(body || ''), ''];
  }
  var AUTO = { opted_out: 'Opted out automatically (they replied STOP)', do_not_contact: 'Marked Do not contact (they replied no thanks)', auto_reply: 'Automatic reply' };

  // One Inbox for every conversation: what people sent us and what we sent them (email, WhatsApp,
  // and outreach marked sent by hand), plus the full sent log and replies logged by hand.
  var INBOX_TABS = [['needs_reply', 'Needs reply'], ['everyone', 'All conversations'], ['unmatched', 'Not matched'], ['sent', 'Sent log'], ['logged', 'Logged replies']];
  R.inbox = function () {
    var parts = location.hash.split('/'), selType = parts[1], selId = parts[2];
    if (selId && (INBOX_VIEW === 'sent' || INBOX_VIEW === 'logged')) INBOX_VIEW = 'everyone';
    var listView = INBOX_VIEW === 'sent' || INBOX_VIEW === 'logged' ? 'needs_reply' : INBOX_VIEW;  // every list comes with the counts
    return get('/inbox?view=' + listView).then(function (d) {
      var c = d.counts, banner = '';
      if (!d.connected) banner = '<div class="banner info">' + (ME.role === 'Admin' ? 'Email replies will appear here once the collections mailbox is connected. Set it up under <a href="#channels">Settings → Channels</a>.' : 'Email replies will appear here once an Admin connects the collections mailbox.') + '</div>';
      else if (d.check_error || d.last_error) banner = '<div class="banner warn">Couldn\'t check the mailbox: ' + esc(d.check_error || d.last_error) + '</div>';
      var count = { needs_reply: ' (' + c.needs_reply + ')', unmatched: ' (' + c.unmatched + ')' };
      view.innerHTML = '<h1>Inbox</h1>' + banner +
        '<div class="row-btns" style="justify-content:space-between;align-items:center;margin-bottom:12px"><div class="tabs" style="margin:0">' +
        INBOX_TABS.map(function (t) {
          return '<button data-iv="' + t[0] + '"' + (t[0] === INBOX_VIEW ? ' class="on"' : '') + '>' + t[1] + (count[t[0]] || '') + '</button>';
        }).join('') + '</div><span class="small muted">' + (d.last_check_at ? 'Checked ' + CL.datetime(d.last_check_at) + ' ' : '') +
        (d.connected ? '<button class="btn sm ghost" id="ibchk">Check mail now</button>' : '') + '</span></div><div id="ibv"></div>';
      CL.$$('[data-iv]').forEach(function (b) {
        b.onclick = function () { INBOX_VIEW = b.dataset.iv; if (location.hash === '#inbox') R.inbox().catch(fail); else location.hash = '#inbox'; };
      });
      var chk = CL.$('#ibchk');
      if (chk) chk.onclick = function () { chk.disabled = true; post('/inbox/check').then(function (r) { CL.toast(r.new + ' new'); R.inbox(); }).catch(function (e) { fail(e); chk.disabled = false; }); };
      if (INBOX_VIEW === 'sent') return sentLog();
      if (INBOX_VIEW === 'logged') return loggedReplies();
      CL.$('#ibv').innerHTML = '<div class="ib' + (selId ? ' open' : '') + '"><div class="card ib-list">' + (d.conversations.length ? d.conversations.map(function (v) {
        var on = v.type === selType && v.id === selId, chan = v.last_channel || v.channel;
        return '<button class="ib-conv' + (on ? ' on' : '') + '" data-ct="' + esc(v.type) + '" data-ci="' + esc(v.id) + '"><b>' + esc(v.name) + (v.unhandled ? '<span class="ib-new" aria-label="needs reply"></span>' : '') + '</b>' +
          '<span class="small muted">' + esc(v.kind) + (v.client_name ? ' · ' + esc(v.client_name) : '') + (chan ? ' · ' + esc(chan) : '') + ' · ' + CL.datetime(v.last_at || v.received_at) + '</span>' +
          '<span class="small">' + (v.last_direction === 'out' ? '<span class="muted">You: </span>' : '') + esc(v.auto_action ? (AUTO[v.auto_action] || v.auto_action) : v.preview) + '</span></button>';
      }).join('') : '<p class="muted" style="padding:14px">' + (INBOX_VIEW === 'needs_reply' ? 'Nothing waiting for a reply.' : 'No messages.') + '</p>') + '</div>' +
        '<div class="ib-thread" id="ibt">' + (selId ? '<p class="muted">Loading…</p>' : '<div class="card"><p class="muted">Pick a conversation to see everything sent to and received from that person, on WhatsApp, Messenger and email, and to reply.</p></div>') + '</div></div>';
      CL.$$('[data-ct]').forEach(function (b) { b.onclick = function () { location.hash = '#inbox/' + b.dataset.ct + '/' + b.dataset.ci; }; });
      if (selId) loadThread(selType, selId);
    });
  };

  function loadThread(type, id) {
    var box = CL.$('#ibt');
    get('/inbox/thread?type=' + encodeURIComponent(type) + '&id=' + encodeURIComponent(id)).then(function (t) {
      var p = t.party;
      var head = '<div class="row-btns" style="align-items:center"><a class="btn sm ghost" href="#inbox">← All</a><h2 style="margin:0">' + esc(p.name) + '</h2>' + CL.pill(p.kind) + '</div>' +
        '<p class="small muted" style="margin:6px 0 0">' + [p.client_name && esc(p.client_name), p.reference_code && '<span class="mono">' + esc(p.reference_code) + '</span>',
          p.balance != null && 'Balance ' + naira(p.balance), p.status && esc(p.status)].filter(Boolean).join(' · ') + '</p>';
      var timeline = t.messages.concat((t.logged_replies || []).map(function (l) { return { direction: 'note', at: l.at, logged: l }; }));
      timeline.sort(function (a, b) { return String(a.at || '').localeCompare(String(b.at || '')); });
      var msgs = timeline.map(function (m) {
        if (m.logged) {
          return '<div class="ib-b note"><span class="meta">Reply logged by hand · ' + CL.datetime(m.at) + '</span>' + CL.pill(m.logged.category) + (m.logged.note ? ' ' + esc(m.logged.note) : '') + '</div>';
        }
        var q = m.direction === 'in' ? splitQuoted(m.body) : [m.body, ''];
        var who = m.direction === 'in' ? esc(m.from || '') : (m.by ? esc(m.by) : 'Waterline');
        var status = m.direction !== 'out' || !m.status ? ''
          : (m.channel === 'WhatsApp' || m.channel === 'Messenger') && WA_LABEL[m.status] ? ' · ' + waPill(m.status) + (m.kind === 'HUMAN_AGENT' ? ' <span class="tiny muted">human agent tag</span>' : '')
          : m.status !== 'Sent' ? ' · <span class="pill' + (m.status === 'Marked sent' ? '' : ' red') + '">' + esc(m.status === 'Logged' ? 'Not sent' : m.status) + '</span>' : '';
        return '<div class="ib-b ' + m.direction + '"><span class="meta">' + who + ' · ' + esc(m.channel) + ' · ' + CL.datetime(m.at) + status +
          (m.subject ? '<br><b>' + esc(m.subject) + '</b>' : '') + '</span>' + esc(q[0]) +
          (q[1] ? '<details><summary>Show quoted text</summary>' + esc(q[1]) + '</details>' : '') +
          (m.attachments && m.attachments.length ? '<span class="meta">Attachments (open in webmail): ' + m.attachments.map(esc).join(', ') + '</span>' : '') +
          (m.auto_action ? '<span class="meta">' + esc(AUTO[m.auto_action] || m.auto_action) + '</span>' : '') +
          (m.error && m.channel !== 'WhatsApp' ? '<span class="meta">' + esc(m.error) + '</span>' : '') + '</div>';
      }).join('');
      var rp = t.reply || {}, waOpen = rp.whatsapp_connected && rp.whatsapp_number && rp.whatsapp_until;
      var chans = [];
      if (rp.whatsapp_connected && rp.whatsapp_number) chans.push('WhatsApp');
      if (rp.email) chans.push('Email');
      // Messenger: only people who messaged the Page (rp.messenger), and only while a reply window is open.
      var fbOk = rp.messenger_connected && rp.messenger, fbAgent = fbOk && !rp.messenger_until && rp.messenger_human_agent_until;
      if (fbOk) chans.unshift('Messenger');
      var fbOpen = fbOk && (rp.messenger_until || rp.messenger_human_agent_until);
      var chan = waOpen ? 'WhatsApp' : fbOpen ? 'Messenger' : (rp.email ? 'Email' : chans[0]);
      var LABEL = { WhatsApp: ['Reply by WhatsApp', 'Send on WhatsApp'], Messenger: ['Reply on Messenger', 'Send on Messenger'], Email: ['Reply by email', 'Send email'] };
      function fbHint() {
        if (rp.messenger_until) return 'Messenger chat open until ' + CL.datetime(rp.messenger_until) + '.';
        if (fbAgent) return 'Their last message was more than 24 hours ago. Until ' + CL.datetime(rp.messenger_human_agent_until) +
          ' you can still reply yourself with Messenger\'s human agent tag: only a personal answer to what they asked, with no promotion, offers or reminders.' +
          '<label class="check" style="margin-top:6px"><input type="checkbox" id="ibha"> This is my own reply to their enquiry, with no promotional content</label>';
        return 'Their last Messenger message was more than 7 days ago, so Messenger won\'t accept a reply until they message the Page again.';
      }
      var canReply = !p.opted_out && chans.length && t.messages.some(function (m) { return m.direction === 'in'; });
      function waHint() {
        return rp.whatsapp_until ? 'WhatsApp chat open until ' + CL.datetime(rp.whatsapp_until) + '. After that, WhatsApp only allows approved templates.'
          : 'Their last WhatsApp message was more than 24 hours ago, so WhatsApp won\'t accept a typed reply.' + (rp.email ? ' Reply by email instead.' : '');
      }
      var open = p.type === 'account' ? '<a class="btn ghost" href="#clients">Find account</a>' : p.type === 'prospect' ? '<a class="btn ghost" href="#prospects/' + esc(p.id) + '">Open prospect</a>' : '';
      var compose = p.opted_out ? '<div class="banner warn">' + (p.type === 'prospect' ? 'This organisation asked not to be contacted.' : 'This person asked us to stop messaging them.') + '</div>'
        : canReply ? '<form id="ibr">' + (chans.length > 1 ? '<div class="tabs" id="ibch">' + chans.map(function (c) { return '<button type="button" data-ch="' + c + '"' + (c === chan ? ' class="on"' : '') + '>' + c + '</button>'; }).join('') + '</div>' : '') +
          '<div class="field"><label for="ibbody" id="iblbl">' + LABEL[chan][0] + '</label><textarea id="ibbody" name="body" required maxlength="6000" placeholder="Write your reply…"></textarea>' +
          '<p class="hint" id="ibwa"' + (chan === 'WhatsApp' ? '' : ' hidden') + '>' + waHint() + '</p>' +
          (fbOk ? '<div class="hint" id="ibfb"' + (chan === 'Messenger' ? '' : ' hidden') + '>' + fbHint() + '</div>' : '') +
          (p.type === 'account' ? '<p class="hint">Checked for wording before it sends. Replies to people who wrote in don\'t count toward outreach limits.</p>' : '') + '</div>' +
          '<div id="ibm"></div><div class="row-btns"><button class="btn" id="ibsend">' + LABEL[chan][1] + '</button><button type="button" class="btn ghost" id="ibdone">Mark done without replying</button>' +
          open + '</div></form>'
        : '<p class="small muted">' + (p.type === 'prospect' ? 'They haven\'t written back yet. Send a new message from the prospect\'s page.' : p.type === 'account' ? 'They haven\'t written back yet. New messages to debtors go out through the Outreach queue.' : 'Nothing to reply to yet.') + '</p>' +
          (open ? '<div class="row-btns">' + open + '</div>' : '');
      box.innerHTML = '<div class="card">' + head + '<div class="ib-msgs">' + (msgs || '<p class="muted">No messages yet.</p>') + '</div>' + compose + '</div>';
      var f = CL.$('#ibr');
      if (f) {
        f.onsubmit = function (e) {
          e.preventDefault();
          var ha = CL.$('#ibha');
          if (chan === 'Messenger' && !fbOpen) { CL.$('#ibm').innerHTML = '<div class="banner bad">Messenger won\'t accept a reply until they message the Page again.</div>'; return; }
          if (chan === 'Messenger' && fbAgent && !(ha && ha.checked)) {
            CL.$('#ibm').innerHTML = '<div class="banner bad">Tick the box to confirm this is your own reply to their enquiry, with no promotional content.</div>'; return;
          }
          var btn = CL.$('button.btn', f); btn.disabled = true;
          post('/inbox/reply', { type: type, id: id, channel: chan, body: CL.$('#ibbody').value, human_agent: chan === 'Messenger' && !!(ha && ha.checked) }).then(function () { CL.toast('Sent'); R.inbox(); })
            .catch(function (err) { btn.disabled = false; CL.$('#ibm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
        };
        CL.$$('[data-ch]', f).forEach(function (b) {
          b.onclick = function () {
            chan = b.dataset.ch;
            CL.$$('[data-ch]', f).forEach(function (x) { x.classList.toggle('on', x === b); });
            CL.$('#iblbl').textContent = LABEL[chan][0];
            CL.$('#ibsend').textContent = LABEL[chan][1];
            CL.$('#ibwa').hidden = chan !== 'WhatsApp';
            if (CL.$('#ibfb')) CL.$('#ibfb').hidden = chan !== 'Messenger';
          };
        });
        CL.$('#ibdone').onclick = function () { post('/inbox/done', { type: type, id: id }).then(function () { CL.toast('Marked done'); location.hash = '#inbox'; }).catch(fail); };
      }
      var last = CL.$$('.ib-b', box).pop(); if (last && window.innerWidth > 760) last.scrollIntoView({ block: 'nearest' });
    }).catch(function (e) { box.innerHTML = '<div class="banner bad">' + esc(e.message) + '</div>'; });
  }

  // Inbox → Sent log (was the Outbox): every message sent, newest first.
  var OUTBOX_FILTER = '';
  function sentLog() {
    var q = OUTBOX_FILTER === 'failed' ? '?failed=true' : OUTBOX_FILTER ? '?channel=' + OUTBOX_FILTER : '';
    return get('/outbox' + q).then(function (rows) {
      function st(r) {
        var cls = { Sent: 'green', Read: 'green', Delivered: 'blue', 'Marked sent': '' }[r.status];
        if (cls === undefined) cls = 'red';
        return '<span class="pill ' + cls + '"' + (r.error ? ' title="' + esc(r.error) + '"' : '') + '>' + esc(r.status === 'Logged' ? 'Not sent' : r.status) + '</span>';
      }
      CL.$('#ibv').innerHTML = '<p class="muted">Everything sent from the portal. WhatsApp and Messenger messages sent from the portal show Sent, Delivered or Read. SMS sent from the Waterline phone and then marked sent show “Marked sent”. Click a name to open the conversation.</p>' +
        '<div class="tabs">' + [['', 'All'], ['Email', 'Email'], ['WhatsApp', 'WhatsApp'], ['Messenger', 'Messenger'], ['SMS', 'SMS'], ['failed', 'Failed or not sent']].map(function (t) {
          return '<button data-of="' + t[0] + '"' + (t[0] === OUTBOX_FILTER ? ' class="on"' : '') + '>' + t[1] + '</button>';
        }).join('') + '</div>' +
        '<div class="card table-wrap"><table><thead><tr><th>When</th><th>Channel</th><th>To</th><th>What</th><th>By</th><th>Status</th></tr></thead><tbody>' +
        (rows.length ? rows.map(function (r) {
          var to = r.party_type && r.party_id ? '<a href="#inbox/' + esc(r.party_type) + '/' + esc(r.party_id) + '">' + esc(r.to) + '</a>' : esc(r.to);
          return '<tr><td class="small nowrap">' + CL.datetime(r.at) + '</td><td class="small">' + esc(r.channel) + '</td><td class="small">' + to + (r.client_name ? '<br><span class="muted">' + esc(r.client_name) + '</span>' : '') + '</td>' +
            '<td class="small">' + esc(r.what || '') + '</td><td class="small">' + esc(r.by || '') + '</td><td>' + st(r) + (r.error ? '<div class="tiny muted" style="max-width:260px">' + esc(r.error) + '</div>' : '') + '</td></tr>';
        }).join('') : '<tr><td colspan="6" class="muted">Nothing here.</td></tr>') + '</tbody></table></div>';
      CL.$$('[data-of]').forEach(function (b) { b.onclick = function () { OUTBOX_FILTER = b.dataset.of; sentLog().catch(fail); }; });
    });
  }

  // Inbox → Logged replies (was Replies): answers ops logged by hand against an outreach message.
  function loggedReplies() {
    return get('/replies').then(function (rows) {
      CL.$('#ibv').innerHTML = '<p class="muted">Replies logged in the last 14 days, for example an answer to an SMS or a phone call. To log one, use “Log reply” in the Outreach queue, or find the debtor under Collection → Clients → Find.</p><div class="card">' + (rows.length ? rows.map(function (i) {
        return '<div class="list-item"><a href="#inbox/account/' + esc(i.account_id) + '"><b>' + esc(i.debtor_name) + '</b></a> <span class="small muted">' + esc(i.client_name) + ' · ' + esc(i.reference_code) + ' · ' + CL.datetime(i.replied_at) + '</span><br>' + CL.pill(i.reply_category) + (i.reply_note ? ' ' + esc(i.reply_note) : '') + '</div>';
      }).join('') : '<p class="muted">No replies logged.</p>') + '</div>';
    });
  }

  R.channels = function () {
    if (ME.role !== 'Admin') { view.innerHTML = '<div class="banner info">Only Waterline Admin can manage channels.</div>'; return Promise.resolve(); }
    return get('/channels').then(function (ch) {
      var e = ch.email, s = e.state || {};
      var src = { portal: ['green', 'Connected from this page'], server: ['amber', 'Using the server\'s mail settings (sending only, no Inbox)'], none: ['red', 'Not connected'] }[e.source];
      view.innerHTML = '<h1>Channels</h1>' +
        '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">Email · ' + esc(e.address) + '</h2><span class="pill ' + src[0] + '">' + src[1] + '</span></div>' +
        '<p class="small muted">Use the login of the collections mailbox in cPanel (the same email address and password you use for webmail). Portal emails are then sent from this address, and replies to it show up in the Inbox. Nothing in the mailbox is moved or deleted.</p>' +
        (s.last_check_at ? '<p class="small">Last mailbox check: ' + CL.datetime(s.last_check_at) + (s.last_error ? ' · <span style="color:var(--red)">' + esc(s.last_error) + '</span>' : ' · OK') + '</p>' : '') +
        '<form id="chf"><div class="field"><label for="ca">Mailbox email address</label><input id="ca" name="address" type="email" value="' + esc(e.address) + '" required></div>' +
        '<div class="field"><label for="cp">Mailbox password</label><input id="cp" name="password" type="password" autocomplete="new-password" placeholder="' + (e.has_password ? 'Saved. Leave blank to keep it.' : 'The webmail password') + '"' + (e.has_password ? '' : ' required') + '></div>' +
        '<div class="field"><label for="cn">Sender name people see</label><input id="cn" name="from_name" type="text" value="' + esc(e.from_name) + '"></div>' +
        '<details><summary class="small">Server settings (change only if the defaults don\'t work)</summary><div style="margin-top:10px">' +
        '<div class="field"><label for="csh">Outgoing (SMTP) server</label><input id="csh" name="smtp_host" type="text" value="' + esc(e.smtp_host) + '"></div>' +
        '<div class="field"><label for="csp">Outgoing port</label><input id="csp" name="smtp_port" type="number" value="' + esc(e.smtp_port) + '"></div>' +
        '<div class="field"><label><input type="checkbox" id="css" name="smtp_ssl"' + (e.smtp_ssl ? ' checked' : '') + '> SSL (port 465). Untick for STARTTLS (port 587).</label></div>' +
        '<div class="field"><label for="cih">Incoming (IMAP) server</label><input id="cih" name="imap_host" type="text" value="' + esc(e.imap_host) + '"></div>' +
        '<div class="field"><label for="cip">Incoming port</label><input id="cip" name="imap_port" type="number" value="' + esc(e.imap_port) + '"></div></div></details>' +
        '<div id="chm"></div><button class="btn">Save</button></form></div>' +
        '<div class="card"><h2>Test it</h2><p class="small muted">Sends a test email and logs in to the mailbox to read it. Reply to the test email, then check the Inbox.</p>' +
        '<div class="row-btns"><input id="ct" type="email" value="' + esc(ME.email) + '" aria-label="Send the test to" style="max-width:280px"><button class="btn ghost" id="ctb">Send test email</button></div><div id="ctr" style="margin-top:10px"></div></div>' +
        (function (d) {
          if (!d) return '';
          var ok = d.current && d.current === d.head;
          return '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">Database</h2><span class="pill ' + (ok ? 'green' : 'red') + '">' + (ok ? 'Up to date' : 'Needs attention') + '</span></div>' +
            '<p class="small muted">Updates apply by themselves after each deploy. Version ' + esc(d.current || 'unknown') + (ok ? '' : ', expected ' + esc(d.head || 'unknown')) + '.</p>' +
            (d.error ? '<p class="small" style="color:var(--red)">' + esc(d.error) + '</p>' : '') +
            (!ok && d.log && d.log.length ? '<details><summary class="small">Update log</summary><pre class="tiny" style="white-space:pre-wrap">' + esc(d.log.join('\n')) + '</pre></details>' : '') + '</div>';
        })(ch.database) +
        '<div id="wacard"></div><div id="fbcard"></div>';
      renderWhatsApp(ch.whatsapp);
      renderFacebookChannel();
      CL.$('#chf').onsubmit = function (ev) {
        ev.preventDefault();
        var body = CL.formJSON(ev.target);
        if (!body.password) delete body.password;
        body.smtp_port = parseInt(body.smtp_port, 10) || null; body.imap_port = parseInt(body.imap_port, 10) || null;
        put('/channels/email', body).then(function () { CL.toast('Saved'); R.channels(); })
          .catch(function (err) { CL.$('#chm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
      CL.$('#ctb').onclick = function () {
        var b = CL.$('#ctb'); b.disabled = true; CL.$('#ctr').innerHTML = '<p class="muted small">Testing… this can take up to 20 seconds.</p>';
        post('/channels/email/test', { to: CL.$('#ct').value }).then(function (r) {
          b.disabled = false;
          CL.$('#ctr').innerHTML =
            '<div class="banner ' + (r.sending.ok ? 'ok' : 'bad') + '">' + (r.sending.ok ? 'Sending works. A test email went to ' + esc(r.sending.to) + '.' : 'Sending failed: ' + esc(r.sending.error)) + '</div>' +
            '<div class="banner ' + (r.reading.ok ? 'ok' : 'bad') + '">' + (r.reading.ok ? 'Reading works. The mailbox has ' + r.reading.messages + ' messages in its inbox.' : 'Reading failed: ' + esc(r.reading.error)) + '</div>';
        }).catch(function (err) { b.disabled = false; CL.$('#ctr').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
    });
  };

  var TPL_STATUS = { APPROVED: ['Approved', 'green'], PENDING: ['In review', 'amber'], REJECTED: ['Rejected', 'red'], ERROR: ['Not accepted', 'red'],
    NOT_SUBMITTED: ['Not submitted', ''], NOT_ON_META: ['Not on WhatsApp', 'red'], PAUSED: ['Paused', 'amber'], DISABLED: ['Disabled', 'red'], IN_APPEAL: ['In appeal', 'amber'] };
  function copyBtn(id) { return '<button type="button" class="btn sm ghost" data-copy="' + id + '">Copy</button>'; }
  function renderWhatsApp(w) {
    var box = CL.$('#wacard');
    var pill = w.connected ? (w.display_number ? ['green', 'Connected · ' + w.display_number] : ['amber', 'Saved, not checked']) : ['red', 'Not connected'];
    var approved = w.templates.filter(function (t) { return t.status === 'APPROVED'; }).length;
    var mode = w.number_mode === 'live' ? '<div class="banner ok">Live number ' + esc(w.display_number) + (w.verified_name ? ' (' + esc(w.verified_name) + ')' : '') + '</div>'
      : w.number_mode === 'test' ? '<div class="banner warn">Meta\'s test number: only numbers on its allowed list can receive messages.</div>'
      : w.connected ? '<div class="banner info">We don\'t know yet whether this is the live number or Meta\'s test number. Press Save and check.</div>' : '';
    box.innerHTML = '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">WhatsApp</h2><span class="pill ' + pill[0] + '">' + esc(pill[1]) + '</span></div>' +
      (w.billing_blocked_at ? '<div class="banner bad"><b>WhatsApp messages are being refused: Meta billing.</b> On ' + CL.datetime(w.billing_blocked_at) + ' WhatsApp refused to send because the WhatsApp Business account has no working payment method. Nothing was sent. Richard needs to fix billing in Meta Business Suite → Billing &amp; payments. This warning goes away after the next message that sends.</div>' : '') +
      mode +
      (w.connected && !w.app_id ? '<p class="small muted">App ID needed to submit the two document-pack templates.</p>' : '') +
      '<p class="small muted">Copy these from Meta: <b>developers.facebook.com → your app → WhatsApp → API Setup</b> (phone number ID and WhatsApp Business account ID), <b>business.facebook.com → Settings → System users</b> (permanent access token) and <b>App settings → Basic</b> (app secret). The token and app secret are stored encrypted and never shown again.</p>' +
      (w.verified_name ? '<p class="small">Meta name: ' + esc(w.verified_name) + (w.quality_rating ? ' · quality ' + esc(w.quality_rating) : '') + '</p>' : '') +
      '<form id="waf"><div class="field"><label for="wpn">Phone number ID</label><input id="wpn" name="phone_number_id" type="text" inputmode="numeric" value="' + esc(w.phone_number_id) + '" required></div>' +
      '<div class="field"><label for="wwb">WhatsApp Business account ID</label><input id="wwb" name="waba_id" type="text" inputmode="numeric" value="' + esc(w.waba_id) + '" required></div>' +
      '<div class="field"><label for="wai">App ID</label><input id="wai" name="app_id" type="text" inputmode="numeric" value="' + esc(w.app_id || '') + '"><p class="hint">App settings → Basic → App ID. Needed only to submit the document-pack templates: WhatsApp wants a sample PDF with them, uploaded under the app.</p></div>' +
      '<div class="field"><label for="wtk">Permanent access token</label><input id="wtk" name="access_token" type="password" autocomplete="off" placeholder="' + (w.has_token ? 'Saved. Leave blank to keep it.' : 'From a system user in Meta Business settings') + '"' + (w.has_token ? '' : ' required') + '></div>' +
      '<div class="field"><label for="was">App secret</label><input id="was" name="app_secret" type="password" autocomplete="off" placeholder="' + (w.has_app_secret ? 'Saved. Leave blank to keep it.' : 'App settings → Basic → App secret') + '"' + (w.has_app_secret ? '' : ' required') + '><p class="hint">Used to check that incoming messages really come from Meta.</p></div>' +
      '<details><summary class="small">Advanced</summary><div class="field" style="margin-top:10px"><label for="wav">Graph API version</label><input id="wav" name="api_version" type="text" value="' + esc(w.api_version) + '"></div></details>' +
      '<div id="wam"></div><button class="btn">Save and check</button></form></div>' +
      (w.verify_token ? '<div class="card"><h2>Receive messages</h2><p class="small muted">In Meta, open your app → <b>WhatsApp → Configuration</b>. Under Webhook, click Edit, paste these two values and click <b>Verify and save</b>. Then, in Webhook fields, subscribe to <b>messages</b>.</p>' +
        '<div class="copy-row"><div><div class="tiny muted">Callback URL</div><span class="mono small" id="wcu" style="word-break:break-all">' + esc(w.webhook_url) + '</span></div>' + copyBtn('wcu') + '</div>' +
        '<div class="copy-row"><div><div class="tiny muted">Verify token</div><span class="mono small" id="wvt" style="word-break:break-all">' + esc(w.verify_token) + '</span></div>' + copyBtn('wvt') + '</div>' +
        '<p class="small">' + (w.last_webhook_at ? 'Last message from Meta: ' + CL.datetime(w.last_webhook_at) : 'Nothing received from Meta yet.') + '</p></div>' : '') +
      (w.connected ? '<div class="card"><h2>Send a test</h2><p class="small muted">Sends one of our approved templates (the estate or school first message) filled with test values, never a real debtor\'s details. It needs at least one template showing APPROVED below. If you\'re on Meta\'s test number, only numbers on its allowed list (API Setup → To) can receive it.</p>' +
        '<div class="row-btns"><input id="wtt" type="tel" placeholder="0803 123 4567" aria-label="Send the test to" style="max-width:220px"><button class="btn ghost" id="wtb">Send test</button></div><div id="wtr" style="margin-top:10px"></div></div>' +
        '<div class="card"><div class="row-btns" style="align-items:center;justify-content:space-between"><h2 style="margin:0">Message templates</h2><span class="small muted">' + approved + ' of ' + w.templates.length + ' approved</span></div>' +
        '<p class="small muted">WhatsApp only delivers messages we start if Meta has approved the wording. Submit sends every live segment\'s current template, plus the prospect first message, follow-up and document pack (marketing; the pack has the PDF as its header), for review (usually minutes to a day). An edited template needs submitting again. <b>Refresh status</b> asks WhatsApp for the latest status, also imports templates created by hand in WhatsApp Manager, and marks ones WhatsApp no longer has as “Not on WhatsApp” (Submit can then send them again). Each template is sent in the language WhatsApp has it in.</p>' +
        '<div class="row-btns" style="margin-bottom:10px"><button class="btn" id="wts">Submit templates</button><button class="btn ghost" id="wtr2">Refresh status</button></div>' +
        '<div class="table-wrap"><table><thead><tr><th>Segment</th><th>Message</th><th>Status</th><th>Language</th></tr></thead><tbody>' + w.templates.map(function (t) {
          var st = TPL_STATUS[t.status] || [t.status, ''];
          return '<tr><td class="small">' + esc(t.segment === 'internal' ? 'Internal (team)' : t.segment.indexOf('prospect_') === 0 ? 'Prospects: ' + (SEG_NAMES[t.segment.slice(9)] || t.segment.slice(9)) + ' (marketing)' : (SEG_NAMES[t.segment] || t.segment)) + '</td><td class="small">' + esc(t.key.replace(/_/g, ' ').toLowerCase()) + (t.variant === 'nd' ? ' (no discount line)' : '') + ' <span class="tiny muted mono">' + esc(t.name) + '</span></td>' +
            '<td><span class="pill ' + st[1] + '">' + esc(st[0]) + '</span>' + (t.reason ? '<div class="tiny muted" style="max-width:280px">' + esc(t.reason) + '</div>' : '') + '</td>' +
            '<td class="small">' + (t.language ? esc(t.language) + (t.language !== 'en' ? ' <span class="tiny muted">(not “en”: sent in this language)</span>' : '') : '<span class="muted">—</span>') + '</td></tr>';
        }).join('') + '</tbody></table></div></div>' : '');

    CL.$('#waf').onsubmit = function (ev) {
      ev.preventDefault();
      var body = CL.formJSON(ev.target);
      ['access_token', 'app_secret'].forEach(function (k) { if (!body[k]) delete body[k]; });
      var btn = CL.$('#waf button.btn'); btn.disabled = true;
      put('/channels/whatsapp', body).then(function (r) {
        renderWhatsApp(r);
        CL.$('#wam').innerHTML = r.check_error ? '<div class="banner bad">Saved, but Meta said: ' + esc(r.check_error) + '</div>' : '<div class="banner ok">Saved. Meta confirmed the number' + (r.display_number ? ' ' + esc(r.display_number) : '') + '.</div>';
      }).catch(function (err) { btn.disabled = false; CL.$('#wam').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
    };
    CL.$$('[data-copy]', box).forEach(function (b) {
      b.onclick = function () {
        var t = CL.$('#' + b.dataset.copy).textContent;
        (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(function () { CL.toast('Copied'); }).catch(function () {
          var r = document.createRange(); r.selectNodeContents(CL.$('#' + b.dataset.copy)); var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); CL.toast('Selected. Copy it now.');
        });
      };
    });
    var tb = CL.$('#wtb');
    if (tb) tb.onclick = function () {
      tb.disabled = true;
      post('/channels/whatsapp/test', { to: CL.$('#wtt').value }).then(function (r) {
        tb.disabled = false; CL.$('#wtr').innerHTML = '<div class="banner ok">Sent the approved template ' + esc(r.template) + ' to ' + esc(r.to) + '. Check that phone\'s WhatsApp.</div>';
      }).catch(function (err) { tb.disabled = false; CL.$('#wtr').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
    };
    var ts = CL.$('#wts');
    if (ts) ts.onclick = function () {
      ts.disabled = true; ts.textContent = 'Submitting…';
      post('/channels/whatsapp/templates/submit').then(function (r) {
        CL.toast(r.submitted + ' submitted' + (r.linked ? ', ' + r.linked + ' already on WhatsApp (linked)' : '') + (r.skipped ? ', ' + r.skipped + ' left alone (already on WhatsApp)' : '') + (r.errors.length ? ', ' + r.errors.length + ' not accepted' : ''));
        R.channels();
      }).catch(function (err) { fail(err); R.channels(); });
    };
    var tr = CL.$('#wtr2');
    if (tr) tr.onclick = function () {
      tr.disabled = true;
      post('/channels/whatsapp/templates/sync').then(function (r) {
        CL.toast(r.updated + ' updated' + (r.imported ? ', ' + r.imported + ' imported from WhatsApp' : '') + (r.missing ? ', ' + r.missing + ' no longer on WhatsApp' : ''));
        R.channels();
      }).catch(function (err) { fail(err); R.channels(); });
    };
  }

  // ---------------------------------------------------------------- expenses
  var EXP_VIEW = null;
  var EXP_PILL = { Submitted: 'amber', Approved: 'blue', Paid: 'green', Rejected: 'red' };
  function expPill(st) { return '<span class="pill ' + (EXP_PILL[st] || '') + '">' + esc(st === 'Submitted' ? 'Waiting for approval' : st) + '</span>'; }
  function bank(p) { return p ? esc(p.account_name) + ' · ' + esc(p.bank_name) + ' · <span class="mono">' + esc(p.account_number) + '</span>' : '<span style="color:var(--red)">No bank details yet</span>'; }

  R.expenses = function () {
    var admin = ME.role === 'Admin';
    if (!EXP_VIEW) EXP_VIEW = admin ? 'topay' : 'mine';
    var tabs = admin ? '<div class="tabs">' + [['topay', 'To pay'], ['all', 'All claims'], ['mine', 'My expenses']].map(function (t) {
      return '<button data-ev="' + t[0] + '"' + (t[0] === EXP_VIEW ? ' class="on"' : '') + '>' + t[1] + '</button>';
    }).join('') + '</div>' : '';
    var done = EXP_VIEW === 'mine' ? expMine(tabs) : expTeam(tabs);
    return done.then(function () {
      CL.$$('[data-ev]').forEach(function (b) { b.onclick = function () { EXP_VIEW = b.dataset.ev; R.expenses(); }; });
    });
  };

  function expMine(tabs) {
    return Promise.all([get('/expenses?scope=mine'), get('/me/payout')]).then(function (res) {
      var d = res[0], pay = res[1] || {}, today = new Date().toISOString().slice(0, 10);
      var owed = d.expenses.filter(function (e) { return e.status === 'Submitted' || e.status === 'Approved'; }).reduce(function (a, e) { return a + e.amount; }, 0);
      view.innerHTML = '<h1>Expenses</h1>' + tabs +
        (pay.account_number ? '' : '<div class="banner warn">Add your bank details below so you can be paid back.</div>') +
        '<div class="card"><h2>Add an expense</h2><p class="small muted">Anything you paid for out of pocket for Waterline work. A photo of the receipt helps it get approved faster.</p><form id="exf">' +
        '<div class="field"><label for="exd">Date spent</label><input id="exd" name="spent_on" type="date" max="' + today + '" value="' + today + '" required></div>' +
        '<div class="field"><label for="exa">Amount (₦)</label><input id="exa" name="amount" type="text" inputmode="decimal" placeholder="12,500" required></div>' +
        '<div class="field"><label for="exc">Category</label><select id="exc" name="category">' + d.categories.map(function (c) { return '<option>' + esc(c) + '</option>'; }).join('') + '</select></div>' +
        '<div class="field"><label for="exn">What was it for?</label><textarea id="exn" name="description" required minlength="3" maxlength="1000" placeholder="Uber to Greenfield Academy, Lekki for onboarding"></textarea></div>' +
        '<div class="field"><label for="exr">Receipt (optional)</label><input id="exr" name="receipt" type="file" accept="image/jpeg,image/png,application/pdf"><p class="hint">JPG, PNG or PDF, up to 5 MB.</p></div>' +
        '<div id="exm"></div><button class="btn">Add expense</button></form></div>' +
        '<div class="card"><div class="row-btns" style="justify-content:space-between;align-items:center"><h2 style="margin:0">My claims</h2>' + (owed ? '<span class="small">Waiting to be paid: <b>' + naira(owed) + '</b></span>' : '') + '</div>' +
        (d.expenses.length ? '<div class="table-wrap"><table><thead><tr><th>Date</th><th>What</th><th class="right">Amount</th><th>Status</th><th></th></tr></thead><tbody>' + d.expenses.map(function (e) {
          return '<tr><td class="small nowrap">' + CL.date(e.spent_on) + '</td><td class="small">' + esc(e.category) + '<br><span class="muted">' + esc(e.description) + '</span>' + (e.receipt_url ? ' · <a href="' + esc(e.receipt_url) + '" target="_blank" rel="noopener">receipt</a>' : '') + '</td>' +
            '<td class="right nowrap">' + naira(e.amount) + '</td><td>' + expPill(e.status) +
            (e.status === 'Paid' ? '<div class="tiny muted">' + CL.date(e.paid_on) + (e.paid_reference ? ' · ' + esc(e.paid_reference) : '') + '</div>' : '') +
            (e.status === 'Rejected' && e.reject_reason ? '<div class="tiny muted">' + esc(e.reject_reason) + '</div>' : '') + '</td>' +
            '<td>' + (e.status === 'Submitted' ? '<button class="btn sm ghost" data-exdel="' + e.id + '">Delete</button>' : '') + '</td></tr>';
        }).join('') + '</tbody></table></div>' : '<p class="muted">No claims yet.</p>') + '</div>' +
        '<div class="card"><h2>Where to pay you</h2><form id="pyf">' +
        '<div class="field"><label for="pyb">Bank</label><input id="pyb" name="bank_name" type="text" value="' + esc(pay.bank_name || '') + '" required placeholder="GTBank"></div>' +
        '<div class="field"><label for="pyn">Account number</label><input id="pyn" name="account_number" type="text" inputmode="numeric" pattern="[0-9]{10}" maxlength="10" value="' + esc(pay.account_number || '') + '" required placeholder="10 digits"></div>' +
        '<div class="field"><label for="pya">Account name</label><input id="pya" name="account_name" type="text" value="' + esc(pay.account_name || '') + '" required></div>' +
        '<p class="hint">Only Waterline Admins see these, to pay your claims. Stored encrypted.</p><div id="pym"></div><button class="btn ghost">Save bank details</button></form></div>';
      CL.$('#exf').onsubmit = function (ev) {
        ev.preventDefault();
        var btn = CL.$('#exf button.btn'); btn.disabled = true;
        CL.api('/collections/ops/expenses', { auth: 'ops', method: 'POST', form: new FormData(ev.target) }).then(function () { CL.toast('Expense added'); R.expenses(); })
          .catch(function (err) { btn.disabled = false; CL.$('#exm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
      CL.$('#pyf').onsubmit = function (ev) {
        ev.preventDefault();
        put('/me/payout', CL.formJSON(ev.target)).then(function () { CL.toast('Bank details saved'); R.expenses(); })
          .catch(function (err) { CL.$('#pym').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
      CL.$$('[data-exdel]').forEach(function (b) {
        b.onclick = function () { if (!confirm('Delete this claim?')) return; del('/expenses/' + b.dataset.exdel).then(function () { CL.toast('Deleted'); R.expenses(); }).catch(fail); };
      });
    });
  }

  function expTeam(tabs) {
    var topay = EXP_VIEW === 'topay';
    return Promise.all([get('/expenses?scope=all'), get('/expenses/summary')]).then(function (res) {
      var rows = res[0].expenses, sm = res[1];
      if (topay) rows = rows.filter(function (e) { return e.status === 'Submitted' || e.status === 'Approved'; });
      view.innerHTML = '<h1>Expenses</h1>' + tabs +
        (topay ? '<div class="stats"><div class="stat"><b>' + naira(sm.total_owed) + '</b><span>Owed to the team</span></div><div class="stat"><b>' + naira(sm.total_paid_this_month) + '</b><span>Paid this month</span></div></div>' +
          (sm.people.filter(function (p) { return p.owed; }).length ? '<div class="card"><h2>Who to pay</h2>' + sm.people.filter(function (p) { return p.owed; }).map(function (p) {
            return '<div class="list-item"><div class="row-btns" style="justify-content:space-between"><b>' + esc(p.name) + '</b><b>' + naira(p.owed) + '</b></div>' +
              '<div class="small">' + bank(p.payout) + '</div><div class="tiny muted">' + p.count_open + ' claim' + (p.count_open === 1 ? '' : 's') + (p.submitted ? ' · ' + naira(p.submitted) + ' not yet approved' : '') + '</div></div>';
          }).join('') + '</div>' : '') : '') +
        '<div class="card">' + (rows.length ? '<div class="table-wrap"><table><thead><tr><th>Who</th><th>Date</th><th>What</th><th class="right">Amount</th><th>Status</th><th></th></tr></thead><tbody>' + rows.map(function (e) {
          var acts = '';
          if (e.status === 'Submitted') acts += '<button class="btn sm" data-exap="' + e.id + '">Approve</button>';
          if (e.status === 'Submitted' || e.status === 'Approved') acts += '<button class="btn sm ' + (e.status === 'Approved' ? '' : 'ghost') + '" data-expd="' + e.id + '">Mark paid</button><button class="btn sm ghost" data-exrj="' + e.id + '">Reject</button>';
          return '<tr><td class="small">' + esc(e.name) + '</td><td class="small nowrap">' + CL.date(e.spent_on) + '</td>' +
            '<td class="small">' + esc(e.category) + '<br><span class="muted">' + esc(e.description) + '</span>' + (e.receipt_url ? ' · <a href="' + esc(e.receipt_url) + '" target="_blank" rel="noopener">receipt</a>' : ' · <span class="muted">no receipt</span>') + '</td>' +
            '<td class="right nowrap">' + naira(e.amount) + '</td><td>' + expPill(e.status) +
            (e.status === 'Paid' ? '<div class="tiny muted">' + CL.date(e.paid_on) + (e.paid_reference ? ' · ' + esc(e.paid_reference) : '') + '</div>' : '') +
            (e.status === 'Rejected' && e.reject_reason ? '<div class="tiny muted">' + esc(e.reject_reason) + '</div>' : '') + '</td>' +
            '<td><div class="row-btns">' + acts + '</div></td></tr>';
        }).join('') + '</tbody></table></div>' : '<p class="muted">' + (topay ? 'Nothing waiting to be paid.' : 'No claims yet.') + '</p>') + '</div>';
      CL.$$('[data-exap]').forEach(function (b) { b.onclick = function () { post('/expenses/' + b.dataset.exap + '/approve').then(function () { CL.toast('Approved'); R.expenses(); }).catch(fail); }; });
      CL.$$('[data-expd]').forEach(function (b) {
        b.onclick = function () {
          var ref = prompt('Mark as paid. Transfer reference (optional):', '');
          if (ref === null) return;
          post('/expenses/' + b.dataset.expd + '/paid', { reference: ref || null }).then(function () { CL.toast('Marked paid'); R.expenses(); }).catch(fail);
        };
      });
      CL.$$('[data-exrj]').forEach(function (b) {
        b.onclick = function () {
          var why = prompt('Why is this claim not approved? They\'ll see this.');
          if (!why) return;
          post('/expenses/' + b.dataset.exrj + '/reject', { reason: why }).then(function () { CL.toast('Rejected'); R.expenses(); }).catch(fail);
        };
      });
    });
  }

  R.team = function () {
    if (ME.role !== 'Admin') { view.innerHTML = '<div class="banner info">Only Waterline Admin can manage the team.</div>'; return Promise.resolve(); }
    return get('/team').then(function (users) {
      view.innerHTML = '<h1>Team</h1>' +
        '<div class="card"><h2>Add a team member</h2><form id="tf">' +
        '<div class="field"><label for="tn">Full name</label><input id="tn" name="name" type="text" required maxlength="160"></div>' +
        '<div class="field"><label for="te">Email</label><input id="te" name="email" type="email" required></div>' +
        '<div class="field"><label for="tr">Role</label><select id="tr" name="role"><option value="Ops">Ops — day-to-day collections work</option><option value="Admin">Admin — also templates, fees, config, data deletion and the team</option></select></div>' +
        '<div class="field"><label for="tp">Starting password</label><input id="tp" name="password" type="text" required minlength="8" autocomplete="off"><p class="tiny muted">At least 8 characters, mixing letters with numbers or symbols. Send it to them privately; they can change it under My account.</p></div>' +
        '<div class="field"><label><input type="checkbox" name="require_2fa" id="t2"> Require an authenticator code at sign-in</label></div>' +
        '<div id="tm"></div><button class="btn">Add team member</button></form></div>' +
        '<div class="card table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>2FA</th><th>Status</th><th></th></tr></thead><tbody>' +
        users.map(function (u) {
          return '<tr><td>' + esc(u.name) + '</td><td class="small">' + esc(u.email) + '</td><td>' + esc(u.role) + '</td><td>' + (u.has_2fa ? 'On' : 'Off') + '</td><td>' + (u.is_active ? 'Active' : 'Deactivated') + '</td><td class="right">' +
            (u.id === ME.id ? '<span class="tiny muted">You</span>' : '<button class="btn sm ghost" data-act="' + u.id + '" data-on="' + (u.is_active ? '0' : '1') + '">' + (u.is_active ? 'Deactivate' : 'Reactivate') + '</button>') + '</td></tr>';
        }).join('') + '</tbody></table></div>';
      CL.$('#tf').onsubmit = function (e) {
        e.preventDefault();
        var body = CL.formJSON(e.target); body.require_2fa = CL.$('#t2').checked;
        post('/team', body).then(function (u) {
          if (u.totp_secret) {
            view.innerHTML = '<h1>Team</h1><div class="card"><h2>' + esc(u.name) + ' was added</h2><p>Ask them to add this secret to an authenticator app (Google Authenticator, 1Password, Authy). It is shown only once.</p>' +
              '<p class="mono" style="word-break:break-all">' + esc(u.totp_secret) + '</p><p class="tiny mono muted" style="word-break:break-all">' + esc(u.otpauth_uri) + '</p><a class="btn" href="#team">Done</a></div>';
          } else { CL.toast(u.name + ' was added'); R.team(); }
        }).catch(function (err) { CL.$('#tm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
      };
      CL.$$('[data-act]').forEach(function (b) {
        b.onclick = function () {
          var on = b.dataset.on === '1';
          if (!on && !confirm('Deactivate this team member? They will be signed out straight away.')) return;
          put('/team/' + b.dataset.act + '/active', { is_active: on }).then(function () { R.team(); }).catch(fail);
        };
      });
    });
  };

  R.account = function () {
    view.innerHTML = '<h1>My account</h1><div class="card"><p>' + esc(ME.name) + ' · ' + esc(ME.email) + ' · ' + esc(ME.role) + '</p></div>' +
      '<div class="card"><h2>Change password</h2><form id="pw">' +
      '<div class="field"><label for="pc">Current password</label><input id="pc" name="current_password" type="password" required autocomplete="current-password"></div>' +
      '<div class="field"><label for="pn">New password</label><input id="pn" name="new_password" type="password" required minlength="8" autocomplete="new-password"></div>' +
      '<div id="pm"></div><button class="btn">Change password</button></form></div>';
    CL.$('#pw').onsubmit = function (e) {
      e.preventDefault();
      post('/me/password', CL.formJSON(e.target)).then(function (r) { if (r && r.token) CL.setToken('ops', r.token, r.persistent); e.target.reset(); CL.$('#pm').innerHTML = '<div class="banner ok">Password changed.</div>'; })
        .catch(function (err) { CL.$('#pm').innerHTML = '<div class="banner bad">' + esc(err.message) + '</div>'; });
    };
    return Promise.resolve();
  };

  function route() {
    var moved = MOVED[tab()];
    if (moved) {
      if (moved[2]) INBOX_VIEW = moved[2];
      history.replaceState(null, '', location.pathname + (moved[1] ? '?' + moved[1] : '') + '#' + moved[0]);
    }
    shell();
    view.innerHTML = '<p class="muted">Loading…</p>';
    (R[tab()] || R.overview)().catch(function (e) { if (e.status !== 401) view.innerHTML = '<div class="banner bad">' + esc(e.message) + '</div>'; });
  }

  function start() {
    if (!CL.getToken('ops')) return loginForm();
    CL.api('/collections/ops/me', { auth: 'ops', noRedirect: true }).then(function (me) {
      ME = me;
      return get('/segments').then(function (segs) {
        segs.forEach(function (g) { SEG_NAMES[g.key] = g.name; });
      }).catch(function () {}).then(function () { window.addEventListener('hashchange', route); route(); });
    }).catch(function () { CL.setToken('ops', null); loginForm(); });
  }
  start();
})();
