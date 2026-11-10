"""Generates one static thank-you page per lead form at /<slug>/thanks/. Re-run after copy edits."""
import json
import re
from pathlib import Path

PUB = Path("/app/frontend/public")
NAV = re.search(r'<details class="site-nav".*?</details>', (PUB / "junk-removal/index.html").read_text(encoding="utf-8"), re.S).group(0)

JUNK_STEPS = ["We price it from your photos and text you the number.",
              "Reply to book a pickup window that works for you.",
              "The crew confirms the price on site before anything is lifted."]
FS_STEPS = ["A coordinator reviews your request and photos.",
            "We reach out by phone or email with a number and next steps &mdash; nobody shows up unannounced.",
            "You pick a start date; we handle the rest."]
QR_STEPS = ["Your request goes straight to the HCOB team.",
            "Someone texts or calls you back shortly to confirm details and pricing.",
            "We lock in a date that works for you."]
CB = {"h1": "Got it &mdash; we'll call you back", "lead": "Someone from HCOB will call you to talk through the job and build your quote.",
      "steps": ["We call you back at the number you gave us.", "We ask a few questions and build your custom quote.", "If it works for you, we book a date on the call."]}
BOOK_STEPS = ["Check your email for your booking confirmation and secure deposit payment link.",
              "We text you before the visit with your cleaner's arrival window.",
              "Your cleaner arrives on your booked date."]

PAGES = [
    dict(slug="junk-removal", name="Junk Removal", source="junk_removal_quote", h1="Received &mdash; we'll have a price back to you today",
         lead="We're pricing it from your photos now and will text you the number. If the load is genuinely bigger than the photos showed, we tell you before we touch anything.",
         steps=JUNK_STEPS, nophoto="No photos? No problem &mdash; text a doorway shot to (410) 870-9347 any time and we'll firm up the number."),
    dict(slug="basement-garage-cleanout", name="Basement &amp; Garage Cleanouts", source="basement_garage_quote", h1="Received &mdash; we'll have a price back to you today",
         lead="We're pricing your basement or garage from your photos now and will text you the number. If it turns out bigger than the photos showed, we tell you before we start.",
         steps=JUNK_STEPS, nophoto="No photos? No problem &mdash; text a doorway shot to (410) 870-9347 any time and we'll firm up the number."),
    dict(slug="carpet-cleaning", name="Carpet Cleaning", source="carpet_cleaning_quote", h1="Received &mdash; we'll have a price back to you today",
         lead="We're pricing it from your photos now and will text you the number. If the carpet turns out to need removal instead of cleaning, we tell you before any work starts.",
         steps=["We price it from your photos and text you the number.", "Reply to pick a day that works for you.", "The crew confirms the scope on site before any work starts."],
         nophoto="No photos? No problem &mdash; text a quick shot of the room to (410) 870-9347 and we'll firm up the number."),
    dict(slug="fresh-start", name="Fresh Start Bundle", source="fresh_start_estimate", h1="Got it. We'll text you a real number today.", text_label="Text photos", lead_on_load=False,
         lead="A coordinator is reviewing your request now. We reply by phone or email &mdash; nobody shows up unannounced.",
         steps=FS_STEPS, nophoto="No photos? No problem &mdash; a coordinator will reach out to talk through what you need."),
    dict(slug="whole-house-cleanout", name="House Cleanouts", source="whole_house_cleanout_quote", h1="Got it. We'll text you a real number today.", text_label="Text photos", lead_on_load=False,
         lead="If you'd rather talk it through, call (410) 870-9347 &mdash; that's Cory's crew, not a call center.",
         steps=["We price the whole property from your photos and text you a written number.", "You pick a date that works against your deadline.", "We send a photo of the keep-pile before anything leaves, and photos of the empty house when we're done."],
         nophoto="No photos? No problem &mdash; text a few to (410) 870-9347 and we'll firm up the number."),
    dict(slug="hoarding-cleanup", name="Hoarding Cleanup", source="hoarding_cleanup_estimate", lead_on_load=False, h1="Thank you &mdash; we've got your request",
         lead="A coordinator is reviewing it privately now. We reply by phone or email, at your pace &mdash; nobody shows up unannounced.",
         steps=FS_STEPS, nophoto="No photos? That's completely fine &mdash; a coordinator will reach out to talk it through."),
    dict(slug="estate-cleanout", name="Estate Cleanouts", source="estate_cleanout_estimate", h1="Got it. We'll text you a real number today.", text_label="Text photos", lead_on_load=False,
         lead="A coordinator is reviewing your request now. We reply by phone or email &mdash; nobody shows up unannounced.",
         steps=["A coordinator reviews your request and photos.", "We reach out by phone or email to talk through the home, timing and what's being kept.", "You pick a start date that fits the family's schedule."],
         nophoto="No photos? No problem &mdash; a coordinator will reach out to talk through what you need."),
    dict(slug="same-day-cleaning", name="Same-Day Cleaning", source="same_day_quote", h1="Got it &mdash; we'll text you a price <span id=\"ty-eta\">soon</span>",
         lead="We're reviewing your request now. Need us faster? Call (410) 870-9347.",
         steps=["We text you an exact, all-in price.", "Reply YES and we dispatch a crew.", "Nothing is charged until you say go."],
         nophoto="No photos? No problem &mdash; text a doorway shot of each room to (410) 870-9347 to speed up your price."),
    dict(slug="cleaning", name="Cleaning", source="cleaning_booking", h1="You're booked &mdash; thank you", lead="Your cleaning is on the calendar.",
         steps=BOOK_STEPS, callback=CB, booking=True),
    dict(slug="deep-cleaning", name="Deep Cleaning", source="deep_cleaning_booking", h1="You're booked &mdash; thank you", lead="Your deep clean is on the calendar.",
         steps=BOOK_STEPS, callback=CB, booking=True),
    dict(slug="move-out-cleaning", name="Move-Out Cleaning", source="move_out_cleaning_booking", h1="You're booked &mdash; thank you", lead="Your move-out clean is on the calendar.",
         steps=BOOK_STEPS, callback=CB, booking=True),
    dict(slug="thank-you", dir="thank-you", back="/", name="HCOB Property Services", source="homepage_quote", h1="Thanks &mdash; we're on it",
         lead="We just sent the HCOB team your request. Someone will text or call you back shortly.", steps=QR_STEPS, back_label="Back to home"),
    dict(slug="property-managers", name="Property Manager Services", source="property_manager_quote", h1="Thanks &mdash; we're on it",
         lead="We just sent the HCOB team your request. Someone will text or call you back shortly.", steps=QR_STEPS),
    dict(slug="landlord-turnover", name="Rental Turnovers", source="landlord_turnover_quote", h1="Thanks &mdash; your turnover request is in",
         lead="We just sent the HCOB team your unit details. Someone will text or call you back shortly with pricing and the soonest start date.", steps=QR_STEPS),
]

