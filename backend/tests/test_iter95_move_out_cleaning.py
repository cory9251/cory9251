"""Iteration 95 — /move-out-cleaning static page, locked moveout calculator APIs, nav/sitemap/homepage link updates."""
import json
import os
import re
from datetime import date, timedelta

import pytest
import requests
from pymongo import MongoClient


def _env(path, key):
    for line in open(path):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')


BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _env("/app/frontend/.env", "REACT_APP_BACKEND_URL")).rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL") or _env("/app/backend/.env", "MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or _env("/app/backend/.env", "DB_NAME")
TEST_NAME = "TEST_iter95 MoveOut"

STATIC_PAGES = ["/cleaning", "/deep-cleaning", "/move-out-cleaning", "/fresh-start",
                "/hoarding-cleanup", "/junk-removal", "/fresh-start/thanks", "/junk-removal/thanks"]


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    yield d
    d.quote_requests.delete_many({"name": {"$regex": "^TEST_iter95"}})
    d.cleaning_quotes.delete_many({"booking.name": {"$regex": "^TEST_iter95"}})
    d.cleaning_quotes.delete_many({"zip": "21207", "ip": {"$exists": True}, "booked": False,
                                   "service_type": "moveout", "bedrooms": 3, "full_baths": 2,
                                   "created_at": {"$gte": (date.today() - timedelta(days=1)).isoformat()}})
    d.va_leads.delete_many({"name": {"$regex": "^TEST_iter95"}})
    c.close()


@pytest.fixture(scope="module")
def html():
    r = requests.get(f"{BASE_URL}/move-out-cleaning", timeout=30)
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    return r.text


@pytest.fixture(scope="module")
def ld(html):
    m = re.search(r'<script type="application/ld\+json" id="ld-main">(.*?)</script>', html, re.S)
    assert m
    return json.loads(m.group(1))


@pytest.fixture(scope="module")
def cfg():
    r = requests.get(f"{BASE_URL}/api/cleaning/config", timeout=20)
    assert r.status_code == 200
    return r.json()


def mo_price(c, bed, fb, hb):
    base = c["base_price"] + max(0, bed - 1) * c["per_bedroom"] + max(0, fb - 1) * c["per_full_bath"] + hb * c["per_half_bath"]
    return round(max(base * c["moveout_multiplier"], c["min_job"]), 2)


# --- Page SEO / head ---
class TestPageSEO:
    def test_title_canonical_h1(self, html):
        assert "<title>Move-Out Cleaning Baltimore, MD | Deposit-Ready | HCOB</title>" in html
        assert '<link rel="canonical" href="https://hcobnetwork.com/move-out-cleaning"' in html
        h1s = re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)
        assert len(h1s) == 1 and h1s[0].strip() == "Move-Out Cleaning in Baltimore, MD"

    def test_jsonld_service(self, ld):
        g = ld["@graph"]
        svc = [n for n in g if n["@type"] == "Service"][0]
        assert svc["serviceType"] == "Move-out cleaning"
        assert svc["provider"]["@id"] == "https://hcobnetwork.com/#localbusiness"
        areas = json.dumps(svc["areaServed"])
        for a in ["Baltimore", "Baltimore County", "Howard County", "Maryland"]:
            assert a in areas
        assert len(svc["offers"]) == 5

    def test_jsonld_breadcrumb_faq(self, ld, html):
        g = ld["@graph"]
        bc = [n for n in g if n["@type"] == "BreadcrumbList"][0]
        assert [i["name"] for i in bc["itemListElement"]] == ["Home", "Cleaning", "Move-Out Cleaning"]
        faq = [n for n in g if n["@type"] == "FAQPage"][0]
        assert len(faq["mainEntity"]) == 7
        assert "AggregateRating" not in html and '"Review"' not in html

    def test_static_prices_match_jsonld(self, html, ld):
        cells = re.findall(r'data-row="[\d-]+">\$([\d.]+)<', html)
        assert cells == ["175", "210", "288.75", "350", "402.50"]
        svc = [n for n in ld["@graph"] if n["@type"] == "Service"][0]
        assert [str(o["price"]) for o in svc["offers"]] == cells

    def test_images(self, html):
        imgs = re.findall(r"<img\b[^>]*>", html)
        assert imgs
        for tag in imgs:
            for attr in ("width=", "height=", "alt=", 'loading="lazy"'):
                assert attr in tag, f"{attr} missing in {tag[:120]}"
        srcs = set(re.findall(r'src="(/move-out-cleaning/img/[^"]+\.webp)"', html))
        assert len(srcs) == 6
        for s in srcs:
            r = requests.get(BASE_URL + s, timeout=20)
            assert r.status_code == 200 and r.headers.get("content-type") == "image/webp", s


