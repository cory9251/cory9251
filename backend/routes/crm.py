"""HCOB VA CRM — Phase 1 (FRD: VA CRM & Lead Management Module).

Eight-stage CRM pipeline layered over the existing `va_leads` collection.
The legacy `stage` field (new_lead→…→paid) still drives the commission
engine UNCHANGED — CRM stage moves sync a mapped legacy stage and invoke the
exact same commission helpers pm.py uses. `crm_stage` is the CRM's source of
truth; `va_user_id` remains the locked first-touch commission attribution;
`assigned_va_user_id` is the working owner (reassignment never moves
attribution unless the Owner overrides with a logged reason).
"""
import asyncio
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional, get_args
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import get_current_user
from notifications import notify_admins
from va_commission import (
    LeadServiceType,
    require_program_manager_or_owner,
    require_owner,
    _normalize_phone,
    _normalize_email,
    _normalize_address,
    _find_duplicate_lead,
    _log_lead_activity,
    _log_violation,
    _serialize_lead,
    _ensure_commission_for_lead,
)

router = APIRouter(tags=["crm"])

CRM_STAGES = ["new", "contacted", "qualified", "quote_sent", "negotiation", "won", "lost", "dormant"]
STAGE_LABELS = {
    "new": "New", "contacted": "Contacted", "qualified": "Qualified",
    "quote_sent": "Quote Sent", "negotiation": "Negotiation",
    "won": "Won", "lost": "Lost", "dormant": "Dormant",
}
LOSS_REASONS = ["price", "timing", "competitor", "unresponsive", "out_of_area", "other"]
CRM_SOURCES = ["web_form", "va_outreach", "referral", "repeat_client", "inbound_call", "other"]
SERVICE_TYPES = set(get_args(LeadServiceType))

LEGACY_TO_CRM = {
    "new_lead": "new", "contacted": "contacted", "quoted": "quote_sent",
    "booked": "won", "completed": "won", "paid": "won", "lost": "lost",
}
# CRM → legacy sync (commission engine keys off the legacy stage — unchanged).
CRM_TO_LEGACY = {
    "new": "new_lead", "contacted": "contacted", "qualified": "contacted",
    "quote_sent": "quoted", "negotiation": "quoted", "won": "booked", "lost": "lost",
}
ADMIN_ONLY_STAGES = {"won", "dormant"}
COMMISSION_LOCKED_LEGACY = ("booked", "completed", "paid")
OPEN_CRM_STAGES = ("new", "contacted", "qualified", "quote_sent", "negotiation")
ACTIVITY_TYPES = ["call", "sms", "email", "note", "site_visit"]
SYSTEM_ACTOR = {"user_id": "system", "name": "System", "role": "system"}

