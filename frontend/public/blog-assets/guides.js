/* "Helpful guides" box on service pages: appends the latest published articles for this page's category. */
(function () {
  var box = document.querySelector("[data-guides-category]");
  if (!box) return;
  var list = box.querySelector("ul");
  var have = {};
  list.querySelectorAll("a").forEach(function (a) { have[a.getAttribute("href")] = 1; });
  fetch("/api/blog/latest?limit=4&category=" + encodeURIComponent(box.getAttribute("data-guides-category")))
    .then(function (r) { return r.json(); })
    .then(function (d) {
      (d.items || []).forEach(function (it) {
        if (have[it.path] || list.children.length >= 5) return;
        var li = document.createElement("li");
        var a = document.createElement("a");
        a.href = it.path; a.textContent = it.title;
        a.setAttribute("data-testid", "helpful-guide-" + it.path.split("/").pop());
        li.appendChild(a); list.appendChild(li);
      });
    })
    .catch(function () {});
})();