STYLE = """
    :root { --bone:#F5F4F0; --char:#1C1A17; --forest:#1B2A22; --terra:#C84B31; --terra2:#A03A24; --mut:#5C6470; --line:#DEDAD2; --card:#FBFAF6; }
    * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
    body { margin:0; font-family:Arial,Helvetica,sans-serif; background:var(--bone); color:var(--char); line-height:1.55; min-height:100vh; display:flex; flex-direction:column; }
    .wrap { max-width:880px; margin:0 auto; padding:0 18px; width:100%; }
    header.top { padding:16px 0; border-bottom:1px solid var(--line); background:rgba(245,244,240,0.92); }
    header.top .wrap { display:flex; align-items:center; justify-content:space-between; gap:10px; }
    .brand { display:flex; align-items:center; gap:10px; text-decoration:none; color:var(--char); min-width:0; }
    .brand .h { width:34px; height:34px; background:var(--forest); color:#fff; display:grid; place-items:center; font-weight:900; border-radius:2px; flex:none; }
    .brand b { font-size:15px; letter-spacing:-0.01em; display:block; }
    .brand small { display:block; font-family:"Courier New",monospace; font-size:11px; letter-spacing:2px; color:var(--mut); text-transform:uppercase; }
    main { flex:1; padding:48px 0 64px; }
    .mono { font-family:"Courier New",monospace; font-size:11px; letter-spacing:2.5px; font-weight:bold; text-transform:uppercase; color:var(--terra2); }
    .check { width:56px; height:56px; border-radius:50%; background:var(--forest); display:grid; place-items:center; margin-bottom:22px; animation:pop .4s ease-out both; }
    .check svg { width:28px; height:28px; fill:none; stroke:#fff; stroke-width:3; stroke-linecap:round; stroke-linejoin:round; }
    @keyframes pop { from { transform:scale(.6); opacity:0; } to { transform:scale(1); opacity:1; } }
    h1 { font-size:32px; line-height:1.08; font-weight:900; letter-spacing:-0.02em; margin:14px 0 14px; max-width:640px; }
    @media (min-width:640px) { h1 { font-size:42px; } }
    .lead { font-size:16.5px; max-width:580px; color:var(--mut); margin:0 0 10px; }
    .ref { display:inline-block; font-family:"Courier New",monospace; font-size:13px; background:var(--card); border:1px solid var(--line); padding:6px 10px; border-radius:2px; margin:6px 0 8px; }
    .note { font-size:14px; color:var(--mut); margin:6px 0; max-width:580px; }
    .details { font-size:14.5px; background:var(--card); border:1px solid var(--line); border-left:3px solid var(--forest); padding:12px 14px; margin:12px 0; max-width:580px; }
    .next { margin:30px 0 0; max-width:580px; }
    .next h2 { font-size:18px; font-weight:900; margin:0 0 12px; }
    .next ol { list-style:none; padding:0; margin:0; counter-reset:s; }
    .next li { counter-increment:s; display:flex; gap:12px; align-items:flex-start; padding:10px 0; border-top:1px solid var(--line); font-size:15px; }
    .next li::before { content:counter(s); flex:none; width:26px; height:26px; border-radius:50%; background:var(--terra); color:#fff; font-weight:900; font-size:13px; display:grid; place-items:center; }
    .cta-row { display:grid; grid-template-columns:1fr; gap:10px; margin:28px 0 0; max-width:520px; }
    @media (min-width:480px) { .cta-row { grid-template-columns:1fr 1fr; } }
    .btn { display:inline-flex; align-items:center; justify-content:center; gap:10px; min-height:52px; background:var(--terra2); color:#fff; font-weight:900; font-size:15px; text-decoration:none; padding:14px 22px; border-radius:2px; letter-spacing:0.03em; text-align:center; transition:background-color .15s ease, transform .15s ease; }
    .btn:hover { background:#7f2d1c; transform:translateY(-1px); }
    .btn.ghost { background:transparent; color:var(--char); border:1.5px solid var(--char); }
    .btn.ghost:hover { background:var(--char); color:#fff; }
    .btn svg { width:16px; height:16px; fill:currentColor; flex:none; }
    .links { display:flex; flex-wrap:wrap; gap:4px 20px; margin-top:22px; }
    .links a { font-size:14px; color:var(--mut); text-decoration:underline; text-underline-offset:3px; padding:10px 2px; }
    .links a:hover { color:var(--char); }
    a:focus-visible { outline:3px solid var(--terra); outline-offset:2px; }
    footer { border-top:1px solid var(--line); padding:18px 0; font-size:12.5px; color:var(--mut); }
    footer a { color:inherit; }
    .hide { display:none !important; }
"""