CRM_SETTINGS_DEFAULTS = {
    "dormant_enabled": False,
    "dormant_flag_days": 14,
    "dormant_recycle_days": 30,
    "sla_hours": 4.0,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _sms_va(va_user_id: str, body: str) -> None:
    """SMS to a VA (Twilio A2P campaign — VA scope only, NEVER client contacts).
    Silently no-ops without creds/phone."""
    try:
        va = await db.users.find_one({"user_id": va_user_id}, {"va_phone": 1, "phone": 1})
        to = (va or {}).get("va_phone") or (va or {}).get("phone")
        if not to:
            return
        from notifications import _resolve_sms_creds, _send_sms_sync
        creds = await _resolve_sms_creds()
        await asyncio.to_thread(
            _send_sms_sync, creds["sid"], creds["token"], creds["from_"], to, body
        )
    except Exception:
        logger.exception("CRM VA SMS failed (non-fatal)")


ET = ZoneInfo("America/New_York")
BUSINESS_START, BUSINESS_END = 9, 17  # Mon–Fri, 9a–5p ET


def business_hours_elapsed(start_iso: str, now: Optional[datetime] = None) -> float:
    """Business hours between two instants (Mon–Fri 9–17 ET)."""
    try:
        start = datetime.fromisoformat(start_iso)
        if not start.tzinfo:
            start = start.replace(tzinfo=timezone.utc)
    except Exception:
        return 0.0
    end = now or datetime.now(timezone.utc)
    if start >= end:
        return 0.0
    s, e = start.astimezone(ET), end.astimezone(ET)
    total = 0.0
    cur = s
    while cur.date() <= e.date():
        if cur.weekday() < 5:
            day_start = cur.replace(hour=BUSINESS_START, minute=0, second=0, microsecond=0)
            day_end = cur.replace(hour=BUSINESS_END, minute=0, second=0, microsecond=0)
            lo = max(cur, day_start) if cur.date() == s.date() else day_start
            hi = min(e, day_end) if cur.date() == e.date() else day_end
            if hi > lo:
                total += (hi - lo).total_seconds() / 3600
        cur = (cur + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return total


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------
async def _crm_user(user: dict = Depends(get_current_user)) -> dict:
    role = user.get("role")
    if role == "admin":
        return user
    if role == "va":
        if (user.get("va_status") or "pending") != "approved":
            raise HTTPException(403, "VA account pending approval — CRM unlocks once approved.")
        return user
    raise HTTPException(403, "CRM access required")


def _deny_read_only(user: dict) -> None:
    if user.get("role") == "admin" and user.get("is_read_only"):
        raise HTTPException(403, "Read-only admin — cannot modify leads")


async def _get_lead_guarded(lead_id: str, user: dict, write: bool = False) -> dict:
    lead = await db.va_leads.find_one({"lead_id": lead_id})
    if not lead or (lead.get("deleted_at") not in (None, "")):
        raise HTTPException(404, "Lead not found")
    if user["role"] == "admin":
        if write:
            _deny_read_only(user)
        return lead
    owner = lead.get("assigned_va_user_id") or lead.get("va_user_id")
    if owner != user["user_id"]:
        raise HTTPException(403, "Not your lead")
    return lead


def _crm_stage_of(lead: dict) -> str:
    return lead.get("crm_stage") or LEGACY_TO_CRM.get(lead.get("stage"), "new")


def _lead_value(lead: dict) -> float:
    for k in ("est_value", "job_value", "estimated_budget"):
        v = lead.get(k)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return 0.0


def _card(lead: dict) -> dict:
    out = _serialize_lead(lead)
    out["crm_stage"] = _crm_stage_of(lead)
    out["value"] = _lead_value(lead)
    st = out["crm_stage"]
    nad = lead.get("next_action_date")
    out["overdue"] = bool(nad and st in OPEN_CRM_STAGES and nad < date.today().isoformat())
    out["sla_state"] = None
    if st in OPEN_CRM_STAGES and lead.get("assigned_va_user_id") and not lead.get("first_contact_at"):
        if int(lead.get("sla_breach_count") or 0) > 0:
            out["sla_state"] = "breached"
        elif lead.get("sla_warned"):
            out["sla_state"] = "warning"
        elif lead.get("sla_started_at"):
            out["sla_state"] = "running"
    return out


async def _notify_user(user_id: str, title: str, body: str, url: Optional[str] = None) -> None:
    await db.notifications.insert_one({
        "notification_id": f"ntf_{uuid.uuid4().hex[:12]}",
        "user_id": user_id, "title": title, "body": body,
        "url": url, "read": False, "created_at": _now_iso(),
    })


# ---------------------------------------------------------------------------
# Startup backfill + web-form mirror (called from server.py)
# ---------------------------------------------------------------------------
async def backfill_crm_leads() -> int:
    n = 0
    async for lead in db.va_leads.find({"crm_stage": {"$exists": False}}):
        crm_stage = LEGACY_TO_CRM.get(lead.get("stage"), "new")
        est = lead.get("job_value") if lead.get("job_value") is not None else lead.get("estimated_budget")
        await db.va_leads.update_one(
            {"lead_id": lead["lead_id"]},
            {"$set": {
                "crm_stage": crm_stage,
                "crm_stage_history": [{
                    "from": None, "to": crm_stage, "at": lead.get("created_at") or _now_iso(),
                    "by": "migration", "by_name": "System",
                    "note": f"Backfilled from legacy stage '{lead.get('stage')}'",
                }],
                "est_value": est,
                "assigned_va_user_id": lead.get("assigned_va_user_id") or lead.get("va_user_id"),
                "assigned_va_name": lead.get("assigned_va_name") or lead.get("va_name"),
                "next_action_date": lead.get("next_action_date"),
                "loss_reason": lead.get("loss_reason"),
            }},
        )
        n += 1
    if n:
        logger.info(f"CRM backfill: initialized crm_stage on {n} leads")
    # Phase 2 backfill — seed activity/SLA fields WITHOUT triggering an SLA
    # storm: pre-existing leads only get an SLA clock on their next assignment.
    m = 0
    async for lead in db.va_leads.find({"last_activity_at": {"$exists": False}}):
        ref = lead.get("updated_at") or lead.get("created_at") or _now_iso()
        sets = {
            "last_activity_at": ref,
            "sla_warned": lead.get("sla_warned", False),
            "sla_breach_count": lead.get("sla_breach_count", 0),
        }
        if "sla_started_at" not in lead:
            sets["sla_started_at"] = None
        if "first_contact_at" not in lead:
            sets["first_contact_at"] = ref if _crm_stage_of(lead) != "new" else None
        await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {"$set": sets})
        m += 1
    if m:
        logger.info(f"CRM backfill (phase 2): seeded activity/SLA fields on {m} leads")
    return n


async def create_lead_from_quote_request(qr: dict) -> Optional[str]:
    """FR-1/FR-5 mirror — every customer web-form request also lands in the
    CRM unassigned queue (source=web_form). Requests/Quotes tabs unchanged."""
    phone_norm = _normalize_phone(qr.get("phone"))
    email_norm = _normalize_email(qr.get("email"))
    dupe = await _find_duplicate_lead(phone_norm, email_norm, "web_form")
    if dupe:
        logger.info(f"CRM mirror skipped for {qr.get('quote_id')} — duplicate of {dupe.get('lead_id')}")
        return None
    now = _now_iso()
    lead_id = f"lead_{uuid.uuid4().hex[:12]}"
    await db.va_leads.insert_one({
        "lead_id": lead_id,
        "va_user_id": None,
        "va_name": None,
        "assigned_va_user_id": None,
        "assigned_va_name": None,
        "prospect_name": (qr.get("name") or "").strip(),
        "prospect_phone": (qr.get("phone") or "").strip(),
        "prospect_phone_norm": phone_norm,
        "prospect_email": (qr.get("email") or "").strip(),
        "prospect_email_norm": email_norm,
        "prospect_address": (qr.get("address") or "").strip(),
        "prospect_address_norm": _normalize_address(qr.get("address")),
        "service_type": "unknown",
        "service_type_raw": (qr.get("service") or "").strip() or None,
        "property_size": None,
        "estimated_budget": None,
        "est_value": None,
        "is_recurring": False,
        "preferred_datetime": None,
        "source": "web_form",
        "notes": (qr.get("message") or "").strip(),
        "quote_request_id": qr.get("quote_id"),
        "stage": "new_lead",
        "stage_history": [{"stage": "new_lead", "at": now, "by": "web_form"}],
        "stage_changed_at": now,
        "crm_stage": "new",
        "crm_stage_history": [{
            "from": None, "to": "new", "at": now,
            "by": "web_form", "by_name": "Web Form",
            "note": f"Created from customer request {qr.get('quote_id')}",
        }],
        "next_action_date": None,
        "last_activity_at": now,
        "first_contact_at": None,
        "sla_started_at": None,
        "sla_warned": False,
        "sla_breach_count": 0,
        "job_value": None,
        "job_profit": None,
        "ownership_locked_at": None,
        "created_at": now,
        "updated_at": now,
    })
    return lead_id


# ---------------------------------------------------------------------------
# Board / lists
# ---------------------------------------------------------------------------
@router.get("/crm/board")
async def crm_board(
    va: Optional[str] = None,
    source: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(_crm_user),
):
    is_admin = user["role"] == "admin"
    query: dict = {"deleted_at": {"$in": [None, ""]}}
    if is_admin:
        if va:
            query["assigned_va_user_id"] = va
    else:
        query["assigned_va_user_id"] = user["user_id"]
    if source:
        query["source"] = source
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [
            {"prospect_name": rx}, {"prospect_phone": rx}, {"prospect_email": rx},
        ]

    leads = await db.va_leads.find(query).sort("updated_at", -1).to_list(2000)
    by_stage: dict = {s: [] for s in CRM_STAGES}
    unassigned = []
    for lead in leads:
        card = _card(lead)
        if not is_admin:
            card.pop("va_user_id", None)
        st = card["crm_stage"] if card["crm_stage"] in by_stage else "new"
        by_stage[st].append(card)
        if is_admin and not lead.get("assigned_va_user_id"):
            unassigned.append(card)

    stages = [
        {
            "stage": s,
            "label": STAGE_LABELS[s],
            "count": len(by_stage[s]),
            "value_total": round(sum(c["value"] for c in by_stage[s]), 2),
            "leads": by_stage[s],
        }
        for s in CRM_STAGES
    ]
    resp = {
        "stages": stages,
        "total_open_value": round(
            sum(c["value"] for s in ("new", "contacted", "qualified", "quote_sent", "negotiation") for c in by_stage[s]), 2
        ),
    }
    if is_admin:
        resp["unassigned"] = unassigned
        vas = await db.users.find(
            {"role": "va", "va_status": "approved"}, {"_id": 0, "user_id": 1, "name": 1}
        ).sort("name", 1).to_list(500)
        resp["vas"] = vas
    return resp


@router.get("/crm/leads/{lead_id}")
async def crm_lead_detail(lead_id: str, user: dict = Depends(_crm_user)):
    lead = await _get_lead_guarded(lead_id, user)
    activity = []
    async for a in db.va_lead_activity.find({"lead_id": lead_id}).sort("created_at", -1).limit(100):
        activity.append({k: v for k, v in a.items() if k != "_id"})
    card = _card(lead)
    if user["role"] != "admin":
        card.pop("va_user_id", None)
    return {
        "lead": card,
        "crm_history": list(reversed(lead.get("crm_stage_history") or [])),
        "activity": activity,
    }


# ---------------------------------------------------------------------------
# Create / edit
# ---------------------------------------------------------------------------
class CrmLeadIn(BaseModel):
    prospect_name: str = Field(min_length=2, max_length=120)
    prospect_phone: Optional[str] = Field(default=None, max_length=40)
    prospect_email: Optional[str] = Field(default=None, max_length=160)
    service_type: str
    source: str
    prospect_address: Optional[str] = Field(default=None, max_length=300)
    est_value: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=2000)
    assign_to: Optional[str] = None  # admin only


