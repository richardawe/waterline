/* A prospect's document pack (/collections/info/<token>): an unlisted link ops send to an organisation.
   The pack is a complete page rendered by the API; this replaces the loading shell with it. */
(function () {
  var API = (window.WATERLINE_API_BASE || 'http://localhost:8001').replace(/\/$/, '');
  var m = location.pathname.match(/\/collections\/info\/([A-Za-z0-9_-]{32,64})\/?$/);
  var token = m ? m[1] : (new URLSearchParams(location.search).get('t') || '');
  var view = document.getElementById('view');
  function show(title, text) {
    view.innerHTML = '';
    var h = document.createElement('h1'); h.textContent = title;
    var p = document.createElement('p'); p.textContent = text;
    view.appendChild(h); view.appendChild(p);
  }
  if (!/^[A-Za-z0-9_-]{32,64}$/.test(token)) return show('Page not found', 'This link isn\'t valid. Please check you copied the whole link.');
  fetch(API + '/collections/public/info/' + encodeURIComponent(token), { credentials: 'omit', referrerPolicy: 'no-referrer' })
    .then(function (r) {
      if (r.status === 404) throw new Error('gone');
      if (!r.ok) throw new Error('error');
      return r.json();
    })
    .then(function (d) { document.open(); document.write(d.html); document.close(); })
    .catch(function (e) {
      if (e.message === 'gone') show('This link isn\'t active', 'It may have been turned off. Contact Waterline Collections for a new one: collections@waterline.ng');
      else show('Something went wrong', 'We couldn\'t load this page. Check your connection and try again.');
    });
})();
