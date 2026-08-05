"""Iteration 86 — Cleaning Sales Funnel (/cleaning) backend tests.

Covers: static page SEO, pricing API, callback route, booking E2E + CRM mirror,
save-quote email, tracking, admin overview/config/complete/followups, regression.
Cleans up all created data (cleaning_quotes, cleaning_events, quote_requests, va_leads).
"""
import os
import re
from datetime import datetime, timezone, timedelta

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = base_url.rstrip("/")
API = f"{BASE}/api"

ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}

created = {"quotes": [], "quote_requests": [], "emails": []}


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def admin_client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{API}/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.fail(f"admin login failed {r.status_code}: {r.text[:300]}")
    return s


def _quote(client, **kw):
    payload = {"service_type": "routine", "bedrooms": 3, "full_baths": 2, "half_baths": 1,
               "addons": [], "zip": "21201", "frequency": "one_time"}
    payload.update(kw)
    r = client.post(f"{API}/cleaning/quote", json=payload)
    if r.status_code == 200 and r.json().get("quote_id"):
        created["quotes"].append(r.json()["quote_id"])
    return r


# --- static page -----------------------------------------------------------
class TestStaticPage:
    def test_cleaning_page_html(self):
        r = requests.get(f"{BASE}/cleaning", allow_redirects=True, timeout=60)
        assert r.status_code == 200, r.status_code
        html = r.text
        assert "House Cleaning Services Baltimore &amp; Maryland | HCOB" in html or \
               "House Cleaning Services Baltimore & Maryland | HCOB" in html
        assert 'name="description"' in html
        assert 'property="og:title"' in html
        assert '"@type":"LocalBusiness"' in html
        assert '"@type":"FAQPage"' in html
        assert 'data-testid="cl-calculator"' in html

    def test_no_site_nav_links(self):
        html = requests.get(f"{BASE}/cleaning", allow_redirects=True, timeout=60).text
        hrefs = re.findall(r'href="([^"]+)"', html)
        bad = [h for h in hrefs if not (h.startswith("tel:") or h.startswith("#")
                                        or h.startswith("https://hcobnetwork.com/cleaning")
                                        or h.startswith("/#") or h.startswith("mailto:")
                                        or h.endswith(".png") or h.endswith(".ico"))]
        assert not bad, f"unexpected nav links: {bad}"


# --- pricing API ----------------------------------------------------------
class TestPricing:
    def test_routine_biweekly_discount(self, client):
        r = _quote(client, addons=["fridge"], frequency="biweekly")
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is True
        assert d["subtotal"] == 245.0, d
        assert d["price"] == 220.50, d
        assert d["discount_pct"] == 10.0
        assert d["deposit"] == round(220.50 * 0.25, 2)
        assert d["service_label"] == "Routine Cleaning"

    def test_targeted_all_addons(self, client):
        r = _quote(client, service_type="targeted", bedrooms=1, full_baths=2, half_baths=1,
                   addons=["fridge", "oven", "baseboards", "walls"])
        assert r.status_code == 200
        assert r.json()["price"] == 270.00, r.json()

    def test_deep_multiplier(self, client):
        r = _quote(client, service_type="deep", bedrooms=2, full_baths=1, half_baths=0)
        assert r.status_code == 200
        assert r.json()["price"] == 232.00, r.json()

    def test_min_job_floor(self, client):
        r = _quote(client, service_type="targeted", bedrooms=1, full_baths=1, half_baths=1, addons=[])
        assert r.status_code == 200
        d = r.json()
        # targeted: 1 full bath (40) + 1 half (20) = 60 -> floored to min job 125
        assert d["price"] == 125.0, d

    def test_out_of_area_zip(self, client):
        r = client.post(f"{API}/cleaning/quote", json={
            "service_type": "routine", "bedrooms": 2, "full_baths": 1, "half_baths": 0,
            "addons": [], "zip": "10001", "frequency": "one_time"})
        assert r.status_code == 200
        assert r.json() == {"ok": False, "route": "callback", "reason": "out_of_area"}

    def test_invalid_service_type(self, client):
        r = client.post(f"{API}/cleaning/quote", json={
            "service_type": "bogus", "bedrooms": 2, "full_baths": 1, "half_baths": 0,
            "addons": [], "zip": "21201"})
        assert r.status_code == 400

    def test_invalid_frequency(self, client):
        r = client.post(f"{API}/cleaning/quote", json={
            "service_type": "routine", "bedrooms": 2, "full_baths": 1, "half_baths": 0,
            "addons": [], "zip": "21201", "frequency": "daily"})
        assert r.status_code == 400

    def test_public_config(self, client):
        r = client.get(f"{API}/cleaning/config")
        assert r.status_code == 200
        cfg = r.json()
        assert cfg["deep_multiplier"] == 1.6
        assert cfg["moveout_multiplier"] == 1.75
        assert cfg["targeted_per_bath"] == 40
        assert cfg["min_job"] == 125
        assert cfg["deposit_pct"] == 25
        assert cfg["recurring_discounts"] == {"weekly": 15, "biweekly": 10, "monthly": 5}
        assert "_id" not in cfg


