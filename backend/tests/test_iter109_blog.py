"""Iteration 109: Blog / Family Resource Center - public pages, sitemap/RSS, admin editor API, publish acceptance test."""
import io
import json
import os
import re
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
SITE = "https://hcobnetwork.com"
CREATED = []


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("session_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    yield s
    for pid in CREATED:
        s.delete(f"{BASE_URL}/api/admin/blog/{pid}", timeout=20)


def page(path, v=None):
    params = {"path": path}
    if v:
        params["v"] = v
    return requests.get(f"{BASE_URL}/api/blog/page", params=params, timeout=20).json()


def ld_types(html):
    types = set()
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S):
        data = json.loads(block)
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        for it in items:
            types.add(it.get("@type"))
    return types


# ---- public pages ----
class TestPublic:
    @pytest.mark.parametrize("path,title", [
        ("/resources", "Family Resource Center | Hoarding, Estate & Cleanout Help | HCOB"),
        ("/resources/hoarding-help", "Hoarding Help in Baltimore: A Guide for Families | HCOB"),
        ("/resources/estate-cleanout-guide", "Estate Cleanout Guide for Maryland Families: Step by Step | HCOB"),
    ])
    def test_guides_api(self, path, title):
        out = page(path)
        assert out["status"] == 200
        h = out["html"]
        assert h.count("<h1") == 1
        assert f"<title>{title.replace('&', '&amp;')}</title>" in h or f"<title>{title}</title>" in h
        assert f'<link rel="canonical" href="{SITE}{path}"' in h
        for og in ("og:title", "og:description", "og:image", "og:url"):
            assert f'property="{og}"' in h

    def test_guide_jsonld(self):
        h = page("/resources/hoarding-help")["html"]
        assert {"Article", "BreadcrumbList", "FAQPage"} <= ld_types(h)

    def test_version_omits_html(self):
        out = page("/blog")
        assert out["version"]
        out2 = page("/blog", v=out["version"])
        assert "html" not in out2 and out2["status"] == 200

    def test_scheduled_post_404(self):
        out = page("/blog/how-to-talk-to-someone-who-hoards")
        assert out["status"] == 404
        assert "noindex" in out["html"]

    def test_category_and_bad_category(self):
        assert page("/blog/category/hoarding-help")["status"] == 200
        assert page("/blog/category/nope-x")["status"] == 404

    def test_sitemap_rss_export_latest(self):
        sm = requests.get(f"{BASE_URL}/api/blog/sitemap.xml", timeout=20)
        assert sm.status_code == 200 and "<urlset" in sm.text
        assert f"{SITE}/resources/hoarding-help" in sm.text
        assert "how-to-talk-to-someone-who-hoards" not in sm.text
        rss = requests.get(f"{BASE_URL}/api/blog/rss.xml", timeout=20)
        assert rss.status_code == 200 and "<rss" in rss.text
        ex = requests.get(f"{BASE_URL}/api/blog/export", timeout=30).json()
        paths = [f["path"] for f in ex["files"]]
        assert "resources/hoarding-help/index.html" in paths
        lt = requests.get(f"{BASE_URL}/api/blog/latest", params={"category": "Hoarding Help", "type": "resource"}, timeout=20).json()
        assert any(i["path"] == "/resources/hoarding-help" for i in lt["items"])

    def test_admin_requires_auth(self):
        assert requests.get(f"{BASE_URL}/api/admin/blog", timeout=20).status_code in (401, 403)


