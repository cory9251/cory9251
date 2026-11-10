# Whole House Cleanout (iteration 104): public config/zip/track/quote/uploads, static HTML, admin config + restore, same-day upload regression
import io
import os
import re
import json
import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/whole-house"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}


def _jpg():
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 100, 50)).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("session_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def _cfg_to_put(cfg):
    keys = ["price_rows", "travel_rate", "travel_free_miles", "travel_basis", "deposit_pct", "card_fee", "quote_turnaround",
            "lead_time_text", "donation_partner", "jobs", "owner_photo_url", "reviews", "rating_text", "gbp_url"]
    out = {k: cfg[k] for k in keys}
    out["core_zips"] = "\n".join(f"{z} {t}" for z, t in cfg["core_zips"].items())
    return out


# ── Static page ──────────────────────────────────────────────────────────────
class TestStatic:
    def test_page_html(self):
        r = requests.get(f"{BASE_URL}/whole-house-cleanout/", timeout=20)
        assert r.status_code == 200
        h = r.text
        assert len(re.findall(r"<h1[\s>]", h)) == 1 and "Whole House Cleanout in Baltimore" in h
        title = re.search(r"<title>(.*?)</title>", h).group(1).replace("&amp;", "&")
        assert len(title) <= 60
        desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1).replace("&amp;", "&")
        assert len(desc) <= 155
        for s in ["$550", "$1,050", "$1,250", "$2,250", "$2,650+", "50% deposit", "3.5% + $0.30", "$4 per mile"]:
            assert s in h, s
        low = h.lower()
        for bad in ["licensed", "bonded", "insured", "mhic", "24/7", "24 hours"]:
            assert bad not in low, bad
        assert "AggregateRating" not in h and '"Review"' not in h
        assert "capture" not in re.search(r'<input[^>]*id="f-files"[^>]*>', h).group(0)
        for p in ["/estate-cleanout", "/hoarding-cleanup", "/landlord-turnover", "/fresh-start"]:
            assert f'href="{p}"' in h
        assert 'data-testid="whc-reviews"' not in h
        assert 'data-testid="whc-job-1"' in h

    def test_ld_offer_matches(self):
        h = requests.get(f"{BASE_URL}/whole-house-cleanout/", timeout=20).text
        ld = json.loads(re.search(r'<script type="application/ld\+json" id="ld-main">(.*?)</script>', h, re.S).group(1).replace("<\\/", "</"))
        svc = [g for g in ld["@graph"] if g.get("@type") == "Service"][0]
        assert svc["offers"]["lowPrice"] == 550

    def test_fresh_start_title_and_sitemap(self):
        h = requests.get(f"{BASE_URL}/fresh-start/", timeout=20).text
        assert "<title>Fresh Start Cleanout &amp; Deep Clean Baltimore | HCOB</title>" in h
        sm = requests.get(f"{BASE_URL}/sitemap.xml", timeout=20).text
        assert "https://hcobnetwork.com/whole-house-cleanout" in sm


