(function () {
  "use strict";
  var C = window.BF_CONFIG, isSet = window.bfIsSet, push = window.bfPush, px = window.bfPixel;
  function $(id) { return document.getElementById(id); }
  function qsa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function ls(fn, d) { try { return fn(); } catch (e) { return d; } }

  // ── Attribution (UTMs / click ids) — first touch kept for the session ─────
  var KEYS = ["utm_source", "utm_medium", "utm_campaign", "utm_content", "fbclid", "gclid"];
  var url = new URLSearchParams(location.search), attr = ls(function () { return JSON.parse(sessionStorage.getItem("bf_attr") || "{}"); }, {}) || {};
  KEYS.forEach(function (k) { if (url.get(k)) attr[k] = url.get(k).slice(0, 400); });
  ls(function () { sessionStorage.setItem("bf_attr", JSON.stringify(attr)); });

  // ── Phone, spots, deposit links ───────────────────────────────────────────
  var spots = Math.max(0, parseInt(C.SPOTS_LEFT, 10) || 0);
  qsa(".js-spots").forEach(function (el) { el.textContent = spots; });
  qsa(".js-phone").forEach(function (a) {
    a.textContent = C.PHONE; a.href = window.bfTel();
    a.addEventListener("click", function () { push("click_to_call", { section: (a.closest("[data-section]") || {}).getAttribute ? a.closest("[data-section]").getAttribute("data-section") : "modal" }); });
  });
  if (isSet(C.DEPOSIT_URL)) {
    qsa(".js-deposit").forEach(function (a) {
      a.href = C.DEPOSIT_URL; a.classList.remove("hidden");
      a.addEventListener("click", function () { push("begin_checkout", { section: a.getAttribute("data-section"), value: 749, currency: "USD" }); });
    });
  }

  // ── Optional media slots ──────────────────────────────────────────────────
  if (C.HERO_IMAGE) { $("hero-img").innerHTML = '<img src="' + encodeURI(C.HERO_IMAGE) + '" alt="Cory Clarke at work" width="1200" height="900" fetchpriority="high" />'; $("hero-img").classList.remove("hidden"); }
  if (C.FOUNDER_VIDEO) {
    $("founder-video").innerHTML = '<video controls preload="none" playsinline' + (C.FOUNDER_VIDEO_POSTER ? ' poster="' + encodeURI(C.FOUNDER_VIDEO_POSTER) + '"' : "") + ' src="' + encodeURI(C.FOUNDER_VIDEO) + '" aria-label="45-second video from Cory Clarke"></video>';
    $("founder-video").classList.remove("hidden");
  }
  if (C.FOUNDER_PHOTO) { $("founder-photo").innerHTML = '<img src="' + encodeURI(C.FOUNDER_PHOTO) + '" alt="Cory Clarke, owner of HCOB Property Services" loading="lazy" decoding="async" />'; $("founder-photo").classList.remove("hidden"); }
  if (C.RESULTS_SCREENSHOT) { $("results-shot").innerHTML = '<img src="' + encodeURI(C.RESULTS_SCREENSHOT) + '" alt="Results from HCOB Property Services\' own Google marketing" loading="lazy" decoding="async" />'; $("results-shot").classList.remove("hidden"); }
  var revs = (C.REVIEWS || []).filter(function (r) { return r && r.name && r.text; }).slice(0, 3);
  if (revs.length) {
    revs.forEach(function (r) {
      var b = document.createElement("blockquote"), p = document.createElement("p"), f = document.createElement("footer");
      p.textContent = "\u201c" + r.text + "\u201d"; f.textContent = r.name + (r.date ? " \u00b7 " + r.date : "");
      b.appendChild(p); b.appendChild(f); $("reviews").appendChild(b);
    });
    $("reviews").classList.remove("hidden");
  }

  // ── Countdown + closed state ──────────────────────────────────────────────
  var deadline = new Date(C.DEADLINE).getTime();
  var timers = qsa(".countdown");
  timers.forEach(function (t) { t.innerHTML = ["days", "hours", "mins", "secs"].map(function (u) { return "<div><b data-u='" + u + "'>0</b><span>" + u + "</span></div>"; }).join(""); });
  function closeOffer() {
    if (document.body.classList.contains("bf-closed")) return;
    document.body.classList.add("bf-closed");
    $("closed").hidden = false;
    closeModal();
  }
  function tick() {
    var left = Math.max(0, deadline - Date.now());
    if (!left || spots <= 0) { closeOffer(); return false; }
    var s = Math.floor(left / 1000), v = { days: Math.floor(s / 86400), hours: Math.floor(s / 3600) % 24, mins: Math.floor(s / 60) % 60, secs: s % 60 };
    timers.forEach(function (t) { qsa("b", t).forEach(function (b) { var n = v[b.getAttribute("data-u")]; b.textContent = n < 10 && b.getAttribute("data-u") !== "days" ? "0" + n : n; }); });
    return true;
  }
  if (tick()) { var iv = setInterval(function () { if (!tick()) clearInterval(iv); }, 1000); }

  // ── Waitlist ──────────────────────────────────────────────────────────────
  $("waitlist-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var name = $("wl-name").value.trim(), email = $("wl-email").value.trim();
    if (name.length < 2 || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { $("wl-err").textContent = "Please enter your name and a valid email."; return; }
    $("wl-err").textContent = "";
    fetch("/api/black-friday/waitlist", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: name, email: email, attribution: attr, website: $("wl-website").value }) })
      .then(function (r) { if (!r.ok) throw new Error(); $("waitlist-form").classList.add("hidden"); $("wl-ok").classList.remove("hidden"); push("waitlist_signup"); })
      .catch(function () { $("wl-err").textContent = "Something went wrong. Please try again."; });
  });

  // ── Sticky bar after hero ─────────────────────────────────────────────────
  var sticky = document.querySelector(".sticky"), modalOpen = false;
  function stickyState() {
    var past = $("hero").getBoundingClientRect().bottom < 0;
    var on = past && !modalOpen;
    sticky.classList.toggle("show", on); sticky.setAttribute("aria-hidden", on ? "false" : "true"); sticky.tabIndex = on ? 0 : -1;
  }
  window.addEventListener("scroll", stickyState, { passive: true });

  // ── Booking modal ─────────────────────────────────────────────────────────
  var modal = $("booking"), lastFocus = null, step = 1, answers = {}, leadId = null, started = false;
  function setStep(n) {
    step = n;
    [1, 2, 3, 4].forEach(function (i) { $("bk-" + i).classList.toggle("hidden", i !== n); });
    $("bk-bar").style.width = (n * 25) + "%";
    $("bk-stepn").textContent = "Step " + n + " of 4";
    var h = qsa("h2", $("bk-" + n))[0];
    if (h) { modal.setAttribute("aria-labelledby", h.id); setTimeout(function () { h.focus(); }, 30); }
  }
  function openModal(section) {
    if (document.body.classList.contains("bf-closed")) return;
    push("cta_click", { section: section });
    lastFocus = document.activeElement; modalOpen = true; stickyState();
    modal.classList.remove("hidden"); document.body.style.overflow = "hidden";
    setStep(leadId ? 4 : step);
    if (!started) { started = true; push("form_start", { section: section }); }
  }
  function closeModal() {
    if (!modalOpen) return;
    modal.classList.add("hidden"); document.body.style.overflow = ""; modalOpen = false; stickyState();
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  qsa(".js-cta").forEach(function (b) { b.addEventListener("click", function () { openModal(b.getAttribute("data-section")); }); });
  $("bk-close").addEventListener("click", closeModal);
  document.addEventListener("keydown", function (e) {
    if (!modalOpen) return;
    if (e.key === "Escape") { closeModal(); return; }
    if (e.key === "Tab") {
      var f = qsa("button, input, a[href], iframe", modal).filter(function (x) { return x.offsetParent !== null && x.tabIndex >= 0; });
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  });
  qsa(".opts").forEach(function (g) {
    qsa("button", g).forEach(function (b) {
      b.addEventListener("click", function () {
        answers[g.getAttribute("data-key")] = b.getAttribute("data-v");
        qsa("button", g).forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
        setStep(g.getAttribute("data-key") === "business_type" ? 2 : 3);
      });
    });
  });
  qsa(".back").forEach(function (b) { b.addEventListener("click", function () { setStep(parseInt(b.getAttribute("data-back"), 10)); }); });

  $("bk-3").addEventListener("submit", function (e) {
    e.preventDefault();
    var name = $("bk-name").value.trim(), phone = $("bk-phone").value.trim(), email = $("bk-email").value.trim(), err = $("bk-err");
    var bad = name.length < 2 ? ["bk-name", "Please enter your name."] : phone.replace(/\D/g, "").length < 10 ? ["bk-phone", "Please enter your 10-digit mobile number."]
      : !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) ? ["bk-email", "Please enter a valid email."] : null;
    qsa("#bk-3 input").forEach(function (i) { i.removeAttribute("aria-invalid"); });
    if (bad) { err.textContent = bad[1]; $(bad[0]).setAttribute("aria-invalid", "true"); $(bad[0]).focus(); return; }
    err.textContent = ""; var btn = $("bk-submit"); btn.disabled = true; btn.textContent = "ONE MOMENT…";
    fetch("/api/black-friday/lead", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ business_type: answers.business_type, has_website: answers.has_website, name: name, phone: phone, email: email, attribution: attr, website: $("bk-website").value }) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) throw new Error(typeof (res.d && res.d.detail) === "string" ? res.d.detail : "Something went wrong. Please try again.");
        leadId = res.d.lead_id;
        if (leadId) { push("generate_lead", { business_type: answers.business_type, has_website: answers.has_website }); px("Lead"); }
        ls(function () { sessionStorage.setItem("bf_lead", JSON.stringify({ id: leadId, name: name, email: email })); });
        setStep(4); loadCalendly(name, email);
      })
      .catch(function (ex) { err.textContent = ex.message; btn.disabled = false; btn.textContent = "SEE AVAILABLE TIMES"; });
  });

  var calLoaded = false;
  function loadCalendly(name, email) {
    if (!isSet(C.CALENDLY_URL)) { $("calendly-embed").classList.add("hidden"); $("calendly-fallback").classList.remove("hidden"); return; }
    if (calLoaded) return; calLoaded = true;
    var css = document.createElement("link"); css.rel = "stylesheet"; css.href = "https://assets.calendly.com/assets/external/widget.css"; document.head.appendChild(css);
    var s = document.createElement("script"); s.src = "https://assets.calendly.com/assets/external/widget.js"; s.async = true;
    s.onload = function () {
      var u = C.CALENDLY_URL + (C.CALENDLY_URL.indexOf("?") > -1 ? "&" : "?") + "hide_gdpr_banner=1" +
        (attr.fbclid ? "&fbclid=" + encodeURIComponent(attr.fbclid) : "") + (attr.gclid ? "&gclid=" + encodeURIComponent(attr.gclid) : "");
      window.Calendly.initInlineWidget({ url: u, parentElement: $("calendly-embed"), prefill: { name: name, email: email },
        utm: { utmSource: attr.utm_source, utmMedium: attr.utm_medium, utmCampaign: attr.utm_campaign, utmContent: attr.utm_content } });
    };
    s.onerror = function () { $("calendly-embed").classList.add("hidden"); $("calendly-fallback").classList.remove("hidden"); };
    document.body.appendChild(s);
  }
  window.addEventListener("message", function (e) {
    if (!/calendly\.com$/.test((e.origin || "").replace(/^https?:\/\//, "").split(":")[0])) return;
    if (!e.data || e.data.event !== "calendly.event_scheduled") return;
    push("schedule_call"); px("Schedule");
    var p = e.data.payload || {}, done = function () { location.href = "/black-friday/thank-you/"; };
    if (!leadId) { setTimeout(done, 400); return; }
    fetch("/api/black-friday/lead/" + leadId + "/scheduled", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
      body: JSON.stringify({ event_uri: p.event && p.event.uri, invitee_uri: p.invitee && p.invitee.uri }) }).catch(function () {}).then(function () { setTimeout(done, 300); });
  });

  stickyState();
})();
