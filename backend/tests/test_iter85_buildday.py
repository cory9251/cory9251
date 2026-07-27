"""Iteration 85 — Community Build Day landing page backend tests.

Covers: public content, RSVP register (dup/validation/honeypot), tracking,
admin overview/settings (LP-13 venue announcement), sponsors CRUD,
CSV export (LP-14), one-pager, and quote-request regression.
"""
import base64
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = base_url.rstrip("/") + "/api"

ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}


@pytest.fixture(scope="session")
def anon():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def admin_client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{BASE}/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"admin login failed {r.status_code}: {r.text[:300]}")
    tok = r.json().get("access_token") or r.json().get("token") or r.json().get("session_token")
    if tok:
        s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="session")
def created(admin_client):
    state = {"emails": [], "sponsors": []}
    yield state
    for sid in state["sponsors"]:
        admin_client.delete(f"{BASE}/buildday/admin/sponsors/{sid}", timeout=30)


# --- Public content -------------------------------------------------------
class TestPublicContent:
    def test_content_shape(self, anon):
        r = anon.get(f"{BASE}/buildday/content", timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ["venue_name", "event_time_label", "bags_stocked", "faqs",
                  "contact_email", "volunteer_link", "sponsors", "presenting_name",
                  "onepager_available", "dropoff_locations"]:
            assert k in d, f"missing {k}"
        assert d["contact_email"] == "Cory@hcobnetwork.com"
        assert d["volunteer_link"] == "/login"
        assert isinstance(d["faqs"], list) and len(d["faqs"]) >= 5
        assert "_id" not in str(d)


# --- RSVP register --------------------------------------------------------
class TestRegister:
    def test_register_and_duplicate_update(self, anon, created):
        email = f"TEST_bd_{uuid.uuid4().hex[:8]}@example.com"
        created["emails"].append(email.lower())
        payload = {"parent_name": "TEST Parent", "email": email, "phone": "410-555-0101",
                   "num_children": 2, "age_ranges": ["4-6", "7-9", "bogus"],
                   "photo_consent": True, "heard_about": "flyer"}
        r = anon.post(f"{BASE}/buildday/register", json=payload, timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["ok"] is True
        assert d["updated"] is False

        # duplicate, case-insensitive, should UPDATE
        p2 = dict(payload, email=email.upper(), parent_name="TEST Parent Updated", num_children=5)
        r2 = anon.post(f"{BASE}/buildday/register", json=p2, timeout=60)
        assert r2.status_code == 200, r2.text[:300]
        assert r2.json()["updated"] is True

    def test_registration_persisted_and_deduped(self, admin_client, created):
        email = created["emails"][0]
        r = admin_client.get(f"{BASE}/buildday/admin/registrations", timeout=30)
        assert r.status_code == 200
        rows = [x for x in r.json()["items"] if x["email"] == email]
        assert len(rows) == 1, f"duplicate rows created: {len(rows)}"
        row = rows[0]
        assert row["parent_name"] == "TEST Parent Updated"
        assert row["num_children"] == 5
        assert row["photo_consent"] is True
        assert sorted(row["age_ranges"]) == ["4-6", "7-9"], row["age_ranges"]
        assert row["heard_about"] == "flyer"
        assert "ip" not in row

    def test_invalid_email_400(self, anon):
        r = anon.post(f"{BASE}/buildday/register", json={
            "parent_name": "TEST Bad", "email": "not-an-email", "num_children": 1}, timeout=30)
        assert r.status_code == 400, r.text[:200]

    @pytest.mark.parametrize("n", [0, 11])
    def test_num_children_out_of_range_422(self, anon, n):
        r = anon.post(f"{BASE}/buildday/register", json={
            "parent_name": "TEST Range", "email": f"TEST_range{n}@example.com",
            "num_children": n}, timeout=30)
        assert r.status_code == 422, r.text[:200]

    def test_honeypot_silently_accepted(self, anon, admin_client):
        email = f"TEST_bd_hp_{uuid.uuid4().hex[:6]}@example.com"
        r = anon.post(f"{BASE}/buildday/register", json={
            "parent_name": "TEST Bot", "email": email, "num_children": 1,
            "website": "http://spam.example"}, timeout=30)
        assert r.status_code == 200
        assert r.json() == {"ok": True}
        rows = admin_client.get(f"{BASE}/buildday/admin/registrations", timeout=30).json()["items"]
        assert not [x for x in rows if x["email"] == email.lower()], "honeypot record was created"


# --- Tracking -------------------------------------------------------------
class TestTracking:
    def test_valid_events(self, anon):
        for ev in ["sponsor_click", "volunteer_click", "donate_view"]:
            r = anon.post(f"{BASE}/buildday/track", json={"event": ev}, timeout=30)
            assert r.status_code == 200 and r.json()["ok"] is True

    def test_unknown_event_400(self, anon):
        r = anon.post(f"{BASE}/buildday/track", json={"event": "hack_me"}, timeout=30)
        assert r.status_code == 400

    def test_counts_in_overview(self, admin_client):
        d = admin_client.get(f"{BASE}/buildday/admin/overview", timeout=30).json()
        a = d["analytics"]
        assert a["sponsor_click"] >= 1 and a["volunteer_click"] >= 1 and a["donate_view"] >= 1
        assert a["register_submit"] >= 1


# --- Admin auth gating ----------------------------------------------------
class TestAdminAuth:
    @pytest.mark.parametrize("path", [
        "/buildday/admin/overview", "/buildday/admin/registrations",
        "/buildday/admin/registrations.csv"])
    def test_get_requires_admin(self, anon, path):
        r = requests.get(f"{BASE}{path}", timeout=30)
        assert r.status_code in (401, 403), f"{path} -> {r.status_code}"

    def test_settings_requires_admin(self):
        r = requests.put(f"{BASE}/buildday/admin/settings", json={"bags_stocked": 9}, timeout=30)
        assert r.status_code in (401, 403)

    def test_sponsor_requires_admin(self):
        r = requests.post(f"{BASE}/buildday/admin/sponsors",
                          json={"name": "TEST X", "tier": "community"}, timeout=30)
        assert r.status_code in (401, 403)


# --- Admin overview + settings -------------------------------------------
class TestAdminSettings:
    def test_overview_shape(self, admin_client):
        r = admin_client.get(f"{BASE}/buildday/admin/overview", timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ["settings", "sponsors", "analytics", "registrations_count"]:
            assert k in d
        assert isinstance(d["registrations_count"], int)
        assert "_id" not in str(d)

    def test_settings_update_reflected_publicly(self, admin_client, anon):
        payload = {
            "bags_stocked": 137,
            "dropoff_locations": [{"name": "TEST Dropoff", "address": "1 Test St"}],
            "faqs": [{"q": "TEST q?", "a": "TEST a."}],
            "contact_email": "Cory@hcobnetwork.com",
        }
        r = admin_client.put(f"{BASE}/buildday/admin/settings", json=payload, timeout=30)
        assert r.status_code == 200, r.text[:300]
        s = r.json()["settings"]
        assert s["bags_stocked"] == 137
        pub = anon.get(f"{BASE}/buildday/content", timeout=30).json()
        assert pub["bags_stocked"] == 137
        assert pub["dropoff_locations"][0]["name"] == "TEST Dropoff"
        assert pub["faqs"][0]["q"] == "TEST q?"
        assert pub["contact_email"] == "Cory@hcobnetwork.com"


# --- LP-13 venue announcement one-time flag -------------------------------
class TestVenueAnnouncement:
    def test_first_venue_set_queues_announcement_once(self, admin_client):
        r1 = admin_client.put(f"{BASE}/buildday/admin/settings",
                              json={"venue_name": "TEST Pavilion", "venue_address": "1 Park Ave"}, timeout=30)
        assert r1.status_code == 200, r1.text[:300]
        d1 = r1.json()
        assert d1["announcement_queued"] is True, "first venue set should queue announcement"
        assert d1["settings"]["location_email_sent_at"]

        r2 = admin_client.put(f"{BASE}/buildday/admin/settings",
                              json={"venue_name": "TEST Pavilion Two"}, timeout=30)
        assert r2.status_code == 200
        assert r2.json()["announcement_queued"] is False, "announcement must be one-time only"


# --- Sponsors -------------------------------------------------------------
class TestSponsors:
    def test_invalid_tier_400(self, admin_client):
        r = admin_client.post(f"{BASE}/buildday/admin/sponsors",
                              json={"name": "TEST Bad Tier", "tier": "platinum"}, timeout=30)
        assert r.status_code == 400

    def test_add_sponsors_sorted_and_presenting(self, admin_client, anon, created):
        c = admin_client.post(f"{BASE}/buildday/admin/sponsors",
                              json={"name": "TEST Community Co", "tier": "community"}, timeout=30)
        assert c.status_code == 200, c.text[:300]
        created["sponsors"].append(c.json()["sponsor_id"])

        p = admin_client.post(f"{BASE}/buildday/admin/sponsors",
                              json={"name": "TEST Presenting Co", "tier": "presenting"}, timeout=30)
        assert p.status_code == 200
        created["sponsors"].append(p.json()["sponsor_id"])

        pub = anon.get(f"{BASE}/buildday/content", timeout=30).json()
        names = [s["name"] for s in pub["sponsors"]]
        assert names[0] == "TEST Presenting Co", f"presenting must sort first: {names}"
        assert pub["presenting_name"] == "TEST Presenting Co"
        assert pub["sponsors"][0]["tier_label"] == "Presenting"

    def test_delete_sponsor(self, admin_client, created):
        sid = created["sponsors"].pop()
        r = admin_client.delete(f"{BASE}/buildday/admin/sponsors/{sid}", timeout=30)
        assert r.status_code == 200
        ov = admin_client.get(f"{BASE}/buildday/admin/overview", timeout=30).json()
        assert sid not in [x["sponsor_id"] for x in ov["sponsors"]]
        r2 = admin_client.delete(f"{BASE}/buildday/admin/sponsors/{sid}", timeout=30)
        assert r2.status_code == 404


# --- LP-14 CSV export -----------------------------------------------------
class TestCsvExport:
    def test_csv(self, admin_client, created):
        r = admin_client.get(f"{BASE}/buildday/admin/registrations.csv", timeout=60)
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        body = r.text
        header = body.splitlines()[0]
        assert "Photo consent" in header
        assert "Parent/Guardian" in header and "Email" in header
        assert created["emails"][0] in body


# --- One-pager ------------------------------------------------------------
class TestOnepager:
    def test_placeholder_then_pdf(self, admin_client, anon):
        r = anon.get(f"{BASE}/buildday/onepager.pdf", timeout=30)
        assert r.status_code == 200
        if "text/html" in r.headers.get("content-type", ""):
            assert "Cory@hcobnetwork.com" in r.text
        pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n" + b"0" * 200
        b64 = base64.b64encode(pdf).decode()
        up = admin_client.post(f"{BASE}/buildday/admin/onepager",
                               json={"filename": "TEST-onepager.pdf", "pdf_b64": f"data:application/pdf;base64,{b64}"},
                               timeout=60)
        assert up.status_code == 200, up.text[:300]
        r2 = anon.get(f"{BASE}/buildday/onepager.pdf", timeout=30)
        assert r2.status_code == 200
        assert r2.headers.get("content-type", "").startswith("application/pdf"), r2.headers
        assert r2.content.startswith(b"%PDF")


# --- Regression: public quote request ------------------------------------
class TestQuoteRegression:
    def test_create_quote_request(self, anon, admin_client):
        r = anon.post(f"{BASE}/public/quote-requests", json={
            "name": "TEST BD Regression",
            "email": f"TEST_qr_{uuid.uuid4().hex[:6]}@example.com",
            "phone": "410-555-0199",
            "service": "Residential cleaning",
            "timeline": "This week",
            "message": "TEST regression from iter85",
        }, timeout=60)
        assert r.status_code in (200, 201), r.text[:400]
        d = r.json()
        assert d["ok"] is True
        qid = d["quote_id"]
        assert qid.startswith("qr_")

        lst = admin_client.get(f"{BASE}/admin/quote-requests?limit=50", timeout=30)
        assert lst.status_code == 200, lst.text[:300]
        items = lst.json().get("items", lst.json() if isinstance(lst.json(), list) else [])
        row = next((x for x in items if x.get("quote_id") == qid), None)
        assert row is not None, "created lead not returned by admin list"
        assert "customer_sms_sent" in row and "customer_email_sent" in row, list(row.keys())
        assert "_id" not in row
        # cleanup
        admin_client.delete(f"{BASE}/admin/quote-requests/{qid}", timeout=30)
