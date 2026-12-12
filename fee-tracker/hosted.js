/* Waterline School Fee Tracker: website-only extras (waterline.ng/fee-tracker/).
 *
 * This file is NOT part of the downloaded offline copy: the build script
 * (scripts/build_fee_tracker_offline.py) leaves it out, so the copy makes no
 * network calls at all. It does two things:
 *
 *  1. Download capture. "Download offline copy" and "Download starter pack"
 *     ask once for an email (nothing else), post it to the Collections API
 *     with which file was chosen, then start the download. A browser that has
 *     already given an email downloads straight away next time. Fee records
 *     are never read or sent: this file does not touch the stored records.
 *  2. "Install app": the browser's own install prompt where there is one
 *     (Chrome, Edge, Android), else short Add to Home Screen / Add to Dock
 *     steps for Safari.
 */
(function () {
  'use strict';
  if (location.protocol === 'file:') return;
  var API_BASE = window.WATERLINE_API_BASE || 'http://localhost:8001';
  var ENDPOINT = API_BASE + '/collections/public/fee-tracker/downloads';
  var REGISTERED_KEY = 'waterline-fee-tracker-download-registered';
  var FILES = {
    html: { href: '/fee-tracker/Waterline-School-Fee-Tracker.html', name: 'Waterline-School-Fee-Tracker.html', what: 'The offline copy: one file (about 140 KB) that opens in your browser without internet.' },
    zip: { href: '/fee-tracker/Waterline-School-Fee-Tracker-Starter-Pack.zip', name: 'Waterline-School-Fee-Tracker-Starter-Pack.zip', what: 'The starter pack (.zip): the offline copy, an Excel template for your student list and a printable quick-start guide.' }
  };
  function $(sel) { return document.querySelector(sel); }

  /* ------------------------------------------------------------ download capture */
  function registered() {
    try { return !!window.localStorage.getItem(REGISTERED_KEY); } catch (e) { return false; }
  }
  function remember() {
    try { window.localStorage.setItem(REGISTERED_KEY, new Date().toISOString()); } catch (e) { /* private window: ask again next time */ }
  }
  function startDownload(kind) {
    var f = FILES[kind], a = document.createElement('a');
    a.href = f.href; a.download = f.name; a.rel = 'noopener';
    a.setAttribute('data-get-go', '');
    document.body.appendChild(a); a.click();
    setTimeout(function () { a.remove(); }, 1000);
  }

  var dlg = $('#ft-get-dlg'), form = $('#ft-get-form'), email = $('#ft-get-email'), err = $('#ft-get-err'), go = $('#ft-get-go');
  var pending = 'html';
  function openDialog(kind) {
    pending = kind;
    $('#ft-get-what').textContent = FILES[kind].what + ' Enter your email and the download starts straight away.';
    err.textContent = '';
    go.disabled = false; go.textContent = 'Download';
    if (dlg.showModal) { if (!dlg.open) dlg.showModal(); } else dlg.setAttribute('open', '');
    email.focus();
  }
  function closeDialog() { if (dlg.open) { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); } }

  document.addEventListener('click', function (e) {
    var el = e.target.closest('a[data-get]');
    if (!el || el.hasAttribute('data-get-go')) return;
    var kind = el.getAttribute('data-get');
    if (!FILES[kind] || registered()) return; // the plain link downloads the file
    e.preventDefault();
    var menu = $('.menu'); if (menu) menu.classList.remove('open');
    openDialog(kind);
  });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var value = email.value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value)) { err.textContent = 'Enter a valid email address.'; email.focus(); return; }
    err.textContent = '';
    go.disabled = true; go.textContent = 'Starting your download…';
    var kind = pending;
    fetch(ENDPOINT, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'omit',
      body: JSON.stringify({ email: value, file: kind })
    }).then(function (res) {
      if (res.ok) { remember(); closeDialog(); startDownload(kind); return; }
      return res.json().catch(function () { return {}; }).then(function (body) {
        var d = body && body.detail;
        if (res.status === 422) {
          go.disabled = false; go.textContent = 'Download';
          err.textContent = (d && (d.message || (typeof d === 'string' && d))) || 'Enter a valid email address.';
          email.focus();
          return;
        }
        throw new Error('status ' + res.status);
      });
    }).catch(function () {
      // Waterline could not be reached: never stand between a bursar and the tracker.
      // The email was not saved, so this browser is asked again next time.
      closeDialog(); startDownload(kind);
    });
  });

  /* ------------------------------------------------------------ install app */
  var btn = $('#ft-install'), deferred = null;
  var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
  var ua = navigator.userAgent || '';
  var iOS = /iphone|ipad|ipod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var macSafari = !iOS && /macintosh/i.test(ua) && /safari/i.test(ua) && !/chrome|chromium|crios|fxios|edg|opr|firefox/i.test(ua);
  function showInstall() { if (!standalone) { btn.hidden = false; document.body.classList.add('ft-can-install'); } }
  if (!standalone) {
    window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); deferred = e; showInstall(); });
    if (iOS || macSafari) showInstall();
  }
  function hideInstall() { btn.hidden = true; document.body.classList.remove('ft-can-install'); }
  window.addEventListener('appinstalled', function () { hideInstall(); deferred = null; });
  btn.addEventListener('click', function () {
    if (deferred) {
      var p = deferred; deferred = null;
      p.prompt();
      p.userChoice.then(function (c) { if (c && c.outcome === 'accepted') hideInstall(); }, function () {});
      return;
    }
    if (macSafari) {
      $('#ft-install-steps').innerHTML = '<li>Click <b>Share</b> in the toolbar, or open the <b>File</b> menu.</li><li>Choose <b>Add to Dock</b>.</li>';
    }
    var d = $('#ft-install-dlg');
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
  });
})();
