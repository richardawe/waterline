/* Waterline School Fee Tracker: storage on this computer only (IndexedDB).
 *
 * Nothing here talks to a server. Three object stores:
 *   kv        school details, fee schedule, levies, small settings (key -> value)
 *   students  one record per student (keyPath id)
 *   payments  one record per payment (keyPath id)
 * If IndexedDB is unavailable (some private-browsing modes) the tracker still
 * runs from memory and the page warns that nothing will be kept.
 */
(function () {
  'use strict';
  var NAME = 'waterline-fee-tracker', VERSION = 1;
  var dbp = null, memoryOnly = false;
  var mem = { kv: {}, students: {}, payments: {} };

  function open() {
    if (dbp) return dbp;
    dbp = new Promise(function (resolve, reject) {
      if (!('indexedDB' in window)) { reject(new Error('no indexedDB')); return; }
      var req = indexedDB.open(NAME, VERSION);
      req.onupgradeneeded = function () {
        var db = req.result;
        if (!db.objectStoreNames.contains('kv')) db.createObjectStore('kv');
        if (!db.objectStoreNames.contains('students')) db.createObjectStore('students', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('payments')) db.createObjectStore('payments', { keyPath: 'id' }).createIndex('studentId', 'studentId');
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
      req.onblocked = function () { reject(new Error('Close other tabs with the fee tracker open, then reload.')); };
    }).catch(function (e) { memoryOnly = true; throw e; });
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
      return { kv: {}, students: [], payments: [] };
    });
  }

  function clone(v) { return JSON.parse(JSON.stringify(v)); }

  /* ops: [{store, put: value, key?}] or [{store, del: key}] in one transaction */
  function write(ops) {
    if (memoryOnly) {
      ops.forEach(function (o) {
        if (o.del !== undefined) delete mem[o.store][o.del];
        else mem[o.store][o.store === 'kv' ? o.key : o.put.id] = clone(o.put);
      });
      return Promise.resolve();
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
    if (memoryOnly) {
      mem = { kv: {}, students: {}, payments: {} };
      Object.keys(data.kv || {}).forEach(function (k) { mem.kv[k] = clone(data.kv[k]); });
      (data.students || []).forEach(function (s) { mem.students[s.id] = clone(s); });
      (data.payments || []).forEach(function (p) { mem.payments[p.id] = clone(p); });
      return Promise.resolve();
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
    isMemoryOnly: function () { return memoryOnly; }
  };
})();