CALL_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.6 10.8c1.4 2.8 3.8 5.1 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.1.4 2.3.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.6 21 3 13.4 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.3.2 2.5.6 3.6.1.3 0 .7-.2 1L6.6 10.8z"/></svg>'
TEXT_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3C6.5 3 2 6.6 2 11c0 2.2 1.1 4.2 2.9 5.6L4 21l4.6-2.1c1.1.3 2.2.5 3.4.5 5.5 0 10-3.6 10-8S17.5 3 12 3zm-4 9.2a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4zm4 0a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4zm4 0a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4z"/></svg>'

SCRIPT = """
  <script>
    (function () {
      var CFG = %s;
      var q = new URLSearchParams(window.location.search);
      function $(id) { return document.getElementById(id); }
      function show(id, text) { var el = $(id); if (text) { el.textContent = text; } el.classList.remove("hide"); }
      var ref = (q.get("ref") || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 40);
      if (ref) { $("ty-ref-val").textContent = ref; show("ty-ref"); }
      if (q.get("kind") === "callback" && CFG.callback) {
        $("ty-heading").innerHTML = CFG.callback.h1; $("ty-lead").textContent = CFG.callback.lead;
        $("ty-steps").innerHTML = CFG.callback.steps.map(function (s, i) { return "<li data-testid='ty-step-" + (i + 1) + "'>" + s + "</li>"; }).join("");
      } else if (CFG.booking) {
        var bits = [];
        if (q.get("svc")) bits.push(q.get("svc"));
        var dt = q.get("date"), m = /^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(dt || "");
        if (m) dt = new Date(+m[1], m[2] - 1, +m[3]).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
        if (dt) bits.push("on " + dt);
        var line = bits.join(" ");
        if (q.get("price")) line += (line ? " \\u00b7 " : "") + "Price: " + q.get("price");
        if (q.get("deposit")) line += " \\u00b7 Deposit due: " + q.get("deposit");
        if (line) show("ty-details", line);
      }
      if (CFG.eta && q.get("eta") && $("ty-eta")) $("ty-eta").textContent = "by " + q.get("eta");
      if (CFG.nophoto !== null) {
        if (q.has("p")) {
          var sent = parseInt(q.get("p"), 10) || 0, failed = parseInt(q.get("f"), 10) || 0;
          show("ty-photos", sent + " file" + (sent === 1 ? "" : "s") + " received." + (failed ? " " + failed + " didn't go through \\u2014 text them to (410) 870-9347." : ""));
        } else if (!q.has("kind")) { $("ty-photos").innerHTML = CFG.nophoto; show("ty-photos"); }
      }
    })();
  </script>"""


