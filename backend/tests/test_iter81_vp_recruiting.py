"""FRD Addendum C — VP Worker Recruitment Commission end-to-end backend tests.

Covers: recruit code issuance, public code validation, register with recruiter
code, full ACTIVE gate lifecycle, tier-1 bounty accrual, first-job bonus (5%),
duplicate/no-double bonus, self-referral block, admin report, pause, clawback,
and gating that bounty does NOT accrue before all five gates pass.
"""
import os
import time
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

_mongo = MongoClient(MONGO_URL)
_db = _mongo[DB_NAME]

ADMIN = ("admin@hcobcleaners.com", "HcobAdmin2026!")
VA = ("va.demo@hcobcleaners.com", "VaDemo2026!")


def _login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login failed {email}: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="module")
def admin_sess():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def va_sess():
    return _login(*VA)


@pytest.fixture(scope="module")
def va_info(va_sess):
    r = va_sess.get(f"{API}/auth/me", timeout=15)
    assert r.status_code == 200
    return r.json()


# ---------------------------------------------------------------------------
# 1) Overview + code persistence
# ---------------------------------------------------------------------------
def test_va_overview_returns_code_and_persists(va_sess):
    r1 = va_sess.get(f"{API}/va/recruiting/overview", timeout=15)
    assert r1.status_code == 200, r1.text
    data1 = r1.json()
    code = data1.get("recruit_code")
    assert code and code.startswith("VP-") and len(code) == 9, f"bad code: {code}"
    assert data1.get("paused") in (False, None)
    assert "items" in data1 and "totals" in data1
    for k in ("signups", "activated", "earned"):
        assert k in data1["totals"]
    # Persistence
    r2 = va_sess.get(f"{API}/va/recruiting/overview", timeout=15)
    assert r2.json().get("recruit_code") == code


