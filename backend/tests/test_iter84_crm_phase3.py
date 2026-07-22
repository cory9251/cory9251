"""Iter 84 — CRM Phase 3 tests:
Lead→Quote linkage, HARD gates (quote_sent / won), Accept auto-Won + Project shell,
Owner dashboard, CSV export (owner-only), Owner daily digest.

Prefix test leads with TEST_P3_ and cleanup at end.
"""
import io
import os
import csv as _csv
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
VA = {"email": "va.demo@hcobcleaners.com", "password": "VaDemo2026!"}
TEST_PREFIX = "TEST_P3_"


# ---------------- Fixtures ----------------
@pytest.fixture(scope="session")
def mongo():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=15)
    assert r.status_code == 200, f"login failed for {creds['email']}: {r.status_code} {r.text[:200]}"
    return s


@pytest.fixture(scope="session")
def admin_session():
    return _login(ADMIN)


@pytest.fixture(scope="session")
def va_session():
    return _login(VA)


@pytest.fixture(scope="session")
def va_user_id(va_session):
    r = va_session.get(f"{API}/auth/me", timeout=15)
    assert r.status_code == 200
    return r.json()["user_id"]


@pytest.fixture(scope="session")
def owner_user_id(admin_session):
    r = admin_session.get(f"{API}/auth/me", timeout=15)
    assert r.status_code == 200
    return r.json()["user_id"]


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo):
    yield
    lids = [d["lead_id"] for d in mongo.va_leads.find(
        {"prospect_name": {"$regex": f"^{TEST_PREFIX}"}}, {"lead_id": 1})]
    if lids:
        mongo.va_leads.delete_many({"lead_id": {"$in": lids}})
        mongo.va_lead_activity.delete_many({"lead_id": {"$in": lids}})
        mongo.crm_quotes.delete_many({"lead_id": {"$in": lids}})
        mongo.commissions.delete_many({"lead_id": {"$in": lids}})
        mongo.projects.delete_many({"crm_lead_id": {"$in": lids}})


def _new_va_lead(va_session, suffix, address="123 Test St, Testville"):
    payload = {
        "prospect_name": f"{TEST_PREFIX}{suffix}_{uuid.uuid4().hex[:6]}",
        "prospect_phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
        "service_type": "routine",
        "source": "va_outreach",
    }
    if address:
        payload["prospect_address"] = address
    r = va_session.post(f"{API}/crm/leads", json=payload, timeout=15)
    assert r.status_code == 200, f"create lead: {r.status_code} {r.text[:300]}"
    return r.json()


# ---------------- Quote creation ----------------
class TestQuoteCreation:
    def test_va_create_quote_auto_advances_stage(self, va_session, mongo):
        lead = _new_va_lead(va_session, "A")
        lid = lead["lead_id"]
        r = va_session.post(f"{API}/crm/leads/{lid}/quotes",
                            json={"amount": 450, "description": "deep clean"}, timeout=15)
        assert r.status_code == 200, r.text
        q = r.json()
        assert q["status"] == "sent"
        assert q["amount"] == 450.0
        assert q.get("quote_id")
        # DB assertions
        db_q = mongo.crm_quotes.find_one({"quote_id": q["quote_id"]})
        assert db_q and db_q["status"] == "sent"
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead.get("est_value") == 450
        assert db_lead.get("crm_stage") == "quote_sent"
        # Activity logged
        act = mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "quote_sent"})
        assert act
        # Save for later tests
        pytest.p3_lead_A = lid  # type: ignore
        pytest.p3_quote_A = q["quote_id"]  # type: ignore

    def test_create_quote_without_address_400(self, va_session, mongo):
        # Create raw doc bypassing API validation (API requires address in some cases)
        # Instead: create then patch address off
        lead = _new_va_lead(va_session, "NOADDR")
        lid = lead["lead_id"]
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {"prospect_address": ""}})
        r = va_session.post(f"{API}/crm/leads/{lid}/quotes",
                            json={"amount": 100}, timeout=15)
        assert r.status_code == 400, f"expected 400, got {r.status_code} {r.text[:200]}"


# ---------------- Hard gates ----------------
class TestHardGates:
    def test_quote_sent_without_quote_400(self, va_session):
        lead = _new_va_lead(va_session, "B")
        lid = lead["lead_id"]
        r = va_session.post(f"{API}/crm/leads/{lid}/stage",
                            json={"stage": "quote_sent", "note": "trying"}, timeout=15)
        assert r.status_code == 400
        assert "quote" in r.text.lower()

    def test_won_without_accepted_quote_400(self, admin_session, va_session):
        lead = _new_va_lead(va_session, "C")
        lid = lead["lead_id"]
        r = admin_session.post(f"{API}/crm/leads/{lid}/stage",
                               json={"stage": "won", "note": "force"}, timeout=15)
        assert r.status_code == 400
        assert "accepted quote" in r.text.lower()


