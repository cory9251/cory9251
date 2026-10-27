"""Iteration 98 — /carpet-cleaning static page: SEO/schema/prices/images, junk-removal quote carpet branch, homepage link migration, site-wide nav/cross-links/sitemap."""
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
PAGE = "/carpet-cleaning"
STATIC_PAGES = [PAGE, "/cleaning", "/deep-cleaning", "/move-out-cleaning", "/hoarding-cleanup", "/fresh-start",
                "/junk-removal", "/basement-garage-cleanout", "/fresh-start/thanks", "/junk-removal/thanks"]
IMAGES = ["west-baltimore-basement-carpet-removal-before.webp", "west-baltimore-basement-carpet-removal-after.webp"]


def _cleanup(d):
    q = {"name": {"$regex": "^TEST_iter98"}}
    d.quote_requests.delete_many(q)
    d.junk_removal_requests.delete_many(q)
    d.leads.delete_many(q)
    d.va_leads.delete_many({"prospect_name": {"$regex": "^TEST_iter98"}})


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


# --- Page SEO / schema ---
class TestPageSEO:
    def test_route(self):
        r = requests.get(BASE_URL + PAGE, timeout=30)
        assert r.status_code == 200 and "text/html" in r.headers.get("content-type", "")

    def test_title_meta_canonical_headings(self, page_html):
        assert "<title>Carpet Cleaning Baltimore, MD | 3 Rooms $199 | HCOB</title>" in page_html
        assert '<link rel="canonical" href="https://hcobnetwork.com/carpet-cleaning" />' in page_html
        assert ('name="description" content="Carpet cleaning in Baltimore with published per-room prices. Pet and smoke odor, '
                'stairs, move-outs and rentals. Quote from photos, no walkthrough."') in page_html
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", page_html, re.S)
        assert len(h1) == 1 and _strip(h1[0]) == "Carpet Cleaning in Baltimore, MD"
        assert len(re.findall(r"<h2[\s>]", page_html)) == 11

    def test_no_placeholders_or_banned(self, page_html):
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", page_html, flags=re.S)
        assert "{" not in body and "}" not in body
        assert "[ADD" not in page_html and "[CONFIRM" not in page_html
        low = page_html.lower()
        assert "iicrc" not in low
        assert "new flooring" not in low

    def test_jsonld_graph(self, page_html):
        g = _graph(page_html)
        types = {n["@type"]: n for n in g}
        assert types["LocalBusiness"]["@id"] == "https://hcobnetwork.com/#localbusiness"
        s = types["Service"]
        assert s["serviceType"] == "Carpet cleaning"
        assert s["provider"] == {"@id": "https://hcobnetwork.com/#localbusiness"}
        assert len(s["areaServed"]) == 4
        assert len(s["offers"]) == 8
        assert [o["price"] for o in s["offers"]] == ["199", "149", "55", "50", "25", "45", "35", "25"]
        assert all(o["priceCurrency"] == "USD" for o in s["offers"])
        bc = [i["name"] for i in types["BreadcrumbList"]["itemListElement"]]
        assert bc == ["Home", "Cleaning", "Carpet Cleaning"]
        assert len(types["FAQPage"]["mainEntity"]) == 8
        assert "AggregateRating" not in page_html and '"Review"' not in page_html

    def test_visible_prices_match(self, page_html):
        t = re.search(r'data-testid="cc-price-table".*?</table>', page_html, re.S).group(0)
        assert re.findall(r'<td class="p">([^<]+)</td>', t) == ["$199", "$149", "$55", "$50", "$25", "$45"]
        a = re.search(r'data-testid="cc-addon-table".*?</table>', page_html, re.S).group(0)
        assert re.findall(r'<td class="p"[^>]*>([^<]+)</td>', a) == ["$35", "Quoted from photos", "$25", "Quoted from photos"]

    def test_hidden_service_field(self, page_html):
        m = re.search(r'<input[^>]*data-testid="cc-service-field"[^>]*>', page_html)
        assert m and 'value="Carpet cleaning"' in m.group(0)

    @pytest.mark.parametrize("img", IMAGES)
    def test_images(self, img, page_html):
        r = requests.get(f"{BASE_URL}{PAGE}/img/{img}", timeout=30)
        assert r.status_code == 200 and r.headers.get("content-type", "").startswith("image/webp")
        assert r.content[:4] == b"RIFF" and r.content[8:12] == b"WEBP"
        tag = re.search(r'<img[^>]*%s[^>]*>' % re.escape(img), page_html).group(0)
        for a in ("width=", "height=", "alt=", 'loading="lazy"'):
            assert a in tag, (img, a)

    @pytest.mark.parametrize("path", ["/deep-cleaning", "/move-out-cleaning", "/junk-removal", "/fresh-start",
                                      "/landlord-turnover", "/service-area", "/cleaning"])
    def test_internal_links(self, path, page_html):
        assert f'href="{path}' in page_html
        assert requests.get(BASE_URL + path, timeout=30).status_code == 200


