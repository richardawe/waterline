/* Waterline School Fee Tracker: storage on this computer only.
 *
 * Nothing here talks to a server. The records are kept in IndexedDB, in three
 * object stores:
 *   kv        school details, fee schedule, levies, small settings (key -> value)
 *   students  one record per student (keyPath id)
 *   payments  one record per payment (keyPath id)
 * Some browsers block IndexedDB for a page opened as a local file (the
 * downloaded offline copy) or in a private window. Then the same three stores
 * are kept as one JSON value in localStorage, which stays in this browser on
 * this computer just the same. Only if both are blocked does the tracker run
 * from memory, and the page warns that nothing will be kept.
 */
(function () {
  'use strict';
  var NAME = 'waterline-fee-tracker', VERSION = 1;
  var LOCAL_KEY = 'waterline-fee-tracker-v1';
  var OPEN_TIMEOUT_MS = 4000;
  var dbp = null;
  var mode = 'indexeddb'; // 'indexeddb' | 'localstorage' | 'memory'
  var mem = { kv: {}, students: {}, payments: {} };

  function localStorageWorks() {
    try {
      var s = window.localStorage, k = LOCAL_KEY + '-check';
      s.setItem(k, '1'); s.removeItem(k);
      return true;
    } catch (e) { return false; }
  }

  function readLocal() {
    try {
      var raw = window.localStorage.getItem(LOCAL_KEY);
      var d = raw ? JSON.parse(raw) : null;
      if (d && typeof d === 'object') return { kv: d.kv || {}, students: d.students || {}, payments: d.payments || {} };
    } catch (e) { /* unreadable: start empty rather than fail */ }
    return { kv: {}, students: {}, payments: {} };
  }
  function writeLocal() {
    if (mode !== 'localstorage') return Promise.resolve();
    try {
      window.localStorage.setItem(LOCAL_KEY, JSON.stringify(mem));
      return Promise.resolve();
    } catch (e) {
      return Promise.reject(new Error('This browser has no room left to save the records. Download a backup now.'));
    }
  }
  function fallBack() {
    mode = localStorageWorks() ? 'localstorage' : 'memory';
    if (mode === 'localstorage') mem = readLocal();
  }

  function open() {
    if (dbp) return dbp;
    dbp = new Promise(function (resolve, reject) {
      var req;
      try {
        if (!('indexedDB' in window) || !window.indexedDB) throw new Error('no indexedDB');
        req = window.indexedDB.open(NAME, VERSION);
      } catch (e) { reject(e); return; }
      // Some browsers never answer for a local file: give up after a few seconds.
      var timer = setTimeout(function () { reject(new Error('IndexedDB did not open')); }, OPEN_TIMEOUT_MS);
      req.onupgradeneeded = function () {
        var db = req.result;
        if (!db.objectStoreNames.contains('kv')) db.createObjectStore('kv');
        if (!db.objectStoreNames.contains('students')) db.createObjectStore('students', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('payments')) db.createObjectStore('payments', { keyPath: 'id' }).createIndex('studentId', 'studentId');
      };
      req.onsuccess = function () { clearTimeout(timer); resolve(req.result); };
      req.onerror = function () { clearTimeout(timer); reject(req.error); };
      req.onblocked = function () { clearTimeout(timer); reject(new Error('Close other tabs with the fee tracker open, then reload.')); };
    }).catch(function (e) { fallBack(); throw e; });
    return dbp;
  }

  function done(tx) {
    return new Promise(function (resolve, reject) {
      tx.oncomplete = function () { resolve(); };
      tx.onerror = tx.onabort = function () { reject(tx.error || new Error('Could not save on this computer.')); };
    });
  }
  function reqP(r) {
    return new Promise(function (resolve, reject) { r.onsuccess = function () { resolve(r.result); }; r.onerror = function () { reject(r.error); }; });
  }
  function values(o) { return Object.keys(o).map(function (k) { return clone(o[k]); }); }

  function loadAll() {
    return open().then(function (db) {
      var tx = db.transaction(['kv', 'students', 'payments'], 'readonly');
      var kvStore = tx.objectStore('kv');
      return Promise.all([
        reqP(kvStore.getAllKeys()), reqP(kvStore.getAll()),
        reqP(tx.objectStore('students').getAll()), reqP(tx.objectStore('payments').getAll())
      ]).then(function (r) {
        var kv = {};
        r[0].forEach(function (k, i) { kv[k] = r[1][i]; });
        return { kv: kv, students: r[2], payments: r[3] };
      });
    }, function () {
      var kv = {};
      Object.keys(mem.kv).forEach(function (k) { kv[k] = clone(mem.kv[k]); });
      return { kv: kv, students: values(mem.students), payments: values(mem.payments) };
    });
  }

  function clone(v) { return v === undefined ? v : JSON.parse(JSON.stringify(v)); }

  /* ops: [{store, put: value, key?}] or [{store, del: key}] in one transaction */
  function write(ops) {
    if (mode !== 'indexeddb') {
      ops.forEach(function (o) {
        if (o.del !== undefined) delete mem[o.store][o.del];
        else mem[o.store][o.store === 'kv' ? o.key : o.put.id] = clone(o.put);
      });
      return writeLocal();
    }
    return open().then(function (db) {
      var stores = {};
      ops.forEach(function (o) { stores[o.store] = true; });
      var tx = db.transaction(Object.keys(stores), 'readwrite');
      ops.forEach(function (o) {
        var st = tx.objectStore(o.store);
        if (o.del !== undefined) st.delete(o.del);
        else if (o.store === 'kv') st.put(clone(o.put), o.key);
        else st.put(clone(o.put));
      });
      return done(tx);
    });
  }

  /* Restore / erase: wipe every store, then write the given data, atomically. */
  function replaceAll(data) {
    if (mode !== 'indexeddb') {
      mem = { kv: {}, students: {}, payments: {} };
      Object.keys(data.kv || {}).forEach(function (k) { mem.kv[k] = clone(data.kv[k]); });
      (data.students || []).forEach(function (s) { mem.students[s.id] = clone(s); });
      (data.payments || []).forEach(function (p) { mem.payments[p.id] = clone(p); });
      return writeLocal();
    }
    return open().then(function (db) {
      var tx = db.transaction(['kv', 'students', 'payments'], 'readwrite');
      var kv = tx.objectStore('kv'), st = tx.objectStore('students'), pay = tx.objectStore('payments');
      kv.clear(); st.clear(); pay.clear();
      Object.keys(data.kv || {}).forEach(function (k) { kv.put(clone(data.kv[k]), k); });
      (data.students || []).forEach(function (s) { st.put(clone(s)); });
      (data.payments || []).forEach(function (p) { pay.put(clone(p)); });
      return done(tx);
    });
  }

  /* Ask the browser not to clear our data when the disk is low. */
  function persist() {
    if (navigator.storage && navigator.storage.persist) {
      return navigator.storage.persisted().then(function (p) { return p || navigator.storage.persist(); }).catch(function () { return false; });
    }
    return Promise.resolve(false);
  }

  window.FeeDB = {
    loadAll: loadAll, write: write, replaceAll: replaceAll, persist: persist,
    isMemoryOnly: function () { return mode === 'memory'; },
    mode: function () { return mode; }
  };
})();
