/* Keeps prerendered blog/resources pages current: swaps in newer content, follows redirects, shows removals. */
(function () {
  if (!document.querySelector('meta[name="hcob-page"]')) return;
  var path = location.pathname.replace(/\/+$/, "") || "/";
  var v = document.documentElement.getAttribute("data-v") || "";
  fetch("/api/blog/page?path=" + encodeURIComponent(path) + "&v=" + encodeURIComponent(v), { credentials: "omit" })
    .then(function (r) { return r.json(); })
    .then(function (d) {
      if (d.status === 301 && d.location) { location.replace(d.location); return; }
      if (d.html && d.version !== v) { document.open(); document.write(d.html); document.close(); }
    })
    .catch(function () {});
})();