# ---------------- Accept flow (CRITICAL) ----------------
class TestAcceptFlow:
    def test_va_cannot_accept_quote(self, va_session):
        qid = getattr(pytest, "p3_quote_A", None)
        assert qid, "pre-req: quote must be created"
        r = va_session.post(f"{API}/crm/quotes/{qid}/status",
                            json={"status": "accepted"}, timeout=15)
        assert r.status_code == 403

    def test_admin_accept_quote_triggers_won_and_project(self, admin_session, mongo, va_user_id):
        lid = getattr(pytest, "p3_lead_A", None)
        qid = getattr(pytest, "p3_quote_A", None)
        assert lid and qid
        r = admin_session.post(f"{API}/crm/quotes/{qid}/status",
                               json={"status": "accepted"}, timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("project_id"), "project_id missing in response"
        # Lead state
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead["crm_stage"] == "won"
        assert db_lead.get("stage") == "booked"
        assert db_lead.get("job_value") == 450
        assert db_lead.get("project_id") == body["project_id"]
        # Project doc
        proj = mongo.projects.find_one({"project_id": body["project_id"]})
        assert proj
        assert proj["crm_lead_id"] == lid
        assert proj["client_name"] == db_lead["prospect_name"]
        assert proj["defaults"]["location"] == db_lead["prospect_address"]
        # Commission
        comm = mongo.commissions.find_one({"lead_id": lid})
        assert comm, "commission doc missing"
        assert comm["status"] == "calculating"
        # Activities
        assert mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "quote_accepted"})
        assert mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "project_created"})
        # VA notified with WON
        notif = mongo.notifications.find_one(
            {"user_id": va_user_id, "title": {"$regex": "^WON:"}})
        assert notif, "VA WON notification not found"

    def test_double_accept_400(self, admin_session):
        qid = getattr(pytest, "p3_quote_A", None)
        r = admin_session.post(f"{API}/crm/quotes/{qid}/status",
                               json={"status": "accepted"}, timeout=15)
        assert r.status_code == 400

    def test_va_can_decline_own_sent_quote(self, va_session, mongo):
        # Create fresh lead+quote
        lead = _new_va_lead(va_session, "DEC")
        lid = lead["lead_id"]
        r = va_session.post(f"{API}/crm/leads/{lid}/quotes",
                            json={"amount": 200}, timeout=15)
        assert r.status_code == 200
        qid = r.json()["quote_id"]
        r2 = va_session.post(f"{API}/crm/quotes/{qid}/status",
                             json={"status": "declined"}, timeout=15)
        assert r2.status_code == 200, r2.text
        db_q = mongo.crm_quotes.find_one({"quote_id": qid})
        assert db_q["status"] == "declined"
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead["crm_stage"] != "won"


# ---------------- Dashboard ----------------
class TestDashboard:
    def test_admin_dashboard(self, admin_session):
        r = admin_session.get(f"{API}/crm/dashboard?days=90", timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d.get("funnel"), list) and len(d["funnel"]) == 8
        conv = d["conversion"]
        for k in ("contact_rate", "quote_rate", "win_rate", "won", "lost", "value_won"):
            assert k in conv, f"missing conversion.{k}"
        assert isinstance(d["aging"], list) and len(d["aging"]) == 5
        assert isinstance(d["leaderboard"], list) and len(d["leaderboard"]) <= 10
        for row in d["leaderboard"]:
            assert "win_rate" in row
        assert isinstance(d["sources"], list)

    def test_days_clamp(self, admin_session):
        r = admin_session.get(f"{API}/crm/dashboard?days=9999", timeout=20)
        assert r.status_code == 200
        assert r.json()["days"] == 365

    def test_va_dashboard_forbidden(self, va_session):
        r = va_session.get(f"{API}/crm/dashboard?days=30", timeout=15)
        assert r.status_code == 403


# ---------------- CSV export ----------------
class TestCsvExport:
    def test_owner_can_export(self, admin_session):
        r = admin_session.get(f"{API}/crm/export.csv", timeout=30)
        assert r.status_code == 200, r.text[:200]
        assert "text/csv" in r.headers.get("content-type", "")
        reader = _csv.reader(io.StringIO(r.text))
        rows = list(reader)
        assert len(rows) >= 2
        header = rows[0]
        for col in ("quote_amount", "quote_status", "project_id"):
            assert col in header, f"missing column {col}"
        # Find TEST_P3_A row and verify it has quote/project data
        name_idx = header.index("prospect_name")
        q_amt_idx = header.index("quote_amount")
        q_st_idx = header.index("quote_status")
        proj_idx = header.index("project_id")
        found = False
        for row in rows[1:]:
            if row[name_idx].startswith(TEST_PREFIX + "A_"):
                assert row[q_amt_idx] not in ("", None)
                assert row[q_st_idx] == "accepted"
                assert row[proj_idx].startswith("proj_")
                found = True
                break
        assert found, "TEST_P3_A lead row not found in CSV"

    def test_va_export_forbidden(self, va_session):
        r = va_session.get(f"{API}/crm/export.csv", timeout=15)
        assert r.status_code == 403


# ---------------- Digest ----------------
class TestDigest:
    def test_admin_digest_run(self, admin_session, mongo, owner_user_id):
        r = admin_session.post(f"{API}/crm/digest/run", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("new_leads", "quotes_sent", "quotes_accepted",
                  "won", "lost", "sla_breaches", "overdue_now", "unassigned_now"):
            assert k in d, f"missing digest.{k}"
            assert isinstance(d[k], int)
        # Owner in-app notification
        notif = mongo.notifications.find_one(
            {"user_id": owner_user_id, "title": "CRM daily digest"},
            sort=[("created_at", -1)])
        assert notif, "owner in-app CRM daily digest notification missing"

    def test_va_digest_forbidden(self, va_session):
        r = va_session.post(f"{API}/crm/digest/run", timeout=15)
        assert r.status_code == 403


# ---------------- Regression spot checks ----------------
class TestRegression:
    def test_activity_endpoint_still_works(self, va_session, mongo):
        lead = _new_va_lead(va_session, "REG_ACT")
        lid = lead["lead_id"]
        r = va_session.post(f"{API}/crm/leads/{lid}/activity",
                            json={"type": "call", "detail": "regression"}, timeout=15)
        assert r.status_code == 200
        assert mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "activity_call"})

    def test_tasks_endpoint_ok(self, va_session):
        r = va_session.get(f"{API}/crm/tasks", timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), (list, dict))
