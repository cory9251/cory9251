"""Generates /app/frontend/public/estate-cleanout/index.html reusing the funnel stylesheet from /hoarding-cleanup."""
import re, os

ROOT = "/app/frontend/public"
src = open(f"{ROOT}/hoarding-cleanup/index.html", encoding="utf-8").read()
style = re.search(r"<style>.*?</style>", src, flags=re.S).group(0)
nav = re.search(r'<details class="site-nav".*?</details>', src, flags=re.S).group(0)
form_js = re.search(r"    function compress\(file\).*?\$\(\"f-gallery\"\)\.addEventListener\(\"change\".*?\n", src, flags=re.S).group(0)
sticky_js = re.search(r"    \(function \(\) \{\n      var bar = \$\(\"sticky-cta\"\).*?\}\)\(\);\n", src, flags=re.S).group(0)

PHONE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.6 10.8c1.4 2.8 3.8 5.1 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.1.4 2.3.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.6 21 3 13.4 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.3.2 2.5.6 3.6.1.3 0 .7-.2 1L6.6 10.8z"/></svg>'
SMS_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3C6.5 3 2 6.6 2 11c0 2.2 1.1 4.2 2.9 5.6L4 21l4.6-2.1c1.1.3 2.2.5 3.4.5 5.5 0 10-3.6 10-8S17.5 3 12 3zm-4 9.2a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4zm4 0a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4zm4 0a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4z"/></svg>'
SMS = "sms:+14108709347?&amp;body=Hi%20HCOB%20Property%20Services%20%E2%80%94%20here%20are%20photos%20for%20an%20estate%20cleanout%20quote.%20"

FAQ = [
    ("How much does an estate cleanout cost in Baltimore?", "It depends on how many loads the home fills and whether you want it cleaned. Our junk loads run $125 to $695, and deep cleaning starts at $200. Send photos and we'll give you one price for the whole job. If the load is genuinely bigger than the photos showed, we tell you before we touch anything."),
    ("Do I need to be there for the estimate or the cleanout?", "No. We quote from photos, so there's no walkthrough. Many families we help live out of town. You can mark what stays, arrange access by lockbox, and get updates while we work. If you'd rather be there, that's fine too."),
    ("Can we keep certain items before you clear the rest?", "Yes. Take what you want first, or mark keep items and we'll work around them. Valuables like cash, jewelry, documents, photos and keepsakes are set aside for you, never tossed. Nothing leaves without your say-so."),
    ("Can I clean out my parent's house before probate is finished?", "In Maryland, a personal representative has to be appointed before estate assets are disposed of, and an inventory of the estate's property is filed. Before anything of value leaves, check with the estate's attorney or the personal representative. We can start with obvious trash and keep everything else set aside. This is general information, not legal advice."),
    ("What happens to everything you remove?", "Usable furniture and household goods go to donation where possible. Everything else goes to a permitted disposal facility. We can't take paint, fuel, chemicals, asbestos or other hazardous materials, but we'll tell you where they can go."),
    ("Will the house be clean when you're done?", "That's the point of calling us. Most haulers stop at broom clean. We can deep clean every room (from $200) and clean or remove carpet, plus touch-up paint and small repairs, all on the same quote. If anything in the cleaning isn't right, tell us within 24 hours and we'll come back and make it right."),
    ("How long does an estate cleanout take?", "It depends on how full the home is and whether cleaning is included. Smaller homes and apartments can often be cleared in a day; packed multi-floor houses take longer. Your quote includes a schedule, and we plan around closing dates and lease deadlines."),
    ("What's the difference between an estate sale and an estate cleanout?", "An estate sale sells valuable contents, usually for a commission. A cleanout clears everything that's left. Many families do both: sale first, then we clear and clean the rest. If there's little of resale value, a cleanout alone is faster."),
    ("Will your truck or crew be obvious to the neighbors?", "Only if you want it to be. Unmarked arrival is available on request. Our crews are judgment-free, sign confidentiality agreements and treat the home with respect, whatever its condition. If the home was heavily packed, see our hoarding cleanup page."),
]

def esc(s):
    return s.replace("&", "&amp;").replace("'", "&#39;") if False else s.replace("&", "&amp;")

def faq_html():
    out = []
    for i, (q, a) in enumerate(FAQ, 1):
        a_html = esc(a).replace("hoarding cleanup page", '<a href="/hoarding-cleanup" data-testid="ec-hoarding-link">hoarding cleanup</a> page')
        out.append(f'      <details data-testid="ec-faq-{i}"><summary>{esc(q)}</summary><p>{a_html}</p></details>')
    return "\n".join(out)

