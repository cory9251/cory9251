"""Live SEO checklist for the blog editor. Returns a 0-100 score, pass/warn items and publish blockers."""
import re

from blog_render import SERVICE_PATHS, plain_text, sanitize, word_count


def _has(text, kw):
    return bool(kw) and kw.lower() in (text or "").lower()


STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by", "is", "it", "your", "you", "how", "what", "do", "does", "be", "from", "its"}


def _slug_has(slug, kw):
    words = [w for w in re.split(r"[^a-z0-9]+", (kw or "").lower()) if w and w not in STOP]
    parts = set((slug or "").split("-"))
    return bool(words) and all(w in parts or (w.endswith("s") and w[:-1] in parts) or (w + "s") in parts for w in words)


def analyze(p: dict, other_focus: set) -> dict:
    body = sanitize(p.get("body_html"))
    text = plain_text(body)
    kw = (p.get("focus_keyword") or "").strip().lower()
    seo_title = p.get("seo_title") or f"{p.get('title') or ''} | HCOB"
    meta = p.get("meta_description") or ""
    h2s = [plain_text(h) for h in re.findall(r"<h2[^>]*>(.*?)</h2>", body, flags=re.S)]
    heads = re.findall(r"<(h[23])\b", body)
    links = re.findall(r'<a href="([^"]+)"', body)
    faq_links = re.findall(r"\]\((/[^)]+)\)", " ".join(f.get("a", "") for f in (p.get("faq") or [])))
    all_links = [l.split("#")[0].rstrip("/") or "/" for l in links + faq_links]
    cta = p.get("cta") or {}
    cta_links = [cta.get("href"), cta.get("secondary_href"), p.get("footer_cta_href")]
    internal = {l for l in all_links if re.match(r"^/(blog|resources)/", l)}
    service = {l for l in all_links + [c for c in cta_links if c] if l in SERVICE_PATHS}
    img = p.get("featured_image") or {}
    body_imgs = re.findall(r"<img\b[^>]*>", body)
    missing_alt = [i for i in body_imgs if not re.search(r'alt="[^"]+"', i)]
    paras = [plain_text(x) for x in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S)]
    long_paras = sum(1 for x in paras if len(re.findall(r"[.!?](\s|$)", x)) > 4)
    long_sent = sum(1 for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) > 30)
    wc = word_count(body)
    first100 = " ".join(text.split()[:100])
    order_ok = not heads or heads[0] == "h2"
    slug = p.get("slug") or ""

    def c(key, label, ok, detail=""):
        return {"key": key, "label": label, "ok": bool(ok), "detail": detail}

    checks = [
        c("kw_title", "Focus keyword in SEO title", _has(seo_title, kw)),
        c("kw_slug", "Focus keyword in slug", _slug_has(slug, kw)),
        c("kw_intro", "Focus keyword in the first 100 words", _has(first100, kw)),
        c("kw_h2", "Focus keyword in at least one H2", any(_has(h, kw) for h in h2s)),
        c("kw_meta", "Focus keyword in meta description", _has(meta, kw)),
        c("title_len", "SEO title 50–60 characters", 50 <= len(seo_title) <= 60, f"{len(seo_title)} characters"),
        c("meta_len", "Meta description 140–160 characters", 140 <= len(meta) <= 160, f"{len(meta)} characters"),
        c("words", "Word count 600+", wc >= 600, f"{wc} words"),
        c("internal", "At least 2 internal links to posts or resource pages", len(internal) >= 2, f"{len(internal)} found"),
        c("service", "At least 1 link to a service page", len(service) >= 1, f"{len(service)} found"),
        c("images_alt", "Featured image with alt text; all body images have alt text",
          img.get("url") and img.get("alt") and not missing_alt, f"{len(missing_alt)} body image(s) missing alt" if missing_alt else ""),
        c("headings", "At least one H2; headings in order", h2s and order_ok, "" if order_ok else "An H3 appears before the first H2"),
        c("readability", "Short paragraphs and sentences", not long_paras and not long_sent,
          f"{long_paras} long paragraph(s), {long_sent} sentence(s) over 30 words" if (long_paras or long_sent) else ""),
        c("slug_len", "Slug under 60 characters", 0 < len(slug) < 60, f"{len(slug)} characters"),
        c("kw_unique", "Focus keyword not used by another published post", kw and kw not in other_focus,
          "Another published page targets this keyword" if kw in other_focus else ""),
    ]
    blockers = []
    if not (p.get("title") or "").strip():
        blockers.append("Title is required")
    if not slug.strip():
        blockers.append("Slug is required")
    if not meta.strip():
        blockers.append("Meta description is required")
    if img.get("url") and not (img.get("alt") or "").strip():
        blockers.append("Featured image needs alt text")
    if missing_alt:
        blockers.append("Every body image needs alt text")
    score = round(100 * sum(1 for x in checks if x["ok"]) / len(checks))
    return {"score": score, "checks": checks, "blockers": blockers, "word_count": wc,
            "reading_time": max(1, -(-wc // 225)), "seo_title": seo_title}
