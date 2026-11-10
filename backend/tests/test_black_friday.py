"""Black Friday landing page API tests: /api/black-friday/lead, /lead/{id}/scheduled, /waitlist, /admin/leads."""
import os
import uuid
import requests
import pytest
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/black-friday"
ADMIN = ("admin@hcobcleaners.com", "HcobAdmin2026!")  # from /app/memory/test_credentials.md
U = uuid.uuid4().hex[:6]

created_leads, created_wl_emails = [], []


def ip_headers():
    # unique spoofed IP per call so the 8/hr rate limit doesn't interfere
    return {"X-Forwarded-For": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"}


def lead_payload(**kw):
    p = {"business_type": "cleaning", "has_website": "outdated", "name": f"TEST_BF {U}",
         "phone": "(410) 555-0101", "email": f"TEST_bf_{U}@example.com",
         "attribution": {"utm_source": "facebook", "utm_campaign": "bf", "fbclid": "xyz"}, "website": ""}
    p.update(kw)
    return p


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code}")
    return s


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    for lid in created_leads:
        db.black_friday_leads.delete_one({"lead_id": lid})
    for em in created_wl_emails:
        db.black_friday_waitlist.delete_one({"email": em})


# --- Lead creation + persistence ---
class TestLead:
    def test_create_lead_and_admin_shows_attribution(self, admin):
        r = requests.post(f"{API}/lead", json=lead_payload(), headers=ip_headers())
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and d["lead_id"].startswith("bf_")
        created_leads.append(d["lead_id"])
        g = admin.get(f"{API}/admin/leads")
        assert g.status_code == 200
        body = g.json()
        lead = next(x for x in body["leads"] if x["lead_id"] == d["lead_id"])
        assert lead["email"] == f"test_bf_{U}@example.com"  # lowercased
        assert lead["business_label"] == "Cleaning" and lead["website_label"] == "Yes, but it's outdated"
        assert lead["attribution"]["utm_source"] == "facebook"
        assert lead["attribution"]["fbclid"] == "xyz"
        assert lead["status"] == "lead"
        assert "_id" not in lead and "ip" not in lead and "user_agent" not in lead
        assert set(body["counts"]) == {"leads", "scheduled", "waitlist"}

    def test_scheduled_marks_status(self, admin):
        r = requests.post(f"{API}/lead", json=lead_payload(email=f"TEST_bf2_{U}@example.com"), headers=ip_headers())
        lid = r.json()["lead_id"]
        created_leads.append(lid)
        s = requests.post(f"{API}/lead/{lid}/scheduled", json={"event_uri": "https://api.calendly.com/x"})
        assert s.status_code == 200 and s.json()["ok"] is True
        s2 = requests.post(f"{API}/lead/{lid}/scheduled", json={})
        assert s2.json()["ok"] is False  # idempotent: already scheduled
        lead = next(x for x in admin.get(f"{API}/admin/leads").json()["leads"] if x["lead_id"] == lid)
        assert lead["status"] == "scheduled" and lead["scheduled_at"]

    def test_scheduled_unknown_id(self):
        r = requests.post(f"{API}/lead/bf_nope000/scheduled", json={})
        assert r.status_code == 200 and r.json()["ok"] is False

    @pytest.mark.parametrize("kw,code", [
        ({"business_type": "bogus"}, 400), ({"has_website": "maybe"}, 400),
        ({"phone": "410-555-12"}, 400), ({"email": "bad@x"}, 400), ({"name": "A"}, 422)])
    def test_validation(self, kw, code):
        r = requests.post(f"{API}/lead", json=lead_payload(**kw), headers=ip_headers())
        assert r.status_code == code, r.text

    def test_honeypot_no_record(self, admin):
        em = f"TEST_hp_{U}@example.com"
        r = requests.post(f"{API}/lead", json=lead_payload(email=em, website="spam.com"), headers=ip_headers())
        assert r.status_code == 200 and r.json()["lead_id"] is None
        assert not any(x["email"] == em.lower() for x in admin.get(f"{API}/admin/leads").json()["leads"])

    def test_admin_requires_auth(self):
        assert requests.get(f"{API}/admin/leads").status_code in (401, 403)


# --- Waitlist ---
class TestWaitlist:
    def test_waitlist_upsert(self, admin):
        em = f"test_wl_{U}@example.com"
        created_wl_emails.append(em)
        r = requests.post(f"{API}/waitlist", json={"name": "TEST_WL", "email": em.upper(), "website": ""}, headers=ip_headers())
        assert r.status_code == 200 and r.json()["ok"] is True
        r2 = requests.post(f"{API}/waitlist", json={"name": "TEST_WL2", "email": em, "website": ""}, headers=ip_headers())
        assert r2.status_code == 200
        wl = [w for w in admin.get(f"{API}/admin/leads").json()["waitlist"] if w["email"] == em]
        assert len(wl) == 1 and wl[0]["name"] == "TEST_WL2" and "_id" not in wl[0]

    def test_waitlist_bad_email(self):
        r = requests.post(f"{API}/waitlist", json={"name": "TEST_WL", "email": "nope@xx"}, headers=ip_headers())
        assert r.status_code == 400


# --- Rate limit (8/hr per IP) ---
class TestRateLimit:
    def test_lead_rate_limit(self):
        h = ip_headers()
        codes = []
        for i in range(9):
            r = requests.post(f"{API}/lead", json=lead_payload(email=f"TEST_rl{i}_{U}@example.com"), headers=h)
            codes.append(r.status_code)
            if r.status_code == 200 and r.json().get("lead_id"):
                created_leads.append(r.json()["lead_id"])
        assert codes[:8] == [200] * 8 and codes[8] == 429, codes