def page(c):
    slug = c["slug"]
    back = c.get("back", f"/{slug}/")
    back_label = c.get("back_label", f"Back to {c['name']}")
    eyebrow = "PROPERTY SERVICES · MARYLAND" if slug == "thank-you" else f"{c['name']} · Maryland"
    steps = "".join(f"<li data-testid=\"ty-step-{i + 1}\">{s}</li>" for i, s in enumerate(c["steps"]))
    cfg = {"callback": c.get("callback"), "booking": bool(c.get("booking")), "eta": slug == "same-day-cleaning",
           "nophoto": c.get("nophoto")}
    has_photos = c.get("nophoto") is not None
    # Every form fires generate_lead on its successful submit; thanks pages never fire it on load.
    lead_js = "" if c.get("lead_on_load", False) is False else f"""
    (function () {{
      var k = 'hcob_lead_' + location.pathname + location.search;
      try {{ if (sessionStorage.getItem(k)) return; sessionStorage.setItem(k, '1'); }} catch (e) {{}}
      var kind = new URLSearchParams(location.search).get('kind');
      gtag('event', 'generate_lead', {{ currency: 'USD', value: 0, lead_source: '{c['source']}' + (kind ? '_' + kind : ''), form_path: location.pathname }});
    }})();"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <!-- Google tag (gtag.js) -->
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-196EVDC1K2">
  </script>
  <script>
    window.dataLayer = window.dataLayer || [];
    function gtag(){{dataLayer.push(arguments);}}
    gtag('js', new Date());
    gtag('config', 'G-196EVDC1K2');{lead_js}
  </script>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>Request Received | {c['name']} — HCOB Property Services</title>
  <meta name="robots" content="noindex,nofollow" />
  <meta name="theme-color" content="#F5F4F0" />
  <style>{STYLE}  </style>
  <link rel="stylesheet" href="/site-nav.css" />
  <script src="/site-nav.js" defer></script>
</head>
<body>
  <header class="top">
    <div class="wrap">
      <a class="brand" href="/" aria-label="HCOB Property Services — home" data-testid="ty-logo-home">
        <div class="h">H</div>
        <div><b>HCOB Property Services</b><small>{eyebrow}</small></div>
      </a>
      <div class="hdr-actions">
        {NAV}
      </div>
    </div>
  </header>

  <main>
    <div class="wrap" data-testid="ty-page-{slug}">
      <div class="check" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></div>
      <div class="mono" role="status">Request received</div>
      <h1 id="ty-heading" data-testid="ty-heading">{c['h1']}</h1>
      <p class="lead" id="ty-lead" data-testid="ty-lead">{c['lead']}</p>
      <div class="ref hide" id="ty-ref" data-testid="ty-ref">Reference: <b id="ty-ref-val"></b></div>
      <div class="details hide" id="ty-details" data-testid="ty-details"></div>
      {'<p class="note hide" id="ty-photos" data-testid="ty-photos"></p>' if has_photos else ''}
      <section class="next" aria-labelledby="ty-next-h">
        <h2 id="ty-next-h">What happens next</h2>
        <ol id="ty-steps" data-testid="ty-steps">{steps}</ol>
      </section>
      <p class="note" style="margin-top:22px">Questions? Call or text us.</p>
      <div class="cta-row">
        <a class="btn" href="tel:+14108709347" data-testid="ty-call">{CALL_SVG}Call (410) 870-9347</a>
        <a class="btn ghost" href="sms:+14108709347" data-testid="ty-text">{TEXT_SVG}{c.get("text_label", "Text us")}</a>
      </div>
      <nav class="links" aria-label="More from HCOB">
        <a href="{back}" data-testid="ty-back">&larr; {back_label}</a>
        <a href="/" data-testid="ty-home">All services</a>
        <a href="/service-area" data-testid="ty-service-area">Service area</a>
      </nav>
    </div>
  </main>

  <footer>
    <div class="wrap">HCOB Property Services &middot; Baltimore, MD &middot; <a href="/service-area">Serving all of Maryland</a> &middot; <a href="tel:+14108709347">(410) 870-9347</a> &middot; Open 24 hours</div>
  </footer>
{SCRIPT % json.dumps(cfg)}
</body>
</html>
"""


for c in PAGES:
    out = PUB / c.get("dir", f"{c['slug']}/thanks") / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(c), encoding="utf-8")
    print("wrote", out)