@router.post("/crm/leads")
async def crm_create_lead(payload: CrmLeadIn, user: dict = Depends(_crm_user)):
    _deny_read_only(user)
    if payload.service_type not in SERVICE_TYPES:
        raise HTTPException(400, "Unknown service type")
    if payload.source not in CRM_SOURCES:
        raise HTTPException(400, "Source must be one of: " + ", ".join(CRM_SOURCES))
    phone_norm = _normalize_phone(payload.prospect_phone)
    email_norm = _normalize_email(payload.prospect_email)
    if not phone_norm and not email_norm:
        raise HTTPException(400, "Phone or email required")
    addr_norm = _normalize_address(payload.prospect_address)
    is_admin = user["role"] == "admin"

    # Self-referral check (VA creators) — existing platform rule carries over.
    if not is_admin:
        va_addr_norm = _normalize_address(user.get("va_address"))
        if va_addr_norm and addr_norm and va_addr_norm == addr_norm:
            await _log_violation(user["user_id"], "self_referral", {
                "prospect_name": payload.prospect_name, "address": payload.prospect_address,
            }, flagged_by=user["user_id"])
            raise HTTPException(400, "Self-referral blocked: this address matches your registered address.")

    dupe = await _find_duplicate_lead(phone_norm, email_norm, user["user_id"])
    if dupe:
        if not is_admin:
            await _log_violation(user["user_id"], "duplicate_lead", {
                "prospect_name": payload.prospect_name,
                "original_lead_id": dupe.get("lead_id"),
            }, flagged_by=user["user_id"])
        raise HTTPException(409, {
            "code": "duplicate_lead",
            "message": (
                f"Already in the pipeline — submitted by {dupe.get('va_name') or 'the web form'} "
                f"on {(dupe.get('created_at') or '')[:10]} (stage: {_crm_stage_of(dupe)}). "
                "First touch keeps attribution."
            ),
        })

    # Attribution: VA creator = self. Admin creator: assign_to locks first touch.
    att_id, att_name = (user["user_id"], user.get("name")) if not is_admin else (None, None)
    if is_admin and payload.assign_to:
        va = await db.users.find_one({"user_id": payload.assign_to, "role": "va", "va_status": "approved"})
        if not va:
            raise HTTPException(400, "assign_to must be an approved VA")
        att_id, att_name = va["user_id"], va.get("name")

    now = _now_iso()
    lead_id = f"lead_{uuid.uuid4().hex[:12]}"
    doc = {
        "lead_id": lead_id,
        "va_user_id": att_id,
        "va_name": att_name,
        "assigned_va_user_id": att_id,
        "assigned_va_name": att_name,
        "prospect_name": payload.prospect_name.strip(),
        "prospect_phone": (payload.prospect_phone or "").strip(),
        "prospect_phone_norm": phone_norm,
        "prospect_email": (payload.prospect_email or "").strip(),
        "prospect_email_norm": email_norm,
        "prospect_address": (payload.prospect_address or "").strip(),
        "prospect_address_norm": addr_norm,
        "service_type": payload.service_type,
        "property_size": None,
        "estimated_budget": None,
        "est_value": payload.est_value,
        "is_recurring": False,
        "preferred_datetime": None,
        "source": payload.source,
        "notes": (payload.notes or "").strip(),
        "stage": "new_lead",
        "stage_history": [{"stage": "new_lead", "at": now, "by": user["user_id"]}],
        "stage_changed_at": now,
        "crm_stage": "new",
        "crm_stage_history": [{
            "from": None, "to": "new", "at": now,
            "by": user["user_id"], "by_name": user.get("name"), "note": "Lead created",
        }],
        "next_action_date": None,
        "last_activity_at": now,
        "first_contact_at": None,
        "sla_started_at": now if att_id else None,
        "sla_warned": False,
        "sla_breach_count": 0,
        "job_value": None,
        "job_profit": None,
        "ownership_locked_at": now if att_id else None,
        "created_at": now,
        "updated_at": now,
    }
    await db.va_leads.insert_one(doc)
    if not is_admin:
        await notify_admins(
            f"New CRM lead: {doc['prospect_name']}",
            f"{user.get('name') or 'A VA'} added a {payload.service_type} lead ({payload.source.replace('_', ' ')})",
            url="/ops/crm",
        )
    elif att_id:
        await _notify_user(att_id, f"New lead assigned: {doc['prospect_name']}",
                           f"{payload.service_type} · {payload.source.replace('_', ' ')} — first contact SLA clock is running.",
                           url="/va/crm")
    return _card(doc)


