/* Progressive enhancement for the shared <details class="site-nav"> menu: hover-open on desktop,
   outside-click/Escape close, current-page marker, NEW badge expiry. Works without JS via <details>. */
(function () {
  var nav = document.querySelector("details.site-nav");
  if (!nav) return;
  var header = nav.closest("header");
  if (header && getComputedStyle(header).position === "static") header.style.position = "relative";

  var path = window.location.pathname.replace(/\/+$/, "") || "/";
  nav.querySelectorAll(".menu a[href]").forEach(function (a) {
    var href = a.getAttribute("href").replace(/\/+$/, "") || "/";
    if (href === path) a.setAttribute("aria-current", "page");
  });

  // Mirrors isFreshStartNew() in src/components/CleaningNavDropdown.jsx (60 days from launch).
  var LAUNCH = Date.UTC(2026, 9, 10);
  if (Date.now() - LAUNCH >= 60 * 24 * 60 * 60 * 1000) {
    nav.querySelectorAll(".new").forEach(function (b) { b.classList.add("hide"); });
  }

  var summary = nav.querySelector("summary");
  summary.setAttribute("aria-haspopup", "true");
  function sync() { summary.setAttribute("aria-expanded", nav.open ? "true" : "false"); }
  nav.addEventListener("toggle", sync); sync();

  if (window.matchMedia("(hover:hover) and (pointer:fine)").matches) {
    var t = null;
    nav.addEventListener("mouseenter", function () { clearTimeout(t); nav.open = true; });
    nav.addEventListener("mouseleave", function () { t = setTimeout(function () { nav.open = false; }, 200); });
  }
  document.addEventListener("click", function (e) { if (nav.open && !nav.contains(e.target)) nav.open = false; });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && nav.open) { nav.open = false; summary.focus(); return; }
    if (!nav.open || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
    var items = Array.prototype.slice.call(nav.querySelectorAll(".menu a"));
    var i = items.indexOf(document.activeElement);
    e.preventDefault();
    if (e.key === "ArrowDown") items[(i + 1) % items.length].focus();
    else items[(i - 1 + items.length) % items.length].focus();
  });
})();
