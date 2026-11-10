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
import csv
import io
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional, get_args
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import get_current_user
from notifications import notify_admins, send_lead_autoresponse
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
    recompute_commission_for_lead,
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
    from lead_triage import SUPPRESS_ALERTS
    if SUPPRESS_ALERTS.get():
        return None  # Jev flagged spam — keep it out of the VA queue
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
    quotes = []
    async for qd in db.crm_quotes.find({"lead_id": lead_id}, {"_id": 0}).sort("created_at", -1):
        quotes.append(qd)
    card = _card(lead)
    if user["role"] != "admin":
        card.pop("va_user_id", None)
    return {
        "lead": card,
        "crm_history": list(reversed(lead.get("crm_stage_history") or [])),
        "activity": activity,
        "quotes": quotes,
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
    # Automated confirmation to the prospect — text always, email when given.
    try:
        ack = await send_lead_autoresponse(
            name=doc["prospect_name"],
            phone=doc["prospect_phone"],
            email=doc["prospect_email"],
            service=payload.service_type.replace("_", " "),
        )
        await db.va_leads.update_one({"lead_id": lead_id}, {"$set": {"customer_ack": ack}})
        doc["customer_ack"] = ack
    except Exception:
        logger.exception("lead autoresponse failed (non-fatal)")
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
    # Phase 3 hard gates — quote linkage
    if target == "quote_sent":
        q_count = await db.crm_quotes.count_documents(
            {"lead_id": lead_id, "status": {"$in": ["sent", "accepted"]}})
        if q_count == 0:
            raise HTTPException(400, "Quote Sent requires a linked quote — add one in the Quotes section first.")
    if target == "won":
        acc = await db.crm_quotes.count_documents({"lead_id": lead_id, "status": "accepted"})
        if acc == 0:
            raise HTTPException(400, "Won requires an accepted quote — accept the client's quote first.")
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
    # Outreach (call / SMS / email) on a NEW lead auto-advances it to Contacted.
    push: dict = {}
    auto_contacted = payload.type in ("call", "sms", "email") and _crm_stage_of(lead) == "new"
    if auto_contacted:
        sets["crm_stage"] = "contacted"
        push["crm_stage_history"] = {
            "from": "new", "to": "contacted", "at": now,
            "by": user["user_id"], "by_name": user.get("name"),
            "note": f"Auto-advanced — {payload.type} logged: {payload.detail.strip()[:140]}",
        }
        legacy_target = CRM_TO_LEGACY.get("contacted")
        prev_legacy = lead.get("stage")
        if legacy_target and legacy_target != prev_legacy and prev_legacy not in ("completed", "paid"):
            sets["stage"] = legacy_target
            sets["stage_changed_at"] = now
            push["stage_history"] = {"stage": legacy_target, "at": now, "by": user["user_id"],
                                     "note": "CRM: Contacted (auto — outreach logged)"}
    update: dict = {"$set": sets}
    if push:
        update["$push"] = push
    await db.va_leads.update_one({"lead_id": lead_id}, update)
    if auto_contacted:
        await _log_lead_activity(lead_id=lead_id, kind="stage_changed", actor=user,
                                 detail={"from": "new", "to": "contacted",
                                         "note": f"Auto-advanced: {payload.type} logged", "crm": True})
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


# ---------------------------------------------------------------------------
# Phase 3 — Quotes: lead→quote link, hard gates, auto-Won + Project shell
# ---------------------------------------------------------------------------
class QuoteIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)
    description: Optional[str] = Field(default=None, max_length=1000)


class QuoteStatusIn(BaseModel):
    status: str  # accepted | declined


