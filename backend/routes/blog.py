"""Blog + Family Resource Center: public pages (rendered HTML), sitemap/RSS, and the admin editor API."""
import asyncio
import copy
import hashlib
import io
import re
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

import blog_render as R
from auth_deps import require_admin
from blog_seo import analyze
from config import db, logger
from storage import get_object, put_object

public_router = APIRouter(prefix="/blog", tags=["blog"])
admin_router = APIRouter(prefix="/admin/blog", tags=["blog-admin"])

ET = ZoneInfo("America/New_York")
DEFAULT_CATEGORIES = ["Hoarding Help", "Estate & Loss", "Decluttering"]
STATUSES = {"draft", "review", "scheduled", "published"}
STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by", "is", "it", "your", "you", "how", "what", "do", "does", "be", "from", "its"}
CONTENT_FIELDS = ["type", "title", "slug", "excerpt", "body_html", "category", "tags", "related", "footer_cta_href", "author",
                  "focus_keyword", "secondary_keywords", "seo_title", "meta_description", "canonical_url", "noindex",
                  "og_title", "og_description", "featured_image", "cta", "faq", "disclaimer"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def auto_slug(title: str) -> str:
    words = [w for w in re.split(r"[^a-z0-9]+", (title or "").lower()) if w and w not in STOP]
    return "-".join(words)[:70].strip("-")


def _clean(doc):
    if doc:
        doc.pop("_id", None)
    return doc


async def _categories() -> List[str]:
    s = await db.blog_settings.find_one({"_id": "main"}) or {}
    return s.get("categories") or DEFAULT_CATEGORIES


async def _promote_due():
    now = _now()
    async for p in db.blog_posts.find({"status": "scheduled", "publish_at": {"$lte": now}}, {"_id": 0, "post_id": 1, "publish_at": 1, "type": 1, "slug": 1}):
        await db.blog_posts.update_one({"post_id": p["post_id"]}, {"$set": {"status": "published", "published_at": p["publish_at"], "updated_at": p["publish_at"]}})
        await db.blog_gone.delete_many({"path": R.post_path(p)})


async def _live(type_: Optional[str] = None) -> list:
    await _promote_due()
    q = {"status": "published"}
    if type_:
        q["type"] = type_
    return [_clean(p) async for p in db.blog_posts.find(q).sort("published_at", -1)]


def _related(p: dict, live: list) -> list:
    by_path = {R.post_path(x): x for x in live}
    picks = [by_path[r] for r in (p.get("related") or []) if r in by_path and r != R.post_path(p)][:3]
    if len(picks) < 3:
        pool = [x for x in live if x["post_id"] != p.get("post_id") and x not in picks]
        pool.sort(key=lambda x: (x.get("category") != p.get("category"), x.get("published_at") or ""), reverse=False)
        same = [x for x in pool if x.get("category") == p.get("category")]
        same.sort(key=lambda x: x.get("published_at") or "", reverse=True)
        rest = [x for x in pool if x.get("category") != p.get("category")]
        rest.sort(key=lambda x: x.get("published_at") or "", reverse=True)
        picks += (same + rest)[: 3 - len(picks)]
    return picks


async def resolve(path: str) -> dict:
    out = await _resolve(path)
    if out.get("html"):
        v = hashlib.sha1(out["html"].encode()).hexdigest()[:16]
        out["version"] = v
        out["html"] = out["html"].replace('<html lang="en">', f'<html lang="en" data-v="{v}">', 1)
    return out


async def _resolve(path: str) -> dict:
    path = "/" + path.strip().strip("/").lower()
    live = await _live()
    live_paths = {R.post_path(x) for x in live}
    cats = await _categories()
    if path == "/resources":
        return {"status": 200, "html": R.render_hub([x for x in live if x["type"] == "resource"], [x for x in live if x["type"] == "post"])}
    if path == "/blog":
        return {"status": 200, "html": R.render_blog_index([x for x in live if x["type"] == "post"], cats)}
    m = re.match(r"^/blog/category/([a-z0-9-]+)$", path)
    if m:
        cat = next((c for c in cats if R.slugify(c) == m.group(1)), None)
        if cat:
            return {"status": 200, "html": R.render_blog_index([x for x in live if x["type"] == "post"], cats, cat)}
        return {"status": 404, "html": R.render_not_found(path)}
    if path in live_paths:
        p = next(x for x in live if R.post_path(x) == path)
        return {"status": 200, "html": R.render_article(p, _related(p, live), live_paths)}
    red = await db.blog_redirects.find_one({"from_path": path}, {"_id": 0})
    if red:
        return {"status": 301, "location": red["to_path"]}
    gone = await db.blog_gone.find_one({"path": path}, {"_id": 0})
    if gone:
        if gone.get("replacement"):
            return {"status": 301, "location": gone["replacement"]}
        return {"status": 410, "html": R.render_gone(path)}
    return {"status": 404, "html": R.render_not_found(path)}


# ---------------- public ----------------
@public_router.get("/page")
async def public_page(path: str = Query(..., max_length=300), v: Optional[str] = None):
    out = await resolve(path)
    if v and v == out.get("version"):
        out.pop("html")
    return out


@public_router.get("/latest")
async def public_latest(category: Optional[str] = None, type: Optional[str] = None, limit: int = Query(4, le=12)):
    live = await _live(type)
    if category:
        live = [x for x in live if x.get("category") == category]
    return {"items": [{"title": x["title"], "path": R.post_path(x), "category": x.get("category"), "excerpt": x.get("excerpt"),
                       "type": x["type"]} for x in live[:limit]]}


async def _sitemap_entries() -> list:
    live = await _live()
    newest = max([x.get("updated_at") or "" for x in live] or [_now()])
    entries = [("/resources", newest), ("/blog", newest)]
    entries += [(f"/blog/category/{R.slugify(c)}", newest) for c in await _categories()
                if any(x.get("category") == c and x["type"] == "post" for x in live)]
    entries += [(R.post_path(x), x.get("updated_at") or x.get("published_at")) for x in live if not x.get("noindex")]
    return [{"loc": R.SITE + p, "lastmod": (lm or _now())[:10]} for p, lm in entries]


def _sitemap_xml(entries) -> str:
    urls = "".join(f"<url><loc>{R.e(x['loc'])}</loc><lastmod>{x['lastmod']}</lastmod></url>" for x in entries)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'


async def _rss_xml() -> str:
    live = await _live()
    items = ""
    for x in live[:30]:
        dt = datetime.fromisoformat(x.get("published_at") or _now())
        link = R.SITE + R.post_path(x)
        items += (f"<item><title>{R.e(x['title'])}</title><link>{link}</link><guid isPermaLink=\"true\">{link}</guid>"
                  f"<pubDate>{format_datetime(dt)}</pubDate><category>{R.e(x.get('category'))}</category>"
                  f"<description>{R.e(x.get('meta_description') or x.get('excerpt'))}</description></item>")
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
            f"<title>HCOB Family Resource Blog</title><link>{R.SITE}/blog</link>"
            f'<atom:link href="{R.SITE}/api/blog/rss.xml" rel="self" type="application/rss+xml" />'
            f"<description>Practical guides on hoarding help, handling a loved one's home, and decluttering in the Baltimore area.</description>"
            f"<language>en-us</language>{items}</channel></rss>\n")