class CrmLeadPatch(BaseModel):
    est_value: Optional[float] = Field(default=None, ge=0)
    next_action_date: Optional[str] = None
    prospect_address: Optional[str] = Field(default=None, max_length=300)
    prospect_phone: Optional[str] = Field(default=None, max_length=40)
    prospect_email: Optional[str] = Field(default=None, max_length=160)
    service_type: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    clear_next_action: Optional[bool] = False


@router.patch("/crm/leads/{lead_id}")
async def crm_edit_lead(lead_id: str, payload: CrmLeadPatch, user: dict = Depends(_crm_user)):
    lead = await _get_lead_guarded(lead_id, user, write=True)
    updates: dict = {}
    if payload.service_type is not None:
        if payload.service_type not in SERVICE_TYPES:
            raise HTTPException(400, "Unknown service type")
        updates["service_type"] = payload.service_type
    if payload.est_value is not None:
        updates["est_value"] = float(payload.est_value)
    if payload.next_action_date is not None:
        updates["next_action_date"] = payload.next_action_date
    if payload.clear_next_action:
        updates["next_action_date"] = None
    if payload.prospect_address is not None:
        updates["prospect_address"] = payload.prospect_address.strip()
        updates["prospect_address_norm"] = _normalize_address(payload.prospect_address)
    if payload.prospect_phone is not None:
        updates["prospect_phone"] = payload.prospect_phone.strip()
        updates["prospect_phone_norm"] = _normalize_phone(payload.prospect_phone)
    if payload.prospect_email is not None:
        updates["prospect_email"] = payload.prospect_email.strip()
        updates["prospect_email_norm"] = _normalize_email(payload.prospect_email)
    if payload.notes is not None:
        updates["notes"] = payload.notes.strip()
    if not updates:
        return _card(lead)
    updates["updated_at"] = _now_iso()
    updates["last_activity_at"] = updates["updated_at"]
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": updates})
    await _log_lead_activity(lead_id=lead_id, kind="edited", actor=user,
                             detail={"fields": [k for k in updates if k != "updated_at"], "crm": True})
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    return _card(fresh)