@router.post("/crm/leads/{lead_id}/quotes")
async def crm_create_quote(lead_id: str, payload: QuoteIn, user: dict = Depends(_crm_user)):
    lead = await _get_lead_guarded(lead_id, user, write=True)
    if not lead.get("service_type") or lead.get("service_type") == "unknown" \
            or not (lead.get("prospect_address") or "").strip():
        raise HTTPException(400, "Set the service type and property address before quoting.")
    now = _now_iso()
    quote = {
        "quote_id": f"cq_{uuid.uuid4().hex[:12]}",
        "lead_id": lead_id,
        "amount": round(float(payload.amount), 2),
        "description": (payload.description or "").strip() or None,
        "status": "sent",
        "sent_at": now,
        "accepted_at": None,
        "declined_at": None,
        "created_by": user["user_id"],
        "created_by_name": user.get("name"),
        "created_at": now,
        "updated_at": now,
    }
    await db.crm_quotes.insert_one({**quote})
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": {
        "est_value": quote["amount"], "last_activity_at": now, "updated_at": now,
    }})
    await _log_lead_activity(lead_id=lead_id, kind="quote_sent", actor=user,
                             detail={"quote_id": quote["quote_id"], "amount": quote["amount"], "crm": True})
    # Auto-advance to Quote Sent when coming from an earlier stage.
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    if _crm_stage_of(fresh) in ("new", "contacted", "qualified"):
        try:
            await crm_move_stage(lead_id, CrmStageIn(
                stage="quote_sent", note=f"Quote sent — ${quote['amount']:,.2f}"), user)
        except HTTPException as e:
            logger.info(f"CRM quote auto-advance blocked for {lead_id}: {e.detail}")
    return quote


class EconomicsIn(BaseModel):
    job_value: Optional[float] = Field(default=None, ge=0)
    job_profit: Optional[float] = Field(default=None, ge=0)


@router.patch("/crm/leads/{lead_id}/economics")
async def crm_lead_economics(lead_id: str, payload: EconomicsIn, user: dict = Depends(_crm_user)):
    """Admin: record job revenue + job profit (the pool base) and recompute
    the commission immediately — no stage change required."""
    if user["role"] != "admin":
        raise HTTPException(403, "Only Ops/Owner can edit job economics.")
    lead = await db.va_leads.find_one({"lead_id": lead_id})
    if not lead:
        raise HTTPException(404, "Lead not found")
    changes = {}
    updates = {}
    for k in ("job_value", "job_profit"):
        v = getattr(payload, k)
        if v is not None and float(v) != (lead.get(k) or None):
            changes[k] = {"from": lead.get(k), "to": float(v)}
            updates[k] = float(v)
    if not updates:
        return {"lead": _card(lead), "commission": None}
    updates["updated_at"] = _now_iso()
    await db.va_leads.update_one({"lead_id": lead_id}, {"$set": updates})
    await _log_lead_activity(lead_id=lead_id, kind="edited", actor=user,
                             detail={"changes": changes, "reason": "Job economics", "crm": True})
    fresh = await db.va_leads.find_one({"lead_id": lead_id})
    comm = await recompute_commission_for_lead(fresh)
    if comm is None and (_crm_stage_of(fresh) == "won"
                         or fresh.get("stage") in ("booked", "completed", "paid")):
        comm = await _ensure_commission_for_lead(fresh, target_status="calculating")
    comm_out = None
    if comm:
        comm_out = {k: comm.get(k) for k in
                    ("commission_id", "amount", "status", "pool_amount", "pool_rate",
                     "category", "tier", "calc_notes", "job_value", "job_profit")}
    return {"lead": _card(fresh), "commission": comm_out}


