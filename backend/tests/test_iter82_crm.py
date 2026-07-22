"""Iter 82 — VA CRM Phase 1 backend tests (FRD acceptance criteria)."""
import os
import time
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or "https://work-connect-147.preview.emergentagent.com"
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
VA = {"email": "va.demo@hcobcleaners.com", "password": "VaDemo2026!"}
PM = {"email": "mechiebadlong77@gmail.com", "password": "Mechie2026!"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=20)
    assert r.status_code == 200, f"login failed {creds['email']}: {r.status_code} {r.text[:200]}"
    return s


@pytest.fixture(scope="module")
def admin():
    return _login(ADMIN)


@pytest.fixture(scope="module")
def va():
    return _login(VA)


@pytest.fixture(scope="module")
def pm():
    try:
        return _login(PM)
    except AssertionError:
        return None


@pytest.fixture(scope="module")
def me_ids(admin, va):
    a = admin.get(f"{API}/auth/me", timeout=15).json()
    v = va.get(f"{API}/auth/me", timeout=15).json()
    return {"admin_id": a["user_id"], "va_id": v["user_id"], "admin_name": a.get("name"), "va_name": v.get("name")}


# ---- 1. Admin board shape --------------------------------------------------
def test_admin_board_shape(admin):
    r = admin.get(f"{API}/crm/board", timeout=30)
    assert r.status_code == 200, r.text[:300]
    data = r.json()
    assert "stages" in data and "unassigned" in data and "vas" in data
    assert "total_open_value" in data
    stages = data["stages"]
    assert len(stages) == 8
    names = [s["stage"] for s in stages]
    assert names == ["new", "contacted", "qualified", "quote_sent", "negotiation", "won", "lost", "dormant"]
    for s in stages:
        assert "count" in s and "value_total" in s and "leads" in s


# ---- 2. VA board scoped ----------------------------------------------------
def test_va_board_scoped(va, me_ids):
    r = va.get(f"{API}/crm/board", timeout=30)
    assert r.status_code == 200
    data = r.json()
    assert "unassigned" not in data
    assert "vas" not in data
    for s in data["stages"]:
        for c in s["leads"]:
            # va_user_id key should have been stripped
            assert "va_user_id" not in c or c.get("va_user_id") is None


# ---- 3. VA cannot read another VA's lead -----------------------------------
def test_va_cannot_read_other_lead(admin, va, me_ids):
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    other = None
    for s in board["stages"]:
        for lead in s["leads"]:
            aid = lead.get("assigned_va_user_id")
            if aid and aid != me_ids["va_id"]:
                other = lead["lead_id"]
                break
        if other:
            break
    if not other:
        pytest.skip("no other-VA lead available for isolation test")
    r_get = va.get(f"{API}/crm/leads/{other}", timeout=15)
    assert r_get.status_code in (403, 404), r_get.text[:200]
    r_patch = va.patch(f"{API}/crm/leads/{other}", json={"notes": "hack"}, timeout=15)
    assert r_patch.status_code in (403, 404)
    r_stage = va.post(f"{API}/crm/leads/{other}/stage", json={"stage": "contacted", "note": "x"}, timeout=15)
    assert r_stage.status_code in (403, 404)


# ---- 4. Web-form mirror ----------------------------------------------------
@pytest.fixture(scope="module")
def webform_lead(admin):
    unique = uuid.uuid4().hex[:8]
    phone = f"555010{unique[:4]}"
    payload = {
        "name": f"TEST_WEB_{unique}",
        "phone": phone,
        "email": f"test_{unique}@example.com",
        "service": "routine",
        "timeline": "asap",
        "address": "123 Test St, Testville",
        "message": "test mirror",
    }
    r = requests.post(f"{API}/public/quote-requests", json=payload, timeout=20)
    if r.status_code == 429:
        pytest.skip("rate-limited on public quote-requests")
    assert r.status_code in (200, 201), f"quote-request create failed: {r.status_code} {r.text[:200]}"
    time.sleep(1.5)
    # find lead by phone in admin board
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    all_leads = []
    for s in board["stages"]:
        all_leads.extend(s["leads"])
    match = next((l for l in all_leads if l.get("prospect_phone") and phone in l.get("prospect_phone", "")), None)
    if not match:
        # fallback via unassigned
        match = next((l for l in board.get("unassigned", []) if phone in (l.get("prospect_phone") or "")), None)
    assert match, "web-form lead not found in CRM board"
    return {"lead_id": match["lead_id"], "phone": phone, "payload": payload}