# ---------------------------------------------------------------------------
# Stage engine — gates + immutable history + legacy/commission sync
# ---------------------------------------------------------------------------
class CrmStageIn(BaseModel):
    stage: str
    note: Optional[str] = Field(default=None, max_length=1000)
    loss_reason: Optional[str] = None
    loss_note: Optional[str] = Field(default=None, max_length=500)
    next_action_date: Optional[str] = None


@router.post("/crm/leads/{lead_id}/stage")
async def crm_move_stage(lead_id: str, payload: CrmStageIn, user: dict = Depends(_crm_user)):
    lead = await _get_lead_guarded(lead_id, user, write=True)
    target = payload.stage
    if target not in CRM_STAGES:
        raise HTTPException(400, "Unknown stage")
    current = _crm_stage_of(lead)
    if target == current:
        return _card(lead)
    is_admin = user["role"] == "admin"
    if target in ADMIN_ONLY_STAGES and not is_admin:
        raise HTTPException(403, f"Only Ops/Owner can mark a lead {STAGE_LABELS[target]}"
                                 + (" — it requires an accepted quote." if target == "won" else "."))
    if lead.get("stage") in COMMISSION_LOCKED_LEGACY and not is_admin:
        raise HTTPException(403, "This lead has active commissions — only Ops/Owner can move it now.")

    # ---- Stage gates (Section 4) -------------------------------------------
    note = (payload.note or "").strip()
    if target == "contacted" and not note:
        raise HTTPException(400, "Log your first outreach to advance — add a note (call / SMS / email summary).")
    missing = []
    if target in ("qualified", "quote_sent", "negotiation", "won"):
        if not lead.get("service_type") or lead.get("service_type") == "unknown":
            missing.append("service type")
        if not (lead.get("prospect_address") or "").strip():
            missing.append("property address")
    if target == "negotiation":
        if not (payload.next_action_date or lead.get("next_action_date")):
            missing.append("next-action date")
    if missing:
        raise HTTPException(400, f"Cannot move to {STAGE_LABELS[target]} yet — missing: " + ", ".join(missing) + ".")
    if target == "lost":
        if payload.loss_reason not in LOSS_REASONS:
            raise HTTPException(400, "Loss reason required: " + ", ".join(LOSS_REASONS))
        if payload.loss_reason == "other" and not (payload.loss_note or "").strip():
            raise HTTPException(400, "Add a short note explaining the loss (reason: other).")

    now = _now_iso()
    updates: dict = {"crm_stage": target, "updated_at": now, "last_activity_at": now}
    if target in ("contacted", "qualified", "quote_sent", "negotiation", "won") and not lead.get("first_contact_at"):
        updates["first_contact_at"] = now
    if payload.next_action_date:
        updates["next_action_date"] = payload.next_action_date
    if target == "lost":
        updates["loss_reason"] = payload.loss_reason
        updates["loss_note"] = (payload.loss_note or "").strip() or None
    history_entry = {
        "from": current, "to": target, "at": now,
        "by": user["user_id"], "by_name": user.get("name"),
        "note": note or None,
    }

    # Legacy stage sync — never regress finalized commission stages.
    legacy_target = CRM_TO_LEGACY.get(target)
    prev_legacy = lead.get("stage")
    push: dict = {"crm_stage_history": history_entry}
    if legacy_target and legacy_target != prev_legacy and prev_legacy not in ("completed", "paid"):
        updates["stage"] = legacy_target
        updates["stage_changed_at"] = now
        push["stage_history"] = {"stage": legacy_target, "at": now, "by": user["user_id"], "note": f"CRM: {STAGE_LABELS[target]}"}

    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": updates, "$push": push})
    await _log_lead_activity(lead_id=lead_id, kind="stage_changed", actor=user,
                             detail={"from": current, "to": target, "note": note or None, "crm": True})
    fresh = await db.va_leads.find_one({"lead_id": lead_id})

    # ---- Commission hooks — identical to the legacy pipeline (UNCHANGED engine)
    if target == "won" and prev_legacy not in COMMISSION_LOCKED_LEGACY and fresh.get("va_user_id"):
        await _ensure_commission_for_lead(fresh, target_status="calculating")
    if target == "lost":
        await db.commissions.update_many(
            {"lead_id": lead_id, "status": {"$in": ["calculating", "pending_approval"]}},
            {"$set": {"status": "rejected", "calc_notes": "Lead marked lost", "updated_at": now}},
        )

    # Notifications (in-app; SMS lands in Phase 2)
    owner_id = fresh.get("assigned_va_user_id")
    if is_admin and owner_id and owner_id != user["user_id"]:
        await _notify_user(owner_id, f"Lead update: {fresh.get('prospect_name')}",
                           f"Your lead moved to {STAGE_LABELS[target]}." + (f" Note: {note}" if note else ""),
                           url="/va/crm")
    if not is_admin and target in ("quote_sent", "lost"):
        await notify_admins(f"CRM: {fresh.get('prospect_name')} → {STAGE_LABELS[target]}",
                            f"{user.get('name') or 'A VA'} moved this lead to {STAGE_LABELS[target]}.",
                            url="/ops/crm")
    return _card(fresh)


