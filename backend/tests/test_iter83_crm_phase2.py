"""Iter 83 — CRM Phase 2 tests: Activity log, Tasks (FR-17/18), SLA engine (FR-8),
Dormant automation (FR-15), Automation endpoint permissions.

Uses direct Mongo backdating for deterministic time-based tests.
Prefixes all test leads with TEST_P2_ and cleans up at end.
CRITICAL: resets crm settings to defaults at the end to prevent background loop churn.
"""
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://work-connect-147.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
VA = {"email": "va.demo@hcobcleaners.com", "password": "VaDemo2026!"}

TEST_PREFIX = "TEST_P2_"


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


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo):
    yield
    # Cleanup TEST_P2_ leads at end
    lids = [d["lead_id"] for d in mongo.va_leads.find({"prospect_name": {"$regex": f"^{TEST_PREFIX}"}}, {"lead_id": 1})]
    if lids:
        mongo.va_leads.delete_many({"lead_id": {"$in": lids}})
        mongo.va_lead_activity.delete_many({"lead_id": {"$in": lids}})
    # CRITICAL: reset settings
    s = _login(ADMIN)
    s.put(f"{API}/crm/settings", json={
        "dormant_enabled": False, "dormant_flag_days": 14,
        "dormant_recycle_days": 30, "sla_hours": 4.0,
    }, timeout=15)


def _create_lead_via_admin_assigned(admin_session, va_user_id, name_suffix):
    payload = {
        "prospect_name": f"{TEST_PREFIX}{name_suffix}_{uuid.uuid4().hex[:6]}",
        "prospect_phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
        "service_type": "routine",
        "source": "va_outreach",
        "prospect_address": "1 Test St, Testville",
        "assign_to": va_user_id,
    }
    r = admin_session.post(f"{API}/crm/leads", json=payload, timeout=15)
    assert r.status_code == 200, f"create lead: {r.status_code} {r.text[:300]}"
    return r.json()


def _create_lead_via_va(va_session, name_suffix):
    payload = {
        "prospect_name": f"{TEST_PREFIX}{name_suffix}_{uuid.uuid4().hex[:6]}",
        "prospect_phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
        "service_type": "routine",
        "source": "va_outreach",
        "prospect_address": "2 VA Ave, Testville",
    }
    r = va_session.post(f"{API}/crm/leads", json=payload, timeout=15)
    assert r.status_code == 200, f"va create lead: {r.status_code} {r.text[:300]}"
    return r.json()


# ---------------- Activity log ----------------
class TestActivityLog:
    def test_va_create_lead_has_running_sla(self, va_session):
        lead = _create_lead_via_va(va_session, "SLA_INIT")
        assert lead["sla_state"] == "running", f"expected running, got {lead['sla_state']}"

    def test_va_log_activity_stops_sla(self, va_session, mongo):
        lead = _create_lead_via_va(va_session, "ACT")
        lid = lead["lead_id"]
        r = va_session.post(f"{API}/crm/leads/{lid}/activity",
                            json={"type": "call", "detail": "Called and left VM"}, timeout=15)
        assert r.status_code == 200, r.text
        card = r.json()
        assert card["sla_state"] is None, f"SLA should be stopped, got {card['sla_state']}"
        # Verify activity was logged
        act = mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "activity_call"})
        assert act, "activity_call not logged"
        # Verify first_contact_at set
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead.get("first_contact_at"), "first_contact_at not set"
        assert db_lead.get("last_activity_at")

    def test_invalid_activity_type(self, va_session):
        lead = _create_lead_via_va(va_session, "BADTYPE")
        r = va_session.post(f"{API}/crm/leads/{lead['lead_id']}/activity",
                            json={"type": "bogus", "detail": "x"}, timeout=15)
        assert r.status_code == 400

    def test_va_cannot_log_on_others_lead(self, admin_session, va_session):
        # Admin creates a lead assigned to nobody -> VA can't touch
        payload = {
            "prospect_name": f"{TEST_PREFIX}FOREIGN_{uuid.uuid4().hex[:6]}",
            "prospect_phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
            "service_type": "routine", "source": "va_outreach",
        }
        r = admin_session.post(f"{API}/crm/leads", json=payload, timeout=15)
        assert r.status_code == 200
        lid = r.json()["lead_id"]
        r2 = va_session.post(f"{API}/crm/leads/{lid}/activity",
                             json={"type": "call", "detail": "sneaky"}, timeout=15)
        assert r2.status_code in (403, 404), f"expected 403/404, got {r2.status_code}"


