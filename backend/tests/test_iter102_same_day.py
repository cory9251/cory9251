"""Iteration 102 — /same-day-cleaning: static page/SEO/schema/nav, 3-tier ZIP, quote API (SAME-DAY high-priority lead),
chunked photo+video upload, admin config (availability presets, tiers, premium, fee, guarantee, reviews), inbound links."""
import glob
import io
import json
import os
import re

import pytest
import requests
from PIL import Image
from pymongo import MongoClient

from nav_expectations import assert_static_nav


def _env(path, key):
    for line in open(path):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')


BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _env("/app/frontend/.env", "REACT_APP_BACKEND_URL")).rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL") or _env("/app/backend/.env", "MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or _env("/app/backend/.env", "DB_NAME")
API = f"{BASE_URL}/api/same-day"
NAME = "TEST_iter102"


def _creds():
    txt = open("/app/memory/test_credentials.md").read()
    m = re.search(r"Email: `([^`]+)`\s*\n- Password: `([^`]+)`", txt)
    return m.group(1), m.group(2)


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    yield d
    d.quote_requests.delete_many({"name": NAME})
    d.same_day_requests.delete_many({"first_name": NAME})
    d.va_leads.delete_many({"prospect_name": NAME})
    d.same_day_uploads.delete_many({})
    d.same_day_chunks.delete_many({})


@pytest.fixture(scope="module")
def page():
    r = requests.get(f"{BASE_URL}/same-day-cleaning/", timeout=30)
    assert r.status_code == 200
    return r.text


@pytest.fixture(scope="module")
def admin():
    email, pw = _creds()
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return s


# ── Static page ───────────────────────────────────────────────────────────────

def test_seo_head(page):
    assert "<title>Same-Day & Emergency Cleaning in Baltimore | HCOB</title>" in page or "<title>Same-Day &amp; Emergency Cleaning in Baltimore | HCOB</title>" in page
    assert 'name="description" content="Need it clean today? Send photos, get an exact quote fast. Same-day crews across Baltimore County & City. Request by noon. Call (410) 870-9347."' in page
    assert 'rel="canonical" href="https://hcobnetwork.com/same-day-cleaning"' in page
    assert 'property="og:title" content="Same-Day Cleaning in Baltimore — Request by Noon"' in page
    assert 'property="og:site_name" content="HCOB Property Services"' in page
    assert "same day cleaning Baltimore" in page  # keywords
    assert page.count("<h1") == 1 and page.count("<h2") == 10


def test_schema_no_prices_no_ratings(page):
    ld = json.loads(re.search(r'<script type="application/ld\+json" id="ld-main">(.*?)</script>', page, flags=re.S).group(1))
    types = [t["@type"] for t in ld["@graph"]]
    assert ["LocalBusiness", "HomeAndConstructionBusiness"] in types
    svc = next(t for t in ld["@graph"] if t["@type"] == "Service")
    assert svc["serviceType"] == "Same-day cleaning" and "offers" not in svc
    assert any(t["@type"] == "BreadcrumbList" for t in ld["@graph"])
    blob = json.dumps(ld)
    assert "AggregateRating" not in blob and '"Review"' not in blob
    lb = next(t for t in ld["@graph"] if "LocalBusiness" in t["@type"])
    assert lb["name"] == "HCOB Property Services"


def test_required_copy_and_constraints(page):
    low = page.lower()
    for banned in ["licensed", "bonded", "insured", "#1 rated", "best in baltimore", "24/7"]:
        assert banned not in low, banned
    assert "Request by Noon, Cleaned Today" in page
    assert "Today: same-day crews open in Baltimore County" in page
    assert "Local crew based on Windsor Mill Rd" in page
    assert "We can't pass an inspection for you" in page
    assert "flat <span id=\"fee-amt\">$50</span> same-day dispatch fee" in page
    assert "priority premium" in page and "Three Steps. No Walkthrough." in page
    assert "Request by 12 PM for same-day in our core area." in page
    assert "Put Us On Your Emergency List" in page
    assert "Your landlord decides deductions" in page
    assert page.count("<details data-testid=\"sd-faq-") == 8
    assert "capture=" not in page  # no camera-forcing attribute
    assert 'accept="image/*,video/*,.heic,.heif,.mov,.mp4" multiple' in page
    assert "scroll-padding-bottom" in page
    for href in ["/move-out-cleaning", "/deep-cleaning", "/junk-removal", "/fresh-start", "/hoarding-cleanup", "/property-managers", "/service-area", "/landlord-turnover", "/cleaning"]:
        assert f'href="{href}"' in page, href
    assert 'href="/sms-terms.html"' in page
    assert '<section id="reviews" class="hide"' in page  # hidden until real reviews configured