# ---------------------------------------------------------------------------
# Assignment / attribution
# ---------------------------------------------------------------------------
class AssignIn(BaseModel):
    va_user_id: str


@router.post("/crm/leads/{lead_id}/assign")
async def crm_assign_lead(lead_id: str, payload: AssignIn,
                          admin: dict = Depends(require_program_manager_or_owner)):
    lead = await db.va_leads.find_one({"lead_id": lead_id})
    if not lead or (lead.get("deleted_at") not in (None, "")):
        raise HTTPException(404, "Lead not found")
    va = await db.users.find_one({"user_id": payload.va_user_id, "role": "va", "va_status": "approved"})
    if not va:
        raise HTTPException(400, "Must assign to an approved VA")
    now = _now_iso()
    updates = {
        "assigned_va_user_id": va["user_id"],
        "assigned_va_name": va.get("name"),
        "updated_at": now,
    }
    first_touch = not lead.get("va_user_id")
    if first_touch:
        # FR-7/FR-9: first assignment of an unassigned lead locks attribution.
        updates["va_user_id"] = va["user_id"]
        updates["va_name"] = va.get("name")
        updates["ownership_locked_at"] = now
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": updates})
    await _log_lead_activity(lead_id=lead_id, kind="assigned", actor=admin, detail={
        "to": va["user_id"], "to_name": va.get("name"),
        "first_touch_locked": first_touch,
        "attribution_unchanged": not first_touch,
    })
    await _notify_user(va["user_id"], f"New lead assigned: {lead.get('prospect_name')}",
                       "Reach out now — the first-contact SLA clock is running.", url="/va/crm")
    await _sms_va(va["user_id"],
                  f"HCOB CRM: New lead assigned — {lead.get('prospect_name')}. "
                  "Reach out now, the first-contact SLA clock is running.")
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    return _card(fresh)


class AttributionOverrideIn(BaseModel):
    va_user_id: str
    reason: str = Field(min_length=3, max_length=500)


@router.post("/crm/leads/{lead_id}/attribution-override")
async def crm_attribution_override(lead_id: str, payload: AttributionOverrideIn,
                                   owner: dict = Depends(require_owner)):
    lead = await db.va_leads.find_one({"lead_id": lead_id})
    if not lead:
        raise HTTPException(404, "Lead not found")
    va = await db.users.find_one({"user_id": payload.va_user_id, "role": "va"})
    if not va:
        raise HTTPException(400, "Unknown VA")
    now = _now_iso()
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": {
        "va_user_id": va["user_id"], "va_name": va.get("name"),
        "attribution_overridden_at": now, "attribution_overridden_by": owner.get("email"),
        "updated_at": now,
    }})
    await _log_lead_activity(lead_id=lead_id, kind="attribution_override", actor=owner, detail={
        "from": lead.get("va_user_id"), "from_name": lead.get("va_name"),
        "to": va["user_id"], "to_name": va.get("name"), "reason": payload.reason.strip(),
    })
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    return _card(fresh)


# ---------------------------------------------------------------------------
# Settings (dormant thresholds + SLA — user-configurable)
# ---------------------------------------------------------------------------
class CrmSettingsIn(BaseModel):
    dormant_enabled: bool
    dormant_flag_days: int = Field(ge=1, le=365)
    dormant_recycle_days: int = Field(ge=1, le=730)
    sla_hours: float = Field(gt=0, le=168)


async def get_crm_settings() -> dict:
    doc = await db.app_settings.find_one({"_id": "crm"}) or {}
    return {**CRM_SETTINGS_DEFAULTS, **{k: doc[k] for k in CRM_SETTINGS_DEFAULTS if k in doc}}


@router.get("/crm/settings")
async def crm_settings_get(admin: dict = Depends(require_program_manager_or_owner)):
    return await get_crm_settings()


@router.put("/crm/settings")
async def crm_settings_put(payload: CrmSettingsIn,
                           admin: dict = Depends(require_program_manager_or_owner)):
    if payload.dormant_recycle_days <= payload.dormant_flag_days:
        raise HTTPException(400, "Recycle days must be greater than flag days")
    await db.app_settings.update_one(
        {"_id": "crm"},
        {"$set": {**payload.model_dump(), "updated_at": _now_iso(), "updated_by": admin.get("email")}},
        upsert=True,
    )
    return await get_crm_settings()


# ---------------------------------------------------------------------------
# Phase 2 — Activity log (FR-16)
# ---------------------------------------------------------------------------
class ActivityIn(BaseModel):
    type: str
    detail: str = Field(min_length=1, max_length=2000)


