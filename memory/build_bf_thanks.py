"""Generates /black-friday/thank-you/ and /black-friday/thank-you-deposit/. Re-run after copy edits."""
from pathlib import Path

BASE = Path("/app/frontend/public/black-friday")

TPL = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>{title} | HCOB Black Friday Growth Stack</title>
  <meta name="robots" content="noindex,nofollow" />
  <meta name="theme-color" content="#111111" />
  <link rel="icon" href="/favicon.ico" />
  <script src="/black-friday/config.js"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Bebas+Neue&family=DM+Sans:wght@400;500;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/black-friday/bf.css" />
</head>
<body>
  <header class="logo-row"><div class="wrap"><span class="logo"><span class="h" aria-hidden="true">H</span>HCOB</span></div></header>
  <main>
    <section class="light" data-section="{slug}">
      <div class="wrap" data-testid="bf-{slug}-page">
        <h1 data-testid="bf-ty-h1">{h1}</h1>
        <p class="sub">Check your email for the call details. Add it to your calendar now.</p>
        <div class="video hidden" id="ty-video" data-testid="bf-ty-video"></div>
        <div class="madefor"><p style="margin:0"><b>Have ready for the call:</b> your business name, the services you want more of, and the towns you serve.</p></div>
        <p style="margin-top:18px">Questions before the call? Text Cory at <a class="js-sms" href="sms:+14108709347" data-testid="bf-ty-phone">(410) 870-9347</a>.</p>
      </div>
    </section>
  </main>
  <footer class="tiny" style="padding-bottom:18px">HCOB Property Services · Baltimore, MD · Privacy note: "We only use your info to contact you about this offer."</footer>
  <script>
    (function () {{
      var C = window.BF_CONFIG;
      document.querySelectorAll(".js-sms").forEach(function (a) {{
        a.textContent = C.PHONE; a.href = window.bfSms();
        a.addEventListener("click", function () {{ window.bfPush("click_to_call", {{ section: "{slug}" }}); }});
      }});
      if (C.THANKYOU_VIDEO) {{
        var v = document.getElementById("ty-video");
        v.innerHTML = '<video controls preload="none" playsinline' + (C.THANKYOU_VIDEO_POSTER ? ' poster="' + encodeURI(C.THANKYOU_VIDEO_POSTER) + '"' : "") + ' src="' + encodeURI(C.THANKYOU_VIDEO) + '" aria-label="60-second video from Cory"></video>';
        v.classList.remove("hidden");
      }}{extra}
    }})();
  </script>
</body>
</html>
"""

PURCHASE = """
      var fired = false;
      try {{ fired = localStorage.getItem("bf_purchase_fired") === "1"; }} catch (e) {{}}
      if (!fired) {{
        try {{ localStorage.setItem("bf_purchase_fired", "1"); }} catch (e) {{}}
        window.bfPush("purchase", {{ value: 749, currency: "USD", transaction_id: "bf_deposit_" + Date.now() }});
        window.bfPixel("Purchase", {{ value: 749, currency: "USD" }});
      }}"""

for slug, title, h1, extra in [
    ("thank-you", "You're booked", "YOU'RE BOOKED.", ""),
    ("thank-you-deposit", "Your spot is locked", "YOUR SPOT IS LOCKED.", PURCHASE.replace("{{", "{").replace("}}", "}")),
]:
    out = BASE / slug / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TPL.format(slug=slug, title=title, h1=h1, extra=extra), encoding="utf-8")
    print("wrote", out)
