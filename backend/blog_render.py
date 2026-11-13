"""Server-side HTML for /blog and /resources. One renderer feeds the live API, build-time prerender and preview."""
import html as _h
import json
import math
import re
from datetime import datetime, timezone

import markdown as _md
import nh3

SITE = "https://hcobnetwork.com"
GA_ID = "G-196EVDC1K2"
PHONE_TEL = "+14108709347"
PHONE = "410-870-9347"
LOGO = f"{SITE}/favicon-192.png"
DEFAULT_OG = f"{SITE}/blog-assets/img/family-resource-center-og.jpg"
SERVICE_PAGES = [
    ("/hoarding-cleanup", "Hoarding Cleanup"), ("/estate-cleanout", "Estate Cleanouts"),
    ("/whole-house-cleanout", "Whole House Cleanout"), ("/fresh-start", "Fresh Start Bundle"),
    ("/junk-removal", "Junk Removal"), ("/basement-garage-cleanout", "Basement & Garage"),
    ("/deep-cleaning", "Deep Cleaning"), ("/move-out-cleaning", "Move-Out Cleaning"),
]
SERVICE_PATHS = {p for p, _ in SERVICE_PAGES}

ALLOWED_TAGS = {"p", "h2", "h3", "strong", "em", "b", "i", "u", "ul", "ol", "li", "a", "img", "blockquote", "br", "hr"}
ALLOWED_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt", "width", "height"}}

e = lambda s: _h.escape(str(s or ""), quote=True)


def sanitize(body: str) -> str:
    return nh3.clean(body or "", tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS, link_rel=None,
                     url_schemes={"http", "https", "mailto", "tel"})


def md_to_html(text: str) -> str:
    return sanitize(_md.markdown(text or "", extensions=["sane_lists"]))


def md_inline(text: str) -> str:
    out = md_to_html(text)
    return re.sub(r"^<p>(.*)</p>$", r"\1", out.strip(), flags=re.S)


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def post_path(p: dict) -> str:
    return f"/{'resources' if p.get('type') == 'resource' else 'blog'}/{p['slug']}"


def plain_text(body_html: str) -> str:
    return re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", body_html or ""))).strip()


def word_count(body_html: str) -> int:
    return len(plain_text(body_html).split())


def reading_time(body_html: str) -> int:
    return max(1, math.ceil(word_count(body_html) / 225))


def _month_year(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime("%B %Y")
    except Exception:
        return datetime.now(timezone.utc).strftime("%B %Y")


def unwrap_dead_links(body: str, live_paths: set) -> str:
    def fix(m):
        href = m.group(1).split("#")[0].rstrip("/")
        if re.match(r"^/(blog|resources)/[a-z0-9-]+$", href) and not href.startswith("/blog/category") and href not in live_paths:
            return m.group(2)
        return m.group(0)
    return re.sub(r'<a href="([^"]+)"[^>]*>(.*?)</a>', fix, body, flags=re.S)


def _lazy_imgs(body: str) -> str:
    return body.replace("<img ", '<img loading="lazy" decoding="async" ')


# ---------- JSON-LD ----------
def breadcrumbs_ld(items):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + u} for i, (n, u) in enumerate(items)]}


def faq_ld(faq):
    return {"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": plain_text(md_inline(f["a"]))}}
        for f in faq if f.get("q") and f.get("a")]}


def article_schema(p: dict) -> dict:
    url = p.get("canonical_url") or SITE + post_path(p)
    img = p.get("featured_image") or {}
    graph = [{
        "@type": "Article", "headline": p.get("title"), "description": p.get("meta_description"),
        "image": abs_url(img.get("og_url") or img.get("url")) or DEFAULT_OG,
        "datePublished": p.get("published_at") or p.get("created_at"),
        "dateModified": p.get("updated_at") or p.get("published_at"),
        "author": {"@type": "Organization", "name": p.get("author") or "HCOB Property Services", "url": SITE},
        "publisher": {"@type": "Organization", "name": "HCOB Property Services", "logo": {"@type": "ImageObject", "url": LOGO}},
        "mainEntityOfPage": url, "articleSection": p.get("category"), "keywords": ", ".join(filter(None, [p.get("focus_keyword")] + (p.get("secondary_keywords") or []))),
    }, breadcrumbs_ld(_crumbs(p))]
    if [f for f in (p.get("faq") or []) if f.get("q") and f.get("a")]:
        graph.append(faq_ld(p["faq"]))
    return {"@context": "https://schema.org", "@graph": graph}


