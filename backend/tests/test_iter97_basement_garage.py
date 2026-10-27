"""Iteration 97 — /basement-garage-cleanout static page: SEO/schema/images, junk-removal quote service_tag mapping, track page, site-wide nav/sitemap."""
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
PAGE = "/basement-garage-cleanout"
STATIC_PAGES = ["/junk-removal", "/cleaning", "/deep-cleaning", "/move-out-cleaning", "/hoarding-cleanup",
                "/fresh-start", PAGE, "/fresh-start/thanks", "/junk-removal/thanks"]
IMAGES = ["west-baltimore-basement-cleanout-before.webp", "west-baltimore-basement-cleanout-after.webp"]


def _cleanup(d):
    q = {"name": {"$regex": "^TEST_iter97"}}
    d.quote_requests.delete_many(q)
    d.junk_removal_requests.delete_many(q)
    d.leads.delete_many(q)
    d.va_leads.delete_many({"prospect_name": {"$regex": "^TEST_iter97"}})


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    _cleanup(d)
    yield d
    _cleanup(d)
    c.close()


@pytest.fixture(scope="module")
def page_html():
    r = requests.get(BASE_URL + PAGE, timeout=30)
    assert r.status_code == 200
    return r.text


def _graph(html):
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)
    assert len(blocks) == 1
    return json.loads(blocks[0])["@graph"]


# --- Page SEO / schema ---
class TestPageSEO:
    def test_route_redirect_and_html(self):
        r = requests.get(BASE_URL + PAGE, timeout=30, allow_redirects=False)
        assert r.status_code in (200, 301, 302, 308)
        r2 = requests.get(BASE_URL + PAGE, timeout=30)
        assert r2.status_code == 200 and "text/html" in r2.headers.get("content-type", "")

    def test_title_meta_canonical_headings(self, page_html):
        assert "<title>Basement &amp; Garage Cleanouts Baltimore, MD | From $125 | HCOB</title>" in page_html \
            or "<title>Basement & Garage Cleanouts Baltimore, MD | From $125 | HCOB</title>" in page_html
        assert '<link rel="canonical" href="https://hcobnetwork.com/basement-garage-cleanout" />' in page_html
        assert 'name="description" content="Basement, garage, attic and shed cleanouts in Baltimore.' in page_html
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", page_html, re.S)
        assert len(h1) == 1
        assert re.sub(r"<[^>]+>", "", h1[0]).replace("&amp;", "&").strip() == "Basement & Garage Cleanouts in Baltimore, MD"
        assert len(re.findall(r"<h2[\s>]", page_html)) == 11

    def test_jsonld_graph(self, page_html):
        g = _graph(page_html)
        types = {n["@type"]: n for n in g}
        assert types["LocalBusiness"]["@id"] == "https://hcobnetwork.com/#localbusiness"
        s = types["Service"]
        assert s["serviceType"] == "Basement and garage cleanout"
        assert s["provider"] == {"@id": "https://hcobnetwork.com/#localbusiness"}
        assert len(s["areaServed"]) == 4
        prices = [o.get("price") for o in s["offers"] if "price" in o]
        assert prices == ["125", "225", "375", "525", "695"]
        shed = [o for o in s["offers"] if "Shed" in o["name"]][0]
        assert shed["priceSpecification"]["minPrice"] == "400"
        labor = [o for o in s["offers"] if "Labor" in o["name"]][0]
        assert labor["priceSpecification"]["@type"] == "UnitPriceSpecification"
        assert labor["priceSpecification"]["price"] == "150" and labor["priceSpecification"]["unitText"] == "HOUR"
        bc = [i["name"] for i in types["BreadcrumbList"]["itemListElement"]]
        assert bc == ["Home", "Junk Removal", "Basement & Garage Cleanouts"]
        assert len(types["FAQPage"]["mainEntity"]) == 8
        assert "AggregateRating" not in page_html and '"Review"' not in page_html

    def test_visible_prices_match(self, page_html):
        m = re.search(r'data-testid="bg-price-table".*?</table>', page_html, re.S)
        assert m
        txt = m.group(0)
        for p in ("$125", "$225", "$375", "$525", "$695"):
            assert p in txt, p
        m2 = re.search(r'data-testid="bg-other-prices".*?</div>\s*</div>\s*</div>\s*<p', page_html, re.S)
        assert m2
        t2 = m2.group(0)
        assert t2.count("From $400") >= 2 and "$150/hr" in t2

    def test_hidden_service_field(self, page_html):
        m = re.search(r'<input[^>]*id="f-service"[^>]*>', page_html)
        assert m and 'value="Basement / garage cleanout"' in m.group(0) and 'data-testid="bg-service-field"' in m.group(0)

    @pytest.mark.parametrize("img", IMAGES)
    def test_images(self, img, page_html):
        r = requests.get(f"{BASE_URL}{PAGE}/img/{img}", timeout=30)
        assert r.status_code == 200 and r.headers.get("content-type", "").startswith("image/webp")
        assert r.content[:4] == b"RIFF" and r.content[8:12] == b"WEBP"
        tag = re.search(r'<img[^>]*%s[^>]*>' % re.escape(img), page_html)
        assert tag, img
        for a in ("width=", "height=", "alt=", 'loading="lazy"'):
            assert a in tag.group(0), (img, a)

    @pytest.mark.parametrize("path", ["/junk-removal", "/deep-cleaning", "/fresh-start", "/landlord-turnover", "/service-area"])
    def test_internal_links(self, path, page_html):
        assert f'href="{path}' in page_html
        assert requests.get(BASE_URL + path, timeout=30).status_code == 200