# ---- admin ----
class TestAdmin:
    def test_list_seeded(self, admin):
        r = admin.get(f"{BASE_URL}/api/admin/blog", timeout=20)
        assert r.status_code == 200
        items = r.json()["items"]
        seeded = [i for i in items if not i["title"].startswith("TEST_")]
        assert len(seeded) >= 8
        st = {i["status"] for i in seeded}
        assert "published" in st and "scheduled" in st
        assert all("seo_score" in i and "body_html" not in i for i in items)
        r2 = admin.get(f"{BASE_URL}/api/admin/blog", params={"status": "scheduled"}, timeout=20).json()["items"]
        assert all(i["status"] == "scheduled" for i in r2)

    def test_markdown_and_slug_check(self, admin):
        md = admin.post(f"{BASE_URL}/api/admin/blog/markdown", json={"markdown": "# Top\n\n## Sub\n\nHello **b**"}, timeout=20).json()
        assert "<h2" in md["html"] and "<h1" not in md["html"]
        sc = admin.get(f"{BASE_URL}/api/admin/blog/slug-check", params={"slug": "hoarding-help", "type": "resource"}, timeout=20).json()
        assert sc["available"] is False

    def test_upload_image(self, admin):
        from PIL import Image
        import random
        from PIL import ImageFilter
        # photo-like image (blurred noise); pure white noise can't reach <200KB at q=40 (reported as minor)
        im = Image.effect_noise((3000, 2000), 60).filter(ImageFilter.GaussianBlur(3)).convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        r = admin.post(f"{BASE_URL}/api/admin/blog/upload-image", files={"file": ("t.png", buf.getvalue(), "image/png")}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["width"] == 1600 and d["url"].endswith(".webp") and d["og_url"].endswith("-og.jpg")
        img = requests.get(BASE_URL + d["url"], timeout=20)
        assert img.status_code == 200 and img.headers["content-type"] == "image/webp" and len(img.content) < 200_000
        og = requests.get(BASE_URL + d["og_url"], timeout=20)
        assert Image.open(io.BytesIO(og.content)).size == (1200, 630)
        bad = admin.post(f"{BASE_URL}/api/admin/blog/upload-image", files={"file": ("t.txt", b"hello", "text/plain")}, timeout=20)
        assert bad.status_code == 400

    def test_acceptance_flow(self, admin):
        r = admin.post(f"{BASE_URL}/api/admin/blog", json={"title": "TEST_ How to Sort a Garage Quickly"}, timeout=20)
        assert r.status_code == 200
        p = r.json()
        CREATED.append(p["post_id"])
        assert p["status"] == "draft" and p["slug"] == "test-sort-garage-quickly"
        body = ("<h2>Garage sorting plan</h2><p>UNIQUEBODYTEXT start with one corner.</p>"
                '<p>See <a href="/blog/how-to-talk-to-someone-who-hoards">talk guide</a> and '
                '<a href="/resources/hoarding-help">hoarding help</a>.</p>')
        payload = dict(title=p["title"], slug=p["slug"], body_html=body, category="Decluttering",
                       meta_description="", faq=[{"q": "TEST_ q one?", "a": "Answer one."}],
                       cta={"headline": "TEST_CTA head", "text": "cta text", "label": "Send photos", "href": "/whole-house-cleanout"},
                       footer_cta_href="/whole-house-cleanout", focus_keyword="garage sorting", status="published")
        # blocked: missing meta description
        r = admin.put(f"{BASE_URL}/api/admin/blog/{p['post_id']}", json=payload, timeout=20)
        assert r.status_code == 400 and "Meta description" in r.text
        payload["meta_description"] = "TEST meta description for garage sorting."
        r = admin.put(f"{BASE_URL}/api/admin/blog/{p['post_id']}", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "published"
        path = f"/blog/{p['slug']}"
        out = page(path)
        assert out["status"] == 200
        h = out["html"]
        assert "UNIQUEBODYTEXT" in h and "TEST_CTA head" in h
        assert {"Article", "BreadcrumbList", "FAQPage"} <= ld_types(h)
        assert 'href="/blog/how-to-talk-to-someone-who-hoards"' not in h, "link to unpublished post should be plain text"
        assert 'href="/resources/hoarding-help"' in h
        assert SITE + path in requests.get(f"{BASE_URL}/api/blog/sitemap.xml", timeout=20).text
        assert SITE + path in requests.get(f"{BASE_URL}/api/blog/rss.xml", timeout=20).text
        assert "UNIQUEBODYTEXT" not in page("/blog")["html"] and p["title"] in page("/blog")["html"]
        # slug change -> 301
        payload["slug"] = "test-garage-renamed"
        r = admin.put(f"{BASE_URL}/api/admin/blog/{p['post_id']}", json=payload, timeout=20)
        assert r.status_code == 200
        old = page(path)
        assert old["status"] == 301 and old["location"] == "/blog/test-garage-renamed"
        assert page("/blog/test-garage-renamed")["status"] == 200
        # revisions
        revs = admin.get(f"{BASE_URL}/api/admin/blog/{p['post_id']}/revisions", timeout=20).json()["items"]
        assert len(revs) >= 2
        rr = admin.post(f"{BASE_URL}/api/admin/blog/{p['post_id']}/revisions/{revs[-1]['revision_id']}/restore", timeout=20)
        assert rr.status_code == 200 and rr.json()["post"]["slug"] == "test-sort-garage-quickly"
        # unpublish -> 410 and removed from sitemap
        u = admin.post(f"{BASE_URL}/api/admin/blog/{p['post_id']}/unpublish", json={}, timeout=20)
        assert u.status_code == 200 and u.json()["status"] == "draft"
        assert page("/blog/test-garage-renamed")["status"] == 410
        assert "test-garage-renamed" not in requests.get(f"{BASE_URL}/api/blog/sitemap.xml", timeout=20).text
        # duplicate
        d = admin.post(f"{BASE_URL}/api/admin/blog/{p['post_id']}/duplicate", timeout=20)
        assert d.status_code == 200
        CREATED.append(d.json()["post_id"])
        assert d.json()["title"].endswith("(copy)") and d.json()["status"] == "draft"
        # delete
        for pid in list(CREATED):
            assert admin.delete(f"{BASE_URL}/api/admin/blog/{pid}", timeout=20).status_code == 200
            assert admin.get(f"{BASE_URL}/api/admin/blog/{pid}", timeout=20).status_code == 404
            CREATED.remove(pid)

    def test_schedule_and_replacement(self, admin):
        p = admin.post(f"{BASE_URL}/api/admin/blog", json={"title": f"TEST_ schedule probe {int(time.time())}"}, timeout=20).json()
        CREATED.append(p["post_id"])
        base = dict(title=p["title"], slug=p["slug"], body_html="<h2>x</h2><p>y</p>", meta_description="TEST meta")
        r = admin.put(f"{BASE_URL}/api/admin/blog/{p['post_id']}", json=dict(base, status="scheduled", publish_at_local="2030-01-05T09:00"), timeout=20)
        assert r.status_code == 200 and r.json()["status"] == "scheduled"
        assert r.json()["publish_at"].startswith("2030-01-05T14:00")  # 9am ET = 14:00 UTC
        assert page(f"/blog/{p['slug']}")["status"] == 404
        r = admin.put(f"{BASE_URL}/api/admin/blog/{p['post_id']}", json=dict(base, status="published"), timeout=20)
        assert r.json()["status"] == "published"
        u = admin.post(f"{BASE_URL}/api/admin/blog/{p['post_id']}/unpublish", json={"replacement": "/resources/hoarding-help"}, timeout=20)
        assert u.status_code == 200
        out = page(f"/blog/{p['slug']}")
        assert out["status"] == 301 and out["location"] == "/resources/hoarding-help"
        assert admin.delete(f"{BASE_URL}/api/admin/blog/{p['post_id']}", timeout=20).status_code == 200
        CREATED.remove(p["post_id"])