def test_form_fields_labelled_and_typed(page):
    for i in ["f-zip", "f-first", "f-phone", "f-email", "f-address", "f-notes", "f-files", "f-consent", "f-date", "f-time"]:
        assert f'<label class="fld" for="{i}"' in page or f'<label for="{i}"' in page, i
    assert 'inputmode="numeric" autocomplete="postal-code"' in page
    assert 'autocomplete="given-name"' in page and 'autocomplete="tel" inputmode="tel"' in page and 'autocomplete="street-address"' in page
    assert 'id="dl-today" value="today" checked' in page
    assert 'role="alert"' in page and 'aria-live="polite"' in page
    assert 'id="f-website" name="website" style="display:none"' in page


def test_nav_everywhere_and_inbound_links(page):
    assert_static_nav(page, "/same-day-cleaning")
    for p in glob.glob("/app/frontend/public/*/index.html") + glob.glob("/app/frontend/public/*/thanks/index.html"):
        html = open(p, encoding="utf-8").read()
        if 'class="site-nav"' in html:
            assert_static_nav(html, p)
    for p in ["cleaning", "deep-cleaning", "move-out-cleaning", "junk-removal"]:
        assert 'data-testid="need-it-today"' in open(f"/app/frontend/public/{p}/index.html", encoding="utf-8").read(), p
    for p in ["Customers", "ServiceArea", "PropertyManagers", "LandlordTurnover"]:
        assert 'data-testid="need-it-today"' in open(f"/app/frontend/src/pages/{p}.jsx").read(), p
    nav = open("/app/frontend/src/components/CleaningNavDropdown.jsx").read()
    assert '{ href: "/same-day-cleaning", label: "Same-Day Cleaning"' in nav
    assert "https://hcobnetwork.com/same-day-cleaning" in open("/app/frontend/public/sitemap.xml").read()
    assert "same-day-cleaning" in open("/app/frontend/public/index.html").read()


def test_app_js_served_and_parses():
    r = requests.get(f"{BASE_URL}/same-day-cleaning/app.js", timeout=30)
    assert r.status_code == 200 and "localStorage" in r.text and "generate_lead" in r.text
    for ev in ["click_call", "click_text", "situation_card_select", "form_start", "form_step_complete", "form_submit", "form_error", "zip_tier_result", "file_upload_start", "file_upload_success", "file_upload_fail", "faq_open"]:
        assert ev in r.text, ev


# ── Public API ────────────────────────────────────────────────────────────────

def test_config_public():
    d = requests.get(f"{API}/config", timeout=30).json()
    assert d["availability"].startswith("Today:") and d["dispatch_fee"] == 50
    assert "21207" in d["tier1_zips"] and "21286" in d["tier2_zips"] and "21207" not in d["tier2_zips"]
    assert d["guarantee"]["enabled"] is True and d["reviews"] == []


@pytest.mark.parametrize("zip_code,tier", [("21207", "tier1"), ("21230", "tier1"), ("21286", "tier2"), ("21401", "tier2"), ("21701", "tier3"), ("20001", "outside")])
def test_zip_tiers(zip_code, tier):
    d = requests.post(f"{API}/zip", json={"zip": zip_code}, timeout=30).json()
    assert d["tier"] == tier and d["serviceable"] == (tier != "outside")
    assert d["message"].startswith("✓") == (tier != "outside")


def test_zip_invalid():
    assert requests.post(f"{API}/zip", json={"zip": "123"}, timeout=30).status_code == 422


def test_track_events():
    assert requests.post(f"{API}/track", json={"event": "form_step_complete", "meta": "1", "sid": "s_test"}, timeout=30).status_code == 200
    assert requests.post(f"{API}/track", json={"event": "nope"}, timeout=30).status_code == 400


