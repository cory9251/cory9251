"""Iteration 100 — /estate-cleanout static page: SEO/schema/prices/images, fresh-start estimate API estate tag, site-wide nav/cross-links/sitemap."""
import json
import os
import re

import pytest
import requests
from pymongo import MongoClient

from nav_expectations import assert_static_nav


def _env(path, key):
    for line in open(path):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')


BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _env("/app/frontend/.env", "REACT_APP_BACKEND_URL")).rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL") or _env("/app/backend/.env", "MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or _env("/app/backend/.env", "DB_NAME")
PAGE = "/estate-cleanout"
FUNNEL_PAGES = ["/junk-removal", "/fresh-start", "/cleaning", "/deep-cleaning", "/hoarding-cleanup",
                "/move-out-cleaning", "/basement-garage-cleanout", "/carpet-cleaning", PAGE]


def _cleanup(d):
    q = {"name": {"$regex": "^TEST_iter100"}}
    d.quote_requests.delete_many(q)
    d.fresh_start_requests.delete_many(q)
    d.leads.delete_many(q)
    d.va_leads.delete_many({"prospect_name": {"$regex": "^TEST_iter100"}})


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


def _strip(s):
    return re.sub(r"<[^>]+>", "", s).replace("&amp;", "&").strip()


# --- Page SEO / schema / prices / images ---
class TestPageSEO:
    def test_route(self):
        r = requests.get(BASE_URL + PAGE, timeout=30)
        assert r.status_code == 200 and "text/html" in r.headers.get("content-type", "")

    def test_title_canonical_headings(self, page_html):
        assert "<title>Estate Cleanout Baltimore, MD | Empty + Clean | HCOB</title>" in page_html
        assert '<link rel="canonical" href="https://hcobnetwork.com/estate-cleanout" />' in page_html
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", page_html, re.S)
        assert len(h1) == 1 and "Estate Cleanout in Baltimore, MD" in _strip(h1[0])
        n = len(re.findall(r"<h2[\s>]", page_html))
        assert 12 <= n <= 14, n

    def test_no_placeholders(self, page_html):
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", page_html, flags=re.S)
        body = re.sub(r"<[^>]+>", " ", body)
        assert "{" not in body and "[" not in body

    def test_jsonld_graph(self, page_html):
        g = _graph(page_html)
        types = {n["@type"]: n for n in g}
        assert types["LocalBusiness"]["@id"] == "https://hcobnetwork.com/#localbusiness"
        s = types["Service"]
        assert s["serviceType"] == "Estate cleanout"
        offers = s["offers"]
        assert len(offers) == 7
        assert [o.get("price") for o in offers[:5]] == ["125", "225", "375", "525", "695"]
        ps = offers[5]["priceSpecification"]
        assert ps["@type"] == "UnitPriceSpecification" and ps["price"] == "150" and ps["unitText"] == "HOUR"
        assert offers[6]["priceSpecification"]["minPrice"] == "200"
        bc = [i["name"] for i in types["BreadcrumbList"]["itemListElement"]]
        assert bc == ["Home", "Estate Cleanout"]
        assert len(types["FAQPage"]["mainEntity"]) == 9
        assert "AggregateRating" not in page_html and '"Review"' not in page_html

    def test_faq_visible_matches_schema(self, page_html):
        q = [x["name"] for x in {n["@type"]: n for n in _graph(page_html)}["FAQPage"]["mainEntity"]]
        vis = re.findall(r'data-testid="ec-faq-\d+"><summary>(.*?)</summary>', page_html)
        assert [_strip(v).replace("&#39;", "'") for v in vis] == q

    def test_visible_prices(self, page_html):
        t = re.search(r'data-testid="ec-load-table".*?</table>', page_html, re.S).group(0)
        assert re.findall(r'<td class="p">([^<]+)</td>', t) == ["$125", "$225", "$375", "$525", "$695"]
        ex = re.search(r'data-testid="ec-price-extras"[^>]*>(.*?)</p>', page_html, re.S).group(1)
        for p in ("$75", "$95", "$400", "$150/hr"):
            assert p in ex
        c = re.search(r'data-testid="ec-clean-table".*?</table>', page_html, re.S).group(0)
        assert re.findall(r'<td class="p">([^<]+)</td>', c) == ["$200", "$232", "$304", "$360", "$408"]
        assert "up to 3 rooms $199" in page_html

    def test_images(self, page_html):
        imgs = re.findall(r'<img[^>]*src="(/estate-cleanout/img/[^"]+)"[^>]*>', page_html)
        assert imgs
        for tag in re.findall(r'<img[^>]*src="/estate-cleanout/img/[^"]+"[^>]*>', page_html):
            for a in ("width=", "height=", "alt=", 'loading="lazy"'):
                assert a in tag, (tag, a)
            alt = re.search(r'alt="([^"]*)"', tag).group(1)
            assert not re.search(r"\d+\s+\w+\s+(st|ave|rd|street|avenue|road)\b", alt, re.I), alt
        for src in imgs:
            r = requests.get(BASE_URL + src, timeout=30)
            assert r.status_code == 200 and r.headers.get("content-type", "").startswith("image/webp"), src
            assert r.content[8:12] == b"WEBP"