@router.post("/crm/quotes/{quote_id}/status")
async def crm_quote_status(quote_id: str, payload: QuoteStatusIn, user: dict = Depends(_crm_user)):
    if payload.status not in ("accepted", "declined"):
        raise HTTPException(400, "Status must be accepted or declined")
    quote = await db.crm_quotes.find_one({"quote_id": quote_id})
    if not quote:
        raise HTTPException(404, "Quote not found")
    lead = await _get_lead_guarded(quote["lead_id"], user, write=True)
    if quote.get("status") != "sent":
        raise HTTPException(400, f"Quote is already {quote.get('status')}")
    is_admin = user["role"] == "admin"
    if payload.status == "accepted" and not is_admin:
        raise HTTPException(403, "Only Ops/Owner can accept a quote (it marks the lead Won).")
    now = _now_iso()
    sets = {"status": payload.status, "updated_at": now,
            f"{payload.status}_at": now,
            f"{payload.status}_by": user["user_id"]}
    await db.crm_quotes.update_one({"quote_id": quote_id}, {"$set": sets})
    await _log_lead_activity(lead_id=lead["lead_id"], kind=f"quote_{payload.status}", actor=user,
                             detail={"quote_id": quote_id, "amount": quote.get("amount"), "crm": True})
    if payload.status == "declined":
        fresh = await db.va_leads.find_one({"lead_id": lead["lead_id"]})
        return {"quote": {k: v for k, v in {**quote, **sets}.items() if k != "_id"},
                "lead": _card(fresh), "project_id": None}

    # --- Accepted: job value → auto-Won → Project shell (FR-20/21/22) -------
    await db.va_leads.update_one({"lead_id": lead["lead_id"]}, {"$set": {
        "job_value": quote.get("amount"), "est_value": quote.get("amount"), "updated_at": now,
    }})
    await crm_move_stage(lead["lead_id"], CrmStageIn(
        stage="won", note=f"Quote accepted — ${float(quote.get('amount') or 0):,.2f}"), user)

    fresh = await db.va_leads.find_one({"lead_id": lead["lead_id"]})
    project_id = fresh.get("project_id")
    if not project_id:
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        service = (fresh.get("service_type") or "job").replace("_", " ").title()
        await db.projects.insert_one({
            "project_id": project_id,
            "title": f"{fresh.get('prospect_name')} — {service}",
            "description": (quote.get("description") or fresh.get("notes") or ""),
            "client_name": fresh.get("prospect_name"),
            "defaults": {
                "location": fresh.get("prospect_address") or None,
                "contact_phone": fresh.get("prospect_phone") or None,
            },
            "notes": [],
            "archived": False,
            "crm_lead_id": fresh["lead_id"],
            "created_at": now,
            "created_by": user["user_id"],
        })
        await db.va_leads.update_one({"lead_id": fresh["lead_id"]},
                                     {"$set": {"project_id": project_id, "updated_at": now}})
        await _log_lead_activity(lead_id=fresh["lead_id"], kind="project_created", actor=user,
                                 detail={"project_id": project_id, "crm": True})
    owner_va = fresh.get("assigned_va_user_id") or fresh.get("va_user_id")
    if owner_va:
        await _notify_user(owner_va, f"WON: {fresh.get('prospect_name')} 🎉",
                           f"Quote accepted (${float(quote.get('amount') or 0):,.2f}) — the job is booked and your commission is in the pipeline.",
                           url="/va/crm")
    fresh = await db.va_leads.find_one({"lead_id": fresh["lead_id"]})
    return {"quote": {k: v for k, v in {**quote, **sets}.items() if k != "_id"},
            "lead": _card(fresh), "project_id": project_id}


# ---------------------------------------------------------------------------
# Phase 3 — Owner dashboard (FR-29): funnel, conversion, aging, leaderboard
# ---------------------------------------------------------------------------
_STAGE_ORDER = {"new": 0, "contacted": 1, "qualified": 2, "quote_sent": 3, "negotiation": 4, "won": 5}


def _max_reached_order(lead: dict) -> int:
    best = _STAGE_ORDER.get(_crm_stage_of(lead), -1)
    for h in lead.get("crm_stage_history") or []:
        best = max(best, _STAGE_ORDER.get(h.get("to"), -1))
    return best


