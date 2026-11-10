# Iteration 105: Jev lead triage (urgency / spam / hazards) + admin spam filter/sort/not-spam
import os
import random
import time
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}

_mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
DB = _mongo[os.environ.get("DB_NAME", "test_database")]

CREATED = []  # quote_ids created by this module


def _ip():
    return f"10.{random.randint(1,250)}.{random.randint(1,250)}.{random.randint(1,250)}"


def _phone():
    return f"410555{random.randint(1000, 9999)}"


def _post_quote(payload):
    r = requests.post(f"{BASE_URL}/api/public/quote-requests", json=payload,
                      headers={"X-Forwarded-For": _ip()}, timeout=40)
    if r.status_code == 200 and r.json().get("quote_id", "").startswith("qr_"):
        CREATED.append(r.json()["quote_id"])
    return r


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code}")
    return s


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for qid in CREATED:
        DB.quote_requests.delete_one({"quote_id": qid})
        DB.va_leads.delete_many({"quote_request_id": qid})
        DB.junk_removal_requests.delete_many({"quote_request_id": qid})
        DB.whole_house_requests.delete_many({"quote_request_id": qid})


@pytest.fixture(scope="module")
def urgent_quote():
    r = _post_quote({
        "name": f"TEST_Urgent {uuid.uuid4().hex[:4]}", "phone": _phone(), "service": "Estate cleanout",
        "timeline": "ASAP",
        "message": "My mother passed and the estate settlement is this Friday. We need the whole house emptied "
                   "before then. There are about 30 old paint cans in the basement and two propane tanks in the garage.",
        "address": "12 Test St, Baltimore MD",
    })
    assert r.status_code == 200, r.text
    return r.json()["quote_id"]


@pytest.fixture(scope="module")
def spam_quote():
    r = _post_quote({
        "name": f"TEST_SEO Agency {uuid.uuid4().hex[:4]}", "phone": _phone(), "email": "seo@rankfast.example",
        "service": "Other", "timeline": "Flexible",
        "message": "Hi, I noticed your website is not ranking on Google page 1. We are an SEO and digital marketing "
                   "agency offering guaranteed first-page rankings and 10x more leads for just $299/month. "
                   "Reply to get a free audit of your site and backlinks package.",
    })
    assert r.status_code == 200, r.text
    return r.json()["quote_id"]


# ---- B1: urgent + hazards
class TestUrgentTriage:
    def test_urgent_triage_fields(self, urgent_quote):
        doc = DB.quote_requests.find_one({"quote_id": urgent_quote}, {"_id": 0})
        t = doc.get("ai_triage")
        print("urgent triage:", t)
        assert t and t["ai_classified"] is True, t
        assert t["urgency"] in ("high", "urgent")
        assert 0 <= t["urgency_score"] <= 3
        assert "chemicals" in t["hazards"] and "fuel" in t["hazards"]
        assert t["is_spam"] is False
        for k in ("asbestos", "chemicals", "fuel", "biohazard"):
            assert 0 <= t["hazard_probabilities"][k] <= 1

    def test_urgent_not_suppressed(self, urgent_quote):
        doc = DB.quote_requests.find_one({"quote_id": urgent_quote}, {"_id": 0})
        assert doc.get("notify_error") != "suppressed_spam"
        assert DB.va_leads.count_documents({"quote_request_id": urgent_quote}) == 1


# ---- B2: spam suppression
class TestSpamTriage:
    def test_spam_flagged(self, spam_quote):
        doc = DB.quote_requests.find_one({"quote_id": spam_quote}, {"_id": 0})
        t = doc.get("ai_triage")
        print("spam triage:", t)
        assert t and t["ai_classified"] is True
        assert t["is_spam"] is True and t["spam_probability"] >= 0.9

    def test_spam_alerts_suppressed(self, spam_quote):
        doc = DB.quote_requests.find_one({"quote_id": spam_quote}, {"_id": 0})
        assert doc["notify_error"] == "suppressed_spam"
        assert doc["customer_sms_error"] == "suppressed_spam"
        assert doc["customer_email_error"] == "suppressed_spam"

    def test_spam_no_crm_or_bell(self, spam_quote):
        doc = DB.quote_requests.find_one({"quote_id": spam_quote}, {"_id": 0})
        assert DB.va_leads.count_documents({"quote_request_id": spam_quote}) == 0
        assert DB.notifications.count_documents({"title": f"New quote request: {doc['name']}"}) == 0