def abs_url(u):
    if not u:
        return None
    return u if u.startswith("http") else SITE + u


def _crumbs(p):
    if p.get("type") == "resource":
        return [("Home", "/"), ("Resources", "/resources"), (p.get("title"), post_path(p))]
    return [("Home", "/"), ("Blog", "/blog"), (p.get("title"), post_path(p))]


# ---------- shell ----------
NAV = """<details class="site-nav" data-testid="site-nav">
  <summary data-testid="site-nav-toggle" aria-label="Services menu"><svg class="burger" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg><span class="lbl">Services</span><svg class="caret" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
  <ul class="menu" data-testid="site-nav-menu" aria-label="Services">
    <li class="grp"><div class="grp-h" role="presentation"><span class="rule" aria-hidden="true"></span>Cleaning</div><ul class="grp-list">
      <li><a href="/deep-cleaning">Deep Cleaning</a></li><li><a href="/carpet-cleaning">Carpet Cleaning</a></li><li><a href="/move-out-cleaning">Move-Out Cleaning</a></li><li><a href="/same-day-cleaning">Same-Day Cleaning</a></li><li><a href="/cleaning">All Cleaning Services</a></li></ul></li>
    <li class="grp"><div class="grp-h" role="presentation"><span class="rule" aria-hidden="true"></span>Cleanouts &amp; Junk</div><ul class="grp-list">
      <li><a href="/junk-removal">Junk Removal</a></li><li><a href="/whole-house-cleanout">Whole House Cleanout</a></li><li><a href="/fresh-start">Fresh Start Bundle</a></li><li><a href="/hoarding-cleanup">Hoarding Cleanup</a></li><li><a href="/basement-garage-cleanout">Basement &amp; Garage</a></li><li><a href="/estate-cleanout">Estate Cleanouts</a></li></ul></li>
    <li class="grp"><div class="grp-h" role="presentation"><span class="rule" aria-hidden="true"></span>For Landlords &amp; Property Managers</div><ul class="grp-list">
      <li><a href="/landlord-turnover">Rental Turnovers</a></li><li><a href="/property-managers">Property Manager Services</a></li></ul></li>
    <li class="util"><ul class="util-list"><li><a href="/resources" data-testid="site-nav-link-resources">Resources</a></li><li><a href="/blog" data-testid="site-nav-link-blog">Blog</a></li><li><a href="/service-area">Service Area</a></li><li><a href="/#how-it-works">How It Works</a></li></ul></li>
  </ul>
</details>"""

CALL_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.6 10.8c1.4 2.8 3.8 5.1 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.1.4 2.3.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1C10.6 21 3 13.4 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.3.2 2.5.6 3.6.1.3 0 .7-.2 1L6.6 10.8z"/></svg>'


def page(*, title, description, path, body, og_title=None, og_description=None, og_image=None, og_type="website",
         canonical=None, noindex=False, jsonld=None, extra_head="", page_path=None) -> str:
    canonical = canonical or SITE + path
    og_image = abs_url(og_image) or DEFAULT_OG
    robots = "noindex, follow" if noindex else "index, follow, max-image-preview:large"
    ld_json = json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/") if jsonld else ""
    ld = f'<script type="application/ld+json">{ld_json}</script>' if jsonld else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
  <script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','{GA_ID}');</script>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <title>{e(title)}</title>
  <meta name="description" content="{e(description)}" />
  <meta name="robots" content="{robots}" />
  <link rel="canonical" href="{e(canonical)}" />
  <meta name="author" content="HCOB Property Services" />
  <meta property="og:type" content="{og_type}" />
  <meta property="og:site_name" content="HCOB Property Services" />
  <meta property="og:title" content="{e(og_title or title)}" />
  <meta property="og:description" content="{e(og_description or description)}" />
  <meta property="og:url" content="{e(canonical)}" />
  <meta property="og:image" content="{e(og_image)}" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="{e(og_title or title)}" />
  <meta name="twitter:description" content="{e(og_description or description)}" />
  <meta name="twitter:image" content="{e(og_image)}" />
  <meta name="hcob-page" content="{e(page_path or path)}" />
  <link rel="icon" href="/favicon.ico" />
  <link rel="alternate" type="application/rss+xml" title="HCOB Family Resource Blog" href="/api/blog/rss.xml" />
  <link rel="stylesheet" href="/site-nav.css" />
  <link rel="stylesheet" href="/blog-assets/blog.css" />
  {ld}
  {extra_head}