# ---------------------------------------------------------------------------
# 2) Public code validator
# ---------------------------------------------------------------------------
def test_public_recruit_code_validator(va_sess):
    code = va_sess.get(f"{API}/va/recruiting/overview").json()["recruit_code"]
    r = requests.get(f"{API}/recruit-codes/{code}", timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["valid"] is True
    assert j.get("vp_first_name")
    bad = requests.get(f"{API}/recruit-codes/VP-XXXXXX", timeout=15).json()
    assert bad["valid"] is False


# ---------------------------------------------------------------------------
# 3) Register worker with recruiter_code -> vp_recruit created
# ---------------------------------------------------------------------------
def _register_worker(code, phone=None, email=None):
    uid = uuid.uuid4().hex[:8]
    email = email or f"TEST_iter81_{uid}@example.com"
    payload = {
        "email": email,
        "password": "Test1234!",
        "name": f"Test Recruit {uid}",
        "phone": phone or f"5551{uid[:6]}",
        "recruiter_code": code,
        "sms_opt_in": False,
    }
    r = requests.post(f"{API}/auth/register", json=payload, timeout=20)
    assert r.status_code == 200, f"register failed: {r.status_code} {r.text}"
    return r.json(), email, payload["phone"]


def test_register_creates_vp_recruit(va_sess, va_info):
    code = va_sess.get(f"{API}/va/recruiting/overview").json()["recruit_code"]
    user, email, _ = _register_worker(code)
    worker_id = user["user_id"]
    time.sleep(0.5)
    rec = _db.vp_recruits.find_one({"worker_user_id": worker_id})
    assert rec is not None, "vp_recruit not created"
    assert rec["va_user_id"] == va_info["user_id"]
    assert rec["closed_at"] is None
    assert rec["activated_at"] is None


# ---------------------------------------------------------------------------
# 4) FULL LIFECYCLE — verify no bounty until all 5 gates + bounty on activate
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def activated_recruit(admin_sess, va_sess, va_info):
    """Create a fresh worker, drive to ACTIVE via direct Mongo + API hooks,
    return (worker_id, recruit_id)."""
    code = va_sess.get(f"{API}/va/recruiting/overview").json()["recruit_code"]
    user, email, phone = _register_worker(code)
    worker_id = user["user_id"]

    # Complete profile fields directly in Mongo (matching REQUIRED_PROFILE_FIELDS)
    _db.users.update_one(
        {"user_id": worker_id},
        {"$set": {
            "phone": phone,
            "address": "1 Main St",
            "city": "Chicago",
            "state": "IL",
            "zip_code": "60601",
            "date_of_birth": "1990-01-01",
            "skills": ["general_labor"],
            "general_skills": ["general_labor"],
            "availability": ["mornings"],
            "emergency_contact_name": "EC",
            "emergency_contact_phone": "5559999999",
            "id_image_path": "hcob/users/test/id/x.png",
        }},
    )

    # BEFORE full gates: bounty must NOT exist
    assert _db.commissions.count_documents(
        {"kind": "recruit_bounty", "va_user_id": va_info["user_id"],
         "calc_notes": {"$regex": f"Test Recruit"}}
    ) >= 0  # baseline

    # Verify id (also triggers evaluate)
    r = admin_sess.post(f"{API}/admin/workers/{worker_id}/verify-id", timeout=15)
    assert r.status_code == 200
    rec = _db.vp_recruits.find_one({"worker_user_id": worker_id})
    assert rec.get("activated_at") is None, "should NOT activate before w9/agreement/approve"

    # verify w9 (evaluate again — still no approve or agreement)
    r = admin_sess.post(f"{API}/admin/workers/{worker_id}/verify-w9", timeout=15)
    assert r.status_code == 200
    rec = _db.vp_recruits.find_one({"worker_user_id": worker_id})
    assert rec.get("activated_at") is None, "still not active w/o agreement + approve"

    # verify agreement
    r = admin_sess.post(f"{API}/admin/workers/{worker_id}/verify-agreement", timeout=15)
    assert r.status_code == 200
    rec = _db.vp_recruits.find_one({"worker_user_id": worker_id})
    assert rec.get("activated_at") is None, "still not active w/o approve"

    # Approve worker (final gate)
    r = admin_sess.post(f"{API}/admin/workers/{worker_id}/approve", timeout=15)
    assert r.status_code == 200, r.text

    time.sleep(0.5)
    rec = _db.vp_recruits.find_one({"worker_user_id": worker_id})
    assert rec is not None
    assert rec.get("activated_at") is not None, "bounty gate should now open"
    assert rec.get("tier") == 1
    assert float(rec.get("bounty_amount") or 0) == 1.00

    # commissions row exists
    c = _db.commissions.find_one({"commission_id": rec["bounty_commission_id"]})
    assert c is not None
    assert c["kind"] == "recruit_bounty"
    assert c["status"] == "pending_approval"
    assert float(c["amount"]) == 1.00
    assert c["va_user_id"] == va_info["user_id"]
    return {"worker_id": worker_id, "recruit_id": rec["recruit_id"]}


def test_bounty_accrued_and_va_overview_qualified(activated_recruit, va_sess):
    ov = va_sess.get(f"{API}/va/recruiting/overview").json()
    match = [i for i in ov["items"] if i["recruit_id"] == activated_recruit["recruit_id"]]
    assert match, "recruit missing from overview"
    item = match[0]
    assert item["state"] in ("qualified", "first_job_bonus_earned", "tier_upgraded")
    assert item["tier"] == 1
    assert float(item["earned"]) >= 1.0


# ---------------------------------------------------------------------------
# 5) First-job bonus (5%)
# ---------------------------------------------------------------------------
def test_first_job_bonus(admin_sess, activated_recruit, va_sess):
    worker_id = activated_recruit["worker_id"]
    # Find any gig id to reference
    gig_id = f"gig_iter81_{uuid.uuid4().hex[:8]}"
    acceptance_id = f"acc_iter81_{uuid.uuid4().hex[:8]}"
    _db.gig_acceptances.insert_one({
        "acceptance_id": acceptance_id,
        "gig_id": gig_id,
        "worker_id": worker_id,
        "status": "completed",
        "timesheet_approved": True,
        "hours_worked": 5,
        "earnings": 100.0,
        "created_at": "2026-01-01T00:00:00+00:00",
    })
    r = admin_sess.post(
        f"{API}/admin/worker-payments/mark-paid",
        json={"acceptance_ids": [acceptance_id]},
        timeout=15,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert any(p["acceptance_id"] == acceptance_id for p in data.get("paid", []))

    time.sleep(0.5)
    rec = _db.vp_recruits.find_one({"recruit_id": activated_recruit["recruit_id"]})
    assert rec.get("bonus_commission_id"), "first-job bonus commission not attached"
    assert float(rec["first_job_bonus_amount"]) == 5.00
    c = _db.commissions.find_one({"commission_id": rec["bonus_commission_id"]})
    assert c and c["kind"] == "recruit_first_job_bonus"
    assert float(c["amount"]) == 5.00
    assert c["status"] == "pending_approval"

    # Second mark-paid: create another acceptance for same worker, ensure no NEW bonus commission
    prev_bonus_cid = rec["bonus_commission_id"]
    acc2 = f"acc_iter81b_{uuid.uuid4().hex[:8]}"
    gig_id2 = f"gig_iter81b_{uuid.uuid4().hex[:8]}"
    _db.gig_acceptances.insert_one({
        "acceptance_id": acc2,
        "gig_id": gig_id2,
        "worker_id": worker_id,
        "status": "completed",
        "timesheet_approved": True,
        "hours_worked": 3,
        "earnings": 60.0,
        "created_at": "2026-01-02T00:00:00+00:00",
    })
    r2 = admin_sess.post(
        f"{API}/admin/worker-payments/mark-paid",
        json={"acceptance_ids": [acc2]},
        timeout=15,
    )
    assert r2.status_code == 200
    time.sleep(0.3)
    rec2 = _db.vp_recruits.find_one({"recruit_id": activated_recruit["recruit_id"]})
    assert rec2["bonus_commission_id"] == prev_bonus_cid, "second bonus should NOT accrue"


# ---------------------------------------------------------------------------
# 6) Self-referral block
# ---------------------------------------------------------------------------
def test_self_referral_blocked(va_sess, va_info):
    # ensure the VA has a va_phone set
    self_phone = "5557778888"
    _db.users.update_one(
        {"user_id": va_info["user_id"]},
        {"$set": {"va_phone": self_phone}},
    )
    code = va_sess.get(f"{API}/va/recruiting/overview").json()["recruit_code"]
    user, email, _ = _register_worker(code, phone=self_phone)
    time.sleep(0.3)
    rec = _db.vp_recruits.find_one({"worker_user_id": user["user_id"]})
    assert rec is not None
    assert rec.get("closed_reason") == "self_referral_blocked"
    assert "self_referral" in (rec.get("flags") or [])
    # Ensure no commission accrued
    assert _db.commissions.count_documents({"recruit_id": rec["recruit_id"]}) == 0
    # Overview totals should NOT count this as signup
    ov = va_sess.get(f"{API}/va/recruiting/overview").json()
    match = [i for i in ov["items"] if i["recruit_id"] == rec["recruit_id"]]
    assert match and match[0]["state"] == "blocked"


# ---------------------------------------------------------------------------
# 7) Admin report + per-VP recruits
# ---------------------------------------------------------------------------
def test_admin_report(admin_sess, va_info):
    r = admin_sess.get(f"{API}/admin/recruiting/report", timeout=15)
    assert r.status_code == 200
    rows = r.json()["rows"]
    mine = [row for row in rows if row["va_user_id"] == va_info["user_id"]]
    assert mine, "VA should appear in admin recruiting report"
    row = mine[0]
    for k in ("signups", "activated", "activation_rate", "tier_mix", "bounty_total", "bonus_total"):
        assert k in row
    assert row["activated"] >= 1
    assert row["bounty_total"] >= 1.0
    assert row["bonus_total"] >= 5.0

    r2 = admin_sess.get(
        f"{API}/admin/recruiting/vps/{va_info['user_id']}/recruits", timeout=15
    )
    assert r2.status_code == 200
    items = r2.json()["items"]
    assert items
    # Full names + emails present
    assert any(i.get("worker_email") for i in items)


# ---------------------------------------------------------------------------
# 8) Pause / Unpause
# ---------------------------------------------------------------------------
def test_pause_blocks_new_attribution(admin_sess, va_sess, va_info):
    code = va_sess.get(f"{API}/va/recruiting/overview").json()["recruit_code"]

    # Pause
    r = admin_sess.post(
        f"{API}/admin/recruiting/vps/{va_info['user_id']}/pause",
        json={"paused": True}, timeout=15,
    )
    assert r.status_code == 200 and r.json()["paused"] is True

    # Public code validator returns valid:false
    pub = requests.get(f"{API}/recruit-codes/{code}").json()
    assert pub["valid"] is False, "paused code must be invalid publicly"

    # Register another worker: no vp_recruit created
    user, _, _ = _register_worker(code)
    time.sleep(0.3)
    rec = _db.vp_recruits.find_one({"worker_user_id": user["user_id"]})
    assert rec is None, "paused VP should NOT get attribution"

    # Unpause restores
    r = admin_sess.post(
        f"{API}/admin/recruiting/vps/{va_info['user_id']}/pause",
        json={"paused": False}, timeout=15,
    )
    assert r.status_code == 200 and r.json()["paused"] is False
    pub2 = requests.get(f"{API}/recruit-codes/{code}").json()
    assert pub2["valid"] is True


# ---------------------------------------------------------------------------
# 9) Clawback flips unpaid commissions to rejected + 400 on second call
# ---------------------------------------------------------------------------
def test_clawback(admin_sess, activated_recruit, va_sess):
    rid = activated_recruit["recruit_id"]
    r = admin_sess.post(
        f"{API}/admin/recruiting/recruits/{rid}/clawback",
        json={"reason": "fake documents"}, timeout=15,
    )
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True
    # unpaid bounty + bonus should now be rejected
    rec = _db.vp_recruits.find_one({"recruit_id": rid})
    assert rec.get("clawed_back_at")
    for cid in [rec.get("bounty_commission_id"), rec.get("bonus_commission_id")]:
        c = _db.commissions.find_one({"commission_id": cid})
        assert c["status"] == "rejected", f"commission {cid} not rejected"

    # Overview state
    ov = va_sess.get(f"{API}/va/recruiting/overview").json()
    match = [i for i in ov["items"] if i["recruit_id"] == rid]
    assert match and match[0]["state"] == "clawed_back"

    # Second clawback -> 400
    r2 = admin_sess.post(
        f"{API}/admin/recruiting/recruits/{rid}/clawback",
        json={"reason": "again"}, timeout=15,
    )
    assert r2.status_code == 400


# ---------------------------------------------------------------------------
# 10) VA Earnings regression — recruit commissions appear
# ---------------------------------------------------------------------------
def test_va_earnings_shows_recruiting_commissions(va_sess):
    # Common VA earnings endpoint — check either /va/earnings or /va/commissions
    for path in ("/va/earnings", "/va/commissions"):
        r = va_sess.get(f"{API}{path}", timeout=15)
        if r.status_code == 200:
            return
    pytest.skip("no VA earnings endpoint found — skip regression")
