(function () {
  "use strict";
  var API = "/api/whole-house";
  var MAX_FILES = 12, FILE_MAX = 250 * 1024 * 1024, CHUNK = 4 * 1024 * 1024;
  var LS_KEY = "hcob_whc_form_v1", SID_KEY = "hcob_whc_sid";
  function $(id) { return document.getElementById(id); }
  function qs(sel, root) { return (root || document).querySelector(sel); }
  function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function ls(fn, fallback) { try { return fn(); } catch (e) { return fallback; } }
  var sid = ls(function () {
    var s = localStorage.getItem(SID_KEY);
    if (!s) { s = "s_" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); localStorage.setItem(SID_KEY, s); }
    return s;
  }, "s_anon") || "s_anon";

  function track(ev, meta, gaName) {
    try { if (window.gtag) window.gtag("event", gaName || ev, { page_path: "/whole-house-cleanout", label: meta || "" }); } catch (e) {}
    try { fetch(API + "/track", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ event: ev, meta: meta ? String(meta).slice(0, 80) : null, sid: sid }), keepalive: true }); } catch (e) {}
  }
  function bindClicks() {
    qsa(".js-call").forEach(function (a) { if (a._b) return; a._b = 1; a.addEventListener("click", function () { var p = a.getAttribute("data-place") || "page"; track("click_call", p, "click_call_" + p); }); });
    qsa(".js-text").forEach(function (a) { if (a._b) return; a._b = 1; a.addEventListener("click", function () { track("click_text", "sms"); }); });
    qsa(".js-out").forEach(function (a) { if (a._b) return; a._b = 1; a.addEventListener("click", function () { var t = a.getAttribute("data-out"); track("click_out", t, t === "fresh_start" ? "bundle_handoff" : "click_out_" + t); }); });
  }
  bindClicks();
  qsa(".faq details").forEach(function (d) { d.addEventListener("toggle", function () { if (d.open) track("faq_open", qs("summary", d).textContent.trim().slice(0, 60)); }); });

  // ── Scroll depth + form view ──────────────────────────────────────────────
  if ("IntersectionObserver" in window) {
    var seen = {};
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting || seen[en.target.id]) return;
        seen[en.target.id] = 1;
        if (en.target.id === "pricing") track("scroll_pricing");
        if (en.target.id === "quote") { track("scroll_form"); track("form_view"); }
      });
    }, { threshold: 0.15 });
    ["pricing", "quote"].forEach(function (id) { if ($(id)) io.observe($(id)); });
  }

  // ── Config hydration (prices, fees, jobs, FAQ) ────────────────────────────
  var CFG = null;
  fetch(API + "/config").then(function (r) { return r.json(); }).then(function (c) {
    CFG = c;
    Object.keys(c.regions || {}).forEach(function (k) { qsa("[data-r='" + k + "']").forEach(function (el) { el.innerHTML = c.regions[k]; }); });
    var rating = qs("#proof [data-testid='whc-proof-rating']");
    if (!rating && c.regions && c.regions.rating) { $("proof").insertAdjacentHTML("beforeend", c.regions.rating); }
    else if (rating && !(c.regions && c.regions.rating)) { rating.remove(); }
    bindClicks();
    if ($("f-zip").value.length === 5) onZip();
  }).catch(function () {});

  // ── State & persistence ───────────────────────────────────────────────────
  var S = { step: 1, bed: 3 };
  var files = [];
  var RADIOS = ["property_type", "fullness", "deadline", "role"], CHECKS = ["areas", "hazards"], TEXTS = ["f-zip", "f-notes", "f-first", "f-phone", "f-email"];
  function save() {
    var st = { step: S.step, bed: S.bed };
    RADIOS.forEach(function (n) { var el = qs("input[name=" + n + "]:checked"); st[n] = el ? el.value : null; });
    CHECKS.forEach(function (n) { st[n] = qsa("input[name=" + n + "]:checked").map(function (x) { return x.value; }); });
    TEXTS.forEach(function (id) { st[id] = $(id).value; });
    ls(function () { localStorage.setItem(LS_KEY, JSON.stringify(st)); });
  }
  (function restore() {
    var st = ls(function () { return JSON.parse(localStorage.getItem(LS_KEY) || "null"); }, null);
    if (!st || typeof st !== "object") return;
    RADIOS.forEach(function (n) { if (st[n]) { var el = qs("input[name=" + n + "][value='" + String(st[n]).replace(/[^a-z_]/g, "") + "']"); if (el) el.checked = true; } });
    CHECKS.forEach(function (n) { (st[n] || []).forEach(function (v) { var el = qs("input[name=" + n + "][value='" + String(v).replace(/[^a-z_]/g, "") + "']"); if (el) el.checked = true; }); });
    TEXTS.forEach(function (id) { if (typeof st[id] === "string") $(id).value = st[id]; });
    if (typeof st.bed === "number") S.bed = Math.max(0, Math.min(6, st.bed));
    if (st.step >= 1 && st.step <= 4) S.step = st.step;
  })();
  function bedText() { $("f-bed").textContent = S.bed === 6 ? "6+" : String(S.bed); }
  bedText();
  var started = false, submitted = false, lastField = null;
  function startOnce() { if (!started) { started = true; track("form_start"); } }
  var form = $("whc-form");
  form.addEventListener("input", function () { startOnce(); save(); });
  form.addEventListener("change", function () { startOnce(); save(); });
  form.addEventListener("focusin", function (e) { var t = e.target; lastField = t.id || t.name || null; });
  qs("#f-files").addEventListener("click", function () { lastField = "photos"; });
  window.addEventListener("pagehide", function () { if (started && !submitted && lastField) track("field_abandon", "step" + S.step + ":" + lastField); });

  qsa(".stepper button").forEach(function (b) {
    b.addEventListener("click", function () { S.bed = Math.max(0, Math.min(6, S.bed + parseInt(b.getAttribute("data-d"), 10))); bedText(); startOnce(); save(); });
  });
  // "None of these" is exclusive
  qsa("input[name=hazards]").forEach(function (i) {
    i.addEventListener("change", function () {
      if (!i.checked) return;
      if (i.value === "none") qsa("input[name=hazards]").forEach(function (x) { if (x !== i) x.checked = false; });
      else $("hz-none").checked = false;
    });
  });

  // ── ZIP ───────────────────────────────────────────────────────────────────
  var bucket = null, lastLogged = null;
  function classify(z) {
    if (!CFG) return null;
    if (CFG.core_zips[z]) return "core";
    var n = parseInt(z, 10);
    if ((n >= CFG.md_range[0] && n <= CFG.md_range[1]) || CFG.md_federal_zips.indexOf(z) >= 0) return "travel";
    return "outside";
  }
  function showZip(b, z) {
    bucket = b;
    var box = $("zip-res");
    if (!b) { box.classList.add("hide"); $("next-1").classList.remove("hide"); return; }
    var rate = CFG ? CFG.travel_rate : 4;
    box.className = "zip-res " + b;
    box.textContent = b === "core" ? "We cover " + (CFG.core_zips[z] || "your area") + ". Keep going."
      : b === "travel" ? "We serve all of Maryland. Beyond 25 miles from Gwynn Oak there's a travel fee up to $" + rate + "/mile - we'll show it on your quote."
      : "We only work in Maryland.";
    $("next-1").classList.toggle("hide", b === "outside");
  }
  function onZip() {
    var z = $("f-zip").value.replace(/\D/g, "").slice(0, 5);
    if ($("f-zip").value !== z) $("f-zip").value = z;
    if (z.length < 5) { showZip(null); return; }
    var b = classify(z);
    if (b) showZip(b, z);
    if (lastLogged !== z) {
      lastLogged = z;
      fetch(API + "/zip", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ zip: z }) })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d && d.bucket) { if (!CFG) { bucket = d.bucket; $("next-1").classList.toggle("hide", d.bucket === "outside"); } track("zip_result", d.bucket, "zip_" + d.bucket); } }).catch(function () {});
    }
  }
  $("f-zip").addEventListener("input", onZip);

  // ── Steps & validation ────────────────────────────────────────────────────
  function showStep(n) {
    S.step = n;
    [1, 2, 3, 4].forEach(function (i) { $("step-" + i).classList.toggle("hide", i !== n); $("ind-" + i).classList.toggle("on", i <= n); });
    clearErrors(); save();
  }
  function clearErrors() {
    $("err-sum").classList.add("hide"); $("err-list").innerHTML = "";
    qsa(".field-err").forEach(function (e) { e.classList.add("hide"); e.textContent = ""; });
    qsa("[aria-invalid]").forEach(function (e) { e.removeAttribute("aria-invalid"); });
  }
  function showErrors(errs) {
    clearErrors();
    if (!errs.length) return false;
    errs.forEach(function (e) {
      var el = $("e-" + e.key); if (el) { el.textContent = e.msg; el.classList.remove("hide"); }
      if (e.input) e.input.setAttribute("aria-invalid", "true");
      var li = document.createElement("li"), a = document.createElement("a"); a.href = "#" + e.focusId; a.textContent = e.msg;
      a.addEventListener("click", function (ev) { ev.preventDefault(); var f = $(e.focusId); if (f) f.focus(); });
      li.appendChild(a); $("err-list").appendChild(li);
      track("form_error", e.key);
    });
    $("err-sum").classList.remove("hide");
    var first = $(errs[0].focusId); if (first && first.offsetParent !== null) first.focus(); else $("err-sum").focus();
    return true;
  }
  var V = {
    1: function () {
      var z = $("f-zip").value;
      if (z.length !== 5) return [{ key: "zip", msg: "Enter the property's 5-digit ZIP code.", focusId: "f-zip", input: $("f-zip") }];
      if (bucket === "outside") return [{ key: "zip", msg: "We only work in Maryland.", focusId: "f-zip", input: $("f-zip") }];
      return [];
    },
    2: function () {
      var e = [];
      if (!qs("input[name=property_type]:checked")) e.push({ key: "property_type", msg: "Pick the property type.", focusId: "pt-rowhome" });
      if (!qs("input[name=fullness]:checked")) e.push({ key: "fullness", msg: "Pick how much is in it - closest is fine.", focusId: "fl-mostly_empty" });
      if (!qs("input[name=areas]:checked")) e.push({ key: "areas", msg: "Pick which areas we're emptying.", focusId: "ar-main" });
      return e;
    },
    3: function () { return qs("input[name=deadline]:checked") ? [] : [{ key: "deadline", msg: "Pick your deadline.", focusId: "dl-this_week" }]; },
    4: function () {
      var e = [];
      if (!$("f-first").value.trim()) e.push({ key: "first_name", msg: "Add your first name.", focusId: "f-first", input: $("f-first") });
      if ($("f-phone").value.replace(/\D/g, "").length < 7) e.push({ key: "phone", msg: "Add the mobile number we should text your quote to.", focusId: "f-phone", input: $("f-phone") });
      var em = $("f-email").value.trim();
      if (em && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(em)) e.push({ key: "email", msg: "That email doesn't look right - fix it or leave it blank.", focusId: "f-email", input: $("f-email") });
      if (!$("f-consent").checked) e.push({ key: "consent", msg: "Tick the box so we can text you your quote.", focusId: "f-consent", input: $("f-consent") });
      return e;
    }
  };
  function go(n) {
    showStep(n);
    $("quote").scrollIntoView({ behavior: "smooth", block: "start" });
    setTimeout(function () { var h = qs("#step-" + n + " .step-t"); if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); } }, 350);
  }
  [1, 2, 3].forEach(function (n) {
    $("next-" + n).addEventListener("click", function () { if (!showErrors(V[n]())) { track("form_step_complete", String(n), "form_step_" + n); go(n + 1); } });
  });
  [2, 3, 4].forEach(function (n) { $("back-" + n).addEventListener("click", function () { go(n - 1); }); });
  showStep(S.step);
  if ($("f-zip").value.length === 5) onZip();

  // ── Files ─────────────────────────────────────────────────────────────────
  function fmt(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
  function isVideo(f) { return /^video\//.test(f.type) || /\.(mov|mp4|m4v|3gp|webm|mkv|avi)$/i.test(f.name); }
  function renderFiles() {
    var list = $("file-list"); list.innerHTML = "";
    files.forEach(function (f, i) {
      var d = document.createElement("div"); d.className = "file"; d.setAttribute("data-testid", "whc-file-" + (i + 1));
      d.innerHTML = "<span class='nm'></span><span class='sz'></span><button type='button'>Remove</button>";
      qs(".nm", d).textContent = (isVideo(f) ? "Video: " : "Photo: ") + f.name; qs(".sz", d).textContent = fmt(f.size);
      var btn = qs("button", d); btn.setAttribute("aria-label", "Remove " + f.name); btn.setAttribute("data-testid", "whc-file-remove-" + (i + 1));
      btn.addEventListener("click", function () {
        files.splice(i, 1); renderFiles();
        $("file-live").textContent = "Removed " + f.name + ". " + files.length + " file" + (files.length === 1 ? "" : "s") + " ready.";
        var nb = qs("#file-list button") || $("f-files"); nb.focus();
      });
      list.appendChild(d);
    });
  }
  $("f-files").addEventListener("change", function () {
    startOnce();
    var added = [], skipped = [];
    Array.prototype.slice.call(this.files || []).forEach(function (f) {
      if (files.length + added.length >= MAX_FILES) { skipped.push(f.name + " (limit " + MAX_FILES + ")"); return; }
      if (f.size > FILE_MAX) { skipped.push(f.name + " (over 250 MB)"); return; }
      added.push(f);
    });
    files = files.concat(added); renderFiles(); this.value = "";
    if (added.length) track("file_upload_attempt", String(added.length));
    $("file-live").textContent = (added.length ? "Added " + added.map(function (f) { return f.name; }).join(", ") + ". " : "") + (skipped.length ? "Skipped " + skipped.join(", ") + ". " : "") + files.length + " file" + (files.length === 1 ? "" : "s") + " ready to send.";
  });

  function postChunk(reqId, token, upId, idx, blob) {
    var fd = new FormData(); fd.append("token", token); fd.append("chunk", blob, "part");
    return fetch(API + "/quote/" + reqId + "/upload/" + upId + "/chunk?index=" + idx, { method: "POST", body: fd }).then(function (r) { if (!r.ok) throw new Error("chunk"); });
  }
  function retry(fn, n) { return fn().catch(function (e) { if (n <= 0) throw e; return new Promise(function (res) { setTimeout(res, 1200); }).then(function () { return retry(fn, n - 1); }); }); }
  function uploadOne(reqId, token, f, row, label) {
    var bar = qs("progress", row), st = qs(".st", row), kind = isVideo(f) ? "video" : "photo";
    return fetch(API + "/quote/" + reqId + "/upload/init", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: token, filename: f.name, size: f.size, content_type: f.type || null }) })
      .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || "init"); return d; }); })
      .then(function (d) {
        var upId = d.upload_id, total = Math.ceil(f.size / CHUNK), i = 0;
        function next() {
          if (i >= total) return Promise.resolve();
          var idx = i; i += 1;
          return retry(function () { return postChunk(reqId, token, upId, idx, f.slice(idx * CHUNK, Math.min(f.size, (idx + 1) * CHUNK))); }, 3)
            .then(function () { var pct = Math.round((idx + 1) / total * 100); bar.value = pct; st.textContent = pct + "%"; $("done-live").textContent = label + " uploading, " + pct + "%"; return next(); });
        }
        return next().then(function () {
          return retry(function () {
            return fetch(API + "/quote/" + reqId + "/upload/" + upId + "/complete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: token, total_chunks: total }) })
              .then(function (r) { return r.json().then(function (d2) { if (!r.ok || !d2.ok) throw new Error(d2.detail || "complete"); return d2; }); });
          }, 2);
        });
      })
      .then(function () { st.textContent = "Sent"; track("file_upload_success", kind); return true; })
      .catch(function (e) { st.textContent = "Failed - " + ((e && e.message) || "text it instead"); $("done-fail").classList.remove("hide"); track("file_upload_fail", kind); return false; });
  }
  function uploadAll(reqId, token) {
    if (!files.length || !reqId) return Promise.resolve(0);
    $("done-upload").classList.remove("hide");
    var rows = files.map(function (f, i) {
      var d = document.createElement("div"); d.className = "file"; d.setAttribute("data-testid", "whc-upload-" + (i + 1));
      d.innerHTML = "<span class='nm'></span><span class='st'>Waiting</span><progress max='100' value='0'></progress>";
      qs(".nm", d).textContent = f.name; qs("progress", d).setAttribute("aria-label", "Upload progress for " + f.name);
      $("done-files").appendChild(d); return d;
    });
    var i = 0, failed = 0;
    function next() {
      if (i >= files.length) { $("done-live").textContent = "All files processed."; return Promise.resolve(failed); }
      var idx = i; i += 1;
      return uploadOne(reqId, token, files[idx], rows[idx], (isVideo(files[idx]) ? "Video " : "Photo ") + (idx + 1) + " of " + files.length)
        .then(function (ok) { if (!ok) failed += 1; return next(); });
    }
    return next();
  }

  // ── Submit ────────────────────────────────────────────────────────────────
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (S.step < 4) { $("next-" + S.step).click(); return; }
    if (bucket === "outside") { go(1); return; }
    if (showErrors(V[4]())) return;
    var btn = $("f-submit"); btn.disabled = true; btn.textContent = "Sending\u2026";
    var payload = {
      zip: $("f-zip").value, property_type: qs("input[name=property_type]:checked").value, bedrooms: S.bed,
      fullness: qs("input[name=fullness]:checked").value,
      areas: qsa("input[name=areas]:checked").map(function (x) { return x.value; }),
      hazards: qsa("input[name=hazards]:checked").map(function (x) { return x.value; }),
      deadline: qs("input[name=deadline]:checked").value, notes: $("f-notes").value.trim() || null,
      first_name: $("f-first").value.trim(), phone: $("f-phone").value.trim(), email: $("f-email").value.trim() || null,
      role: (qs("input[name=role]:checked") || {}).value || null, sms_consent: $("f-consent").checked,
      website: $("f-website").value, sid: sid
    };
    fetch(API + "/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) { var dt = res.d && res.d.detail; throw new Error(Array.isArray(dt) ? "Please check the form and try again." : (dt || "Something went wrong.")); }
        submitted = true;
        ls(function () { localStorage.removeItem(LS_KEY); });
        form.classList.add("hide"); $("done").classList.remove("hide");
        track("form_submit", res.d.bucket || "", "form_submit");
        if (res.d.request_id) { try { if (window.gtag) window.gtag("event", "generate_lead", { currency: "USD", value: 0, lead_type: "whole_house_cleanout", transport_type: "beacon" }); } catch (e) {} }
        $("quote").scrollIntoView({ behavior: "auto", block: "start" });
        $("done-title").setAttribute("tabindex", "-1"); $("done-title").focus({ preventScroll: true });
        var n = files.length;
        uploadAll(res.d.request_id, res.d.upload_token).then(function (failed) {
          setTimeout(function () {
            window.location.href = "/whole-house-cleanout/thanks/?t=" + Date.now().toString(36) + "&ref=" + encodeURIComponent(res.d.request_id || "") + (n ? "&p=" + (n - failed) + "&f=" + failed : "");
          }, failed ? 4000 : 600);
        });
      })
      .catch(function (e) {
        btn.disabled = false; btn.textContent = "Get my cleanout price";
        showErrors([{ key: "consent", msg: (e && e.message) || "Something went wrong - call or text (410) 870-9347.", focusId: "f-submit" }]);
      });
  });

  track("page_view");
})();