@router.get("/crm/dashboard")
async def crm_dashboard(days: int = 30, admin: dict = Depends(require_program_manager_or_owner)):
    days = max(1, min(days, 365))
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat()
    leads = await db.va_leads.find(
        {"deleted_at": {"$in": [None, ""]}, "created_at": {"$gte": since}}
    ).to_list(5000)

    funnel = {s: {"count": 0, "value": 0.0} for s in CRM_STAGES}
    reached = {"contacted": 0, "quote_sent": 0, "won": 0}
    won_value = 0.0
    lost = 0
    by_va: dict = {}
    by_source: dict = {}
    aging = {s: {"count": 0, "days_total": 0.0, "stuck_7d": 0} for s in OPEN_CRM_STAGES}

    for lead in leads:
        st = _crm_stage_of(lead)
        val = _lead_value(lead)
        if st in funnel:
            funnel[st]["count"] += 1
            funnel[st]["value"] += val
        order = _max_reached_order(lead)
        if order >= _STAGE_ORDER["contacted"]:
            reached["contacted"] += 1
        if order >= _STAGE_ORDER["quote_sent"]:
            reached["quote_sent"] += 1
        won = st == "won"
        if won:
            reached["won"] += 1
            won_value += val
        if st == "lost":
            lost += 1
        if st in aging:
            hist = lead.get("crm_stage_history") or []
            entered = (hist[-1].get("at") if hist else None) or lead.get("created_at")
            try:
                d = datetime.fromisoformat(entered)
                if not d.tzinfo:
                    d = d.replace(tzinfo=timezone.utc)
                age_days = (now - d).total_seconds() / 86400
            except Exception:
                age_days = 0
            aging[st]["count"] += 1
            aging[st]["days_total"] += age_days
            if age_days > 7:
                aging[st]["stuck_7d"] += 1
        va_id = lead.get("va_user_id")
        if va_id:
            row = by_va.setdefault(va_id, {"va_user_id": va_id, "va_name": lead.get("va_name"),
                                           "leads": 0, "won": 0, "lost": 0, "value_won": 0.0})
            row["leads"] += 1
            if won:
                row["won"] += 1
                row["value_won"] += val
            if st == "lost":
                row["lost"] += 1
        src = lead.get("source") or "other"
        srow = by_source.setdefault(src, {"source": src, "leads": 0, "won": 0, "lost": 0, "value_won": 0.0})
        srow["leads"] += 1
        if won:
            srow["won"] += 1
            srow["value_won"] += val
        if st == "lost":
            srow["lost"] += 1

    total = len(leads)

    def _rate(a, b):
        return round(a / b, 3) if b else 0.0

    leaderboard = sorted(by_va.values(), key=lambda r: (r["won"], r["value_won"]), reverse=True)[:10]
    for r in leaderboard:
        r["win_rate"] = _rate(r["won"], r["won"] + r["lost"])
        r["value_won"] = round(r["value_won"], 2)
    sources = sorted(by_source.values(), key=lambda r: r["leads"], reverse=True)
    for r in sources:
        r["win_rate"] = _rate(r["won"], r["won"] + r["lost"])
        r["value_won"] = round(r["value_won"], 2)

    return {
        "days": days,
        "total_leads": total,
        "funnel": [{"stage": s, "label": STAGE_LABELS[s],
                    "count": funnel[s]["count"], "value": round(funnel[s]["value"], 2)}
                   for s in CRM_STAGES],
        "conversion": {
            "contact_rate": _rate(reached["contacted"], total),
            "quote_rate": _rate(reached["quote_sent"], total),
            "win_rate": _rate(reached["won"], reached["won"] + lost),
            "won": reached["won"],
            "lost": lost,
            "value_won": round(won_value, 2),
        },
        "aging": [{"stage": s, "label": STAGE_LABELS[s], "count": aging[s]["count"],
                   "avg_days": round(aging[s]["days_total"] / aging[s]["count"], 1) if aging[s]["count"] else 0,
                   "stuck_7d": aging[s]["stuck_7d"]}
                  for s in OPEN_CRM_STAGES],
        "leaderboard": leaderboard,
        "sources": sources,
    }