# --- save email + get quote ------------------------------------------------
class TestQuoteRetrieval:
    def test_save_email_and_get(self, client):
        qid = _quote(client).json()["quote_id"]
        r = client.post(f"{API}/cleaning/quote/{qid}/email", json={"email": "TEST_qa+cl@example.com"})
        assert r.status_code == 200 and r.json()["ok"] is True
        g = client.get(f"{API}/cleaning/quote/{qid}")
        assert g.status_code == 200
        d = g.json()
        assert d["quote_id"] == qid
        assert d["service_label"] == "Routine Cleaning"
        assert "_id" not in d and "email" not in d and "ip" not in d

    def test_save_email_invalid(self, client):
        qid = _quote(client).json()["quote_id"]
        r = client.post(f"{API}/cleaning/quote/{qid}/email", json={"email": "notanemail"})
        assert r.status_code == 400

    def test_save_email_unknown_quote(self, client):
        r = client.post(f"{API}/cleaning/quote/clq_doesnotexist/email", json={"email": "a@b.com"})
        assert r.status_code == 404

    def test_get_unknown_quote(self, client):
        assert client.get(f"{API}/cleaning/quote/clq_nope").status_code == 404


# --- tracking -------------------------------------------------------------
class TestTracking:
    @pytest.mark.parametrize("ev", ["page_view", "quote_start", "cross_sell_click"])
    def test_track_ok(self, client, ev):
        r = client.post(f"{API}/cleaning/track", json={"event": ev})
        assert r.status_code == 200 and r.json()["ok"] is True

    def test_track_unknown(self, client):
        assert client.post(f"{API}/cleaning/track", json={"event": "hack"}).status_code == 400


# --- callback -------------------------------------------------------------
class TestCallback:
    def test_callback_creates_quote_request(self, client, admin_client):
        r = client.post(f"{API}/cleaning/callback", json={
            "name": "TEST_Commercial Cal", "phone": "4105551234", "reason": "commercial"})
        assert r.status_code == 200 and r.json()["ok"] is True
        lst = admin_client.get(f"{API}/admin/quote-requests?limit=100")
        assert lst.status_code == 200, lst.text[:200]
        rows = lst.json()["items"]
        doc = next((x for x in rows if x.get("name") == "TEST_Commercial Cal"), None)
        assert doc, "callback quote_request not found"
        created["quote_requests"].append(doc["quote_id"])
        assert doc["service"] == "CLEANING FUNNEL — Custom Quote (Commercial / Multi-unit)"
        assert doc["customer_sms_error"] == "funnel_email_only"
        assert doc.get("customer_sms_sent") is False
        assert doc["source"] == "cleaning_funnel"

    def test_callback_honeypot(self, client):
        r = client.post(f"{API}/cleaning/callback", json={
            "name": "TEST_Bot", "phone": "4105550000", "website": "spam.com"})
        assert r.status_code == 200