@public_router.get("/sitemap.xml")
async def public_sitemap():
    return Response(_sitemap_xml(await _sitemap_entries()), media_type="application/xml")


@public_router.get("/rss.xml")
async def public_rss():
    return Response(await _rss_xml(), media_type="application/rss+xml")


@public_router.get("/export")
async def public_export():
    """Every live page as a static file, used by the build-time prerender."""
    live = await _live()
    paths = ["/resources", "/blog"] + [f"/blog/category/{R.slugify(c)}" for c in await _categories()] + [R.post_path(x) for x in live]
    files = []
    for p in paths:
        out = await resolve(p)
        if out["status"] == 200:
            files.append({"path": p.strip("/") + "/index.html", "content": out["html"]})
    files.append({"path": "blog/rss.xml", "content": await _rss_xml()})
    return {"files": files, "sitemap": await _sitemap_entries()}


@public_router.get("/media/{path:path}")
async def public_media(path: str):
    if not path.startswith("blog/") or ".." in path:
        raise HTTPException(404, "Not found")
    rec = await db.blog_media.find_one({"path": path}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Not found")
    data, _ = await asyncio.to_thread(get_object, path)
    return Response(data, media_type=rec["content_type"], headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


# ---------------- admin ----------------
class FeaturedImage(BaseModel):
    url: Optional[str] = Field(default=None, max_length=500)
    og_url: Optional[str] = Field(default=None, max_length=500)
    alt: Optional[str] = Field(default="", max_length=250)


class Cta(BaseModel):
    headline: Optional[str] = Field(default="", max_length=160)
    text: Optional[str] = Field(default="", max_length=400)
    label: Optional[str] = Field(default="", max_length=80)
    href: Optional[str] = Field(default="", max_length=300)
    secondary_label: Optional[str] = Field(default="", max_length=80)
    secondary_href: Optional[str] = Field(default="", max_length=300)


class Faq(BaseModel):
    q: str = Field(default="", max_length=300)
    a: str = Field(default="", max_length=2000)


class PostIn(BaseModel):
    type: str = "post"
    title: str = Field(default="", max_length=200)
    slug: str = Field(default="", max_length=120)
    excerpt: str = Field(default="", max_length=400)
    body_html: str = Field(default="", max_length=200_000)
    category: str = Field(default="Hoarding Help", max_length=80)
    tags: List[str] = Field(default_factory=list)
    related: List[str] = Field(default_factory=list)
    footer_cta_href: str = Field(default="/hoarding-cleanup", max_length=300)
    author: str = Field(default="HCOB Property Services", max_length=120)
    focus_keyword: str = Field(default="", max_length=120)
    secondary_keywords: List[str] = Field(default_factory=list)
    seo_title: str = Field(default="", max_length=200)
    meta_description: str = Field(default="", max_length=400)
    canonical_url: str = Field(default="", max_length=400)
    noindex: bool = False
    og_title: str = Field(default="", max_length=200)
    og_description: str = Field(default="", max_length=400)
    featured_image: FeaturedImage = Field(default_factory=FeaturedImage)
    cta: Cta = Field(default_factory=Cta)
    faq: List[Faq] = Field(default_factory=list)
    disclaimer: str = Field(default="", max_length=600)
    status: str = "draft"
    publish_at_local: Optional[str] = None
    autosave: bool = False


def _normalize(d: dict) -> dict:
    d["type"] = "resource" if d.get("type") == "resource" else "post"
    d["slug"] = R.slugify(d.get("slug")) or auto_slug(d.get("title"))
    d["body_html"] = R.sanitize(re.sub(r"<(/?)h1\b", r"<\1h2", d.get("body_html") or ""))
    d["tags"] = [t.strip() for t in d.get("tags") or [] if t.strip()][:20]
    d["secondary_keywords"] = [k.strip() for k in d.get("secondary_keywords") or [] if k.strip()][:5]
    d["related"] = [r for r in d.get("related") or [] if r][:3]
    d["faq"] = [f for f in d.get("faq") or [] if (f.get("q") or "").strip() or (f.get("a") or "").strip()]
    return d


async def _other_focus(post_id: Optional[str]) -> set:
    live = await _live()
    return {(x.get("focus_keyword") or "").lower() for x in live if x["post_id"] != post_id and x.get("focus_keyword")}


async def _with_seo(p: dict) -> dict:
    a = analyze(p, await _other_focus(p.get("post_id")))
    p = dict(p, seo_score=a["score"], reading_time=a["reading_time"], path=R.post_path(p))
    return p


@admin_router.get("")
async def admin_list(status: Optional[str] = None, category: Optional[str] = None, q: Optional[str] = None, _=Depends(require_admin)):
    await _promote_due()
    query = {}
    if status:
        query["status"] = status
    if category:
        query["category"] = category
    if q:
        query["title"] = {"$regex": re.escape(q), "$options": "i"}
    items = []
    async for p in db.blog_posts.find(query, {"_id": 0}).sort("updated_at", -1):
        p = await _with_seo(p)
        p.pop("body_html", None)
        items.append(p)
    return {"items": items, "categories": await _categories()}


@admin_router.get("/categories")
async def admin_categories(_=Depends(require_admin)):
    return {"categories": await _categories()}


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)


@admin_router.post("/categories")
async def admin_add_category(payload: CategoryIn, _=Depends(require_admin)):
    cats = await _categories()
    name = payload.name.strip()
    if name.lower() in {c.lower() for c in cats}:
        raise HTTPException(400, "That category already exists")
    cats.append(name)
    await db.blog_settings.update_one({"_id": "main"}, {"$set": {"categories": cats}}, upsert=True)
    return {"categories": cats}


class CategoryRename(BaseModel):
    old: str = Field(min_length=1, max_length=60)
    new: str = Field(min_length=2, max_length=60)


@admin_router.put("/categories")
async def admin_rename_category(payload: CategoryRename, _=Depends(require_admin)):
    cats = await _categories()
    if payload.old not in cats:
        raise HTTPException(404, "Category not found")
    new = payload.new.strip()
    if new.lower() in {c.lower() for c in cats if c != payload.old}:
        raise HTTPException(400, "That category already exists")
    cats = [new if c == payload.old else c for c in cats]
    await db.blog_settings.update_one({"_id": "main"}, {"$set": {"categories": cats}}, upsert=True)
    await db.blog_posts.update_many({"category": payload.old}, {"$set": {"category": new}})
    return {"categories": cats}


@admin_router.delete("/categories")
async def admin_delete_category(name: str, _=Depends(require_admin)):
    cats = await _categories()
    if name not in cats:
        raise HTTPException(404, "Category not found")
    n = await db.blog_posts.count_documents({"category": name})
    if n:
        raise HTTPException(400, f"{n} post(s) still use this category. Move them first.")
    if len(cats) <= 1:
        raise HTTPException(400, "Keep at least one category")
    cats = [c for c in cats if c != name]
    await db.blog_settings.update_one({"_id": "main"}, {"$set": {"categories": cats}}, upsert=True)
    return {"categories": cats}


@admin_router.get("/slug-check")
async def admin_slug_check(slug: str, type: str = "post", exclude: Optional[str] = None, _=Depends(require_admin)):
    s = R.slugify(slug)
    q = {"slug": s, "type": "resource" if type == "resource" else "post"}
    if exclude:
        q["post_id"] = {"$ne": exclude}
    taken = bool(await db.blog_posts.find_one(q, {"_id": 1})) or (q["type"] == "post" and s == "category")
    return {"slug": s, "available": not taken}


@admin_router.get("/link-targets")
async def admin_link_targets(q: str = "", _=Depends(require_admin)):
    out = [{"title": n, "path": p, "kind": "service"} for p, n in R.SERVICE_PAGES]
    async for p in db.blog_posts.find({}, {"_id": 0, "title": 1, "slug": 1, "type": 1, "status": 1}):
        out.append({"title": p["title"], "path": R.post_path(p), "kind": p["type"], "status": p["status"]})
    out += [{"title": "Family Resource Center", "path": "/resources", "kind": "hub"}, {"title": "Blog", "path": "/blog", "kind": "hub"}]
    if q:
        out = [x for x in out if q.lower() in x["title"].lower() or q.lower() in x["path"]]
    return {"items": out[:40]}


@admin_router.post("/analyze")
async def admin_analyze(payload: PostIn, post_id: Optional[str] = None, _=Depends(require_admin)):
    d = _normalize(payload.model_dump())
    d["post_id"] = post_id
    d["published_at"] = d["updated_at"] = _now()
    a = analyze(d, await _other_focus(post_id))
    a["schema"] = R.article_schema(d)
    a["path"] = R.post_path(d)
    a["url"] = R.SITE + a["path"]
    return a


@admin_router.post("/preview", response_class=HTMLResponse)
async def admin_preview(payload: PostIn, post_id: Optional[str] = None, _=Depends(require_admin)):
    d = _normalize(payload.model_dump())
    d.update(post_id=post_id or "preview", updated_at=_now(), published_at=_now())
    live = await _live()
    live_paths = {R.post_path(x) for x in live} | {R.post_path(d)}
    html = R.render_article(d, _related(d, live), live_paths)
    return HTMLResponse(html.replace('<script src="/blog-assets/blog.js" defer></script>', ""))


class MarkdownIn(BaseModel):
    markdown: str = Field(max_length=200_000)


@admin_router.post("/markdown")
async def admin_markdown(payload: MarkdownIn, _=Depends(require_admin)):
    return {"html": re.sub(r"<(/?)h1\b", r"<\1h2", R.md_to_html(payload.markdown))}


def _process_image(raw: bytes):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    im = im.convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
    q, buf = 82, io.BytesIO()
    while True:
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=q, method=6)
        if buf.tell() < 200_000 or im.width <= 640:
            break
        if q > 46:
            q -= 7
        else:
            im = im.resize((int(im.width * 0.85), int(im.height * 0.85)), Image.LANCZOS)
    og = io.BytesIO()
    ImageOps.fit(im, (1200, 630), Image.LANCZOS).save(og, "JPEG", quality=80, optimize=True)
    return buf.getvalue(), og.getvalue(), im.size