# ---------------------------------------------------------------------------
# Phase 3 — CSV export (Owner only, FR-31)
# ---------------------------------------------------------------------------
@router.get("/crm/export.csv")
async def crm_export_csv(owner: dict = Depends(require_owner)):
    leads = await db.va_leads.find({"deleted_at": {"$in": [None, ""]}}).sort("created_at", -1).to_list(10000)
    latest_quote: dict = {}
    async for qd in db.crm_quotes.find({}, {"_id": 0}).sort("created_at", 1):
        latest_quote[qd["lead_id"]] = qd
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["lead_id", "created_at", "prospect_name", "phone", "email", "address",
                "service_type", "source", "crm_stage", "est_value", "attribution_va",
                "assigned_va", "next_action_date", "first_contact_at", "loss_reason",
                "quote_amount", "quote_status", "project_id"])
    for lead in leads:
        qd = latest_quote.get(lead["lead_id"], {})
        w.writerow([
            lead.get("lead_id"), lead.get("created_at"), lead.get("prospect_name"),
            lead.get("prospect_phone"), lead.get("prospect_email"), lead.get("prospect_address"),
            lead.get("service_type"), lead.get("source"), _crm_stage_of(lead),
            _lead_value(lead), lead.get("va_name"), lead.get("assigned_va_name"),
            lead.get("next_action_date"), lead.get("first_contact_at"), lead.get("loss_reason"),
            qd.get("amount"), qd.get("status"), lead.get("project_id"),
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="crm_leads_{date.today().isoformat()}.csv"'},
    )


# ---------------------------------------------------------------------------
# Phase 3 — Owner daily digest (FR-30)
# ---------------------------------------------------------------------------
async def _build_digest(hours: int = 24) -> dict:
    now = datetime.now(timezone.utc)
    since = (now - timedelta(hours=hours)).isoformat()
    new_leads = await db.va_leads.count_documents(
        {"deleted_at": {"$in": [None, ""]}, "created_at": {"$gte": since}})
    kinds: dict = {}
    async for a in db.va_lead_activity.find({"created_at": {"$gte": since}}, {"kind": 1, "detail": 1}):
        kinds.setdefault(a.get("kind"), []).append(a)
    won_moves = [a for a in kinds.get("stage_changed", []) if (a.get("detail") or {}).get("to") == "won"]
    lost_moves = [a for a in kinds.get("stage_changed", []) if (a.get("detail") or {}).get("to") == "lost"]
    open_q = {"deleted_at": {"$in": [None, ""]}, "crm_stage": {"$in": list(OPEN_CRM_STAGES)}}
    overdue_now = await db.va_leads.count_documents(
        {**open_q, "assigned_va_user_id": {"$nin": [None, ""]},
         "next_action_date": {"$nin": [None, ""], "$lt": date.today().isoformat()}})
    unassigned_now = await db.va_leads.count_documents(
        {**open_q, "assigned_va_user_id": {"$in": [None, ""]}})
    return {
        "new_leads": new_leads,
        "quotes_sent": len(kinds.get("quote_sent", [])),
        "quotes_accepted": len(kinds.get("quote_accepted", [])),
        "won": len(won_moves),
        "lost": len(lost_moves),
        "sla_breaches": len(kinds.get("sla_breach", [])),
        "sla_returns": len(kinds.get("sla_auto_return", [])),
        "dormant_flagged": len(kinds.get("dormant_flagged", [])),
        "overdue_now": overdue_now,
        "unassigned_now": unassigned_now,
    }


async def send_owner_digest() -> dict:
    d = await _build_digest(24)
    lines = [
        f"New leads: {d['new_leads']}",
        f"Quotes sent: {d['quotes_sent']} · accepted: {d['quotes_accepted']}",
        f"Won: {d['won']} · Lost: {d['lost']}",
        f"SLA breaches: {d['sla_breaches']} · auto-returned: {d['sla_returns']}",
        f"Dormant flagged: {d['dormant_flagged']}",
        f"Right now — overdue follow-ups: {d['overdue_now']} · unassigned queue: {d['unassigned_now']}",
    ]
    body_txt = "\n".join(lines)
    owners = await db.users.find({"role": "admin", "is_owner": True}).to_list(10)
    for o in owners:
        await _notify_user(o["user_id"], "CRM daily digest", body_txt, url="/ops/crm")
    try:
        from notifications import _resolve_email_creds, _send_email_sync, _email_layout
        creds = await _resolve_email_creds()
        if creds.get("api_key") and creds.get("sender"):
            html = _email_layout(
                "CRM daily digest",
                "".join(f"<p style='margin:6px 0'>{ln}</p>" for ln in lines),
                cta_label="Open the CRM",
                cta_url="https://hcobnetwork.com/ops/crm",
            )
            for o in owners:
                if o.get("email"):
                    await asyncio.to_thread(_send_email_sync, creds["api_key"], creds["sender"],
                                            o["email"], "HCOB CRM — daily digest", html)
    except Exception:
        logger.exception("Owner digest email failed (non-fatal)")
    await db.app_settings.update_one(
        {"_id": "crm"},
        {"$set": {"last_digest_date": datetime.now(ET).date().isoformat()}},
        upsert=True,
    )
    return d


@router.post("/crm/digest/run")
async def crm_digest_run(admin: dict = Depends(require_program_manager_or_owner)):
    """Manual digest trigger (also used by tests). Auto-sends daily at 7am ET."""
    return await send_owner_digest()


async def crm_digest_loop() -> None:
    while True:
        try:
            local = datetime.now(ET)
            if local.hour >= 7:
                doc = await db.app_settings.find_one({"_id": "crm"}) or {}
                if doc.get("last_digest_date") != local.date().isoformat():
                    await send_owner_digest()
                    logger.info("CRM owner daily digest sent")
        except Exception:
            logger.exception("CRM digest loop iteration failed")
        await asyncio.sleep(600)