def _base_quote(**kw):
    q = {"service": "move_out", "deadline": "today", "zip": "21207", "property_type": "apartment", "bedrooms": 2, "bathrooms": 1,
         "condition": "very_dirty", "extras": ["fridge", "oven"], "first_name": NAME, "phone": "4105550100", "address_later": True,
         "role": "Tenant", "contact_pref": "Text", "sms_consent": True, "situation": "move_out", "sid": "s_test"}
    q.update(kw)
    return q


def test_quote_without_files_creates_high_priority_lead(db):
    r = requests.post(f"{API}/quote", json=_base_quote(), timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] and d["request_id"].startswith("sd_") and d["upload_token"] and d["tier"] == "tier1" and d["eta"]
    qr = db.quote_requests.find_one({"same_day_id": d["request_id"]})
    assert qr["source"] == "same_day" and qr["priority"] == "high" and qr["status"] == "new"
    assert qr["service"] == "SAME-DAY — Move-out clean" and qr["timeline"] == "Today"
    assert "HIGH PRIORITY" in qr["message"] and "Tier 1 core" in qr["message"] and "Inside fridge, Inside oven" in qr["message"]
    assert "Situation: Move-out or key handover" in qr["message"] and "Address: will send later" in qr["message"]
    sd = db.same_day_requests.find_one({"request_id": d["request_id"]})
    assert sd["files"] == [] and sd["tier"] == "tier1"


def test_quote_validation():
    assert requests.post(f"{API}/quote", json=_base_quote(zip="20001"), timeout=30).status_code == 400
    assert requests.post(f"{API}/quote", json=_base_quote(sms_consent=False), timeout=30).status_code == 400
    assert requests.post(f"{API}/quote", json=_base_quote(address_later=False, address=None), timeout=30).status_code == 400
    assert requests.post(f"{API}/quote", json=_base_quote(deadline="date", deadline_date=None), timeout=30).status_code == 400
    assert requests.post(f"{API}/quote", json=_base_quote(condition="level3"), timeout=30).status_code == 400
    ok = requests.post(f"{API}/quote", json=_base_quote(deadline="date", deadline_date="2026-11-03 14:00", address="1 Main St", address_later=False), timeout=30)
    assert ok.status_code == 200


def test_quote_honeypot(db):
    r = requests.post(f"{API}/quote", json=_base_quote(website="http://spam", first_name="TEST_iter102_bot"), timeout=30)
    assert r.status_code == 200 and r.json()["request_id"] is None
    assert db.quote_requests.find_one({"name": "TEST_iter102_bot"}) is None


def _upload(rid, tok, name, data, ct, chunk=64 * 1024):
    i = requests.post(f"{API}/quote/{rid}/upload/init", json={"token": tok, "filename": name, "size": len(data), "content_type": ct}, timeout=30)
    assert i.status_code == 200, i.text
    up = i.json()["upload_id"]
    n = (len(data) + chunk - 1) // chunk
    for k in range(n):
        c = requests.post(f"{API}/quote/{rid}/upload/{up}/chunk", params={"index": k}, data={"token": tok}, files={"chunk": ("part", data[k * chunk:(k + 1) * chunk])}, timeout=60)
        assert c.status_code == 200, c.text
    st = requests.get(f"{API}/quote/{rid}/upload/{up}/status", params={"token": tok}, timeout=30).json()
    assert st["received"] == list(range(n))
    missing = requests.post(f"{API}/quote/{rid}/upload/{up}/complete", json={"token": tok, "total_chunks": n + 1}, timeout=60).json()
    assert missing["ok"] is False and missing["missing"] == [n]
    done = requests.post(f"{API}/quote/{rid}/upload/{up}/complete", json={"token": tok, "total_chunks": n}, timeout=120)
    assert done.status_code == 200, done.text
    return done.json(), i.json()["kind"]


def test_chunked_photo_and_video_upload(db):
    d = requests.post(f"{API}/quote", json=_base_quote(), timeout=30).json()
    rid, tok = d["request_id"], d["upload_token"]
    im = Image.new("RGB", (900, 700), (200, 80, 40)); b = io.BytesIO(); im.save(b, "PNG")
    res, kind = _upload(rid, tok, "IMG_0001.PNG", b.getvalue(), "image/png")
    assert kind == "image" and res["kind"] == "image" and res["count"] == 1
    res, kind = _upload(rid, tok, "walkthrough.MOV", os.urandom(300 * 1024), "video/quicktime")
    assert kind == "video" and res["kind"] == "video" and res["count"] == 2
    qr = db.quote_requests.find_one({"same_day_id": rid})
    assert len(qr["photos"]) == 1 and len(qr["videos"]) == 1
    assert db.same_day_chunks.count_documents({"upload_id": {"$exists": True}}) == 0
    assert db.files.count_documents({"same_day_id": rid}) == 2
    db.files.delete_many({"same_day_id": rid})