# ── Public API ───────────────────────────────────────────────────────────────
class TestPublic:
    def test_config(self):
        r = requests.get(f"{API}/config", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "$550" in d["regions"]["pricing"] and d["travel_rate"] == 4
        assert d["quote_turnaround"] == "the same day"
        assert d["regions"]["faq_donate"] == ""
        assert "21207" in d["core_zips"]

    @pytest.mark.parametrize("z,b", [("21207", "core"), ("21740", "travel"), ("19103", "outside")])
    def test_zip(self, z, b):
        r = requests.post(f"{API}/zip", json={"zip": z}, timeout=20)
        assert r.status_code == 200 and r.json()["bucket"] == b
        if b == "core":
            assert r.json()["town"] == "Gwynn Oak"

    def test_zip_bad(self):
        assert requests.post(f"{API}/zip", json={"zip": "12a"}, timeout=20).status_code == 422

    @pytest.mark.parametrize("ev", ["click_call", "click_out", "scroll_pricing", "zip_result", "faq_open"])
    def test_track_ok(self, ev):
        r = requests.post(f"{API}/track", json={"event": ev, "meta": "TEST_whc"}, timeout=20)
        assert r.status_code == 200 and r.json()["ok"] is True

    def test_track_unknown(self):
        assert requests.post(f"{API}/track", json={"event": "evil"}, timeout=20).status_code == 400

    def test_quote_validation(self):
        base = {"zip": "19103", "property_type": "rowhome", "bedrooms": 3, "fullness": "normal", "areas": ["main"],
                "deadline": "flexible", "first_name": "TEST_whc", "phone": "4105550100", "sms_consent": True}
        r = requests.post(f"{API}/quote", json=base, timeout=20)
        assert r.status_code == 400 and "Maryland" in r.json()["detail"]
        r = requests.post(f"{API}/quote", json={**base, "zip": "21207", "sms_consent": False}, timeout=20)
        assert r.status_code == 400
        r = requests.post(f"{API}/quote", json={**base, "zip": "21207", "areas": []}, timeout=20)
        assert r.status_code == 400

    def test_quote_and_upload(self, admin):
        p = {"zip": "21207", "property_type": "rowhome", "bedrooms": 3, "fullness": "normal", "areas": ["main", "basement"],
             "hazards": ["none"], "deadline": "flexible", "first_name": "TEST_whc_api", "phone": "4105550100",
             "email": "test_whc@example.com", "role": "self", "sms_consent": True}
        r = requests.post(f"{API}/quote", json=p, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["request_id"].startswith("whc_") and d["upload_token"]
        jpg = _jpg()
        i = requests.post(f"{API}/quote/{d['request_id']}/upload/init",
                          json={"token": d["upload_token"], "filename": "t.jpg", "size": len(jpg), "content_type": "image/jpeg"}, timeout=20)
        assert i.status_code == 200, i.text
        up = i.json()["upload_id"]
        c = requests.post(f"{API}/quote/{d['request_id']}/upload/{up}/chunk?index=0",
                          data={"token": d["upload_token"]}, files={"chunk": ("part", jpg)}, timeout=30)
        assert c.status_code == 200, c.text
        f = requests.post(f"{API}/quote/{d['request_id']}/upload/{up}/complete", json={"token": d["upload_token"], "total_chunks": 1}, timeout=60)
        assert f.status_code == 200 and f.json().get("ok"), f.text
        ov = admin.get(f"{API}/admin/overview", timeout=20).json()
        rec = [x for x in ov["recent"] if x["request_id"] == d["request_id"]][0]
        assert len(rec["files"]) == 1 and "upload_token" not in rec

    def test_bad_upload_token(self):
        r = requests.post(f"{API}/quote/whc_nope/upload/init", json={"token": "x", "filename": "a.jpg", "size": 10}, timeout=20)
        assert r.status_code in (403, 404)


# ── Admin ────────────────────────────────────────────────────────────────────
class TestAdmin:
    def test_requires_auth(self):
        assert requests.get(f"{API}/admin/overview", timeout=20).status_code in (401, 403)

    def test_edit_and_restore(self, admin):
        orig = admin.get(f"{API}/admin/overview", timeout=20).json()["config"]
        put = _cfg_to_put(orig)
        try:
            m = json.loads(json.dumps(put))
            m["price_rows"][0]["low"] = 600
            m["travel_basis"] = "each way"
            m["donation_partner"] = "TEST_whc Habitat ReStore"
            m["core_zips"] += "\n21740 Hagerstown"
            r = admin.put(f"{API}/admin/config", json=m, timeout=30)
            assert r.status_code == 200, r.text
            c = requests.get(f"{API}/config", timeout=20).json()
            assert "$600" in c["regions"]["pricing"]
            assert "each way" in c["regions"]["travel"]
            assert "TEST_whc Habitat ReStore" in c["regions"]["faq_donate"]
            assert requests.post(f"{API}/zip", json={"zip": "21740"}, timeout=20).json()["bucket"] == "core"
            h = requests.get(f"{BASE_URL}/whole-house-cleanout/", timeout=20).text
            assert "$600" in h and 'data-testid="whc-faq-donate"' in h  # baked
            # publishing a job without consent -> error
            bad = json.loads(json.dumps(put))
            bad["jobs"].append({"neighborhood": "TEST_whc job", "before_url": "/a.webp", "after_url": "/b.webp", "published": True, "consent": False})
            r2 = admin.put(f"{API}/admin/config", json=bad, timeout=30)
            assert r2.status_code == 422 and "consent" in r2.json()["detail"]
            # unpublish seeded job -> section gone
            un = json.loads(json.dumps(put))
            un["jobs"][0]["published"] = False
            assert admin.put(f"{API}/admin/config", json=un, timeout=30).status_code == 200
            assert requests.get(f"{API}/config", timeout=20).json()["regions"]["jobs"] == ""
        finally:
            r = admin.put(f"{API}/admin/config", json=put, timeout=30)
            assert r.status_code == 200
        c = requests.get(f"{API}/config", timeout=20).json()
        assert "$550" in c["regions"]["pricing"] and "measured one-way from our base on Windsor Mill Rd" in c["regions"]["travel"]
        assert c["regions"]["faq_donate"] == "" and "21740" not in c["core_zips"] and c["regions"]["jobs"]


# ── Regression: same-day uploads via shared register_chunked_uploads ─────────
class TestSameDayRegression:
    def test_same_day_quote_upload(self):
        S = f"{BASE_URL}/api/same-day"
        p = {"service": "deep", "deadline": "tomorrow", "zip": "21207", "property_type": "apartment", "bedrooms": 1, "bathrooms": 1,
             "condition": "light", "address_later": True, "first_name": "TEST_whc_sameday", "phone": "4105550101", "sms_consent": True}
        r = requests.post(f"{S}/quote", json=p, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        jpg = _jpg()
        i = requests.post(f"{S}/quote/{d['request_id']}/upload/init", json={"token": d["upload_token"], "filename": "t.jpg", "size": len(jpg), "content_type": "image/jpeg"}, timeout=20)
        assert i.status_code == 200, i.text
        up = i.json()["upload_id"]
        c = requests.post(f"{S}/quote/{d['request_id']}/upload/{up}/chunk?index=0", data={"token": d["upload_token"]}, files={"chunk": ("part", jpg)}, timeout=30)
        assert c.status_code == 200
        f = requests.post(f"{S}/quote/{d['request_id']}/upload/{up}/complete", json={"token": d["upload_token"], "total_chunks": 1}, timeout=60)
        assert f.status_code == 200 and f.json().get("ok"), f.text