# --- Cleaning API (moveout) ---
class TestCleaningAPI:
    def test_track_with_and_without_page(self, db):
        r = requests.post(f"{BASE_URL}/api/cleaning/track", json={"event": "page_view", "page": "move_out_cleaning"})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert db.cleaning_events.find_one({"page": "move_out_cleaning", "event": "page_view"}) is not None
        r2 = requests.post(f"{BASE_URL}/api/cleaning/track", json={"event": "page_view"})
        assert r2.status_code == 200 and r2.json()["ok"] is True
        r3 = requests.post(f"{BASE_URL}/api/cleaning/track", json={"event": "page_view", "page": "x" * 41})
        assert r3.status_code == 422

    def test_out_of_area_routes_callback(self):
        r = requests.post(f"{BASE_URL}/api/cleaning/quote", json={"service_type": "moveout", "bedrooms": 3, "full_baths": 2,
                                                              "half_baths": 0, "addons": [], "zip": "10001", "frequency": "one_time"})
        assert r.status_code == 200
        assert r.json() == {"ok": False, "route": "callback", "reason": "out_of_area"}

    def test_quote_and_book_moveout(self, cfg, db):
        r = requests.post(f"{BASE_URL}/api/cleaning/quote", json={"service_type": "moveout", "bedrooms": 3, "full_baths": 2,
                                                              "half_baths": 0, "addons": [], "zip": "21207", "frequency": "one_time"})
        assert r.status_code == 200, r.text
        q = r.json()
        assert q["ok"] is True and q["price"] == mo_price(cfg, 3, 2, 0)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        b = requests.post(f"{BASE_URL}/api/cleaning/book", json={
            "quote_id": q["quote_id"], "name": TEST_NAME + " API", "phone": "4105550101", "email": "test_iter95@example.com",
            "address": "123 Test St, Baltimore MD 21207", "preferred_date": tomorrow, "payment_method": "card"}, timeout=40)
        assert b.status_code == 200, b.text
        assert b.json()["price"] == q["price"]
        doc = db.cleaning_quotes.find_one({"quote_id": q["quote_id"]})
        assert doc["service_type"] == "moveout" and doc["booked"] is True
        qr = db.quote_requests.find_one({"cleaning_quote_id": q["quote_id"]})
        assert qr and "Move" in qr["service"]

    def test_callback(self, db):
        r = requests.post(f"{BASE_URL}/api/cleaning/callback", json={"name": TEST_NAME + " CB", "phone": "4105550102",
                                                                  "zip": "10001", "details": "Move-out clean.", "reason": "out_of_area"}, timeout=40)
        assert r.status_code == 200 and r.json()["ok"] is True
        assert db.quote_requests.find_one({"name": TEST_NAME + " CB"}) is not None


# --- Site-wide links ---
class TestSiteLinks:
    @pytest.mark.parametrize("path", STATIC_PAGES)
    def test_nav_order(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200
        ids = re.findall(r'data-testid="site-nav-link-([a-z-]+)"', r.text)
        want = ["deep-cleaning", "move-out-cleaning", "fresh-start", "hoarding-cleanup", "junk-removal"]
        assert all(w in ids for w in want), (path, ids)
        idx = [ids.index(w) for w in want]
        # iter96 inserted "landlord-turnover" right after move-out-cleaning
        assert idx == sorted(idx) and idx[-1] - idx[0] == 5, (path, ids)
        assert 'href="/move-out-cleaning" data-testid="site-nav-link-move-out-cleaning"' in r.text

    def test_homepage_config(self):
        r = requests.get(f"{BASE_URL}/api/site/homepage", timeout=20)
        assert r.status_code == 200
        cs = [s for s in r.json()["core_services"] if s.get("slug") == "move-out-cleaning"]
        assert cs and cs[0]["href"] == "/move-out-cleaning"

    def test_sitemap(self):
        r = requests.get(f"{BASE_URL}/sitemap.xml", timeout=20)
        assert r.status_code == 200
        assert "<loc>https://hcobnetwork.com/move-out-cleaning</loc>" in r.text

    def test_cleaning_and_deep_links(self):
        c = requests.get(f"{BASE_URL}/cleaning", timeout=20).text
        assert re.search(r'<a[^>]*href="/move-out-cleaning"[^>]*data-testid="cl-svc-moveout-link"|<a[^>]*data-testid="cl-svc-moveout-link"[^>]*href="/move-out-cleaning"', c)
        d = requests.get(f"{BASE_URL}/deep-cleaning", timeout=20).text
        assert re.search(r'<a[^>]*href="/move-out-cleaning"[^>]*data-testid="dc-trigger-move-out"|<a[^>]*data-testid="dc-trigger-move-out"[^>]*href="/move-out-cleaning"', d)