</head>
<body>
  <a class="skip" href="#main">Skip to content</a>
  <header class="top"><div class="wrap">
    <a class="brand" href="/" aria-label="HCOB Property Services home" data-testid="blog-logo-home"><div class="h">H</div><div><b>HCOB Property Services</b><small>FAMILY RESOURCE CENTER</small></div></a>
    <div class="hdr-actions">{NAV}<a class="call" href="tel:{PHONE_TEL}" aria-label="Call or text {PHONE}" data-testid="blog-header-call">{CALL_SVG}<span>{PHONE}</span></a></div>
  </div></header>
  <main id="main">{body}</main>
  <section class="foot-cta" data-testid="blog-footer-cta"><div class="wrap">
    <p class="fc-line">When you're ready, we're here. Call or text <a href="tel:{PHONE_TEL}">{PHONE}</a>.</p>
    __FOOTER_CTA__
  </div></section>
  <footer class="nap"><address>
    <b>HCOB Property Services</b>
    <a href="tel:{PHONE_TEL}">(410) 870-9347</a> <span class="sep">&middot;</span> 7126 Windsor Mill Rd, Gwynn Oak, MD 21207
    <span class="sep">&middot;</span> <a href="/resources" data-testid="footer-resources-link">Family Resource Center</a> <span class="sep">&middot;</span> <a href="/blog">Blog</a> <span class="sep">&middot;</span> <a href="/service-area">Service Area</a>
  </address></footer>
  <script src="/site-nav.js" defer></script>
  <script src="/blog-assets/blog.js" defer></script>
</body>
</html>"""


def _footer_cta(href):
    href = href or "/hoarding-cleanup"
    return f'<a class="btn" href="{e(href)}" data-testid="blog-footer-cta-btn">Send Photos for a Private Quote</a>'


def _finish(doc, footer_href):
    return doc.replace("__FOOTER_CTA__", _footer_cta(footer_href))


def _crumb_html(items):
    lis = "".join(
        f'<li><a href="{e(u)}">{e(n)}</a></li>' if i < len(items) - 1 else f'<li aria-current="page">{e(n)}</li>'
        for i, (n, u) in enumerate(items))
    return f'<nav class="crumbs" aria-label="Breadcrumb" data-testid="blog-breadcrumb"><ol>{lis}</ol></nav>'


def _img_tag(img, cls, eager=False, sizes="(max-width: 760px) 100vw, 720px"):
    if not img or not img.get("url"):
        return ""
    load = 'fetchpriority="high"' if eager else 'loading="lazy" decoding="async"'
    return f'<img class="{cls}" src="{e(img["url"])}" alt="{e(img.get("alt"))}" width="1600" height="900" sizes="{sizes}" {load} />'


def card_html(p: dict, testid_prefix="blog-card") -> str:
    img = p.get("featured_image") or {}
    return f"""<a class="card" href="{post_path(p)}" data-testid="{testid_prefix}-{e(p['slug'])}">
  {_img_tag(img, "card-img") if img.get("url") else '<span class="card-img ph" aria-hidden="true"></span>'}
  <span class="card-body"><span class="cat">{e(p.get('category'))}</span><b>{e(p['title'])}</b><span class="ex">{e(p.get('excerpt'))}</span><span class="more">Read {reading_time(p.get('body_html'))} min &rarr;</span></span>
