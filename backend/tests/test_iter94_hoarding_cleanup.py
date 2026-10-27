"""Iteration 94 — /hoarding-cleanup static page, service_tag on fresh-start estimate, nav/sitemap/homepage link updates."""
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


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    yield d
    d.quote_requests.delete_many({"name": {"$regex": "^TEST_iter94"}})
    d.fresh_start_requests.delete_many({"name": {"$regex": "^TEST_iter94"}})
    try:
        d.va_leads.delete_many({"name": {"$regex": "^TEST_iter94"}})
    except Exception:
        pass
    c.close()


@pytest.fixture(scope="module")
def page_html():
    r = requests.get(f"{BASE_URL}/hoarding-cleanup", timeout=30, allow_redirects=True)
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    return r.text


def _graph(html):
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    nodes = []
    for b in blocks:
        j = json.loads(b)
        nodes += j.get("@graph", [j])
    return nodes


# --- Static page SEO ---
class TestHoardingPage:
    def test_title_canonical_h1(self, page_html):
        assert "<title>Hoarding Cleanup in Baltimore, MD | Judgment-Free | HCOB</title>" in page_html
        assert 'rel="canonical" href="https://hcobnetwork.com/hoarding-cleanup"' in page_html
        h1s = re.findall(r"<h1[^>]*>(.*?)</h1>", page_html, re.S)
        assert len(h1s) == 1 and h1s[0].strip() == "Hoarding Cleanup in Baltimore, MD"

    def test_jsonld(self, page_html):
        nodes = _graph(page_html)
        types = [n.get("@type") for n in nodes]
        assert "Service" in types and "BreadcrumbList" in types and "FAQPage" in types
        assert "AggregateRating" not in page_html and '"Review"' not in page_html
        svc = next(n for n in nodes if n.get("@type") == "Service")
        assert svc["serviceType"] == "Hoarding cleanup"
        assert svc["provider"]["@id"] == "https://hcobnetwork.com/#localbusiness"
        offers = svc.get("offers") or svc.get("hasOfferCatalog", {}).get("itemListElement")
        prices = []
        for o in offers:
            p = o.get("price") or o.get("priceSpecification", {}).get("price")
            prices.append(str(p))
            cur = o.get("priceCurrency") or o.get("priceSpecification", {}).get("priceCurrency")
            assert cur == "USD"
        assert [float(p) for p in prices] == [125, 225, 375, 525, 695]

    def test_price_table(self, page_html):
        m = re.search(r'data-testid="hc-price-table".*?</table>', page_html, re.S)
        assert m
        for p in ["$125", "$225", "$375", "$525", "$695"]:
            assert p in m.group(0)

    @pytest.mark.parametrize("which", ["before", "after"])
    def test_images(self, page_html, which):
        path = f"/hoarding-cleanup/img/west-baltimore-basement-hoarding-cleanup-{which}.webp"
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/webp")
        tag = re.search(r"<img[^>]*" + re.escape(path) + r"[^>]*>", page_html).group(0)
        assert "width=" in tag and "height=" in tag and 'loading="lazy"' in tag

    def test_hidden_service_field(self, page_html):
        assert re.search(r'id="f-service" value="Hoarding cleanup" data-testid="hc-service-field"', page_html)


# --- Estimate API with service_tag ---
class TestEstimate:
    def test_with_service_tag(self, db):
        r = requests.post(f"{BASE_URL}/api/fresh-start/estimate", json={
            "name": "TEST_iter94 Hoard", "phone": "4105550194", "service_tag": "Hoarding cleanup"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] and d["request_id"] and d["upload_token"]
        fs = db.fresh_start_requests.find_one({"request_id": d["request_id"]})
        assert fs["service_tag"] == "Hoarding cleanup"
        qr = db.quote_requests.find_one({"quote_id": fs["quote_request_id"]})
        assert qr["service"].startswith("HOARDING CLEANUP — ")

    def test_without_service_tag(self, db):
        r = requests.post(f"{BASE_URL}/api/fresh-start/estimate", json={
            "name": "TEST_iter94 Plain", "phone": "4105550195"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        fs = db.fresh_start_requests.find_one({"request_id": d["request_id"]})
        assert fs["service_tag"] is None
        qr = db.quote_requests.find_one({"quote_id": fs["quote_request_id"]})
        assert qr["service"].startswith("FRESH START — ")

    def test_service_tag_too_long(self):
        r = requests.post(f"{BASE_URL}/api/fresh-start/estimate", json={
            "name": "TEST_iter94 Long", "phone": "4105550196", "service_tag": "x" * 61}, timeout=30)
        assert r.status_code == 422


# --- Track ---
class TestTrack:
    def test_track_with_page(self):
        r = requests.post(f"{BASE_URL}/api/fresh-start/track", json={"event": "page_view", "page": "hoarding_cleanup"}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True

    def test_track_without_page(self):
        r = requests.post(f"{BASE_URL}/api/fresh-start/track", json={"event": "page_view"}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True

    def test_track_bad_event(self):
        r = requests.post(f"{BASE_URL}/api/fresh-start/track", json={"event": "nope"}, timeout=30)
        assert r.status_code == 400


# --- Homepage config / fresh-start / sitemap / nav ---
class TestSiteWide:
    def test_homepage_declutter_href(self):
        r = requests.get(f"{BASE_URL}/api/site/homepage", timeout=30)
        assert r.status_code == 200
        card = next(c for c in r.json()["core_services"] if c["slug"] == "declutter")
        assert card["href"] == "/hoarding-cleanup"

    def test_fresh_start_title_and_faq(self):
        html = requests.get(f"{BASE_URL}/fresh-start/", timeout=30).text
        assert "<title>Whole-House Cleanouts in Baltimore | Fresh Start | HCOB</title>" in html
        m = re.search(r'<a[^>]*data-testid="faq-hoarding-link"[^>]*>', html) or re.search(r'<a[^>]*href="/hoarding-cleanup"[^>]*data-testid="faq-hoarding-link"', html)
        assert m and "/hoarding-cleanup" in m.group(0)

    def test_sitemap(self):
        r = requests.get(f"{BASE_URL}/sitemap.xml", timeout=30)
        assert r.status_code == 200
        assert "<loc>https://hcobnetwork.com/hoarding-cleanup</loc>" in r.text

    @pytest.mark.parametrize("path", ["/hoarding-cleanup/", "/fresh-start/", "/junk-removal/", "/cleaning/",
                                      "/deep-cleaning/", "/fresh-start/thanks/", "/junk-removal/thanks/"])
    def test_static_nav_order(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        if r.status_code == 404:
            pytest.skip(f"{path} not found")
        html = r.text
        testids = re.findall(r'data-testid="(site-nav-link-[a-z0-9-]+)"', html)
        assert "site-nav-link-hoarding-cleanup" in testids, f"{path}: {testids}"
        i = testids.index("site-nav-link-fresh-start")
        assert testids[i + 1] == "site-nav-link-hoarding-cleanup"
        assert re.search(r'data-testid="site-nav-link-hoarding-cleanup"[^>]*>\s*Hoarding Cleanup', html) or \
            re.search(r'href="/hoarding-cleanup"[^>]*data-testid="site-nav-link-hoarding-cleanup"[^>]*>\s*Hoarding Cleanup', html)