# --- Estimate API (estate tag) ---
class TestEstimateAPI:
    def _post(self, name, **extra):
        p = {"name": name, "phone": "4105550100", "address": "21215", "services": ["junk_removal", "deep_cleaning"],
             "volume": "not_sure", "timeline": "flexible", "sms_consent": False, "website": "",
             "notes": "Role: Executor · Also wants: paint / small repairs", "service_tag": "Estate cleanout"}
        p.update(extra)
        return requests.post(f"{BASE_URL}/api/fresh-start/estimate", json=p, timeout=30)

    def test_estate_tag(self, db):
        r = self._post("TEST_iter100 Estate")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] and d["request_id"].startswith("fs_") and d["upload_token"]
        qr = db.quote_requests.find_one({"name": "TEST_iter100 Estate"})
        assert qr["service"] == "ESTATE CLEANOUT — Junk & Clutter Removal + Deep House Cleaning"
        assert qr["message"].startswith("ESTATE CLEANOUT estimate request")
        assert "paint / small repairs" in qr["message"]
        fs = db.fresh_start_requests.find_one({"name": "TEST_iter100 Estate"})
        assert fs["service_tag"] == "Estate cleanout"
        assert fs["services"] == ["junk_removal", "deep_cleaning"]
        _cleanup(db)

    def test_unknown_service_tolerated(self, db):
        """Public form is lenient by design: unknown service values are dropped and fall back to not_sure (200)."""
        r = self._post("TEST_iter100 Unknown", services=["bogus_service"])
        _cleanup(db)
        assert r.status_code == 200, f"got {r.status_code}"

    def test_missing_name_422(self):
        assert self._post("x").status_code == 422


# --- Site nav / cross-links / sitemap ---
class TestSiteLinks:
    @pytest.mark.parametrize("path", FUNNEL_PAGES)
    def test_static_nav(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200
        assert_static_nav(r.text, path)

    @pytest.mark.parametrize("path,tid", [("/fresh-start", "fs-estate-link"), ("/junk-removal", "jr-estate-link"),
                                          ("/hoarding-cleanup", "hc-estate-link")])
    def test_cross_links(self, path, tid):
        t = requests.get(BASE_URL + path, timeout=30).text
        m = re.search(r'<a[^>]*data-testid="%s"[^>]*>' % tid, t)
        assert m and 'href="/estate-cleanout"' in m.group(0), tid

    def test_fresh_start_title_clean(self):
        t = requests.get(BASE_URL + "/fresh-start", timeout=30).text
        title = re.search(r"<title>(.*?)</title>", t, re.S).group(1).lower()
        for w in ("estate", "deceased", "probate"):
            assert w not in title

    def test_sitemap(self):
        assert "https://hcobnetwork.com/estate-cleanout" in requests.get(f"{BASE_URL}/sitemap.xml", timeout=30).text

    def test_thanks_estate_backlink(self):
        t = requests.get(f"{BASE_URL}/fresh-start/thanks/", timeout=30).text
        assert 'svc") === "estate"' in t and "/estate-cleanout/" in t and "Back to Estate Cleanouts" in t