</a>"""


def _cta_box(cta: dict, tid="blog-cta-box") -> str:
    if not cta or not (cta.get("headline") or cta.get("text")):
        return ""
    sec = ""
    if cta.get("secondary_label") and cta.get("secondary_href"):
        sec = f' <a class="sec" href="{e(cta["secondary_href"])}" data-testid="{tid}-secondary">{e(cta["secondary_label"])} &rarr;</a>'
    btn = f'<a class="btn" href="{e(cta.get("href") or "/hoarding-cleanup")}" data-testid="{tid}-btn">{e(cta.get("label") or "Get a Private Quote")}</a>' if cta.get("label") or cta.get("href") else ""
    return f'<aside class="cta-box" data-testid="{tid}"><b>{e(cta.get("headline"))}</b><p>{e(cta.get("text"))}</p><div class="cta-actions">{btn}{sec}</div></aside>'


def render_article(p: dict, related: list, live_paths: set) -> str:
    body = _lazy_imgs(unwrap_dead_links(sanitize(p.get("body_html")), live_paths))
    faq = [f for f in (p.get("faq") or []) if f.get("q") and f.get("a")]
    faq_html = ""
    if faq:
        items = "".join(f'<div class="qa"><h3>{e(f["q"])}</h3><p>{unwrap_dead_links(md_inline(f["a"]), live_paths)}</p></div>' for f in faq)
        faq_html = f'<section class="faq" data-testid="blog-faq"><h2>Frequently asked questions</h2>{items}</section>'
    rel_html = ""
    if related:
        rel_html = f'<section class="related" data-testid="blog-related"><h2>Related reading</h2><div class="cards">{"".join(card_html(r, "related-card") for r in related)}</div></section>'
    small = f'<p class="small-print" data-testid="blog-disclaimer">{e(p.get("disclaimer"))}</p>' if p.get("disclaimer") else ""
    updated = _month_year(p.get("updated_at") or p.get("published_at") or "")
    img = p.get("featured_image") or {}
    body_out = f"""<article class="article wrap-narrow" data-testid="blog-article">
  {_crumb_html(_crumbs(p))}
  <p class="cat-line"><a href="/blog/category/{slugify(p.get('category'))}">{e(p.get('category'))}</a></p>
  <h1 data-testid="blog-title">{e(p.get('title'))}</h1>
  <p class="meta" data-testid="blog-meta">Updated {updated} &middot; {reading_time(p.get('body_html'))} min read</p>
  {_img_tag(img, "hero-img", eager=True)}
  <div class="prose" data-testid="blog-body">{body}</div>
  {_cta_box(p.get('cta'))}
  {faq_html}
  {small}
  {rel_html}
</article>"""
    doc = page(title=p.get("seo_title") or f"{p.get('title')} | HCOB", description=p.get("meta_description"),
               path=post_path(p), body=body_out, og_title=p.get("og_title"), og_description=p.get("og_description"),
               og_image=img.get("og_url") or img.get("url"), og_type="article", canonical=p.get("canonical_url"),
               noindex=bool(p.get("noindex")), jsonld=article_schema(p),
               extra_head=f'<meta property="article:published_time" content="{e(p.get("published_at"))}" /><meta property="article:modified_time" content="{e(p.get("updated_at"))}" />')
    return _finish(doc, p.get("footer_cta_href"))


def render_blog_index(posts: list, categories: list, active: str = None) -> str:
    chips = [f'<a class="chip{" on" if not active else ""}" href="/blog" data-testid="blog-filter-all">All</a>']
    for c in categories:
        s = slugify(c)
        chips.append(f'<a class="chip{" on" if active == c else ""}" href="/blog/category/{s}" data-testid="blog-filter-{s}">{e(c)}</a>')
    shown = [p for p in posts if not active or p.get("category") == active]
    cards = "".join(card_html(p) for p in shown) or '<p class="empty" data-testid="blog-empty">New articles are on the way. Check back soon.</p>'
    title = f"{active} Articles | HCOB Family Resource Blog" if active else "Blog: Hoarding, Estate & Decluttering Guides | HCOB"
    desc = (f"Practical {active.lower()} guides for Baltimore-area families from the HCOB Property Services crew." if active
            else "Practical guides on hoarding help, handling a loved one's home, and decluttering, written by the HCOB crew for Baltimore-area families.")
    path = f"/blog/category/{slugify(active)}" if active else "/blog"
    crumbs = [("Home", "/"), ("Blog", "/blog")] + ([(active, path)] if active else [])
    body = f"""<div class="wrap index" data-testid="blog-index">
  {_crumb_html(crumbs)}
  <h1>{e(active) if active else "Latest Articles"}</h1>
  <p class="lead">Practical guides from our crews in the field. Read what you need and reach out only when you're ready.</p>
  <nav class="chips" aria-label="Filter by category" data-testid="blog-filters">{"".join(chips)}</nav>
  <div class="cards grid" data-testid="blog-cards">{cards}</div>