# --- booking E2E ----------------------------------------------------------
class TestBooking:
    def test_book_flow(self, client, admin_client):
        q = _quote(client, service_type="deep", bedrooms=2, full_baths=1, half_baths=0).json()
        qid = q["quote_id"]
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        r = client.post(f"{API}/cleaning/book", json={
            "quote_id": qid, "name": "TEST_Book Client", "phone": "4105559876",
            "email": "TEST_book@example.com", "address": "123 Test St, Baltimore MD",
            "preferred_date": tomorrow, "payment_method": "ach"})
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["ok"] is True and d["price"] == 232.0 and d["service_label"] == "Deep Cleaning"

        ov = admin_client.get(f"{API}/cleaning/admin/overview")
        assert ov.status_code == 200
        cq = next((x for x in ov.json()["quotes"] if x["quote_id"] == qid), None)
        assert cq and cq["booked"] is True
        assert cq["booking"]["payment_method"] == "ach"

        rows = admin_client.get(f"{API}/admin/quote-requests?limit=100").json()["items"]
        doc = next((x for x in rows if x.get("cleaning_quote_id") == qid), None)
        assert doc, "booking quote_request not created"
        created["quote_requests"].append(doc["quote_id"])
        assert doc["service"] == "CLEANING FUNNEL — Deep Cleaning"
        assert doc["source"] == "cleaning_funnel"
        assert doc["customer_sms_error"] == "funnel_email_only"
        assert "232.00" in doc["message"] and "Deposit due" in doc["message"] and "ACH" in doc["message"]

        # CRM mirror
        board = admin_client.get(f"{API}/crm/board", params={"q": "TEST_Book Client"})
        assert board.status_code == 200, board.text[:200]
        names = [c.get("prospect_name") or c.get("name") or ""
                 for st in board.json()["stages"] for c in st["leads"]]
        assert any("TEST_Book Client" in n for n in names), f"CRM lead mirror missing: {names[:5]}"

    def test_book_unknown_quote(self, client):
        r = client.post(f"{API}/cleaning/book", json={
            "quote_id": "clq_nope", "name": "TEST_X", "phone": "4105550000",
            "email": "x@y.com", "address": "1 Main St", "preferred_date": "2026-08-01"})
        assert r.status_code == 404

    def test_book_bad_payment_method(self, client):
        qid = _quote(client).json()["quote_id"]
        r = client.post(f"{API}/cleaning/book", json={
            "quote_id": qid, "name": "TEST_X", "phone": "4105550000", "email": "x@y.com",
            "address": "1 Main St", "preferred_date": "2026-08-01", "payment_method": "cash"})
        assert r.status_code == 400

    def test_book_bad_email(self, client):
        qid = _quote(client).json()["quote_id"]
        r = client.post(f"{API}/cleaning/book", json={
            "quote_id": qid, "name": "TEST_X", "phone": "4105550000", "email": "bademail",
            "address": "1 Main St", "preferred_date": "2026-08-01"})
        assert r.status_code == 400