@admin_router.post("/upload-image")
async def admin_upload_image(file: UploadFile = File(...), _=Depends(require_admin)):
    raw = await file.read()
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(400, "Image is too large (15 MB max)")
    try:
        webp, og, size = await asyncio.to_thread(_process_image, raw)
    except Exception:
        raise HTTPException(400, "That file isn't a supported image (JPG, PNG, WebP, HEIC not supported)")
    key = uuid.uuid4().hex[:16]
    main_path, og_path = f"blog/{key}.webp", f"blog/{key}-og.jpg"
    await asyncio.to_thread(put_object, main_path, webp, "image/webp")
    await asyncio.to_thread(put_object, og_path, og, "image/jpeg")
    await db.blog_media.insert_many([
        {"path": main_path, "content_type": "image/webp", "bytes": len(webp), "created_at": _now()},
        {"path": og_path, "content_type": "image/jpeg", "bytes": len(og), "created_at": _now()}])
    return {"url": f"/api/blog/media/{main_path}", "og_url": f"/api/blog/media/{og_path}", "width": size[0], "height": size[1], "kb": len(webp) // 1024}


async def _get(post_id: str) -> dict:
    p = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Post not found")
    return p


async def _save_revision(post: dict, autosave: bool):
    snap = {k: post.get(k) for k in CONTENT_FIELDS + ["status", "publish_at"]}
    if autosave:
        await db.blog_revisions.delete_many({"post_id": post["post_id"], "autosave": True})
    await db.blog_revisions.insert_one({"revision_id": uuid.uuid4().hex[:12], "post_id": post["post_id"], "autosave": autosave,
                                        "title": post.get("title"), "snapshot": snap, "created_at": _now()})
    old = [r["revision_id"] async for r in db.blog_revisions.find({"post_id": post["post_id"]}, {"revision_id": 1}).sort("created_at", -1).skip(40)]
    if old:
        await db.blog_revisions.delete_many({"revision_id": {"$in": old}})


def _parse_local(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s[:16]).replace(tzinfo=ET).astimezone(timezone.utc).isoformat()
    except ValueError:
        raise HTTPException(400, "Schedule date/time is invalid")


@admin_router.post("")
async def admin_create(payload: PostIn, _=Depends(require_admin)):
    d = _normalize(payload.model_dump(exclude={"status", "publish_at_local", "autosave"}))
    base, n = d["slug"] or "untitled", 2
    d["slug"] = base
    while await db.blog_posts.find_one({"slug": d["slug"], "type": d["type"]}):
        d["slug"], n = f"{base}-{n}", n + 1
    now = _now()
    d.update(post_id=f"bp_{uuid.uuid4().hex[:12]}", status="draft", publish_at=None, published_at=None, created_at=now, updated_at=now)
    await db.blog_posts.insert_one(copy.deepcopy(d))
    await _save_revision(d, False)
    return _clean(d)


@admin_router.get("/{post_id}")
async def admin_get(post_id: str, _=Depends(require_admin)):
    await _promote_due()
    p = await _get(post_id)
    if p.get("publish_at"):
        p["publish_at_local"] = datetime.fromisoformat(p["publish_at"]).astimezone(ET).strftime("%Y-%m-%dT%H:%M")
    return p


@admin_router.put("/{post_id}")
async def admin_update(post_id: str, payload: PostIn, _=Depends(require_admin)):
    cur = await _get(post_id)
    d = _normalize(payload.model_dump(exclude={"publish_at_local", "autosave", "status"}))
    if not d["slug"]:
        raise HTTPException(400, "Slug is required")
    if await db.blog_posts.find_one({"slug": d["slug"], "type": d["type"], "post_id": {"$ne": post_id}}) or (d["type"] == "post" and d["slug"] == "category"):
        raise HTTPException(400, "That slug is already used by another page")
    status = cur["status"] if payload.autosave else payload.status
    if payload.autosave and status in ("scheduled", "published"):
        blk = analyze(dict(cur, **d), set())["blockers"]
        if blk:
            raise HTTPException(400, "Not auto-saved: " + "; ".join(blk))
    if status not in STATUSES:
        raise HTTPException(400, "Invalid status")
    now = _now()
    upd = dict(d, status=status, updated_at=now)
    if not payload.autosave:
        if status in ("scheduled", "published"):
            a = analyze(dict(cur, **d), set())
            if a["blockers"]:
                raise HTTPException(400, "Can't publish yet: " + "; ".join(a["blockers"]))
        if status == "scheduled":
            upd["publish_at"] = _parse_local(payload.publish_at_local)
            if not upd["publish_at"]:
                raise HTTPException(400, "Pick a date and time to schedule")
            if upd["publish_at"] <= now:
                upd.update(status="published", published_at=now)
        elif status == "published":
            upd["published_at"] = cur.get("published_at") or now
            upd["publish_at"] = cur.get("publish_at")
        else:
            upd["publish_at"] = None
    old_path, new_path = R.post_path(cur), R.post_path(d)
    was_live = cur["status"] == "published"
    now_live = upd["status"] == "published"
    if was_live and old_path != new_path:
        await db.blog_redirects.update_many({"to_path": old_path}, {"$set": {"to_path": new_path}})
        await db.blog_redirects.update_one({"from_path": old_path}, {"$set": {"from_path": old_path, "to_path": new_path, "created_at": now}}, upsert=True)
    if now_live:
        await db.blog_redirects.delete_many({"from_path": new_path})
        await db.blog_gone.delete_many({"path": new_path})
    elif was_live:
        await db.blog_gone.update_one({"path": old_path}, {"$set": {"path": old_path, "replacement": None, "created_at": now}}, upsert=True)
    await db.blog_posts.update_one({"post_id": post_id}, {"$set": upd})
    new = await _get(post_id)
    await _save_revision(new, payload.autosave)
    return await _with_seo(new)


@admin_router.post("/{post_id}/duplicate")
async def admin_duplicate(post_id: str, _=Depends(require_admin)):
    cur = await _get(post_id)
    payload = PostIn(**{k: cur.get(k) for k in CONTENT_FIELDS if cur.get(k) is not None})
    payload.title = f"{cur['title']} (copy)"
    payload.slug = f"{cur['slug']}-copy"
    payload.focus_keyword = ""
    return await admin_create(payload)


class RemoveIn(BaseModel):
    replacement: Optional[str] = Field(default=None, max_length=300)


@admin_router.post("/{post_id}/unpublish")
async def admin_unpublish(post_id: str, payload: RemoveIn, _=Depends(require_admin)):
    cur = await _get(post_id)
    path = R.post_path(cur)
    await db.blog_posts.update_one({"post_id": post_id}, {"$set": {"status": "draft", "publish_at": None, "updated_at": _now()}})
    await db.blog_gone.update_one({"path": path}, {"$set": {"path": path, "replacement": (payload.replacement or None), "created_at": _now()}}, upsert=True)
    return await _with_seo(await _get(post_id))


@admin_router.delete("/{post_id}")
async def admin_delete(post_id: str, replacement: Optional[str] = None, _=Depends(require_admin)):
    cur = await _get(post_id)
    path = R.post_path(cur)
    if cur["status"] == "published" or await db.blog_redirects.find_one({"to_path": path}):
        await db.blog_gone.update_one({"path": path}, {"$set": {"path": path, "replacement": replacement or None, "created_at": _now()}}, upsert=True)
    await db.blog_posts.delete_one({"post_id": post_id})
    await db.blog_revisions.delete_many({"post_id": post_id})
    return {"ok": True}


@admin_router.get("/{post_id}/revisions")
async def admin_revisions(post_id: str, _=Depends(require_admin)):
    items = [r async for r in db.blog_revisions.find({"post_id": post_id}, {"_id": 0, "snapshot": 0}).sort("created_at", -1)]
    return {"items": items}


@admin_router.post("/{post_id}/revisions/{revision_id}/restore")
async def admin_restore(post_id: str, revision_id: str, _=Depends(require_admin)):
    r = await db.blog_revisions.find_one({"post_id": post_id, "revision_id": revision_id}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Revision not found")
    snap = {k: v for k, v in r["snapshot"].items() if k in CONTENT_FIELDS}
    return {"post": dict(await _get(post_id), **snap)}


# ---------------- seed ----------------
async def seed_blog():
    if await db.blog_settings.find_one({"_id": "main", "seeded_v1": True}):
        return
    from blog_seed import GUIDES, IMG, POSTS
    now = datetime.now(timezone.utc)
    first = (now + timedelta(days=7)).astimezone(ET).replace(hour=9, minute=0, second=0, microsecond=0)
    rows = [(g, "published", now.isoformat()) for g in GUIDES]
    rows += [(dict(p, type="post"), "scheduled", (first + timedelta(weeks=i)).astimezone(timezone.utc).isoformat()) for i, p in enumerate(POSTS)]
    for src, status, when in rows:
        if await db.blog_posts.find_one({"slug": src["slug"], "type": src["type"]}):
            continue
        d = {k: v for k, v in src.items() if k not in ("body", "featured_alt")}
        d.update(
            post_id=f"bp_{uuid.uuid4().hex[:12]}", body_html=R.md_to_html(src["body"]), author="HCOB Property Services",
            faq=[{"q": q, "a": a} for q, a in src.get("faq", [])], tags=[], canonical_url="", noindex=False, og_title="", og_description="",
            disclaimer=src.get("disclaimer", ""), cta=dict({"secondary_label": "", "secondary_href": ""}, **src["cta"]),
            featured_image={"url": f"{IMG}{src['slug']}.webp", "og_url": f"{IMG}{src['slug']}-og.jpg", "alt": src["featured_alt"]},
            status=status, publish_at=when if status == "scheduled" else None, published_at=when if status == "published" else None,
            created_at=now.isoformat(), updated_at=when if status == "published" else now.isoformat())
        await db.blog_posts.insert_one(d)
    await db.blog_settings.update_one({"_id": "main"}, {"$set": {"seeded_v1": True, "categories": await _categories()}}, upsert=True)
    await db.blog_posts.create_index([("type", 1), ("slug", 1)], unique=True)
    await db.blog_posts.create_index("status")
    logger.info("Blog content seeded")