</div>"""
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "name": title, "url": SITE + path, "description": desc},
        breadcrumbs_ld(crumbs)]}
    return _finish(page(title=title, description=desc, path=path, body=body, jsonld=ld), "/hoarding-cleanup")


def render_hub(resources: list, latest: list) -> str:
    cats = [
        ("Hoarding Help", "For people living with too much stuff, and the families who love them.", "/resources/hoarding-help"),
        ("After a Loss", "What to do with a loved one's home and belongings, step by step.", "/resources/estate-cleanout-guide"),
        ("Latest Articles", "Practical guides from our crews in the field.", "/blog"),
    ]
    live = {post_path(r) for r in resources}
    cat_cards = "".join(
        f'<a class="hub-card" href="{u}" data-testid="hub-card-{slugify(t)}"><b>{e(t)}</b><span>{e(d)}</span><span class="more">Read &rarr;</span></a>'
        for t, d, u in cats if u == "/blog" or u in live)
    extra = [r for r in resources if post_path(r) not in {c[2] for c in cats}]
    extra_html = f'<h2>More guides</h2><div class="cards grid">{"".join(card_html(r) for r in extra)}</div>' if extra else ""
    latest_html = f'<h2>Recent articles</h2><div class="cards grid" data-testid="hub-latest">{"".join(card_html(p) for p in latest[:3])}</div>' if latest else ""
    body = f"""<div class="wrap hub" data-testid="resources-hub">
  {_crumb_html([("Home", "/"), ("Resources", "/resources")])}
  <h1>Family Resource Center</h1>
  <p class="lead">Some of the hardest calls we get don't start with "I need a crew." They start with "I don't know where to begin." This page is for that moment. Read what you need, take your time, and reach out only when you're ready.</p>
  <img class="hero-img" src="/blog-assets/img/family-resource-center.webp" alt="Two people holding hands in support" width="1600" height="900" fetchpriority="high" />
  <div class="hub-grid">{cat_cards}</div>
  {extra_html}
  {latest_html}
  <p class="area-note" data-testid="hub-area-note">HCOB Property Services serves Baltimore City and the surrounding area, including Pikesville, Catonsville, Randallstown, Windsor Mill, Ellicott City, Halethorpe and Owings Mills.</p>
</div>"""
    title = "Family Resource Center | Hoarding, Estate & Cleanout Help | HCOB"
    desc = "Free guides for Baltimore families dealing with hoarding, a loved one's passing, or a home that's become too much. Practical steps, local resources, no pressure."
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "name": "Family Resource Center", "url": SITE + "/resources", "description": desc},
        breadcrumbs_ld([("Home", "/"), ("Resources", "/resources")])]}
    return _finish(page(title=title, description=desc, path="/resources", body=body, jsonld=ld,
                        og_image="/blog-assets/img/family-resource-center-og.jpg"), "/hoarding-cleanup")


def render_gone(path: str) -> str:
    body = f"""<div class="wrap-narrow gone" data-testid="blog-gone"><h1>This article has been removed</h1>
<p>The page you're looking for is no longer available. You can find our current guides in the <a href="/resources">Family Resource Center</a> or on the <a href="/blog">blog</a>.</p></div>"""
    return _finish(page(title="Article removed | HCOB", description="This article is no longer available.", path=path, body=body, noindex=True), "/hoarding-cleanup")


def render_not_found(path: str) -> str:
    body = """<div class="wrap-narrow gone" data-testid="blog-not-found"><h1>We couldn't find that page</h1>
<p>Try the <a href="/resources">Family Resource Center</a> or the <a href="/blog">blog</a>.</p></div>"""
    return _finish(page(title="Page not found | HCOB", description="Page not found.", path=path, body=body, noindex=True), "/hoarding-cleanup")