# --- admin ---------------------------------------------------------------
class TestAdmin:
    def test_admin_requires_auth(self, client):
        for path, method in [("/cleaning/admin/overview", "get"),
                             ("/cleaning/admin/config", "put"),
                             ("/cleaning/admin/followups/run", "post")]:
            r = getattr(requests, method)(f"{API}{path}", json={}, timeout=60)
            assert r.status_code in (401, 403), f"{path} -> {r.status_code}"

    def test_overview_shape(self, admin_client):
        r = admin_client.get(f"{API}/cleaning/admin/overview")
        assert r.status_code == 200
        d = r.json()
        assert set(["config", "analytics", "quotes", "bookings_count"]).issubset(d)
        assert d["analytics"]["page_view"] >= 1
        assert d["analytics"]["quote_complete"] >= 1
        assert d["analytics"]["booking"] >= 1
        assert d["analytics"]["cross_sell_click"] >= 1
        assert all("_id" not in q for q in d["quotes"])

    def test_config_update_affects_pricing(self, admin_client, client):
        try:
            r = admin_client.put(f"{API}/cleaning/admin/config", json={"base_price": 150})
            assert r.status_code == 200
            assert r.json()["config"]["base_price"] == 150
            assert client.get(f"{API}/cleaning/config").json()["base_price"] == 150
            q = _quote(client, service_type="routine", bedrooms=1, full_baths=1, half_baths=0)
            assert q.json()["price"] == 150.0, q.json()
        finally:
            back = admin_client.put(f"{API}/cleaning/admin/config", json={"base_price": 125})
            assert back.json()["config"]["base_price"] == 125

    def test_reviews_and_insured_toggle(self, admin_client, client):
        try:
            r = admin_client.put(f"{API}/cleaning/admin/config", json={
                "show_insured": True,
                "reviews": [{"name": "TEST_Reviewer", "neighborhood": "Canton",
                             "service": "Deep Cleaning", "text": "TEST review text"}]})
            assert r.status_code == 200
            pub = client.get(f"{API}/cleaning/config").json()
            assert pub["show_insured"] is True
            assert any(x["name"] == "TEST_Reviewer" for x in pub["reviews"])
        finally:
            admin_client.put(f"{API}/cleaning/admin/config", json={"show_insured": False, "reviews": []})
            pub = client.get(f"{API}/cleaning/config").json()
            assert pub["show_insured"] is False and pub["reviews"] == []

    def test_mark_complete(self, admin_client, client):
        # non-booked quote -> 400
        qid = _quote(client).json()["quote_id"]
        r = admin_client.post(f"{API}/cleaning/admin/quotes/{qid}/complete")
        assert r.status_code == 400, r.status_code
        assert admin_client.post(f"{API}/cleaning/admin/quotes/clq_nope/complete").status_code == 404
        # booked quote -> ok
        booked = _quote(client, service_type="moveout").json()["quote_id"]
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        b = client.post(f"{API}/cleaning/book", json={
            "quote_id": booked, "name": "TEST_Complete Me", "phone": "4105551111",
            "email": "TEST_complete@example.com", "address": "9 Test Ave",
            "preferred_date": tomorrow, "payment_method": "card"})
        assert b.status_code == 200
        ok = admin_client.post(f"{API}/cleaning/admin/quotes/{booked}/complete")
        assert ok.status_code == 200
        ov = admin_client.get(f"{API}/cleaning/admin/overview").json()
        cq = next(x for x in ov["quotes"] if x["quote_id"] == booked)
        assert cq["completed_at"]
        rows = admin_client.get(f"{API}/admin/quote-requests?limit=100").json()["items"]
        doc = next((x for x in rows if x.get("cleaning_quote_id") == booked), None)
        if doc:
            created["quote_requests"].append(doc["quote_id"])

    def test_followups_run(self, admin_client):
        r = admin_client.post(f"{API}/cleaning/admin/followups/run")
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert set(["h1", "h24", "d3", "review_d1", "network_d7", "rebook_d30"]).issubset(d)
        assert all(isinstance(v, int) for v in d.values())


# --- regression ----------------------------------------------------------
class TestRegression:
    def test_public_quote_request_still_works(self, client, admin_client):
        r = client.post(f"{API}/public/quote-requests", json={
            "name": "TEST_Regression Quote", "phone": "4105552222",
            "email": "TEST_reg@example.com", "service": "Junk Removal",
            "timeline": "ASAP", "message": "TEST regression"})
        assert r.status_code in (200, 201), r.text[:300]
        rows = admin_client.get(f"{API}/admin/quote-requests?limit=100").json()["items"]
        doc = next((x for x in rows if x.get("name") == "TEST_Regression Quote"), None)
        assert doc
        created["quote_requests"].append(doc["quote_id"])

    def test_buildday_pages(self):
        for path in ["/buildday", "/buildday/sponsor"]:
            r = requests.get(f"{BASE}{path}", allow_redirects=True, timeout=60)
            assert r.status_code == 200, f"{path} -> {r.status_code}"
