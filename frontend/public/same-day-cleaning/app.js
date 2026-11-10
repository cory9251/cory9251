(function () {
  "use strict";
  var API = "/api/same-day";
  var MAX_FILES = 12, FILE_MAX = 250 * 1024 * 1024, CHUNK = 4 * 1024 * 1024;
  var LS_KEY = "hcob_same_day_form_v1", SID_KEY = "hcob_same_day_sid";
  function $(id) { return document.getElementById(id); }
  function qs(sel, root) { return (root || document).querySelector(sel); }
  function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function ls(fn, fallback) { try { return fn(); } catch (e) { return fallback; } }
  var sid = ls(function () {
    var s = localStorage.getItem(SID_KEY);
    if (!s) { s = "s_" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); localStorage.setItem(SID_KEY, s); }
    return s;
  }, "s_anon");

  function track(ev, meta, gaParams) {
    try { window.gtag && window.gtag("event", ev, Object.assign({ page_path: "/same-day-cleaning" }, gaParams || (meta ? { label: meta } : {}))); } catch (e) {}
    try { fetch(API + "/track", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ event: ev, meta: meta ? String(meta).slice(0, 80) : null, sid: sid }), keepalive: true }); } catch (e) {}
  }
  qsa(".js-call").forEach(function (a) { a.addEventListener("click", function () { track("click_call", a.getAttribute("data-place") || "page", { placement: a.getAttribute("data-place") || "page" }); }); });
  qsa(".js-text").forEach(function (a) { a.addEventListener("click", function () { track("click_text", "sms"); }); });
  qsa(".faq details").forEach(function (d) { d.addEventListener("toggle", function () { if (d.open) track("faq_open", qs("summary", d).textContent.trim().slice(0, 60)); }); });

  // ── Config (availability line, premium, fee, guarantee, reviews, tiers) ────
  var CFG = null;
  function applyConfig(c) {
    CFG = c;
    if (c.availability) {
      $("avail-text").textContent = c.availability;
      $("avail").className = "avail " + (c.availability_preset === "limited" ? "limited" : c.availability_preset === "full" ? "full" : "");
    }
    if (c.premium_text) $("premium-text").textContent = c.premium_text;
    if (typeof c.dispatch_fee === "number") {
      $("fee-amt").textContent = "$" + c.dispatch_fee;
      $("g-line2").textContent = ($("g-line2").textContent || "").replace(/\$\d+/, "$" + c.dispatch_fee);
    }
    if (c.guarantee) {
      if (!c.guarantee.enabled || (!c.guarantee.line1 && !c.guarantee.line2)) { $("promise").classList.add("hide"); }
      else {
        $("promise").classList.remove("hide");
        if (c.guarantee.line1) $("g-line1").textContent = c.guarantee.line1; else $("g-line1").classList.add("hide");
        if (c.guarantee.line2) $("g-line2").textContent = c.guarantee.line2; else $("g-line2").classList.add("hide");
      }
    }
    var revs = (c.reviews || []).filter(function (r) { return r && r.text && r.name; });
    if (revs.length) {
      var list = $("rev-list"); list.innerHTML = "";
      revs.slice(0, 5).forEach(function (r, i) {
        var b = document.createElement("blockquote"); b.setAttribute("data-testid", "sd-review-" + (i + 1));
        var stars = "\u2605".repeat(Math.max(1, Math.min(5, r.rating || 5)));
        b.innerHTML = "<div aria-label='" + (r.rating || 5) + " out of 5 stars' style='color:#D9641A;letter-spacing:2px'>" + stars + "</div><p style='margin:8px 0 0'></p><footer></footer>";
        qs("p", b).textContent = r.text;
        qs("footer", b).textContent = r.name + (r.neighborhood ? " · " + r.neighborhood : "") + " · Google review";
        list.appendChild(b);
      });
      if (c.gbp_url) { $("gbp-link").href = c.gbp_url; $("gbp-link").classList.remove("hide"); }
      $("reviews").classList.remove("hide");
    }
  }
  fetch(API + "/config").then(function (r) { return r.json(); }).then(applyConfig).catch(function () {});

  // ── State & persistence ───────────────────────────────────────────────────
  var S = { step: 1, situation: null, bed: 1, bath: 1 };
  var files = [];
  function formState() {
    var st = { step: S.step, situation: S.situation, bed: S.bed, bath: S.bath, extras: [] };
    ["service", "deadline", "property_type", "condition", "role", "contact_pref"].forEach(function (n) { var el = qs("input[name=" + n + "]:checked"); st[n] = el ? el.value : null; });
    qsa("input[name=extras]:checked").forEach(function (x) { st.extras.push(x.value); });
    ["f-date", "f-time", "f-zip", "f-notes", "f-first", "f-phone", "f-email", "f-address"].forEach(function (id) { st[id] = $(id).value; });
    st.later = $("f-later").checked;
    return st;
  }
  function save() { ls(function () { localStorage.setItem(LS_KEY, JSON.stringify(formState())); }); }
  function restore() {
    var st = ls(function () { return JSON.parse(localStorage.getItem(LS_KEY) || "null"); }, null);
    if (!st) return;
    ["service", "deadline", "property_type", "condition", "role", "contact_pref"].forEach(function (n) { if (st[n]) { var el = qs("input[name=" + n + "][value='" + st[n] + "']"); if (el) el.checked = true; } });
    (st.extras || []).forEach(function (v) { var el = qs("input[name=extras][value='" + v + "']"); if (el) el.checked = true; });
    ["f-date", "f-time", "f-zip", "f-notes", "f-first", "f-phone", "f-email", "f-address"].forEach(function (id) { if (st[id]) $(id).value = st[id]; });
    $("f-later").checked = !!st.later;
    S.situation = st.situation || null; S.bed = typeof st.bed === "number" ? st.bed : 1; S.bath = typeof st.bath === "number" ? st.bath : 1;
    if (st.step >= 1 && st.step <= 3) S.step = st.step;
  }
  restore();
  $("f-bed").textContent = S.bed === 6 ? "6+" : S.bed; $("f-bath").textContent = S.bath === 6 ? "6+" : S.bath;
  var started = false;
  function startOnce() { if (!started) { started = true; track("form_start"); } }
  qs("#sd-form").addEventListener("input", function () { startOnce(); save(); });
  qs("#sd-form").addEventListener("change", function () { startOnce(); save(); });

  // ── Situation cards ───────────────────────────────────────────────────────
  qsa(".sit button").forEach(function (b) {
    b.addEventListener("click", function () {
      S.situation = b.getAttribute("data-sit");
      var el = qs("input[name=service][value='" + b.getAttribute("data-svc") + "']"); if (el) el.checked = true;
      if (S.situation === "pm") { var r = $("r-pm"); if (r) r.checked = true; }
      if (S.situation === "str") { var h = $("r-host"); if (h) h.checked = true; }
      filterExtras(); showStep(1); startOnce(); save();
      track("situation_card_select", S.situation);
      $("quote").scrollIntoView({ behavior: "smooth", block: "start" });
      setTimeout(function () { $("dl-today").focus({ preventScroll: true }); }, 450);
    });
  });

  // ── Extras depend on service ──────────────────────────────────────────────
  var EXTRA_FOR = { move_out: null, deep: ["fridge", "oven", "carpets", "pet", "mold_odor", "walls", "windows"], regular: ["fridge", "oven", "carpets", "pet", "walls", "windows"],
    carpet: ["pet", "mold_odor", "trash"], junk: ["trash", "mold_odor", "carpets"], not_sure: null };
  function filterExtras() {
    var svc = (qs("input[name=service]:checked") || {}).value || "not_sure";
    var allow = EXTRA_FOR[svc] || null;
    qsa("#g-extras .opt").forEach(function (o) {
      var ok = !allow || allow.indexOf(o.getAttribute("data-x")) >= 0;
      o.classList.toggle("hide", !ok);
      if (!ok) qs("input", o).checked = false;
    });
  }
  qsa("input[name=service]").forEach(function (i) { i.addEventListener("change", filterExtras); });
  filterExtras();

  // ── Deadline date reveal ──────────────────────────────────────────────────
  function syncDate() { var on = ($("dl-date") || {}).checked; $("date-row").classList.toggle("hide", !on); if (on && !$("f-date").value) { $("f-date").min = new Date().toISOString().slice(0, 10); } }
  qsa("input[name=deadline]").forEach(function (i) { i.addEventListener("change", syncDate); });
  syncDate();

  // ── Steppers ──────────────────────────────────────────────────────────────
  qsa(".stepper button").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.getAttribute("data-step"), d = parseInt(b.getAttribute("data-d"), 10);
      S[k] = Math.max(0, Math.min(6, S[k] + d));
      $("f-" + k).textContent = S[k] === 6 ? "6+" : S[k];
      startOnce(); save();
    });
  });

  // ── ZIP tiers ─────────────────────────────────────────────────────────────
  var TIER_COPY = {
    tier1: "\u2713 Same-day available. Request by 12 PM and we'll be there today.",
    tier2: "\u2713 We serve you. Same-day when a crew is free \u2014 otherwise first slot tomorrow. We'll tell you which before you commit.",
    tier3: "\u2713 We come to you. Next-day priority rather than same-day at this distance \u2014 we'll confirm a time with your quote.",
    outside: "We're Maryland only \u2014 sorry we can't help with this one."
  };
  var zipTier = null, lastLogged = null;
  function classify(z) {
    if (!CFG) return null;
    if (CFG.tier1_zips.indexOf(z) >= 0) return "tier1";
    if (CFG.tier2_zips.indexOf(z) >= 0) return "tier2";
    var n = parseInt(z, 10);
    if ((n >= CFG.md_range[0] && n <= CFG.md_range[1]) || (CFG.md_federal_zips || []).indexOf(z) >= 0) return "tier3";
    return "outside";
  }
  function showTier(t) {
    zipTier = t;
    var box = $("zip-res");
    if (!t) { box.classList.add("hide"); $("next-1").classList.remove("hide"); return; }
    box.className = "zip-res " + t; box.textContent = (CFG && CFG.tier_copy && CFG.tier_copy[t]) || TIER_COPY[t]; box.classList.remove("hide");
    $("next-1").classList.toggle("hide", t === "outside");
  }
  function onZip() {
    var z = $("f-zip").value.replace(/\D/g, "").slice(0, 5); $("f-zip").value = z;
    if (z.length < 5) { showTier(null); return; }
    var t = classify(z);
    if (t) showTier(t);
    if (lastLogged !== z) {
      lastLogged = z;
      fetch(API + "/zip", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ zip: z }) })
        .then(function (r) { return r.ok ? r.json() : null; }).then(function (d) { if (d && d.tier) { showTier(d.tier); track("zip_tier_result", d.tier); } }).catch(function () {});
    }
  }
  $("f-zip").addEventListener("input", onZip);
  if ($("f-zip").value.length === 5) { var waitCfg = setInterval(function () { if (CFG) { clearInterval(waitCfg); onZip(); } }, 150); }

  // ── Steps & validation ────────────────────────────────────────────────────
  function showStep(n) {
    S.step = n;
    [1, 2, 3].forEach(function (i) { $("step-" + i).classList.toggle("hide", i !== n); $("ind-" + i).classList.toggle("on", i <= n); });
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
    var list = $("err-list");
    errs.forEach(function (e) {
      var el = $("e-" + e.key); if (el) { el.textContent = e.msg; el.classList.remove("hide"); }
      if (e.input) { e.input.setAttribute("aria-invalid", "true"); }
      var li = document.createElement("li"), a = document.createElement("a"); a.href = "#" + (e.focusId || ("e-" + e.key)); a.textContent = e.msg;
      a.addEventListener("click", function (ev) { ev.preventDefault(); var f = $(e.focusId); if (f && f.offsetParent !== null) f.focus(); });
      li.appendChild(a); list.appendChild(li);
      track("form_error", e.key);
    });
    $("err-sum").classList.remove("hide");
    var first = $(errs[0].focusId); if (first && first.offsetParent !== null) first.focus(); else $("err-sum").focus();
    return true;
  }
  function v1() {
    var errs = [];
    if (!qs("input[name=service]:checked")) errs.push({ key: "service", msg: "Pick what you need (closest is fine).", focusId: "svc-move_out" });
    var dl = qs("input[name=deadline]:checked");
    if (!dl) errs.push({ key: "deadline", msg: "Pick when you need it done by.", focusId: "dl-today" });
    else if (dl.value === "date" && !$("f-date").value) errs.push({ key: "deadline", msg: "Pick the date you need it done by.", focusId: "f-date", input: $("f-date") });
    var z = $("f-zip").value;
    if (z.length !== 5) errs.push({ key: "zip", msg: "Enter your 5-digit ZIP code.", focusId: "f-zip", input: $("f-zip") });
    else if (zipTier === "outside") errs.push({ key: "zip", msg: "We're Maryland only — sorry we can't help with this one.", focusId: "f-zip", input: $("f-zip") });
    return errs;
  }
  function v2() {
    var errs = [];
    if (!qs("input[name=property_type]:checked")) errs.push({ key: "property_type", msg: "Pick the property type.", focusId: "pt-apartment" });
    if (!qs("input[name=condition]:checked")) errs.push({ key: "condition", msg: "Pick how it looks right now — closest is fine.", focusId: "cd-light" });
    return errs;
  }
  function v3() {
    var errs = [];
    if ($("f-first").value.trim().length < 1) errs.push({ key: "first_name", msg: "Add your first name.", focusId: "f-first", input: $("f-first") });
    if ($("f-phone").value.replace(/\D/g, "").length < 7) errs.push({ key: "phone", msg: "Add the mobile number we should text your price to.", focusId: "f-phone", input: $("f-phone") });
    var em = $("f-email").value.trim();
    if (em && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(em)) errs.push({ key: "email", msg: "That email doesn't look right — fix it or leave it blank.", focusId: "f-email", input: $("f-email") });
    if (!$("f-address").value.trim() && !$("f-later").checked) errs.push({ key: "address", msg: "Add the property address, or tick \u201cI'll send this later\u201d.", focusId: "f-address", input: $("f-address") });
    if (!$("f-consent").checked) errs.push({ key: "consent", msg: "Tick the box so we can text you your price.", focusId: "f-consent", input: $("f-consent") });
    return errs;
  }
  function go(n) { showStep(n); $("quote").scrollIntoView({ behavior: "smooth", block: "start" }); setTimeout(function () { var h = qs("#step-" + n + " .step-t"); if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); } }, 350); }
  $("next-1").addEventListener("click", function () { if (!showErrors(v1())) { track("form_step_complete", "1", { step: 1 }); go(2); } });
  $("next-2").addEventListener("click", function () { if (!showErrors(v2())) { track("form_step_complete", "2", { step: 2 }); go(3); } });
  $("back-2").addEventListener("click", function () { go(1); });
  $("back-3").addEventListener("click", function () { go(2); });
  showStep(S.step);

  // ── Files (selected now, uploaded after submit) ───────────────────────────
  function fmt(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
  function isVideo(f) { return /^video\//.test(f.type) || /\.(mov|mp4|m4v|3gp|webm|mkv|avi)$/i.test(f.name); }
  function renderFiles() {
    var list = $("file-list"); list.innerHTML = "";
    files.forEach(function (f, i) {
      var d = document.createElement("div"); d.className = "file"; d.setAttribute("data-testid", "sd-file-" + (i + 1));
      d.innerHTML = "<span class='nm'></span><span class='sz'></span><button type='button'>Remove</button>";
      qs(".nm", d).textContent = (isVideo(f) ? "Video: " : "Photo: ") + f.name; qs(".sz", d).textContent = fmt(f.size);
      var btn = qs("button", d); btn.setAttribute("aria-label", "Remove " + f.name); btn.setAttribute("data-testid", "sd-file-remove-" + (i + 1));
      btn.addEventListener("click", function () { files.splice(i, 1); renderFiles(); $("file-live").textContent = "Removed " + f.name + ". " + files.length + " file" + (files.length === 1 ? "" : "s") + " ready."; });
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
    $("file-live").textContent = (added.length ? "Added " + added.map(function (f) { return (isVideo(f) ? "video " : "photo ") + f.name; }).join(", ") + ". " : "") + (skipped.length ? "Skipped " + skipped.join(", ") + ". " : "") + files.length + " file" + (files.length === 1 ? "" : "s") + " ready to send.";
  });

  // ── Upload (chunked + resumable) ──────────────────────────────────────────
  function postChunk(reqId, token, upId, idx, blob) {
    var fd = new FormData(); fd.append("token", token); fd.append("chunk", blob, "part");
    return fetch(API + "/quote/" + reqId + "/upload/" + upId + "/chunk?index=" + idx, { method: "POST", body: fd }).then(function (r) { if (!r.ok) throw new Error("chunk"); });
  }
  function retry(fn, n) { return fn().catch(function (e) { if (n <= 0) throw e; return new Promise(function (res) { setTimeout(res, 1200); }).then(function () { return retry(fn, n - 1); }); }); }
  function uploadOne(reqId, token, f, row, overall) {
    var bar = qs("progress", row), st = qs(".st", row), kind = isVideo(f) ? "video" : "photo";
    var bucket = f.size > 100 * 1048576 ? ">100MB" : f.size > 25 * 1048576 ? "25-100MB" : f.size > 5 * 1048576 ? "5-25MB" : "<5MB";
    track("file_upload_start", kind + " " + bucket, { file_type: kind, size_bucket: bucket });
    return fetch(API + "/quote/" + reqId + "/upload/init", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: token, filename: f.name, size: f.size, content_type: f.type || null }) })
      .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || "init"); return d; }); })
      .then(function (d) {
        var upId = d.upload_id, total = Math.ceil(f.size / CHUNK), i = 0;
        function next() {
          if (i >= total) return Promise.resolve();
          var idx = i; i += 1;
          return retry(function () { return postChunk(reqId, token, upId, idx, f.slice(idx * CHUNK, Math.min(f.size, (idx + 1) * CHUNK))); }, 3)
            .then(function () { var pct = Math.round((idx + 1) / total * 100); bar.value = pct; st.textContent = pct + "%"; $("done-live").textContent = overall + " uploading, " + pct + "%"; return next(); });
        }
        return next().then(function () {
          return retry(function () {
            return fetch(API + "/quote/" + reqId + "/upload/" + upId + "/complete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: token, total_chunks: total }) })
              .then(function (r) { return r.json().then(function (d2) { if (!r.ok || !d2.ok) throw new Error(d2.detail || "complete"); return d2; }); });
          }, 2);
        });
      })
      .then(function () { st.textContent = "Sent"; row.style.borderColor = "#1F7A3D"; track("file_upload_success", kind + " " + bucket, { file_type: kind, size_bucket: bucket }); })
      .catch(function (e) { st.textContent = "Failed — " + ((e && e.message) || "try texting it"); row.style.borderColor = "#B3261E"; $("done-fail").classList.remove("hide"); track("file_upload_fail", kind + " " + bucket, { file_type: kind, size_bucket: bucket }); });
  }
  function uploadAll(reqId, token) {
    if (!files.length || !reqId) return Promise.resolve();
    $("done-upload").classList.remove("hide");
    var wrap = $("done-files"); wrap.innerHTML = "";
    var rows = files.map(function (f, i) {
      var d = document.createElement("div"); d.className = "file"; d.style.flexWrap = "wrap"; d.setAttribute("data-testid", "sd-upload-" + (i + 1));
      d.innerHTML = "<span class='nm'></span><span class='st'>Waiting</span><progress max='100' value='0' aria-label='Upload progress'></progress>";
      qs(".nm", d).textContent = f.name; wrap.appendChild(d); return d;
    });
    var i = 0;
    function next() {
      if (i >= files.length) { $("done-live").textContent = "All files processed."; return Promise.resolve(); }
      var idx = i; i += 1;
      return uploadOne(reqId, token, files[idx], rows[idx], (isVideo(files[idx]) ? "Video" : "Photo") + " " + (idx + 1) + " of " + files.length).then(next);
    }
    return next();
  }

  // ── Submit ────────────────────────────────────────────────────────────────
  qs("#sd-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (S.step < 3) { $("next-" + S.step).click(); return; }
    if (showErrors(v3())) return;
    var btn = $("f-submit"); btn.disabled = true; btn.textContent = "Sending\u2026";
    var dl = qs("input[name=deadline]:checked").value;
    var payload = {
      service: qs("input[name=service]:checked").value, deadline: dl,
      deadline_date: dl === "date" ? ($("f-date").value + ($("f-time").value ? " " + $("f-time").value : "")) : null,
      zip: $("f-zip").value, property_type: qs("input[name=property_type]:checked").value, bedrooms: S.bed, bathrooms: S.bath,
      condition: qs("input[name=condition]:checked").value, extras: qsa("input[name=extras]:checked").map(function (x) { return x.value; }),
      notes: $("f-notes").value.trim() || null, first_name: $("f-first").value.trim(), phone: $("f-phone").value.trim(),
      email: $("f-email").value.trim() || null, address: $("f-address").value.trim() || null, address_later: $("f-later").checked,
      role: (qs("input[name=role]:checked") || {}).value || null, contact_pref: (qs("input[name=contact_pref]:checked") || {}).value || "Text",
      sms_consent: $("f-consent").checked, situation: S.situation, website: $("f-website").value, sid: sid
    };
    fetch(API + "/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) { var dt = res.d && res.d.detail; throw new Error(Array.isArray(dt) ? "Please check the form and try again." : (dt || "Something went wrong.")); }
        ls(function () { localStorage.removeItem(LS_KEY); });
        $("done-eta").textContent = res.d.eta || "soon";
        qs("#sd-form").classList.add("hide"); $("done").classList.remove("hide");
        track("form_submit", res.d.tier || "", { tier: res.d.tier || "", files: files.length });
        if (res.d.request_id) { try { window.gtag && window.gtag("event", "generate_lead", { currency: "USD", value: 0, lead_type: "same_day", transport_type: "beacon" }); } catch (e) {} }
        $("quote").scrollIntoView({ behavior: "auto", block: "start" });
        $("done-title").setAttribute("tabindex", "-1"); $("done-title").focus({ preventScroll: true });
        var n = files.length;
        uploadAll(res.d.request_id, res.d.upload_token).then(function () {
          var failed = qsa("#done-files .st").filter(function (x) { return x.textContent.indexOf("Failed") === 0; }).length;
          window.location.href = "/same-day-cleaning/thanks/?t=" + Date.now().toString(36) + "&ref=" + encodeURIComponent(res.d.request_id || "") +
            "&eta=" + encodeURIComponent(res.d.eta || "") + (n ? "&p=" + (n - failed) + "&f=" + failed : "");
        });
      })
      .catch(function (e) {
        btn.disabled = false; btn.textContent = "Get my same-day price";
        showErrors([{ key: "consent", msg: (e && e.message) || "Something went wrong \u2014 call or text (410) 870-9347.", focusId: "f-submit" }]);
      });
  });

  track("page_view");
})();
