"""Iteration 96 — /landlord-turnover page assets, quote-request API w/ fixed service, site-wide nav/link/sitemap updates."""
import json
import os
import re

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
TEST_NAME = "TEST_iter96 Turnover"
SERVICE = "Rental turnover / eviction cleanout"

STATIC_PAGES = ["/cleaning", "/deep-cleaning", "/move-out-cleaning", "/fresh-start",
                "/hoarding-cleanup", "/junk-removal", "/fresh-start/thanks", "/junk-removal/thanks"]
IMAGES = ["baltimore-empty-rental-bedroom-hardwood-floor-after-cleaning.webp",
          "baltimore-empty-rental-kitchen-after-cleaning.webp",
          "baltimore-empty-rental-living-room-brick-wall-after-cleaning.webp"]


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    yield d
    d.quote_requests.delete_many({"name": {"$regex": "^TEST_iter96"}})
    d.va_leads.delete_many({"prospect_name": {"$regex": "^TEST_iter96"}})
    d.leads.delete_many({"name": {"$regex": "^TEST_iter96"}})
    c.close()


# --- Page route + assets ---
class TestPageAssets:
    def test_route_serves_spa(self):
        r = requests.get(f"{BASE_URL}/landlord-turnover", timeout=30)
        assert r.status_code == 200
        assert "text/html" in r.headers.get("content-type", "")
        assert '<div id="root"' in r.text

    @pytest.mark.parametrize("img", IMAGES)
    def test_images_webp(self, img):
        r = requests.get(f"{BASE_URL}/landlord-turnover/img/{img}", timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("image/webp")
        assert len(r.content) > 5000
        assert r.content[:4] == b"RIFF" and r.content[8:12] == b"WEBP"


# --- Quote request with the fixed service ---
class TestQuoteRequest:
    def test_quote_fixed_service_persists(self, db):
        payload = {"name": TEST_NAME, "phone": "4105550196", "email": "", "service": SERVICE,
                   "timeline": "ASAP / same week", "address": "21207", "message": "TEST iter96 api", "website": ""}
        r = requests.post(f"{BASE_URL}/api/public/quote-requests", json=payload, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("ok") is True or "quote_id" in data
        doc = db.quote_requests.find_one({"name": TEST_NAME}, {"_id": 0})
        assert doc is not None
        assert doc["service"] == SERVICE
        assert doc["timeline"] == "ASAP / same week"

    def test_quote_missing_name_rejected(self):
        r = requests.post(f"{BASE_URL}/api/public/quote-requests",
                          json={"name": "", "phone": "4105550196", "service": SERVICE, "timeline": "x"}, timeout=30)
        assert r.status_code in (400, 422)


# --- Site-wide links ---
class TestSiteLinks:
    @pytest.mark.parametrize("path", STATIC_PAGES)
    def test_static_nav_order(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200
        ids = re.findall(r'data-testid="site-nav-link-([a-z-]+)"', r.text)
        assert "landlord-turnover" in ids, (path, ids)
        assert ids[ids.index("move-out-cleaning") + 1] == "landlord-turnover", (path, ids)
        m = re.search(r'<a[^>]*href="([^"]+)"[^>]*data-testid="site-nav-link-landlord-turnover"[^>]*>(.*?)</a>', r.text, re.S)
        assert m, path
        assert m.group(1) == "/landlord-turnover"
        assert "Rental Turnovers" in re.sub(r"<[^>]+>", "", m.group(2))

    def test_junk_removal_links(self):
        t = requests.get(f"{BASE_URL}/junk-removal", timeout=30).text
        for tid in ("jr-turnovers-link", "jr-evictions-link"):
            m = re.search(r'<a[^>]*data-testid="%s"[^>]*>' % tid, t)
            assert m, tid
            assert 'href="/landlord-turnover"' in m.group(0), m.group(0)

    def test_move_out_pm_link(self):
        t = requests.get(f"{BASE_URL}/move-out-cleaning", timeout=30).text
        m = re.search(r'<a[^>]*data-testid="mo-pm-link"[^>]*>', t)
        assert m and 'href="/landlord-turnover"' in m.group(0)

    def test_sitemap(self):
        t = requests.get(f"{BASE_URL}/sitemap.xml", timeout=30).text
        assert "<loc>https://hcobnetwork.com/landlord-turnover</loc>" in t

    def test_homepage_jsonld_offer(self):
        t = requests.get(f"{BASE_URL}/", timeout=30).text
        blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', t, re.S)
        found = False
        for b in blocks:
            data = json.loads(b)
            if "https://hcobnetwork.com/landlord-turnover" in json.dumps(data):
                found = True
        assert found