# --- Junk removal quote API service_tag mapping ---
class TestQuoteAPI:
    def _post(self, name, tag="__omit__"):
        p = {"name": name, "phone": "4105550197", "location": "21207", "items": ["garage_basement_attic"],
             "volume": "half_truck", "timeline": "flexible", "sms_consent": True, "website": ""}
        if tag != "__omit__":
            p["service_tag"] = tag
        return requests.post(f"{BASE_URL}/api/junk-removal/quote", json=p, timeout=30)

    def test_basement_tag(self, db):
        r = self._post("TEST_iter97 Basement", "BASEMENT / Garage Cleanout")
        assert r.status_code == 200, r.text
        assert r.json()["request_id"]
        qr = db.quote_requests.find_one({"name": "TEST_iter97 Basement"})
        assert qr["service"].startswith("BASEMENT / GARAGE CLEANOUT — Garage, basement or attic")
        assert qr["source"] == "junk_removal"
        jr = db.junk_removal_requests.find_one({"name": "TEST_iter97 Basement"})
        assert jr["service_tag"] == "BASEMENT / GARAGE CLEANOUT"

    def test_random_and_omitted_tag_fallback(self, db):
        assert self._post("TEST_iter97 Random", "random").status_code == 200
        assert self._post("TEST_iter97 Omit").status_code == 200
        for n in ("TEST_iter97 Random", "TEST_iter97 Omit"):
            assert db.quote_requests.find_one({"name": n})["service"].startswith("JUNK REMOVAL — ")
        _cleanup(db)

    def test_no_consent_400(self):
        r = requests.post(f"{BASE_URL}/api/junk-removal/quote", json={"name": "TEST_iter97 X", "phone": "4105550197",
                          "location": "21207", "sms_consent": False, "service_tag": "Basement / garage cleanout"}, timeout=30)
        assert r.status_code == 400

    def test_track(self):
        r = requests.post(f"{BASE_URL}/api/junk-removal/track", json={"event": "page_view", "page": "basement_garage_cleanout"}, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert requests.post(f"{BASE_URL}/api/junk-removal/track", json={"event": "bogus"}, timeout=30).status_code == 400


# --- Site-wide nav / links / sitemap ---
class TestSiteLinks:
    @pytest.mark.parametrize("path", STATIC_PAGES)
    def test_static_nav_order(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200
        ids = re.findall(r'data-testid="site-nav-link-([a-z-]+)"', r.text)
        assert ids.count("basement-garage-cleanout") == 1, (path, ids)
        assert ids[ids.index("junk-removal") + 1] == "basement-garage-cleanout", (path, ids)

    def test_junk_removal_links(self):
        t = requests.get(f"{BASE_URL}/junk-removal", timeout=30).text
        for tid in ("jr-garage-cleanouts-link", "jr-basement-cleanouts-link", "jr-tier-basement-link"):
            m = re.search(r'<a[^>]*data-testid="%s"[^>]*>' % tid, t)
            assert m and 'href="/basement-garage-cleanout"' in m.group(0), tid

    def test_sitemap(self):
        t = requests.get(f"{BASE_URL}/sitemap.xml", timeout=30).text
        assert "https://hcobnetwork.com/basement-garage-cleanout" in t

    def test_homepage_jsonld_offer(self):
        t = requests.get(f"{BASE_URL}/", timeout=30).text
        assert '"url":"https://hcobnetwork.com/basement-garage-cleanout"' in t.replace(" ", "")