@router.post("/crm/leads/{lead_id}/activity")
async def crm_log_activity(lead_id: str, payload: ActivityIn, user: dict = Depends(_crm_user)):
    lead = await _get_lead_guarded(lead_id, user, write=True)
    if payload.type not in ACTIVITY_TYPES:
        raise HTTPException(400, "Activity type must be one of: " + ", ".join(ACTIVITY_TYPES))
    now = _now_iso()
    await _log_lead_activity(lead_id=lead_id, kind=f"activity_{payload.type}", actor=user,
                             detail={"text": payload.detail.strip(), "crm": True})
    sets = {"last_activity_at": now, "updated_at": now}
    if not lead.get("first_contact_at"):
        sets["first_contact_at"] = now  # stops the first-contact SLA clock
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": sets})
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    return _card(fresh)


# ---------------------------------------------------------------------------
# Phase 2 — Daily task list (FR-17/FR-18)
# ---------------------------------------------------------------------------
@router.get("/crm/tasks")
async def crm_tasks(va: Optional[str] = None, user: dict = Depends(_crm_user)):
    is_admin = user["role"] == "admin"
    q: dict = {"deleted_at": {"$in": [None, ""]}, "crm_stage": {"$in": list(OPEN_CRM_STAGES)}}
    if is_admin:
        if va:
            q["assigned_va_user_id"] = va
        else:
            q["assigned_va_user_id"] = {"$nin": [None, ""]}
    else:
        q["assigned_va_user_id"] = user["user_id"]
    today = date.today().isoformat()
    overdue, due_today, missing = [], [], []
    async for lead in db.va_leads.find(q).limit(1000):
        card = _card(lead)
        if not is_admin:
            card.pop("va_user_id", None)
        nad = lead.get("next_action_date")
        if not nad:
            missing.append(card)
        elif nad < today:
            overdue.append(card)
        elif nad == today:
            due_today.append(card)
    overdue.sort(key=lambda c: c.get("next_action_date") or "")
    return {"today": today, "overdue": overdue, "due_today": due_today,
            "missing_next_action": missing}


# ---------------------------------------------------------------------------
# Phase 2 — Automation engine: SLA (FR-8) + dormant (FR-15)
# ---------------------------------------------------------------------------
async def _sla_sweep(settings: dict, now: datetime, counts: dict) -> None:
    sla_hours = float(settings["sla_hours"])
    q = {
        "deleted_at": {"$in": [None, ""]},
        "crm_stage": {"$in": list(OPEN_CRM_STAGES)},
        "assigned_va_user_id": {"$nin": [None, ""]},
        "first_contact_at": {"$in": [None, ""]},
        "sla_started_at": {"$nin": [None, ""]},
    }
    n_iso = now.isoformat()
    async for lead in db.va_leads.find(q).limit(500):
        elapsed = business_hours_elapsed(lead["sla_started_at"], now)
        va_id = lead["assigned_va_user_id"]
        name = lead.get("prospect_name") or "a lead"
        if elapsed >= sla_hours:
            if int(lead.get("sla_breach_count") or 0) == 0:
                # First breach — alert VA + Owner, restart the window (FR-8).
                await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {"$set": {
                    "sla_breach_count": 1, "sla_breached_at": n_iso,
                    "sla_started_at": n_iso, "sla_warned": False, "updated_at": n_iso,
                }})
                await _log_lead_activity(lead_id=lead["lead_id"], kind="sla_breach",
                                         actor=SYSTEM_ACTOR, detail={"breach": 1, "sla_hours": sla_hours})
                await _notify_user(va_id, f"SLA BREACH: {name}",
                                   f"First contact is overdue ({sla_hours:g} business hrs). "
                                   "Contact them now — one more missed window returns this lead to the pool.",
                                   url="/va/crm")
                await _sms_va(va_id, f"HCOB CRM: SLA breached on lead {name}. "
                                     "Contact them now or the lead returns to the pool.")
                await notify_admins(f"SLA breach: {name}",
                                    f"{lead.get('assigned_va_name') or 'VA'} missed the first-contact SLA.",
                                    url="/ops/crm")
                counts["sla_breaches"] += 1
            else:
                # Second breach — auto-return to the unassigned pool (FR-8).
                await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {"$set": {
                    "assigned_va_user_id": None, "assigned_va_name": None,
                    "sla_started_at": None, "sla_warned": False, "sla_breach_count": 0,
                    "sla_returned_at": n_iso, "updated_at": n_iso,
                }})
                await _log_lead_activity(lead_id=lead["lead_id"], kind="sla_auto_return",
                                         actor=SYSTEM_ACTOR,
                                         detail={"from_va": va_id, "from_va_name": lead.get("assigned_va_name")})
                await _notify_user(va_id, f"Lead returned to pool: {name}",
                                   "Second first-contact SLA breach — the lead was auto-returned to the unassigned pool.",
                                   url="/va/crm")
                await _sms_va(va_id, f"HCOB CRM: Lead {name} was returned to the pool after a second SLA breach.")
                await notify_admins(f"Lead auto-returned to pool: {name}",
                                    f"Second SLA breach by {lead.get('assigned_va_name') or 'VA'} — reassign from the unassigned queue.",
                                    url="/ops/crm")
                counts["sla_returns"] += 1
        elif elapsed >= 0.75 * sla_hours and not lead.get("sla_warned"):
            await db.va_leads.update_one({"lead_id": lead["lead_id"]},
                                         {"$set": {"sla_warned": True, "updated_at": n_iso}})
            hrs_left = max(sla_hours - elapsed, 0)
            await _notify_user(va_id, f"SLA warning: {name}",
                               f"About {hrs_left:.1f} business hrs left to make first contact.",
                               url="/va/crm")
            await _sms_va(va_id, f"HCOB CRM: ~{hrs_left:.1f} business hrs left to contact lead {name}.")
            counts["sla_warnings"] += 1