def faq_ld():
    import json
    return json.dumps({"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in FAQ]}, ensure_ascii=False)

LD = '''{"@context":"https://schema.org","@graph":[
  {"@type":"LocalBusiness","@id":"https://hcobnetwork.com/#localbusiness","name":"HCOB Property Services","telephone":"+1-410-870-9347","url":"https://hcobnetwork.com"},
  {"@type":"Service","@id":"https://hcobnetwork.com/estate-cleanout#service","name":"Estate Cleanout in Baltimore, MD","serviceType":"Estate cleanout","url":"https://hcobnetwork.com/estate-cleanout","description":"Estate cleanouts in Baltimore City, Baltimore County and Howard County: sorting with your keep list, valuables set aside, donation, hauling and deep cleaning under one quote from photos.","provider":{"@id":"https://hcobnetwork.com/#localbusiness"},"areaServed":[{"@type":"City","name":"Baltimore"},{"@type":"AdministrativeArea","name":"Baltimore County"},{"@type":"AdministrativeArea","name":"Howard County"},{"@type":"State","name":"Maryland"}],"offers":[
  {"@type":"Offer","name":"Minimum load","price":"125","priceCurrency":"USD","url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Quarter load","price":"225","priceCurrency":"USD","url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Half load","description":"A garage bay or a full bedroom","price":"375","priceCurrency":"USD","url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Three-quarter load","description":"A packed basement","price":"525","priceCurrency":"USD","url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Full load","description":"A full garage or small apartment","price":"695","priceCurrency":"USD","url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Labor only, per hour (1-hour minimum)","priceCurrency":"USD","priceSpecification":{"@type":"UnitPriceSpecification","price":"150","priceCurrency":"USD","unitText":"HOUR"},"url":"https://hcobnetwork.com/estate-cleanout#pricing"},
  {"@type":"Offer","name":"Deep cleaning after the cleanout","priceCurrency":"USD","priceSpecification":{"@type":"PriceSpecification","minPrice":"200","priceCurrency":"USD"},"url":"https://hcobnetwork.com/estate-cleanout#pricing"}]},
  {"@type":"BreadcrumbList","itemListElement":[{"@type":"ListItem","position":1,"name":"Home","item":"https://hcobnetwork.com/"},{"@type":"ListItem","position":2,"name":"Estate Cleanout","item":"https://hcobnetwork.com/estate-cleanout"}]},
  ''' + faq_ld() + '''
  ]}'''

EXTRA_CSS = '''
    .cmp { width:100%; border-collapse:collapse; margin-top:16px; background:#fff; border:1px solid var(--line); font-size:13.5px; }
    .cmp th, .cmp td { padding:11px 12px; text-align:left; border-top:1px solid var(--line); vertical-align:top; }
    .cmp thead th { border-top:0; background:var(--forest); color:#fff; font-family:"Courier New",monospace; font-size:11px; letter-spacing:2px; text-transform:uppercase; }
    .cmp td.d { font-weight:900; }
    .cmp td.them { color:var(--mut); }
    .cmp td.us { font-weight:bold; color:var(--forest); background:#F3F6F2; }
    .bul ul { margin:0; padding:0; list-style:none; }
    .bul li { position:relative; padding:7px 0 7px 26px; font-size:14px; border-top:1px solid var(--line); }
    .bul li:first-child { border-top:0; }
    .bul li::before { content:""; position:absolute; left:0; top:13px; width:14px; height:14px; background:var(--forest); -webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='%23000' d='M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z'/%3E%3C/svg%3E") center/contain no-repeat; mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='%23000' d='M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z'/%3E%3C/svg%3E") center/contain no-repeat; }
    h3.sub { font-size:17px; margin:22px 0 8px; }
    .zips { display:grid; grid-template-columns:1fr; gap:6px; margin-top:14px; font-size:13.5px; }
    .zips div { background:#fff; border:1px solid var(--line); padding:10px 12px; border-radius:2px; }
    .zips span { color:var(--mut); font-family:"Courier New",monospace; font-size:11.5px; letter-spacing:1px; display:block; margin-top:2px; }
    .strip { background:var(--forest); color:#fff; text-align:center; font-weight:900; font-size:14px; padding:18px 14px; }
    .strip span { opacity:.5; padding:0 10px; }
    .cs-stats { grid-template-columns:repeat(2,1fr); }
    @media (min-width:600px) { .zips { grid-template-columns:1fr 1fr; } .cs-stats { grid-template-columns:repeat(4,1fr); } }
  </style>'''

head = f'''<!DOCTYPE html>
<html lang="en">
<head>
  <!-- Google tag (gtag.js) -->
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-196EVDC1K2">
  </script>
  <script>
    window.dataLayer = window.dataLayer || [];
    function gtag(){{dataLayer.push(arguments);}}
    gtag('js', new Date());

    gtag('config', 'G-196EVDC1K2');
  </script>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>Estate Cleanout Baltimore, MD | Empty + Clean | HCOB</title>
  <meta name="description" content="Estate cleanouts in Baltimore, MD: we sort, donate, haul and deep clean under one quote. Published prices, photo quotes, nothing leaves without your OK." />
  <link rel="canonical" href="https://hcobnetwork.com/estate-cleanout" />
  <meta name="author" content="HCOB Property Services" />
  <meta property="og:type" content="website" />
  <meta property="og:site_name" content="HCOB Property Services" />
  <meta property="og:title" content="Estate Cleanout Baltimore, MD | Empty + Clean | HCOB" />
  <meta property="og:description" content="Estate cleanouts in Baltimore, MD: we sort, donate, haul and deep clean under one quote. Published prices, photo quotes, nothing leaves without your OK." />
  <meta property="og:image" content="https://hcobnetwork.com/estate-cleanout/img/west-baltimore-basement-cleanout-after.webp" />
  <meta property="og:url" content="https://hcobnetwork.com/estate-cleanout" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="Estate Cleanout Baltimore, MD | Empty + Clean | HCOB" />
  <meta name="twitter:description" content="We sort, donate, haul and deep clean under one quote. Published prices, photo quotes, nothing leaves without your OK." />
  <meta name="twitter:image" content="https://hcobnetwork.com/estate-cleanout/img/west-baltimore-basement-cleanout-after.webp" />
  <script type="application/ld+json">
  {LD}
  </script>
  {style[:-8]}{EXTRA_CSS}
  <link rel="stylesheet" href="/site-nav.css" />
  <script src="/site-nav.js" defer></script>
</head>'''

body = f'''
<body>
  <header class="top">
    <div class="wrap">
      <a class="brand" href="/" aria-label="HCOB Property Services — home" data-testid="ec-logo-home">
        <div class="h">H</div>
        <div><b>HCOB Property Services</b><small>ESTATE CLEANOUTS · BALTIMORE</small></div>
      </a>
      <div class="hdr-actions">
        {nav}
        <a class="call js-call" href="tel:+14108709347" aria-label="Call (410) 870-9347" data-testid="ec-header-call">
          {PHONE_ICON}
          <span>(410) 870-9347</span>
        </a>
      </div>
    </div>
  </header>

  <!-- 1 HERO -->
  <section class="hero" id="hero">
    <div class="wrap">
      <span class="judge" data-testid="ec-badge">Estate Cleanouts &middot; Baltimore City, Baltimore County &amp; Howard County</span>
      <h1 data-testid="ec-h1">Estate Cleanout in Baltimore, MD &mdash; Emptied, Cleaned and Ready to List</h1>
      <p class="lead" data-testid="ec-answer">Settling a loved one's home is hard enough. Our estate cleanout Baltimore families count on works like this: we sort, set aside valuables, donate what we can, haul the rest and deep clean the house, so it goes from full to empty and listing-ready under one quote. Send photos and get a real price. No walkthrough required. Your quote is the price, and nothing leaves without your say-so.</p>
      <div class="cta-row">
        <a class="btn" href="#quote" data-testid="ec-hero-cta">Get my price from photos</a>
        <a class="btn ghost js-call" href="tel:+14108709347" data-testid="ec-hero-call">Call (410) 870-9347 or text photos</a>
      </div>
      <div class="trust" data-testid="ec-trust-strip">4.9&#9733; on Google (43 reviews) &nbsp;&bull;&nbsp; Published prices &mdash; loads from $125 &nbsp;&bull;&nbsp; Vetted crews, GPS-verified arrival &nbsp;&bull;&nbsp; Confidentiality agreement on every job</div>
    </div>
  </section>

  <!-- 2 NOT JUST HAULED -->
  <section id="difference">
    <div class="wrap">
      <div class="mono">The Difference</div>
      <h2>Not Just Hauled Away. Emptied and Cleaned.</h2>
      <p class="lead" style="font-size:15px">Most junk haulers stop at "broom clean." The house still needs scrubbing, the carpets still smell, and there are nail holes in every wall. HCOB is one managed team that can do all of it, so you make one call, get one quote and pay one invoice.</p>
      <table class="cmp" data-testid="ec-compare-table">
        <thead><tr><th scope="col"></th><th scope="col">Typical junk hauler</th><th scope="col">HCOB</th></tr></thead>
        <tbody>
          <tr><td class="d">Sorting &amp; keep piles</td><td class="them">Sometimes</td><td class="us">Yes &mdash; you decide what stays</td></tr>
          <tr><td class="d">Valuables &amp; papers</td><td class="them">Rarely mentioned</td><td class="us">Set aside, never tossed</td></tr>
          <tr><td class="d">Hauling &amp; donation</td><td class="them">Yes</td><td class="us">Yes</td></tr>
          <tr><td class="d">Deep cleaning</td><td class="them">No ("broom clean")</td><td class="us">Yes &mdash; from $200</td></tr>
          <tr><td class="d">Carpet</td><td class="them">No</td><td class="us">Cleaning or removal</td></tr>
          <tr><td class="d">Paint &amp; small repairs</td><td class="them">No</td><td class="us">Yes</td></tr>
          <tr><td class="d">Price before we start</td><td class="them">On-site estimate</td><td class="us">Quote from photos</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <!-- 3 INCLUDED -->
  <section id="included">
    <div class="wrap">
      <div class="mono">Scope</div>
      <h2>What's Included in an Estate Cleanout</h2>
      <div class="bul" data-testid="ec-included"><ul>
        <li>A plan built around your keep list. Mark what stays; we work around it.</li>
        <li>Valuables set aside: cash, jewelry, documents, photos and keepsakes are handed to you, not tossed.</li>
        <li>Donation first: usable furniture and household goods go to donation where possible; the rest goes to a permitted disposal facility.</li>
        <li>Every room, plus basement, attic, garage, shed and yard. Stairs included.</li>
        <li><a href="/deep-cleaning" data-testid="ec-deep-link">Deep cleaning</a> and <a href="/carpet-cleaning" data-testid="ec-carpet-link">carpet cleaning</a> or removal, plus touch-up paint and small repairs, so the home is ready for listing photos.</li>
        <li>Unmarked arrival on request. Judgment-free, always.</li>
      </ul></div>
      <h3 class="sub">What we can't take</h3>
      <p style="font-size:14.5px">Paint, fuel, chemicals, asbestos and other hazardous materials. We'll tell you where they can go.</p>
    </div>
  </section>

  <!-- 4 PRICES -->
  <section id="pricing">
    <div class="wrap">
      <div class="mono">Pricing</div>
      <h2>Estate Cleanout Prices</h2>
      <p class="lead" style="font-size:15px">Real prices, published. Send photos and we'll tell you which load size fits. If the load is genuinely bigger than the photos showed, we say so before touching anything.</p>
      <table class="ptable" data-testid="ec-load-table">
        <thead><tr><th scope="col">Junk removal loads</th><th scope="col">What it holds</th><th scope="col" style="text-align:right">Price</th></tr></thead>
        <tbody>
          <tr><td class="k">Minimum</td><td class="w">A few items</td><td class="p">$125</td></tr>
          <tr><td class="k">Quarter</td><td class="w">A small room's worth</td><td class="p">$225</td></tr>
          <tr><td class="k">Half</td><td class="w">A garage bay or a full bedroom</td><td class="p">$375</td></tr>
          <tr><td class="k">Three-quarter</td><td class="w">A packed basement</td><td class="p">$525</td></tr>
          <tr><td class="k">Full</td><td class="w">A full garage or small apartment</td><td class="p">$695</td></tr>
        </tbody>
      </table>
      <p class="small" style="margin-top:10px" data-testid="ec-price-extras">Single items from $75 &middot; Appliances from $95 &middot; Hot tub and shed teardown from $400 (quoted from photos) &middot; Labor only $150/hr (1-hour minimum) &middot; Stairs included &middot; Plus Maryland sales tax where applicable.</p>
      <table class="ptable" data-testid="ec-clean-table" style="margin-top:18px">
        <thead><tr><th scope="col">Deep cleaning after the cleanout</th><th scope="col" style="text-align:right">Price</th></tr></thead>
        <tbody>
          <tr><td class="k">1 bed / 1 bath</td><td class="p">$200</td></tr>
          <tr><td class="k">2 bed / 1 bath</td><td class="p">$232</td></tr>
          <tr><td class="k">3 bed / 2 bath</td><td class="p">$304</td></tr>
          <tr><td class="k">4 bed / 2.5 bath</td><td class="p">$360</td></tr>
          <tr><td class="k">5 bed / 3 bath</td><td class="p">$408</td></tr>
        </tbody>
      </table>
      <p style="font-size:14.5px;margin-top:10px">Carpet cleaning: up to 3 rooms $199.</p>
      <h3 class="sub">What changes the price</h3>
      <p style="font-size:14.5px">Number of loads (the biggest factor) &middot; heavy or specialty items (pianos, safes, hot tubs, sheds) &middot; home size and condition for cleaning &middot; add-ons (carpet, paint, repairs) &middot; tight deadlines. <b>What doesn't:</b> stairs, rowhome steps, or which floor things are on.</p>
      <h3 class="sub">One quote for the whole house</h3>
      <p style="font-size:14.5px">Our Fresh Start bundle (deep clean + junk + carpet) begins around $700 &mdash; see our <a href="/fresh-start" data-testid="ec-fresh-start-link">whole-house cleanouts</a>.</p>
      <p class="small">Payment: Card payments add 3.5% + $0.30. ACH has no fee. <a href="/junk-removal" data-testid="ec-junk-link">See all junk removal prices</a>.</p>
      <p style="margin-top:16px"><a class="btn" href="#quote" data-testid="ec-pricing-cta">Get my price from photos</a></p>
    </div>
  </section>

  <!-- 5 HOW IT WORKS -->
  <section id="how">
    <div class="wrap">
      <div class="mono">How It Works</div>
      <h2>How It Works</h2>
      <div class="steps" data-testid="ec-steps">
        <div class="step"><div class="n"></div><div><b>Send photos</b><p>Every room, closet, basement and garage. No walkthrough required.</p></div></div>
        <div class="step"><div class="n"></div><div><b>Get one quote</b><p>Cleanout, cleaning and extras together. Your quote is the price.</p></div></div>
        <div class="step"><div class="n"></div><div><b>Tell us what stays</b><p>Mark keep items or send a list. Nothing leaves without your say-so.</p></div></div>
        <div class="step"><div class="n"></div><div><b>We clear, donate and haul</b><p>Vetted crews with GPS-verified arrival and platform-tracked work.</p></div></div>
        <div class="step"><div class="n"></div><div><b>We clean and hand back</b><p>Deep clean, carpet and touch-ups, then keys back to you or to the lockbox.</p></div></div>
      </div>
    </div>
  </section>

  <!-- 6 OUT OF TOWN -->
  <section id="remote">
    <div class="wrap">
      <div class="mono">From Anywhere</div>
      <h2>Settling a Baltimore Home From Out of Town?</h2>
      <p class="lead" style="font-size:15px">Many families we help live hours away. You can handle the whole cleanout without flying back for an estimate.</p>
      <div class="bul" data-testid="ec-remote"><ul>
        <li>Quotes from photos.</li>
        <li>Lockbox or key handoff with your realtor or a neighbor.</li>
        <li>GPS-verified arrival, so you know when the crew is actually on site.</li>
        <li>Every crew member signs a confidentiality agreement.</li>
      </ul></div>
    </div>
  </section>

  <!-- 7 MARYLAND NOTES -->
  <section id="notes">
    <div class="wrap">
      <div class="mono">Before You Start</div>
      <h2>Maryland Estate Notes Before You Clear the House</h2>
      <p class="small">General information, not legal advice.</p>
      <h3 class="sub">Who can authorize the cleanout</h3>
      <p style="font-size:14.5px">In Maryland, the person who settles an estate is called the personal representative (often called the executor). Maryland's Register of Wills says a personal representative must be appointed before disposing of estate assets and must file an inventory of the estate's property. If the estate is still being opened, or anything may have value, check with the estate's attorney or the personal representative before items leave. We set valuables and papers aside either way.</p>
      <h3 class="sub">Why city and county bulk pickup won't cover a whole house</h3>
      <div class="bul"><ul>
        <li><b>Baltimore City:</b> up to 3 bulk items per month on an assigned Saturday, booked through 311 at least 4 working days ahead, out by 7 a.m.; no construction debris.</li>
        <li><b>Baltimore County:</b> two scheduled bulk collections per year for single-family homes and townhomes, 3 items each, nothing over 8 feet. County drop-off centers are free to residents.</li>
        <li>A full house usually means dozens of items, so a cleanout crew is faster.</li>
      </ul></div>
      <p class="small" style="margin-top:10px">City and County rules as of October 2026. Check baltimorecity.gov or baltimorecountymd.gov for current details.</p>
    </div>
  </section>

  <!-- 8 ROWHOMES -->
  <section id="rowhomes">
    <div class="wrap">
      <div class="mono">Local Know-How</div>
      <h2>Rowhome and Older-Home Cleanouts</h2>
      <p>Baltimore rowhomes come with steep stairs, narrow halls, basements reached through the kitchen, and street or alley loading. Our crews plan for it. Stairs are included in the price, we protect floors and railings, and we load with the neighbors' parking in mind. Older homes in Pikesville, Catonsville and Ellicott City get the same care for attics, sheds and garages.</p>
    </div>
  </section>

  <!-- 9 RECENT JOBS -->
  <section id="recent" class="real-work" aria-label="Recent cleanout jobs" data-testid="ec-recent">
    <div class="wrap">
      <div class="mono">Real Work</div>
      <h2>Recent Cleanout Jobs</h2>
      <p class="lead">Faces, addresses and anything personal kept out of it &mdash; but the work is real, and so are the results.</p>
      <article class="cs" data-testid="ec-job-1">
        <div class="cs-imgs">
          <figure class="cs-img before"><img src="/estate-cleanout/img/west-baltimore-basement-cleanout-before.webp" width="1600" height="1200" alt="West Baltimore basement piled with bins, boxes, bags and furniture before a basement cleanout" loading="lazy" decoding="async" /><figcaption>BEFORE</figcaption></figure>
          <figure class="cs-img after"><img src="/estate-cleanout/img/west-baltimore-basement-cleanout-after.webp" width="1600" height="1200" alt="West Baltimore basement with a cleared, scraped and cleaned floor after a basement cleanout and deep clean" loading="lazy" decoding="async" /><figcaption>AFTER</figcaption></figure>
        </div>
        <div class="cs-body">
          <div class="cs-eyebrow">Recent job</div>
          <h3 class="cs-title">Basement cleanout and clean &mdash; West Baltimore</h3>
          <div class="cs-meta">West Baltimore &middot; Basement, stairs and four rooms &middot; Done in 5 hours</div>
          <div class="cs-stats">
            <div class="cs-stat"><div class="v">2</div><div class="l">truckloads hauled</div></div>
            <div class="cs-stat"><div class="v">2</div><div class="l">areas of carpet removed</div></div>
            <div class="cs-stat"><div class="v">4</div><div class="l">rooms deep cleaned</div></div>
            <div class="cs-stat"><div class="v">5</div><div class="l">hours on site</div></div>
          </div>
        </div>
      </article>
    </div>
  </section>

  <!-- 10 WHO WE HELP -->
  <section id="who">
    <div class="wrap">
      <div class="mono">Who This Is For</div>
      <h2>Who We Help</h2>
      <div class="who" data-testid="ec-who">
        <div class="card"><b><h3 style="display:inline;font-size:inherit">Families</h3></b><span>Adult children and spouses clearing a parent's or partner's home, at your pace.</span></div>
        <div class="card"><b><h3 style="display:inline;font-size:inherit">Executors and personal representatives</h3></b><span>One quote and one invoice for the estate's records.</span></div>
        <div class="card"><b><h3 style="display:inline;font-size:inherit">Senior moves</h3></b><span>Moving a parent to assisted living or a smaller home? We clear what isn't coming and clean what's left.</span></div>
      </div>
    </div>
  </section>

  <!-- 11 REVIEWS -->
  <section id="reviews" data-testid="ec-reviews-section">
    <div class="wrap">
      <div class="mono">Reviews</div>
      <h2>What Families Say</h2>
      <p class="lead" style="font-size:15px">Real Google reviews from HCOB customers, pulled live from our Google Business Profile.</p>
      <!-- Elfsight Google Reviews | Untitled Google Reviews 2 -->
      <script src="https://elfsightcdn.com/platform.js" async></script>
      <div class="elfsight-app-ff29c5be-cbda-4ff2-994c-6fc08abb42d3" data-elfsight-app-lazy data-testid="ec-reviews-widget"></div>
    </div>
  </section>

  <!-- 12 AREAS -->
  <section id="areas">
    <div class="wrap">
      <div class="mono">Service Area</div>
      <h2>Estate Cleanout Areas We Serve</h2>
      <p class="lead" style="font-size:15px">We're based in Gwynn Oak and work across Baltimore City, Baltimore County and Howard County, plus all of Maryland by scheduled booking.</p>
      <div class="zips" data-testid="ec-zips">
        <div>Gwynn Oak, Windsor Mill, Woodlawn<span>21207, 21244</span></div>
        <div>Pikesville, Randallstown, Stevenson, Mount Washington, Park Heights<span>21208, 21209, 21215, 21133, 21153</span></div>
        <div>Catonsville, Halethorpe, Irvington, Arbutus<span>21228, 21227, 21229</span></div>
        <div>Ellicott City<span>21043</span></div>
        <div>West Baltimore<span>21216, 21217, 21223</span></div>
        <div>North &amp; Central Baltimore<span>21210, 21211, 21212, 21218</span></div>
        <div>Downtown &amp; South Baltimore<span>21201, 21202, 21230</span></div>
      </div>
      <p style="margin-top:14px;font-size:14.5px"><a href="/service-area" data-testid="ec-service-area-link">See our full service area</a></p>
    </div>
  </section>

  <!-- 13 FAQ -->
  <section id="faq" class="faq">
    <div class="wrap">
      <div class="mono">Questions</div>
      <h2>Estate Cleanout FAQ</h2>
{faq_html()}
    </div>
  </section>

  <!-- 14 FORM -->
  <section id="quote">
    <div class="wrap">
      <div class="mono">Your Price</div>
      <h2>Get Your Estate Cleanout Price</h2>
      <p class="lead" style="font-size:15px">Send photos. Get a real price. Your quote is the price.</p>
      <div class="form-card" id="form-card" data-testid="ec-form">
        <div id="view-form">
          <input type="hidden" id="f-service" value="Estate cleanout" data-testid="ec-service-field" />
          <label class="fld" for="f-name">Your name *</label>
          <input type="text" id="f-name" maxlength="120" autocomplete="name" data-testid="fs-name" />
          <label class="fld" for="f-phone">Phone *</label>
          <input type="tel" id="f-phone" maxlength="40" autocomplete="tel" inputmode="tel" data-testid="fs-phone" />
          <label class="fld" for="f-address">Property ZIP *</label>
          <input type="text" id="f-address" maxlength="300" autocomplete="postal-code" inputmode="numeric" data-testid="fs-address" />
          <label class="fld" for="f-email">Email <small>(optional)</small></label>
          <input type="email" id="f-email" maxlength="160" autocomplete="email" inputmode="email" data-testid="fs-email" />

          <label class="fld">Photos <small>(every room, closet, basement and garage)</small></label>
          <div class="photo-box" data-testid="fs-photo-box">
            <p class="why">Doorway shots of each room are plenty. Nothing needs to be moved first &mdash; we price it as it is.</p>
            <input type="file" id="f-camera" accept="image/*,video/*" capture="environment" multiple class="hide" data-testid="fs-photo-camera" />
            <input type="file" id="f-gallery" accept="image/*,video/*" multiple class="hide" data-testid="fs-photo-gallery" />
            <div class="photo-btns">
              <button type="button" class="btn" id="btn-camera" data-testid="fs-btn-camera">Take photos</button>
              <button type="button" class="btn forest" id="btn-gallery" data-testid="fs-btn-gallery">Choose from phone</button>
            </div>
            <div class="thumbs hide" id="thumbs" data-testid="fs-thumbs"></div>
            <div class="count" id="photo-count">No photos yet &mdash; up to 12.</div>
          </div>

          <label class="fld">Your role <small>(optional)</small></label>
          <div class="chips" id="role-chips" data-testid="ec-role">
            <div class="chip" data-v="Family member" data-testid="ec-role-family">Family member</div>
            <div class="chip" data-v="Executor / personal representative" data-testid="ec-role-executor">Executor or personal representative</div>
            <div class="chip" data-v="Attorney" data-testid="ec-role-attorney">Attorney</div>
            <div class="chip" data-v="Realtor" data-testid="ec-role-realtor">Realtor</div>
            <div class="chip" data-v="Other" data-testid="ec-role-other">Other</div>
          </div>

          <label class="fld">What you need <small>(pick any)</small></label>
          <div class="chips" id="svc-chips" data-testid="fs-services">
            <div class="chip on" data-v="junk_removal" data-testid="fs-svc-junk_removal">Sort &amp; haul</div>
            <div class="chip on" data-v="deep_cleaning" data-testid="fs-svc-deep_cleaning">Deep clean</div>
            <div class="chip" data-v="carpet_odor" data-testid="fs-svc-carpet_odor">Carpet</div>
            <div class="chip" data-v="paint_repairs" data-testid="fs-svc-paint_repairs">Paint/repairs</div>
            <div class="chip" data-v="not_sure" data-testid="fs-svc-not_sure">Not sure</div>
          </div>

          <label class="fld">Deadline <small>(optional)</small></label>
          <div class="chips" id="time-chips" data-testid="fs-timeline">
            <div class="chip" data-v="asap" data-testid="fs-time-asap">Closing date coming up</div>
            <div class="chip" data-v="two_weeks" data-testid="fs-time-two_weeks">Lease ends soon</div>
            <div class="chip on" data-v="flexible" data-testid="fs-time-flexible">No rush</div>
          </div>

          <label class="fld">Best way to reach you <small>(optional)</small></label>
          <div class="chips" id="contact-chips" data-testid="ec-contact">
            <div class="chip" data-v="Call" data-testid="ec-contact-call">Call</div>
            <div class="chip on" data-v="Text" data-testid="ec-contact-text">Text</div>
            <div class="chip" data-v="Email" data-testid="ec-contact-email">Email</div>
          </div>

          <label class="fld" for="f-notes">Anything we should know? <small>(keep items, access, lockbox)</small></label>
          <textarea id="f-notes" maxlength="2000" data-testid="fs-notes"></textarea>

          <div class="chk"><input type="checkbox" id="f-sms" data-testid="fs-sms-consent" /><label for="f-sms">Yes, HCOB Property Services (HCOB Network) may text me about this quote at the number above. Message &amp; data rates may apply. Reply STOP to opt out, HELP for help. See our <a href="/sms-terms.html" target="_blank" rel="noopener">SMS Terms</a> and <a href="/privacy.html" target="_blank" rel="noopener">Privacy Policy</a>. Optional.</label></div>
          <input type="text" id="f-website" style="display:none" tabindex="-1" autocomplete="off" />

          <div class="msg err hide" id="f-err" data-testid="fs-error"></div>
          <div class="progress hide" id="f-progress" data-testid="fs-progress"></div>
          <p style="margin:20px 0 0"><button class="btn" id="f-submit" style="width:100%" data-testid="fs-submit">Get my price</button></p>
          <div class="fine" data-testid="ec-form-alt">Prefer to talk? <a class="tel js-call" href="tel:+14108709347">Call (410) 870-9347</a> or <a class="tel js-text" href="{SMS}">text photos</a>. Nothing leaves without your say-so.</div>
        </div>
      </div>
    </div>
  </section>

  <div class="strip" data-testid="ec-final-strip">Real prices. No walkthrough required. <span>&middot;</span> Your quote is the price. <span>&middot;</span> By the Community. For the Community.</div>

  <footer class="nap" data-testid="ec-footer-nap"><address class="nap-block">
      <b>HCOB Property Services</b>
      <a class="tel js-call" href="tel:+14108709347" data-testid="nap-phone">(410) 870-9347</a>
      <span class="sep">&middot;</span> <span data-testid="nap-hours">Open 24 hours &middot; 7 days a week</span><br>
      <span data-testid="nap-area">Baltimore, MD &middot; <a href="/service-area" data-testid="nap-service-area-link">Serving all of Maryland</a></span>
      <span class="sep">&middot;</span> <a href="https://hcobnetwork.com" data-testid="nap-website">hcobnetwork.com</a>
    </address></footer>

  <div class="sticky-cta" id="sticky-cta" data-testid="ec-sticky-cta" aria-hidden="true">
    <a class="call js-call" href="tel:+14108709347" aria-label="Call (410) 870-9347" data-testid="ec-sticky-call">{PHONE_ICON}</a>
    <a class="call txt js-text" href="{SMS}" aria-label="Text photos to (410) 870-9347" data-testid="ec-sticky-text">{SMS_ICON}<small>Text photos</small></a>
    <a class="btn" href="#quote" data-testid="ec-sticky-quote">Get my price</a>
  </div>

  <script>
  (function () {{
    var MAX = 12, MAX_EDGE = 1600;
    var S = {{ photos: [], services: ["junk_removal", "deep_cleaning"], timeline: "flexible", role: null, contact: "Text", started: false }};
    function $(id) {{ return document.getElementById(id); }}
    function track(ev) {{ try {{ fetch("/api/fresh-start/track", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ event: ev, page: "estate_cleanout" }}), keepalive: true }}); }} catch (e) {{}} }}
    function started() {{ if (!S.started) {{ S.started = true; track("form_start"); }} }}
    document.querySelectorAll(".js-call").forEach(function (a) {{ a.addEventListener("click", function () {{ track("call_click"); }}); }});
    document.querySelectorAll(".js-text").forEach(function (a) {{ a.addEventListener("click", function () {{ track("text_click"); }}); }});
    function bindChips(id, multi, onChange) {{
      $(id).querySelectorAll(".chip").forEach(function (ch) {{
        ch.addEventListener("click", function () {{
          started();
          if (multi) {{ ch.classList.toggle("on"); }}
          else {{ $(id).querySelectorAll(".chip").forEach(function (x) {{ x.classList.toggle("on", x === ch); }}); }}
          onChange();
        }});
      }});
    }}
    function on(id) {{ var el = $(id).querySelector(".chip.on"); return el ? el.dataset.v : null; }}
    bindChips("svc-chips", true, function () {{ S.services = Array.prototype.map.call($("svc-chips").querySelectorAll(".chip.on"), function (x) {{ return x.dataset.v; }}); }});
    bindChips("time-chips", false, function () {{ S.timeline = on("time-chips") || "flexible"; }});
    bindChips("role-chips", false, function () {{ S.role = on("role-chips"); }});
    bindChips("contact-chips", false, function () {{ S.contact = on("contact-chips"); }});
    ["f-name", "f-phone", "f-email", "f-address", "f-notes"].forEach(function (id) {{ $(id).addEventListener("focus", started); }});
{form_js}
    function uploadPhoto(reqId, token, p) {{
      var fd = new FormData();
      fd.append("token", token);
      fd.append("file", p.blob || p.file, (p.file.name || "photo").replace(/\\.[^.]+$/, "") + (p.blob ? ".jpg" : ""));
      return fetch("/api/fresh-start/estimate/" + reqId + "/photos", {{ method: "POST", body: fd }}).then(function (r) {{ return r.ok; }}).catch(function () {{ return false; }});
    }}
    $("f-submit").addEventListener("click", function () {{
      var err = $("f-err"); err.classList.add("hide");
      var name = $("f-name").value.trim(), phone = $("f-phone").value.trim(), zip = $("f-address").value.trim();
      if (name.length < 2 || phone.replace(/\\D/g, "").length < 7) {{ err.textContent = "Your name and a phone number are all we need to get started."; err.classList.remove("hide"); $("f-name").focus(); return; }}
      if (zip.length < 3) {{ err.textContent = "Add the property ZIP so we can check crew availability."; err.classList.remove("hide"); $("f-address").focus(); return; }}
      var btn = this; btn.disabled = true; btn.textContent = "Sending…";
      var prog = $("f-progress"); prog.classList.remove("hide"); prog.textContent = "Sending your request…";
      var services = S.services.filter(function (v) {{ return v !== "paint_repairs"; }});
      if (!services.length) services = ["not_sure"];
      var extra = [];
      if (S.role) extra.push("Role: " + S.role);
      if (S.services.indexOf("paint_repairs") >= 0) extra.push("Also wants: paint / small repairs");
      if (S.contact) extra.push("Best way to reach: " + S.contact);
      var notes = ($("f-notes").value.trim() + (extra.length ? "\\n" + extra.join(" · ") : "")).trim() || null;
      fetch("/api/fresh-start/estimate", {{
        method: "POST", headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ name: name, phone: phone, email: $("f-email").value.trim() || null, address: zip, services: services, volume: "not_sure", notes: notes, timeline: S.timeline, sms_consent: $("f-sms").checked, website: $("f-website").value, service_tag: $("f-service").value }})
      }}).then(function (r) {{ return r.json().then(function (d) {{ return {{ ok: r.ok, d: d }}; }}); }})
        .then(function (res) {{
          if (!res.ok) {{ var dt = res.d && res.d.detail; throw new Error(Array.isArray(dt) ? "Please check the form and try again." : (dt || "Something went wrong.")); }}
          var reqId = res.d.request_id, token = res.d.upload_token, sent = 0, failed = 0, i = 0;
          function next() {{
            if (!reqId || i >= S.photos.length) return Promise.resolve();
            var p = S.photos[i]; i += 1; prog.textContent = "Uploading " + i + " of " + S.photos.length + "…";
            return uploadPhoto(reqId, token, p).then(function (ok) {{ if (ok) {{ sent += 1; p.status = "SENT"; }} else {{ failed += 1; p.status = "FAILED"; }} renderThumbs(); return next(); }});
          }}
          return next().then(function () {{ window.location.href = "/fresh-start/thanks/?t=" + Date.now().toString(36) + "&svc=estate" + (S.photos.length ? ("&p=" + sent + "&f=" + failed) : ""); }});
        }})
        .catch(function (e) {{ btn.disabled = false; btn.textContent = "Get my price"; prog.classList.add("hide"); err.textContent = (e && e.message) || "Something went wrong — call or text (410) 870-9347."; err.classList.remove("hide"); }});
    }});
    track("page_view");
{sticky_js.replace('$("estimate")', '$("quote")')}
  }})();
  </script>
</body>
</html>
'''

os.makedirs(f"{ROOT}/estate-cleanout/img", exist_ok=True)
for n in ("before", "after"):
    s = f"{ROOT}/basement-garage-cleanout/img/west-baltimore-basement-cleanout-{n}.webp"
    d = f"{ROOT}/estate-cleanout/img/west-baltimore-basement-cleanout-{n}.webp"
    if not os.path.exists(d):
        open(d, "wb").write(open(s, "rb").read())
html = head + body
assert "{" not in re.sub(r"<script.*?</script>|<style>.*?</style>", "", html, flags=re.S), "brace leaked"
open(f"{ROOT}/estate-cleanout/index.html", "w", encoding="utf-8").write(html)
print("written", len(html))