def test_upload_rejects_bad_token_and_types():
    d = requests.post(f"{API}/quote", json=_base_quote(), timeout=30).json()
    rid, tok = d["request_id"], d["upload_token"]
    assert requests.post(f"{API}/quote/{rid}/upload/init", json={"token": "nope", "filename": "a.jpg", "size": 10}, timeout=30).status_code == 403
    assert requests.post(f"{API}/quote/{rid}/upload/init", json={"token": tok, "filename": "a.pdf", "size": 10, "content_type": "application/pdf"}, timeout=30).status_code == 400
    assert requests.post(f"{API}/quote/{rid}/upload/init", json={"token": tok, "filename": "a.mov", "size": 251 * 1024 * 1024}, timeout=30).status_code == 413
    assert requests.post(f"{API}/quote/{rid}/upload/init", json={"token": tok, "filename": "IMG.HEIC", "size": 10, "content_type": ""}, timeout=30).json()["kind"] == "image"


# ── Admin ─────────────────────────────────────────────────────────────────────

def test_admin_requires_auth():
    assert requests.get(f"{API}/admin/overview", timeout=30).status_code in (401, 403)


def test_admin_presets_and_config_roundtrip(admin):
    h = {}
    requests = admin  # noqa: F841 — session carries the httpOnly cookie
    ov = requests.get(f"{API}/admin/overview", headers=h, timeout=30).json()
    assert set(ov["presets"]) == {"open", "limited", "full"} and "photo_upload_rate" in ov["stats"] and "step2_dropoff" in ov["stats"]
    cfg = ov["config"]
    original = {k: cfg[k] for k in ["availability_preset", "availability_custom", "tier1_zips", "tier2_zips", "premium_text", "dispatch_fee",
                                   "guarantee_enabled", "guarantee_line1", "guarantee_line2", "reviews", "gbp_url"]}
    try:
        for preset in ["limited", "full"]:
            r = requests.put(f"{API}/admin/config", headers=h, json={**original, "availability_preset": preset}, timeout=30)
            assert r.status_code == 200, r.text
            assert requests.get(f"{API}/config", timeout=30).json()["availability"] == ov["presets"][preset]
        custom = {**original, "availability_preset": "custom", "availability_custom": "Today: TEST custom line.",
                  "tier1_zips": ["21207, 21244", "99999"], "tier2_zips": ["21207", "21286"], "dispatch_fee": 75,
                  "guarantee_enabled": False,
                  "reviews": [{"name": "Dana", "neighborhood": "Catonsville", "text": "Fast and thorough.", "rating": 5}], "gbp_url": "https://g.page/test"}
        r = requests.put(f"{API}/admin/config", headers=h, json=custom, timeout=30)
        assert r.status_code == 200, r.text
        pub = requests.get(f"{API}/config", timeout=30).json()
        assert pub["availability"] == "Today: TEST custom line." and pub["dispatch_fee"] == 75
        assert pub["tier1_zips"] == ["21207", "21244", "99999"] and pub["tier2_zips"] == ["21286"]  # 21207 removed from tier2
        assert pub["guarantee"]["enabled"] is False and pub["reviews"][0]["name"] == "Dana" and pub["gbp_url"] == "https://g.page/test"
        assert requests.post(f"{API}/zip", json={"zip": "99999"}, timeout=30).json()["tier"] == "tier1"
        bad = requests.put(f"{API}/admin/config", headers=h, json={**original, "tier1_zips": ["abc"]}, timeout=30)
        assert bad.status_code == 400
    finally:
        r = requests.put(f"{API}/admin/config", headers=h, json=original, timeout=30)
        assert r.status_code == 200
    assert requests.get(f"{API}/config", timeout=30).json()["dispatch_fee"] == original["dispatch_fee"]
