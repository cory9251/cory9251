"""Iter 89 — Fresh Start funnel (/fresh-start) + cleaning nav dropdown backend regression.

Run: cd /app/backend && python -m pytest tests/test_iter89_fresh_start.py -q
Uses the public preview URL from frontend/.env (same as the other funnel suites).
"""
import io
import os
import re

import pytest
import requests
from PIL import Image

BASE = None
for line in open("/app/frontend/.env"):
    if line.startswith("REACT_APP_BACKEND_URL="):
        BASE = line.strip().split("=", 1)[1]
assert BASE, "REACT_APP_BACKEND_URL missing"
API = f"{BASE}/api"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}


def _img(w=1800, h=1200, color=(120, 90, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="JPEG", quality=88)
    return buf.getvalue()


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return s


@pytest.fixture(scope="module")
def page_html():
    r = requests.get(f"{BASE}/fresh-start/", timeout=30)
    assert r.status_code == 200
    return r.text


# --- Static page -----------------------------------------------------------
def test_page_single_h1_and_message_match(page_html):
    assert len(re.findall(r"<h1", page_html)) == 1
    assert "Need a Fresh Start? See the Transformation" in page_html


def test_page_never_claims_licensed_bonded_insured(page_html):
    assert not re.search(r"licensed|bonded|insured", page_html, re.I)


def test_page_schema_and_seo(page_html):
    assert '"@type":"FAQPage"' in page_html
    assert '"@type":"LocalBusiness"' in page_html
    assert 'rel="canonical" href="https://hcobnetwork.com/fresh-start"' in page_html
    assert "<title>Fresh Start Bundle: Cleanout, Deep Clean &amp; Carpets | HCOB</title>" in page_html
    assert "/sms-terms.html" in page_html


def test_page_hoarding_only_in_metadata_and_one_faq(page_html):
    body = page_html.split("<body>", 1)[1]
    # Hoarding is a FAQ answer plus cross-links to /hoarding-cleanup, never its own section.
    assert 'href="/hoarding-cleanup"' in body and "<h2>hoarding" not in body.lower()


def test_page_minimal_header_logo_and_call(page_html):
    assert 'data-testid="fs-logo-home"' in page_html and 'href="/"' in page_html
    assert 'href="tel:+14108709347"' in page_html


def test_cleaning_pages_got_minimal_header():
    for path, tid in (("/cleaning/", "cl-logo-home"), ("/deep-cleaning/", "dc-logo-home")):
        h = requests.get(f"{BASE}{path}", timeout=30).text
        assert f'data-testid="{tid}"' in h
        assert 'class="call"' in h


def test_sitemap_lists_fresh_start():
    assert "https://hcobnetwork.com/fresh-start" in requests.get(f"{BASE}/sitemap.xml", timeout=30).text


# --- Public API ------------------------------------------------------------
def test_config_defaults_and_pairs_shape():
    c = requests.get(f"{API}/fresh-start/config", timeout=30).json()
    assert [r["key"] for r in c["pricing_rows"]] == ["deep", "junk", "carpet", "bundle"]
    assert "starts at $200" in c["pricing_rows"][0]["how"]
    assert isinstance(c["pairs"], list)
    assert c["show_confidentiality"] is True


def test_track_whitelist():
    assert requests.post(f"{API}/fresh-start/track", json={"event": "call_click"}, timeout=30).status_code == 200
    assert requests.post(f"{API}/fresh-start/track", json={"event": "bogus"}, timeout=30).status_code == 400


def test_estimate_flow_with_photo_and_flags(admin):
    r = requests.post(f"{API}/fresh-start/estimate", json={
        "name": "Iter89 Flag", "phone": "4105559999", "email": "iter89@example.com",
        "services": ["junk_removal", "bogus"], "volume": "whole_home",
        "notes": "basement has mold and we can't access the back room", "timeline": "two_weeks",
        "sms_consent": True,
    }, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    rid, tok = d["request_id"], d["upload_token"]
    assert rid and tok and d["photos_max"] == 12

    # photo upload — valid, wrong token, non-image
    up = requests.post(f"{API}/fresh-start/estimate/{rid}/photos",
                       data={"token": tok}, files={"file": ("a.jpg", _img(), "image/jpeg")}, timeout=60)
    assert up.status_code == 200 and up.json()["count"] == 1
    assert requests.post(f"{API}/fresh-start/estimate/{rid}/photos", data={"token": "nope"},
                         files={"file": ("a.jpg", _img(), "image/jpeg")}, timeout=60).status_code == 403
    assert requests.post(f"{API}/fresh-start/estimate/{rid}/photos", data={"token": tok},
                         files={"file": ("a.jpg", b"not an image", "image/jpeg")}, timeout=60).status_code == 400

    # inbox mirror
    items = admin.get(f"{API}/admin/quote-requests?status=new", timeout=30).json()["items"]
    q = next(x for x in items if x.get("fresh_start_id") == rid)
    assert q["source"] == "fresh_start"
    assert q["service"].startswith("FRESH START — Junk & Clutter Removal")
    assert q["timeline"] == "Within 2 weeks"
    assert q["fs_flagged"] is True
    assert any("Whole-home" in x for x in q["fs_flag_reasons"])
    assert any("mold" in x for x in q["fs_flag_reasons"])
    assert q["customer_sms_error"] == "funnel_email_only"
    assert len(q["fs_photos"]) == 1
    assert "REVIEW BEFORE DISPATCH" in q["message"]

    # photo: admin can view (resized), anonymous cannot
    path = q["fs_photos"][0]
    img = admin.get(f"{API}/files/{path}", timeout=60)
    assert img.status_code == 200 and img.headers["content-type"].startswith("image/jpeg")
    assert max(Image.open(io.BytesIO(img.content)).size) <= 1600
    assert requests.get(f"{API}/files/{path}", timeout=30).status_code == 401

    # admin overview joins status + never leaks the upload token
    ov = admin.get(f"{API}/fresh-start/admin/overview", timeout=30).json()
    row = next(x for x in ov["requests"] if x["request_id"] == rid)
    assert row["status"] == "new" and row["flagged"] is True and "upload_token" not in row
    assert row["service_labels"] == ["Junk & Clutter Removal"]

    # mark complete → inbox flips to won
    assert admin.post(f"{API}/fresh-start/admin/requests/{rid}/complete", timeout=30).status_code == 200
    items = admin.get(f"{API}/admin/quote-requests?status=won", timeout=30).json()["items"]
    assert any(x.get("fresh_start_id") == rid for x in items)


def test_estimate_not_flagged_when_calm():
    r = requests.post(f"{API}/fresh-start/estimate", json={
        "name": "Iter89 Calm", "phone": "4105558888", "services": [], "volume": "room_or_two",
        "notes": "two cats, third-floor walkup", "timeline": "flexible",
    }, timeout=60)
    assert r.status_code == 200
    # Empty services coerces to "not sure yet"; flags stay off.
    s = requests.Session()
    s.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    ov = s.get(f"{API}/fresh-start/admin/overview", timeout=30).json()
    row = next(x for x in ov["requests"] if x["request_id"] == r.json()["request_id"])
    assert row["flagged"] is False and row["services"] == ["not_sure"]


def test_estimate_validation_and_honeypot():
    assert requests.post(f"{API}/fresh-start/estimate", json={
        "name": "X", "phone": "4105550000"}, timeout=30).status_code == 422
    assert requests.post(f"{API}/fresh-start/estimate", json={
        "name": "Bad Email", "phone": "4105550000", "email": "nope"}, timeout=30).status_code == 400
    hp = requests.post(f"{API}/fresh-start/estimate", json={
        "name": "Bot", "phone": "4105550000", "website": "spam.example"}, timeout=30).json()
    assert hp["ok"] is True and hp["request_id"] is None


# --- Admin config + pairs --------------------------------------------------
def test_admin_config_roundtrip(admin):
    assert requests.put(f"{API}/fresh-start/admin/config", json={"starting_from": "$1"}, timeout=30).status_code == 401
    r = admin.put(f"{API}/fresh-start/admin/config", json={
        "starting_from": "$650", "show_donation": False, "donation_partner": "ReStore",
        "pricing_rows": [{"key": "deep", "component": "Deep House Cleaning", "how": "From $200"},
                         {"key": "junk", "component": "Junk & Clutter Removal", "how": "Quarter truck $x"},
                         {"key": "carpet", "component": "Carpet", "how": "$y per room"},
                         {"key": "bundle", "component": "Fresh Start Bundle", "how": "10% off"}],
    }, timeout=30)
    assert r.status_code == 200
    pub = requests.get(f"{API}/fresh-start/config", timeout=30).json()
    assert pub["starting_from"] == "$650" and pub["show_donation"] is False
    assert pub["pricing_rows"][1]["how"] == "Quarter truck $x"
    # restore defaults
    from routes.fresh_start import DEFAULT_CONFIG
    admin.put(f"{API}/fresh-start/admin/config", json={
        "starting_from": "", "show_donation": True, "donation_partner": "",
        "pricing_rows": DEFAULT_CONFIG["pricing_rows"]}, timeout=30)
    assert requests.get(f"{API}/fresh-start/config", timeout=30).json()["starting_from"] == ""


def test_admin_pairs_lifecycle(admin):
    r = admin.post(f"{API}/fresh-start/admin/pairs",
                   files={"before": ("b.jpg", _img(900, 1400, (80, 80, 80)), "image/jpeg"),
                          "after": ("a.jpg", _img(900, 1400, (230, 230, 220)), "image/jpeg")},
                   data={"caption": "Iter89 pair"}, timeout=90)
    assert r.status_code == 200, r.text
    p = r.json()["pair"]
    pub = requests.get(f"{API}/fresh-start/config", timeout=30).json()
    assert any(x["pair_id"] == p["pair_id"] for x in pub["pairs"])
    for pid in (p["before_id"], p["after_id"]):
        im = requests.get(f"{API}/fresh-start/gallery/{pid}.jpg", timeout=30)
        assert im.status_code == 200
        assert Image.open(io.BytesIO(im.content)).size == (1600, 1200)
    assert admin.put(f"{API}/fresh-start/admin/pairs/{p['pair_id']}", json={"caption": "Renamed"}, timeout=30).status_code == 200
    assert admin.post(f"{API}/fresh-start/admin/pairs/reorder", json={"order": [p["pair_id"]]}, timeout=30).status_code == 200
    assert admin.delete(f"{API}/fresh-start/admin/pairs/{p['pair_id']}", timeout=30).status_code == 200
    assert admin.delete(f"{API}/fresh-start/admin/pairs/{p['pair_id']}", timeout=30).status_code == 404
    assert requests.get(f"{API}/fresh-start/gallery/{p['before_id']}.jpg", timeout=30).status_code == 404


def test_admin_followups_run_shape(admin):
    r = admin.post(f"{API}/fresh-start/admin/followups/run", timeout=60)
    assert r.status_code == 200
    assert set(r.json()) == {"nudge_d1", "review_d1", "recurring_d60"}


def test_flag_regex_unit():
    from routes.fresh_start import _flag_reasons
    assert _flag_reasons("room_or_two", "two dogs and a cat") == []
    assert _flag_reasons("whole_home", "")[0].startswith("Whole-home")
    r = _flag_reasons("not_sure", "there might be bed bugs and some sewage backup")
    assert len(r) == 1 and "bed bugs" in r[0] and "sewage" in r[0]