# ---------------- Tasks (FR-17/18) ----------------
class TestTasks:
    def test_va_tasks_scoped_and_bucketed(self, va_session, va_user_id):
        # Create three leads: overdue, due_today, missing
        past = (datetime.now(timezone.utc) - timedelta(days=3)).date().isoformat()
        today = datetime.now(timezone.utc).date().isoformat()

        lead_over = _create_lead_via_va(va_session, "TASK_OVER")
        va_session.patch(f"{API}/crm/leads/{lead_over['lead_id']}",
                         json={"next_action_date": past}, timeout=15)
        lead_today = _create_lead_via_va(va_session, "TASK_TDY")
        va_session.patch(f"{API}/crm/leads/{lead_today['lead_id']}",
                         json={"next_action_date": today}, timeout=15)
        lead_missing = _create_lead_via_va(va_session, "TASK_MISS")

        r = va_session.get(f"{API}/crm/tasks", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "overdue" in data and "due_today" in data and "missing_next_action" in data
        assert data["today"] == today
        overdue_ids = [c["lead_id"] for c in data["overdue"]]
        today_ids = [c["lead_id"] for c in data["due_today"]]
        missing_ids = [c["lead_id"] for c in data["missing_next_action"]]
        assert lead_over["lead_id"] in overdue_ids
        assert lead_today["lead_id"] in today_ids
        assert lead_missing["lead_id"] in missing_ids
        # Overdue card should have overdue=true
        card = next(c for c in data["overdue"] if c["lead_id"] == lead_over["lead_id"])
        assert card.get("overdue") is True
        # Sort oldest first
        dates = [c["next_action_date"] for c in data["overdue"]]
        assert dates == sorted(dates)
        # VA never sees va_user_id
        for bucket in ("overdue", "due_today", "missing_next_action"):
            for c in data[bucket]:
                assert "va_user_id" not in c, "VA should not see va_user_id"

    def test_admin_tasks_all_and_filtered(self, admin_session, va_user_id):
        # Admin without va -> returns all assigned open leads
        r = admin_session.get(f"{API}/crm/tasks", timeout=15)
        assert r.status_code == 200
        all_data = r.json()
        # Filter by VA
        r2 = admin_session.get(f"{API}/crm/tasks?va={va_user_id}", timeout=15)
        assert r2.status_code == 200
        va_data = r2.json()
        # All returned leads must be scoped to va_user_id
        for bucket in ("overdue", "due_today", "missing_next_action"):
            for c in va_data[bucket]:
                assert c.get("va_user_id") == va_user_id or c.get("assigned_va_user_id") == va_user_id


# ---------------- SLA Engine ----------------
class TestSLA:
    def test_sla_breach_then_return(self, admin_session, va_session, va_user_id, mongo):
        # Create fresh lead assigned to VA
        lead = _create_lead_via_admin_assigned(admin_session, va_user_id, "SLA_BR")
        lid = lead["lead_id"]
        # Backdate sla_started_at 2 business days
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {
            "sla_started_at": past, "first_contact_at": None,
            "sla_breach_count": 0, "sla_warned": False,
        }})
        # Run automation
        r = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        assert r.status_code == 200, r.text
        counts = r.json()
        assert counts.get("sla_breaches", 0) >= 1, f"expected sla_breaches>=1, got {counts}"

        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead["sla_breach_count"] == 1
        assert db_lead.get("sla_breached_at")
        # sla_started_at should be reset (recent)
        started = datetime.fromisoformat(db_lead["sla_started_at"])
        assert (datetime.now(timezone.utc) - started).total_seconds() < 300

        # VA in-app notification
        n = mongo.notifications.find_one({"user_id": va_user_id, "title": {"$regex": "SLA BREACH"}})
        assert n, "VA didn't get SLA BREACH notification"
        # Activity kind=sla_breach logged
        act = mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "sla_breach"})
        assert act, "sla_breach activity not logged"

        # ---- Second breach: backdate again -> auto-return
        past2 = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {"sla_started_at": past2}})
        r2 = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        counts2 = r2.json()
        assert counts2.get("sla_returns", 0) >= 1, f"expected sla_returns>=1, got {counts2}"
        db_lead2 = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead2["assigned_va_user_id"] is None, "should be back in pool"
        assert db_lead2["va_user_id"] == va_user_id, "attribution should be unchanged"
        act2 = mongo.va_lead_activity.find_one({"lead_id": lid, "kind": "sla_auto_return"})
        assert act2, "sla_auto_return not logged"
        # In admin board unassigned[]
        r3 = admin_session.get(f"{API}/crm/board", timeout=20)
        assert r3.status_code == 200
        board = r3.json()
        unass_ids = [c["lead_id"] for c in board.get("unassigned", [])]
        assert lid in unass_ids, "returned lead should appear in unassigned queue"

    def test_sla_warning_path(self, admin_session, va_user_id, mongo):
        lead = _create_lead_via_admin_assigned(admin_session, va_user_id, "SLA_WARN")
        lid = lead["lead_id"]
        # Backdate to ~3.5 business hours ago; use 4h calendar in-business-hours or
        # rely on setting sla_hours high enough. Simplest: set sla_hours to something
        # large so business_hours_elapsed >= 0.75 * sla_hours but < sla_hours.
        # Actual: set sla_started_at 3.5 business hours ago. But time of day matters.
        # Use a controlled sla_hours=100 (so 0.75*100=75 needed). Business days ~8hrs.
        # 12 business days ~ 96 hrs. That's >= 75 but < 100.
        admin_session.put(f"{API}/crm/settings", json={
            "dormant_enabled": False, "dormant_flag_days": 14,
            "dormant_recycle_days": 30, "sla_hours": 100.0,
        }, timeout=15)
        # Backdate 14 calendar days -> ~10 business days -> ~80 business hrs
        past = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {
            "sla_started_at": past, "first_contact_at": None,
            "sla_breach_count": 0, "sla_warned": False,
        }})
        r = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        assert r.status_code == 200
        counts = r.json()
        assert counts.get("sla_warnings", 0) >= 1, f"expected sla_warnings>=1, got {counts}"
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead.get("sla_warned") is True
        # Card sla_state = warning
        r2 = admin_session.get(f"{API}/crm/leads/{lid}", timeout=15)
        card = r2.json()["lead"]
        assert card.get("sla_state") == "warning", f"expected warning, got {card.get('sla_state')}"

        # Reset sla_hours
        admin_session.put(f"{API}/crm/settings", json={
            "dormant_enabled": False, "dormant_flag_days": 14,
            "dormant_recycle_days": 30, "sla_hours": 4.0,
        }, timeout=15)

    def test_sla_never_sweeps_leads_with_first_contact(self, admin_session, va_user_id, mongo):
        lead = _create_lead_via_admin_assigned(admin_session, va_user_id, "SLA_FC")
        lid = lead["lead_id"]
        # Set first_contact_at + backdate sla_started_at
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {
            "sla_started_at": past,
            "first_contact_at": datetime.now(timezone.utc).isoformat(),
            "sla_breach_count": 0, "sla_warned": False,
        }})
        r = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        assert r.status_code == 200
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead.get("sla_breach_count", 0) == 0, "lead with first_contact should not breach"
        assert db_lead.get("sla_warned") is False