# ---- B3: admin list filters / sort / not-spam
class TestAdminList:
    def test_default_excludes_spam(self, admin, spam_quote, urgent_quote):
        r = admin.get(f"{BASE_URL}/api/admin/quote-requests", timeout=20)
        assert r.status_code == 200
        data = r.json()
        ids = [i["quote_id"] for i in data["items"]]
        assert spam_quote not in ids and urgent_quote in ids
        assert "spam" in data["counts"] and data["counts"]["spam"] >= 1
        assert all(not (i.get("ai_triage") or {}).get("is_spam") for i in data["items"])
        assert all("_id" not in i for i in data["items"])

    def test_spam_only(self, admin, spam_quote):
        r = admin.get(f"{BASE_URL}/api/admin/quote-requests", params={"spam": "true"}, timeout=20)
        assert r.status_code == 200
        items = r.json()["items"]
        assert spam_quote in [i["quote_id"] for i in items]
        assert all(i["ai_triage"]["is_spam"] is True for i in items)

    def test_sort_urgency(self, admin, urgent_quote):
        r = admin.get(f"{BASE_URL}/api/admin/quote-requests", params={"sort": "urgency"}, timeout=20)
        assert r.status_code == 200
        scores = [(i.get("ai_triage") or {}).get("urgency_score") for i in r.json()["items"]]
        nums = [s for s in scores if s is not None]
        assert nums == sorted(nums, reverse=True)
        # docs with a score must come before unscored docs
        first_none = next((k for k, s in enumerate(scores) if s is None), len(scores))
        assert all(s is None for s in scores[first_none:])

    def test_bad_sort_422(self, admin):
        r = admin.get(f"{BASE_URL}/api/admin/quote-requests", params={"sort": "bogus"}, timeout=20)
        assert r.status_code == 422

    def test_requires_admin(self):
        assert requests.get(f"{BASE_URL}/api/admin/quote-requests", timeout=20).status_code in (401, 403)
        assert requests.post(f"{BASE_URL}/api/admin/quote-requests/qr_x/not-spam", timeout=20).status_code in (401, 403)

    def test_not_spam_404(self, admin):
        r = admin.post(f"{BASE_URL}/api/admin/quote-requests/qr_doesnotexist/not-spam", timeout=20)
        assert r.status_code == 404

    def test_not_spam_moves_back(self, admin, spam_quote):
        r = admin.post(f"{BASE_URL}/api/admin/quote-requests/{spam_quote}/not-spam", timeout=20)
        assert r.status_code == 200 and r.json()["ok"] is True
        doc = DB.quote_requests.find_one({"quote_id": spam_quote}, {"_id": 0})
        assert doc["ai_triage"]["is_spam"] is False
        assert doc["ai_triage"]["overridden_by"] == ADMIN["email"]
        ids = [i["quote_id"] for i in admin.get(f"{BASE_URL}/api/admin/quote-requests", timeout=20).json()["items"]]
        assert spam_quote in ids
        # CRM mirror created after override
        assert DB.va_leads.count_documents({"quote_request_id": spam_quote}) == 1


# ---- B5: triage on other funnels
class TestOtherFunnels:
    def test_junk_removal_triage(self):
        r = requests.post(f"{BASE_URL}/api/junk-removal/quote", headers={"X-Forwarded-For": _ip()}, timeout=40, json={
            "name": f"TEST_Junk {uuid.uuid4().hex[:4]}", "phone": _phone(), "location": "21201 Baltimore",
            "items": ["furniture"], "volume": "not_sure", "timeline": "flexible", "sms_consent": True,
            "access_notes": "Old couch and a few gallons of motor oil in the shed",
        })
        assert r.status_code == 200, r.text
        rid = r.json()["request_id"]
        doc = DB.quote_requests.find_one({"junk_removal_id": rid}, {"_id": 0})
        assert doc
        CREATED.append(doc["quote_id"])
        print("junk triage:", doc.get("ai_triage"))
        assert doc["ai_triage"]["ai_classified"] is True
        assert "urgency_score" in doc["ai_triage"]

    def test_triage_failure_does_not_break_submit(self):
        # Run triage directly with a 1ms timeout — must fall back, not raise.
        import asyncio
        import sys
        sys.path.insert(0, "/app/backend")
        from lead_triage import triage_quote
        qid = f"qr_TEST_{uuid.uuid4().hex[:8]}"
        DB.quote_requests.insert_one({"quote_id": qid, "name": "TEST_Timeout", "message": "hi", "created_at": "x"})
        CREATED.append(qid)
        res = asyncio.run(triage_quote({"quote_id": qid, "name": "TEST_Timeout", "message": "hi"}, timeout=0.001))
        assert res["ai_classified"] is False and "error" in res
