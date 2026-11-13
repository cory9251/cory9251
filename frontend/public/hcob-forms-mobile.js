(function () {
  var SEL = ".chip, .pill, .addon, .svc";
  var lastId = null;

  function enhance(el) {
    if (el.tagName !== "BUTTON" && !el.hasAttribute("role")) {
      el.setAttribute("role", "button");
      el.setAttribute("tabindex", "0");
    }
    el.setAttribute("aria-pressed", el.classList.contains("on") ? "true" : "false");
  }

  function labelGroups() {
    document.querySelectorAll(".chips, .pills, .addons, .svc-grid").forEach(function (g) {
      if (g.hasAttribute("aria-label") || g.hasAttribute("aria-labelledby") || g.hasAttribute("role")) return;
      g.setAttribute("role", "group");
      var p = g.previousElementSibling;
      while (p && !/^(LABEL|H3|H4|P)$/.test(p.tagName) && !p.classList.contains("lbl")) p = p.previousElementSibling;
      if (p && p.textContent.trim()) g.setAttribute("aria-label", p.textContent.trim().replace(/\s+/g, " ").slice(0, 80));
    });
  }

  function scan() { document.querySelectorAll(SEL).forEach(enhance); labelGroups(); }

  document.addEventListener("keydown", function (e) {
    var el = e.target.closest && e.target.closest(SEL);
    if (!el || el.tagName === "BUTTON" || e.target !== el) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); }
  });

  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest(SEL);
    lastId = el ? el.getAttribute("data-testid") : null;
  }, true);

  new MutationObserver(function (muts) {
    var added = false;
    muts.forEach(function (m) {
      if (m.type === "attributes" && m.target.matches && m.target.matches(SEL)) enhance(m.target);
      if (m.type === "childList" && m.addedNodes.length) added = true;
    });
    if (!added) return;
    scan();
    if (lastId && (document.activeElement === document.body || !document.activeElement)) {
      var t = document.querySelector('[data-testid="' + lastId + '"]');
      if (t && t.focus) t.focus({ preventScroll: true });
    }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });

  var typing = 'input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=hidden]), textarea, select';
  document.addEventListener("focusin", function (e) { if (e.target.matches && e.target.matches(typing)) document.body.classList.add("hcob-kb-open"); });
  document.addEventListener("focusout", function () {
    setTimeout(function () {
      var a = document.activeElement;
      if (!(a && a.matches && a.matches(typing))) document.body.classList.remove("hcob-kb-open");
    }, 120);
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", scan); else scan();
})();