# --- Junk removal quote API carpet branch ---
class TestQuoteAPI:
    def _post(self, name, **extra):
        p = {"name": name, "phone": "4105550198", "location": "21207", "items": ["other"], "volume": "not_sure",
             "timeline": "flexible", "sms_consent": True, "website": ""}
        p.update(extra)
        return requests.post(f"{BASE_URL}/api/junk-removal/quote", json=p, timeout=30)

    def test_carpet_no_scope(self, db):
        r = self._post("TEST_iter98 NoScope", service_tag="Carpet cleaning")
        assert r.status_code == 200, r.text
        qr = db.quote_requests.find_one({"name": "TEST_iter98 NoScope"})
        assert qr["service"] == "CARPET CLEANING — scope from photos"
        assert "Carpet scope:" in qr["message"] and "Roughly how much" not in qr["message"]
        jr = db.junk_removal_requests.find_one({"name": "TEST_iter98 NoScope"})
        assert jr["service_tag"] == "CARPET CLEANING" and jr["carpet"]["pets_odor"] is False
        _cleanup(db)

    def test_rooms_out_of_range_422(self):
        assert self._post("TEST_iter98 Big", service_tag="Carpet cleaning", rooms=60).status_code == 422

    def test_regression_no_tag(self, db):
        assert self._post("TEST_iter98 Junk", items=["furniture"], volume="few_items").status_code == 200
        qr = db.quote_requests.find_one({"name": "TEST_iter98 Junk"})
        assert qr["service"].startswith("JUNK REMOVAL — ")
        assert "Roughly how much" in qr["message"] and "Carpet scope" not in qr["message"]
        assert db.junk_removal_requests.find_one({"name": "TEST_iter98 Junk"})["carpet"] is None
        _cleanup(db)


# --- Homepage / nav / links / sitemap ---
class TestSiteLinks:
    def test_homepage_api_card(self):
        d = requests.get(f"{BASE_URL}/api/site/homepage", timeout=30).json()
        txt = json.dumps(d)
        cards = []

        def walk(o):
            if isinstance(o, dict):
                if o.get("slug") == "carpet-cleaning" and "desc" in o:  # service cards (not label chips)
                    cards.append(o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(d)
        assert cards, txt[:500]
        assert all(c.get("href") == "/carpet-cleaning" for c in cards), cards

    @pytest.mark.parametrize("path", STATIC_PAGES)
    def test_static_nav_order(self, path):
        r = requests.get(BASE_URL + path, timeout=30)
        assert r.status_code == 200
        ids = re.findall(r'data-testid="site-nav-link-([a-z-]+)"', r.text)
        assert ids.count("carpet-cleaning") == 1, (path, ids)
        assert ids[ids.index("deep-cleaning") + 1] == "carpet-cleaning", (path, ids)

    @pytest.mark.parametrize("path,tid", [("/fresh-start", "fs-carpet-link"), ("/move-out-cleaning", "mo-carpet-link"),
                                          ("/hoarding-cleanup", "hc-carpet-link"), ("/basement-garage-cleanout", "bg-carpet-link")])
    def test_cross_links(self, path, tid):
        t = requests.get(BASE_URL + path, timeout=30).text
        m = re.search(r'<a[^>]*data-testid="%s"[^>]*>' % tid, t)
        assert m and 'href="/carpet-cleaning"' in m.group(0), tid
        title = re.search(r"<title>(.*?)</title>", t, re.S).group(1).lower()
        h1 = _strip(re.search(r"<h1[^>]*>(.*?)</h1>", t, re.S).group(1)).lower()
        assert "carpet cleaning" not in title and "carpet cleaning" not in h1

    def test_sitemap(self):
        assert "https://hcobnetwork.com/carpet-cleaning" in requests.get(f"{BASE_URL}/sitemap.xml", timeout=30).text

    def test_homepage_jsonld_offer(self):
        t = requests.get(f"{BASE_URL}/", timeout=30).text
        assert '"url":"https://hcobnetwork.com/carpet-cleaning"' in t.replace(" ", "")
