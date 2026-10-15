"""Iter 90 — Junk Removal funnel (/junk-removal) backend + static page regression.

Run: cd /app/backend && python -m pytest tests/test_iter90_junk_removal.py -q
"""
import io
import re

import pytest
import requests
from PIL import Image

BASE = None
for line in open("/app/frontend/.env"):
    if line.startswith("REACT_APP_BACKEND_URL="):
        BASE = line.strip().split("=", 1)[1]
assert BASE
API = f"{BASE}/api"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}


def _img() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1800, 1200), (120, 90, 60)).save(buf, format="JPEG", quality=88)
    return buf.getvalue()


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    assert s.post(f"{API}/auth/login", json=ADMIN, timeout=30).status_code == 200
    return s


@pytest.fixture(scope="module")
def page_html():
    r = requests.get(f"{BASE}/junk-removal/", timeout=30)
    assert r.status_code == 200
    return r.text


def test_page_seo_and_structure(page_html):
    assert len(re.findall(r"<h1", page_html)) == 1
    assert "Junk Removal in Baltimore &mdash; Priced Before We Show Up" in page_html
    assert "<title>Junk Removal Baltimore MD | Same-Week Pickup From $125</title>" in page_html
    assert 'rel="canonical" href="https://hcobnetwork.com/junk-removal"' in page_html
    assert 'id="pricing"' in page_html
    assert page_html.count("application/ld+json") == 3
    assert '"lowPrice":125' in page_html and '"highPrice":695' in page_html
    assert '"@type":"FAQPage"' in page_html


def test_page_business_name_and_constraints(page_html):
    body = page_html.split("<body", 1)[1]
    assert "HCOB Property Services" in body
    assert not re.search(r"licensed|bonded|insured", page_html, re.I)
    # the only "HCOB Network" on the page is inside the SMS-consent line (registered A2P brand)
    assert body.count("HCOB Network") == 1 and "HCOB Property Services (HCOB Network) may text me" in body
    assert "/sms-terms.html" in body
    # the four SEO column headings are verbatim
    for h in ("FURNITURE", "APPLIANCES", "WHOLE SPACES", "DEBRIS"):
        assert f"<b>{h}</b>" in body
    assert "City rules as of October 2026" in body
    assert 'href="/fresh-start"' in body and 'href="/deep-cleaning"' in body


def test_config_defaults():
    c = requests.get(f"{API}/junk-removal/config", timeout=30).json()
    assert [t["price"] for t in c["load_tiers"]] == ["$125", "$225", "$375", "$525", "$695"]
    assert len(c["single_items"]) == 8 and len(c["city_rows"]) == 9
    assert c["low_price"] == 125 and c["high_price"] == 695
    assert c["show_same_day"] is True and c["show_donation"] is True and c["plus_tax"] is False


def test_track_events():
    for ev in ("page_view", "pricing_view", "xlink_fresh_start", "xlink_deep_cleaning", "text_click"):
        assert requests.post(f"{API}/junk-removal/track", json={"event": ev}, timeout=30).status_code == 200
    assert requests.post(f"{API}/junk-removal/track", json={"event": "nope"}, timeout=30).status_code == 400


def test_quote_requires_consent_and_location():
    base = {"name": "Iter90", "phone": "4105557777", "location": "21204", "items": ["furniture"]}
    assert requests.post(f"{API}/junk-removal/quote", json={**base, "sms_consent": False}, timeout=30).status_code == 400
    assert requests.post(f"{API}/junk-removal/quote", json={**base, "location": "", "sms_consent": True}, timeout=30).status_code == 422
    hp = requests.post(f"{API}/junk-removal/quote", json={**base, "sms_consent": True, "website": "bot"}, timeout=30).json()
    assert hp["ok"] is True and hp["request_id"] is None


def test_quote_flow_photo_inbox_and_admin(admin):
    r = requests.post(f"{API}/junk-removal/quote", json={
        "name": "Iter90 Heavy", "phone": "4105557778", "email": "iter90@example.com", "location": "100 Main St, Towson",
        "items": ["construction_debris", "garage_basement_attic", "bogus"], "volume": "more", "timeline": "this_week",
        "access_notes": "basement, narrow stairs", "sms_consent": True,
    }, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    rid, tok = d["request_id"], d["upload_token"]
    up = requests.post(f"{API}/junk-removal/quote/{rid}/photos", data={"token": tok},
                       files={"file": ("a.jpg", _img(), "image/jpeg")}, timeout=60)
    assert up.status_code == 200 and up.json()["count"] == 1
    assert requests.post(f"{API}/junk-removal/quote/{rid}/photos", data={"token": "bad"},
                         files={"file": ("a.jpg", _img(), "image/jpeg")}, timeout=60).status_code == 403

    items = admin.get(f"{API}/admin/quote-requests?status=new", timeout=30).json()["items"]
    q = next(x for x in items if x.get("junk_removal_id") == rid)
    assert q["source"] == "junk_removal"
    assert q["service"] == "JUNK REMOVAL — Construction debris + Garage, basement or attic"
    assert q["timeline"] == "This week" and q["address"] == "100 Main St, Towson"
    assert q["fs_flagged"] is True and "QUOTE BY WEIGHT/SCOPE" in q["message"]
    assert len(q["photos"]) == 1 and q["sms_consent"] is True
    assert q["customer_sms_error"] == "funnel_email_only"

    path = q["photos"][0]
    img = admin.get(f"{API}/files/{path}", timeout=60)
    assert img.status_code == 200 and max(Image.open(io.BytesIO(img.content)).size) <= 1600
    assert requests.get(f"{API}/files/{path}", timeout=30).status_code == 401

    ov = admin.get(f"{API}/junk-removal/admin/overview", timeout=30).json()
    row = next(x for x in ov["requests"] if x["request_id"] == rid)
    assert row["heavy"] is True and row["status"] == "new" and "upload_token" not in row
    assert row["item_labels"] == ["Construction debris", "Garage, basement or attic"]
    assert ov["analytics"]["form_complete"] >= 1 and ov["analytics"]["photo_upload"] >= 1


def test_admin_config_roundtrip(admin):
    assert requests.put(f"{API}/junk-removal/admin/config", json={"plus_tax": True}, timeout=30).status_code == 401
    r = admin.put(f"{API}/junk-removal/admin/config", json={
        "plus_tax": True, "show_same_day": False, "show_donation": False, "low_price": 150,
        "city_as_of": "City rules as of January 2027 — check 311.",
        "load_tiers": [{"key": "min", "label": "Minimum", "looks_like": "x", "price": "$150", "fill": 10}],
    }, timeout=30)
    assert r.status_code == 200
    pub = requests.get(f"{API}/junk-removal/config", timeout=30).json()
    assert pub["plus_tax"] is True and pub["show_same_day"] is False and pub["low_price"] == 150
    assert pub["load_tiers"][0]["price"] == "$150" and "January 2027" in pub["city_as_of"]
    from routes.junk_removal import DEFAULT_CONFIG
    admin.put(f"{API}/junk-removal/admin/config", json={
        k: DEFAULT_CONFIG[k] for k in ("plus_tax", "show_same_day", "show_donation", "low_price", "city_as_of", "load_tiers")
    }, timeout=30)
    assert requests.get(f"{API}/junk-removal/config", timeout=30).json()["low_price"] == 125


def test_homepage_and_sitemap_link_junk_removal():
    assert "https://hcobnetwork.com/junk-removal" in requests.get(f"{BASE}/sitemap.xml", timeout=30).text
    assert "https://hcobnetwork.com/junk-removal" in requests.get(f"{BASE}/", timeout=30).text