# ---------------- Dormant automation ----------------
class TestDormant:
    def test_dormant_flag_and_recycle(self, admin_session, va_session, va_user_id, mongo):
        # Enable dormant with short windows
        r = admin_session.put(f"{API}/crm/settings", json={
            "dormant_enabled": True, "dormant_flag_days": 5,
            "dormant_recycle_days": 10, "sla_hours": 4.0,
        }, timeout=15)
        assert r.status_code == 200

        # Create lead via VA -> log activity so first_contact_at set (avoids SLA interference)
        lead = _create_lead_via_va(va_session, "DORM")
        lid = lead["lead_id"]
        va_session.post(f"{API}/crm/leads/{lid}/activity",
                        json={"type": "call", "detail": "initial"}, timeout=15)
        # Move to contacted so it's still open
        va_session.post(f"{API}/crm/leads/{lid}/stage",
                        json={"stage": "contacted", "note": "spoke"}, timeout=15)

        # Backdate 6 days
        six_days = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid}, {"$set": {
            "last_activity_at": six_days, "stage_changed_at": six_days,
            "updated_at": six_days, "created_at": six_days,
        }})
        r2 = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        assert r2.status_code == 200
        counts = r2.json()
        assert counts.get("dormant_flagged", 0) >= 1, f"expected dormant_flagged>=1, got {counts}"
        db_lead = mongo.va_leads.find_one({"lead_id": lid})
        assert db_lead["crm_stage"] == "dormant"
        # crm_stage_history has System entry
        hist_syst = [h for h in db_lead.get("crm_stage_history", []) if h.get("by") == "system" and h.get("to") == "dormant"]
        assert hist_syst, "no system dormant entry in history"

        # VA can move OUT of dormant to contacted (target 'contacted' not admin-only)
        r3 = va_session.post(f"{API}/crm/leads/{lid}/stage",
                             json={"stage": "contacted", "note": "woke up"}, timeout=15)
        assert r3.status_code == 200, f"VA move out of dormant failed: {r3.status_code} {r3.text[:200]}"

        # Now test recycle on a NEW lead (since above was woken)
        lead2 = _create_lead_via_va(va_session, "RECYCLE")
        lid2 = lead2["lead_id"]
        va_session.post(f"{API}/crm/leads/{lid2}/activity",
                        json={"type": "call", "detail": "init2"}, timeout=15)
        # Set to dormant directly via mongo backdate + first flag then recycle
        eleven = (datetime.now(timezone.utc) - timedelta(days=11)).isoformat()
        mongo.va_leads.update_one({"lead_id": lid2}, {"$set": {
            "crm_stage": "dormant", "last_activity_at": eleven,
            "stage_changed_at": eleven, "updated_at": eleven, "created_at": eleven,
            "dormant_flagged_at": eleven,
        }})
        r4 = admin_session.post(f"{API}/crm/automation/run", timeout=30)
        counts4 = r4.json()
        assert counts4.get("dormant_recycled", 0) >= 1, f"expected dormant_recycled>=1, got {counts4}"
        db_lead2 = mongo.va_leads.find_one({"lead_id": lid2})
        assert db_lead2["crm_stage"] == "new"
        assert db_lead2["assigned_va_user_id"] is None
        assert db_lead2["va_user_id"] == va_user_id, "attribution should be intact"
        assert db_lead2.get("dormant_recycled_at")

        # CRITICAL: reset settings
        admin_session.put(f"{API}/crm/settings", json={
            "dormant_enabled": False, "dormant_flag_days": 14,
            "dormant_recycle_days": 30, "sla_hours": 4.0,
        }, timeout=15)


# ---------------- Permissions ----------------
class TestPermissions:
    def test_va_cannot_run_automation(self, va_session):
        r = va_session.post(f"{API}/crm/automation/run", timeout=15)
        assert r.status_code == 403, f"expected 403, got {r.status_code}"