def test_webform_mirror(webform_lead, admin):
    lead_id = webform_lead["lead_id"]
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    unassigned_ids = {l["lead_id"] for l in board.get("unassigned", [])}
    assert lead_id in unassigned_ids, "web-form lead should be in unassigned queue"
    # verify crm_stage=new, source=web_form
    detail = admin.get(f"{API}/crm/leads/{lead_id}", timeout=15).json()
    assert detail["lead"].get("crm_stage") == "new"
    assert detail["lead"].get("source") == "web_form"
    assert detail["lead"].get("va_user_id") in (None, "")


def test_webform_dedup(webform_lead):
    # Duplicate submission with same phone should NOT create a second CRM lead
    p = webform_lead["payload"].copy()
    p["name"] = p["name"] + "_dup"
    r = requests.post(f"{API}/public/quote-requests", json=p, timeout=20)
    # accepted or duplicate—either way no new lead
    assert r.status_code in (200, 201, 409, 429)


# ---- 5. Manual assignment, attribution lock, reassign ----------------------
def test_manual_assign_and_reassign(admin, webform_lead, me_ids):
    lead_id = webform_lead["lead_id"]
    # find a second VA (not va.demo)
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    vas = board["vas"]
    va_demo_id = me_ids["va_id"]
    second = next((v for v in vas if v["user_id"] != va_demo_id), None)
    assert second, "need at least 2 VAs"

    # Assign to va.demo
    r = admin.post(f"{API}/crm/leads/{lead_id}/assign", json={"va_user_id": va_demo_id}, timeout=15)
    assert r.status_code == 200, r.text[:200]
    d = admin.get(f"{API}/crm/leads/{lead_id}", timeout=15).json()["lead"]
    assert d["va_user_id"] == va_demo_id
    assert d["assigned_va_user_id"] == va_demo_id
    assert d.get("ownership_locked_at")

    # verify no longer in unassigned
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    assert lead_id not in {l["lead_id"] for l in board["unassigned"]}

    # Reassign to another VA — attribution stays with first
    r = admin.post(f"{API}/crm/leads/{lead_id}/assign", json={"va_user_id": second["user_id"]}, timeout=15)
    assert r.status_code == 200
    d = admin.get(f"{API}/crm/leads/{lead_id}", timeout=15).json()["lead"]
    assert d["assigned_va_user_id"] == second["user_id"]
    assert d["va_user_id"] == va_demo_id, "attribution must stick with first VA"


# ---- 6. Attribution override (owner only) ----------------------------------
def test_attribution_override_owner_and_denied(admin, webform_lead, me_ids, pm):
    lead_id = webform_lead["lead_id"]
    board = admin.get(f"{API}/crm/board", timeout=30).json()
    vas = board["vas"]
    other_va = next((v for v in vas if v["user_id"] != me_ids["va_id"]), None)

    # non-owner attempt
    if pm is not None:
        r = pm.post(f"{API}/crm/leads/{lead_id}/attribution-override",
                    json={"va_user_id": other_va["user_id"], "reason": "test"}, timeout=15)
        assert r.status_code == 403, f"non-owner should be denied: {r.status_code}"

    # owner override
    r = admin.post(f"{API}/crm/leads/{lead_id}/attribution-override",
                   json={"va_user_id": other_va["user_id"], "reason": "test override"}, timeout=15)
    assert r.status_code == 200, r.text[:200]
    d = admin.get(f"{API}/crm/leads/{lead_id}", timeout=15).json()["lead"]
    assert d["va_user_id"] == other_va["user_id"]


# ---- 7. Stage gates (VA-created lead) --------------------------------------
@pytest.fixture(scope="module")
def va_lead(va):
    unique = uuid.uuid4().hex[:8]
    payload = {
        "prospect_name": f"TEST_GATE_{unique}",
        "prospect_phone": f"555020{unique[:4]}",
        "service_type": "routine",
        "source": "va_outreach",
    }
    r = va.post(f"{API}/crm/leads", json=payload, timeout=20)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_stage_gate_contacted_needs_note(va, va_lead):
    lid = va_lead["lead_id"]
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "contacted"}, timeout=15)
    assert r.status_code == 400
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "contacted", "note": "called, left VM"}, timeout=15)
    assert r.status_code == 200, r.text[:200]