async def _dormant_sweep(settings: dict, now: datetime, counts: dict) -> None:
    if not settings.get("dormant_enabled"):
        return
    flag_days = int(settings["dormant_flag_days"])
    recycle_days = int(settings["dormant_recycle_days"])
    cutoff_flag = (now - timedelta(days=flag_days)).isoformat()
    cutoff_recycle = (now - timedelta(days=recycle_days)).isoformat()
    n_iso = now.isoformat()

    def _ref(lead: dict) -> Optional[str]:
        return (lead.get("last_activity_at") or lead.get("stage_changed_at")
                or lead.get("updated_at") or lead.get("created_at"))

    flagged_by_va: dict = {}
    async for lead in db.va_leads.find({
        "deleted_at": {"$in": [None, ""]},
        "crm_stage": {"$in": list(OPEN_CRM_STAGES)},
        "assigned_va_user_id": {"$nin": [None, ""]},
    }).limit(1000):
        ref = _ref(lead)
        if not ref or ref >= cutoff_flag:
            continue
        cur = _crm_stage_of(lead)
        await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {
            "$set": {"crm_stage": "dormant", "dormant_flagged_at": n_iso, "updated_at": n_iso},
            "$push": {"crm_stage_history": {
                "from": cur, "to": "dormant", "at": n_iso,
                "by": "system", "by_name": "System",
                "note": f"No activity for {flag_days}+ days",
            }},
        })
        await _log_lead_activity(lead_id=lead["lead_id"], kind="dormant_flagged",
                                 actor=SYSTEM_ACTOR, detail={"from": cur, "flag_days": flag_days})
        va_id = lead["assigned_va_user_id"]
        flagged_by_va[va_id] = flagged_by_va.get(va_id, 0) + 1
        counts["dormant_flagged"] += 1
    for va_id, cnt in flagged_by_va.items():
        await _notify_user(va_id, f"{cnt} lead{'s' if cnt > 1 else ''} went dormant",
                           f"No activity for {flag_days}+ days. Log an outreach to wake them "
                           f"before they return to the pool at {recycle_days} days.",
                           url="/va/crm")

    recycled_by_va: dict = {}
    async for lead in db.va_leads.find({
        "deleted_at": {"$in": [None, ""]},
        "crm_stage": "dormant",
        "assigned_va_user_id": {"$nin": [None, ""]},
    }).limit(1000):
        ref = _ref(lead)
        if not ref or ref >= cutoff_recycle:
            continue
        await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {
            "$set": {
                "crm_stage": "new",
                "assigned_va_user_id": None, "assigned_va_name": None,
                "sla_started_at": None, "sla_warned": False, "sla_breach_count": 0,
                "dormant_recycled_at": n_iso, "updated_at": n_iso,
                "last_activity_at": n_iso,
            },
            "$push": {"crm_stage_history": {
                "from": "dormant", "to": "new", "at": n_iso,
                "by": "system", "by_name": "System",
                "note": f"Recycled to unassigned pool after {recycle_days}+ days dormant",
            }},
        })
        await _log_lead_activity(lead_id=lead["lead_id"], kind="dormant_recycled",
                                 actor=SYSTEM_ACTOR,
                                 detail={"from_va": lead["assigned_va_user_id"], "recycle_days": recycle_days})
        va_id = lead["assigned_va_user_id"]
        recycled_by_va[va_id] = recycled_by_va.get(va_id, 0) + 1
        counts["dormant_recycled"] += 1
    for va_id, cnt in recycled_by_va.items():
        await _notify_user(va_id, f"{cnt} dormant lead{'s' if cnt > 1 else ''} returned to pool",
                           "They sat dormant past the recycle threshold and are back in the unassigned queue.",
                           url="/va/crm")
    if counts["dormant_recycled"]:
        await notify_admins(
            f"CRM: {counts['dormant_recycled']} dormant lead(s) recycled to the pool",
            "Reassign them from the unassigned queue.", url="/ops/crm",
        )


async def run_crm_automation() -> dict:
    settings = await get_crm_settings()
    now = datetime.now(timezone.utc)
    counts = {"sla_warnings": 0, "sla_breaches": 0, "sla_returns": 0,
              "dormant_flagged": 0, "dormant_recycled": 0}
    await _sla_sweep(settings, now, counts)
    await _dormant_sweep(settings, now, counts)
    if any(counts.values()):
        logger.info(f"CRM automation sweep: {counts}")
    return counts


@router.post("/crm/automation/run")
async def crm_automation_run(admin: dict = Depends(require_program_manager_or_owner)):
    """Manual sweep trigger (also used by tests). The loop runs every 5 min."""
    return await run_crm_automation()


async def crm_automation_loop() -> None:
    while True:
        try:
            await run_crm_automation()
        except Exception:
            logger.exception("CRM automation loop iteration failed")
        await asyncio.sleep(300)