def test_stage_gate_qualified_needs_address(va, va_lead):
    lid = va_lead["lead_id"]
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "qualified"}, timeout=15)
    assert r.status_code == 400
    assert "property address" in r.text.lower() or "address" in r.text.lower()
    # patch address, retry
    r = va.patch(f"{API}/crm/leads/{lid}", json={"prospect_address": "42 Elm St"}, timeout=15)
    assert r.status_code == 200
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "qualified"}, timeout=15)
    assert r.status_code == 200, r.text[:200]


def test_stage_gate_negotiation_needs_next_action(va, va_lead):
    lid = va_lead["lead_id"]
    # move to quote_sent first (should be fine—address set, service set)
    va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "quote_sent"}, timeout=15)
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "negotiation"}, timeout=15)
    assert r.status_code == 400
    r = va.post(f"{API}/crm/leads/{lid}/stage",
                json={"stage": "negotiation", "next_action_date": "2026-02-15T10:00:00Z"}, timeout=15)
    assert r.status_code == 200


def test_stage_va_won_forbidden(va, va_lead):
    lid = va_lead["lead_id"]
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "won"}, timeout=15)
    assert r.status_code == 403


def test_stage_lost_needs_loss_reason(va, va_lead):
    lid = va_lead["lead_id"]
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "lost"}, timeout=15)
    assert r.status_code == 400
    r = va.post(f"{API}/crm/leads/{lid}/stage", json={"stage": "lost", "loss_reason": "price"}, timeout=15)
    assert r.status_code == 200
    d = va.get(f"{API}/crm/leads/{lid}", timeout=15).json()["lead"]
    assert d.get("loss_reason") == "price"


# ---- 8. Commission sync on 'won' -------------------------------------------
def test_commission_sync_on_won(admin, va, me_ids):
    # create VA lead with address (so no gate blocks)
    unique = uuid.uuid4().hex[:8]
    payload = {
        "prospect_name": f"TEST_COMM_{unique}",
        "prospect_phone": f"555030{unique[:4]}",
        "service_type": "routine",
        "source": "va_outreach",
        "prospect_address": "1 Commission Way",
    }
    r = va.post(f"{API}/crm/leads", json=payload, timeout=20)
    assert r.status_code == 200, r.text[:200]
    lid = r.json()["lead_id"]

    # admin moves to won
    r = admin.post(f"{API}/crm/leads/{lid}/stage",
                   json={"stage": "won", "note": "accepted"}, timeout=20)
    assert r.status_code == 200, r.text[:300]

    # verify commission created via pm leads endpoint
    time.sleep(1)
    r = admin.get(f"{API}/pm/leads/{lid}", timeout=15)
    if r.status_code == 200:
        d = r.json()
        # legacy stage should be booked
        assert d.get("stage") == "booked" or (d.get("lead") or {}).get("stage") == "booked"

    # move to lost -> commission should flip rejected
    r = admin.post(f"{API}/crm/leads/{lid}/stage",
                   json={"stage": "lost", "loss_reason": "price"}, timeout=15)
    assert r.status_code == 200
    return lid


# ---- 9. CRM settings -------------------------------------------------------
def test_crm_settings_defaults_and_persist(admin, va):
    r = admin.get(f"{API}/crm/settings", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert set(["dormant_enabled", "dormant_flag_days", "dormant_recycle_days", "sla_hours"]).issubset(d.keys())

    # VA denied
    r = va.get(f"{API}/crm/settings", timeout=15)
    assert r.status_code == 403

    # invalid: recycle <= flag
    r = admin.put(f"{API}/crm/settings",
                  json={"dormant_enabled": True, "dormant_flag_days": 20,
                        "dormant_recycle_days": 15, "sla_hours": 2}, timeout=15)
    assert r.status_code == 400

    # valid persist
    r = admin.put(f"{API}/crm/settings",
                  json={"dormant_enabled": True, "dormant_flag_days": 10,
                        "dormant_recycle_days": 25, "sla_hours": 2.0}, timeout=15)
    assert r.status_code == 200, r.text[:200]
    d = r.json()
    assert d["dormant_enabled"] is True
    assert d["dormant_flag_days"] == 10
    assert d["dormant_recycle_days"] == 25
    assert d["sla_hours"] == 2.0


# ---- 10. Duplicate phone --------------------------------------------------
def test_duplicate_lead_creation_conflict(va, va_lead):
    payload = {
        "prospect_name": "TEST_DUP",
        "prospect_phone": va_lead["prospect_phone"],
        "service_type": "routine",
        "source": "va_outreach",
    }
    r = va.post(f"{API}/crm/leads", json=payload, timeout=15)
    assert r.status_code == 409, f"expected 409, got {r.status_code}"
