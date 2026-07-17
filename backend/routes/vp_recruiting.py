"""FRD Addendum C — VP Worker Recruitment Commission.

Tiered one-time bounties ($1/$3/$5) when a recruited worker reaches ACTIVE
(approved + ID + profile + W-9 + signed agreement), a 90-day tier-upgrade
delta, and a 5% first-job bonus on the recruit's first payroll-cleared job
(180-day window). All events accrue as line items in db.commissions and ride
the existing PM → Owner → paid monthly cycle. Engine functions are exception
-safe: hooks in auth/admin/trades/profile/worker_payments must never break.
"""
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import require_admin, _worker_is_fully_active, _profile_missing_fields
from va_commission import require_va_active, _normalize_phone

router = APIRouter(tags=["vp-recruiting"])

TIER_BOUNTY = {1: 1.00, 2: 3.00, 3: 5.00}
UPGRADE_WINDOW_DAYS = 90
FIRST_JOB_WINDOW_DAYS = 180
FIRST_JOB_BONUS_PCT = 0.05
VELOCITY_MIN_SIGNUPS = 10
VELOCITY_MIN_ACTIVATION_RATE = 0.20


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse(dt: Optional[str]) -> Optional[datetime]:
    if not dt:
        return None
    try:
        d = datetime.fromisoformat(dt)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _mask_name(name: Optional[str]) -> str:
    parts = (name or "").strip().split()
    if not parts:
        return "New recruit"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0].upper()}."


def _recruit_is_active(user: dict) -> bool:
    """FRD 'ACTIVE' gate — dispatch-eligible AND ICA + W-9 verified."""
    return bool(
        _worker_is_fully_active(user)
        and user.get("w9_verified")
        and user.get("agreement_verified")
    )


async def _compute_tier(user: dict) -> int:
    verified = [
        c for c in (user.get("specialist_trades") or [])
        if c.get("status") == "verified"
    ]
    if not verified:
        return 1
    licensed_ids = set()
    async for t in db.trade_definitions.find({"licensed": True}, {"trade_id": 1}):
        licensed_ids.add(t["trade_id"])
    if any(c.get("trade") in licensed_ids for c in verified):
        return 3
    return 2


def _derive_state(rec: dict, user: Optional[dict]) -> str:
    if rec.get("clawed_back_at"):
        return "clawed_back"
    if rec.get("closed_reason") == "self_referral_blocked":
        return "blocked"
    if rec.get("closed_reason") == "already_in_network":
        return "already_in_network"
    if rec.get("bonus_commission_id"):
        return "first_job_bonus_earned"
    if rec.get("closed_at"):
        return "closed"
    if rec.get("upgrade_commission_ids"):
        return "tier_upgraded"
    if rec.get("activated_at"):
        return "qualified"
    if user and not _profile_missing_fields(user):
        return "profile_complete"
    return "signup"


def _recruit_earned(rec: dict) -> float:
    return round(
        float(rec.get("bounty_amount") or 0)
        + float(rec.get("upgrade_total") or 0)
        + float(rec.get("first_job_bonus_amount") or 0),
        2,
    )


async def _notify_va(user_id: str, title: str, body: str) -> None:
    await db.notifications.insert_one({
        "notification_id": f"ntf_{uuid.uuid4().hex[:12]}",
        "user_id": user_id,
        "title": title,
        "body": body,
        "read": False,
        "created_at": _now_iso(),
    })


async def _accrue(rec: dict, *, kind: str, amount: float, masked: str, note: str) -> str:
    """Insert a recruiting commission line item into the shared ledger."""
    cid = f"comm_{uuid.uuid4().hex[:12]}"
    now = _now_iso()
    await db.commissions.insert_one({
        "commission_id": cid,
        "lead_id": None,
        "kind": kind,
        "engine": "recruiting_v1",
        "va_user_id": rec["va_user_id"],
        "va_name": rec.get("va_name"),
        "prospect_name": masked,
        "service_type": "recruiting",
        "category": "recruiting",
        "amount": round(float(amount), 2),
        "status": "pending_approval",
        "calc_notes": note,
        "recruit_id": rec["recruit_id"],
        "pm_action_at": None,
        "pm_action_note": None,
        "owner_action_at": None,
        "paid_at": None,
        "payout_reference": None,
        "payout_method": None,
        "created_at": now,
        "updated_at": now,
    })
    return cid


async def _ensure_unique_code(va_user_id: str) -> str:
    for _ in range(10):
        code = f"VP-{uuid.uuid4().hex[:6].upper()}"
        if not await db.users.find_one({"recruit_code": code}):
            await db.users.update_one(
                {"user_id": va_user_id}, {"$set": {"recruit_code": code}}
            )
            return code
    raise HTTPException(500, "Could not generate a unique recruit code")


# ---------------------------------------------------------------------------
# Engine — called from hooks across the app. NEVER raises.
# ---------------------------------------------------------------------------
async def attach_recruit_attribution(worker_doc: dict, raw_code: str) -> None:
    """Lock attribution at account creation (first touch wins, one VP per
    worker for life). Self-referral + duplicate-contact signals void the
    attribution but keep an audit record for the admin view."""
    try:
        code = (raw_code or "").strip().upper()
        if not code:
            return
        va = await db.users.find_one({"recruit_code": code, "role": "va"})
        if not va:
            logger.info(f"recruit code {code} not found — no attribution")
            return
        if (va.get("va_status") or "pending") != "approved" or va.get("recruiting_paused"):
            logger.info(f"recruit code {code} VP not eligible — no attribution")
            return
        now = _now_iso()
        base = {
            "recruit_id": f"rcr_{uuid.uuid4().hex[:12]}",
            "va_user_id": va["user_id"],
            "va_name": va.get("name"),
            "worker_user_id": worker_doc["user_id"],
            "worker_name": worker_doc.get("name"),
            "recruit_code": code,
            "created_at": now,
            "updated_at": now,
            "activated_at": None,
            "tier": None,
            "bounty_amount": None,
            "bounty_commission_id": None,
            "upgrade_commission_ids": [],
            "upgrade_total": 0,
            "bonus_commission_id": None,
            "first_job_bonus_amount": None,
            "first_job_acceptance_id": None,
            "closed_at": None,
            "closed_reason": None,
            "clawed_back_at": None,
            "flags": [],
        }
        wp = _normalize_phone(worker_doc.get("phone"))
        vp = _normalize_phone(va.get("va_phone"))
        if (wp and vp and wp == vp) or (worker_doc.get("email") == va.get("email")):
            base.update({
                "closed_at": now,
                "closed_reason": "self_referral_blocked",
                "flags": ["self_referral"],
            })
            await db.vp_recruits.insert_one(base)
            return
        if wp:
            async for o in db.users.find(
                {"user_id": {"$ne": worker_doc["user_id"]}, "phone": {"$nin": [None, ""]}},
                {"phone": 1},
            ):
                if _normalize_phone(o.get("phone")) == wp:
                    base.update({
                        "closed_at": now,
                        "closed_reason": "already_in_network",
                        "flags": ["duplicate_contact"],
                    })
                    break
        await db.vp_recruits.insert_one(base)
        if not base.get("closed_at"):
            await _notify_va(
                va["user_id"],
                "New recruit signed up",
                f"{_mask_name(worker_doc.get('name'))} joined with your recruit link. "
                "Your bounty unlocks when they finish onboarding (profile, agreement, W-9).",
            )
    except Exception:
        logger.exception("attach_recruit_attribution failed (non-fatal)")


async def evaluate_recruit(worker_user_id: str) -> None:
    """Re-check a recruit's qualification. Fires the tier bounty the moment
    the worker reaches ACTIVE, and the 90-day tier-upgrade delta after."""
    try:
        rec = await db.vp_recruits.find_one({
            "worker_user_id": worker_user_id,
            "closed_at": None,
            "clawed_back_at": None,
        })
        if not rec:
            return
        user = await db.users.find_one({"user_id": worker_user_id})
        if not user:
            return
        now = datetime.now(timezone.utc)
        masked = _mask_name(user.get("name"))

        if not rec.get("activated_at"):
            if not _recruit_is_active(user):
                return
            tier = await _compute_tier(user)
            amount = TIER_BOUNTY[tier]
            cid = await _accrue(
                rec, kind="recruit_bounty", amount=amount, masked=masked,
                note=f"Recruit bounty — Tier {tier} — {masked}",
            )
            await db.vp_recruits.update_one(
                {"recruit_id": rec["recruit_id"]},
                {"$set": {
                    "activated_at": now.isoformat(),
                    "tier": tier,
                    "bounty_amount": amount,
                    "bounty_commission_id": cid,
                    "updated_at": now.isoformat(),
                }},
            )
            await _notify_va(
                rec["va_user_id"],
                f"Recruit bounty earned: ${amount:.2f}",
                f"{masked} is fully onboarded — your Tier {tier} bounty was added to your commissions.",
            )
            return

        activated = _parse(rec.get("activated_at"))
        cur_tier = int(rec.get("tier") or 1)
        if not activated or cur_tier >= 3:
            return
        if now > activated + timedelta(days=UPGRADE_WINDOW_DAYS):
            return
        new_tier = await _compute_tier(user)
        if new_tier <= cur_tier:
            return
        delta = round(TIER_BOUNTY[new_tier] - TIER_BOUNTY[cur_tier], 2)
        cid = await _accrue(
            rec, kind="recruit_tier_upgrade", amount=delta, masked=masked,
            note=f"Recruit tier upgrade {cur_tier}\u2192{new_tier} (+${delta:.2f}) — {masked}",
        )
        await db.vp_recruits.update_one(
            {"recruit_id": rec["recruit_id"]},
            {
                "$set": {"tier": new_tier, "updated_at": now.isoformat()},
                "$push": {"upgrade_commission_ids": cid},
                "$inc": {"upgrade_total": delta},
            },
        )
        await _notify_va(
            rec["va_user_id"],
            f"Recruit tier upgraded: +${delta:.2f}",
            f"{masked} verified a higher qualification within 90 days — the bounty difference was added to your commissions.",
        )
    except Exception:
        logger.exception("evaluate_recruit failed (non-fatal)")


async def on_first_job_paid(acceptance: dict, amount: float) -> None:
    """Hook from worker payroll mark-paid — 5% of the contractor payout on the
    recruit's first payroll-cleared job. Worker payout is NEVER reduced."""
    try:
        rec = await db.vp_recruits.find_one({
            "worker_user_id": acceptance.get("worker_id"),
            "clawed_back_at": None,
            "closed_at": None,
            "bonus_commission_id": None,
            "activated_at": {"$ne": None},
        })
        if not rec:
            return
        now = datetime.now(timezone.utc)
        activated = _parse(rec.get("activated_at"))
        if activated and now > activated + timedelta(days=FIRST_JOB_WINDOW_DAYS):
            await db.vp_recruits.update_one(
                {"recruit_id": rec["recruit_id"]},
                {"$set": {
                    "closed_at": now.isoformat(),
                    "closed_reason": "first_job_window_expired",
                    "updated_at": now.isoformat(),
                }},
            )
            return
        bonus = round(float(amount or 0) * FIRST_JOB_BONUS_PCT, 2)
        if bonus <= 0:
            return
        user = await db.users.find_one(
            {"user_id": rec["worker_user_id"]}, {"name": 1}
        )
        masked = _mask_name((user or {}).get("name"))
        cid = await _accrue(
            rec, kind="recruit_first_job_bonus", amount=bonus, masked=masked,
            note=f"First-job bonus — 5% of ${float(amount):.2f} contractor payout — {masked}",
        )
        await db.vp_recruits.update_one(
            {"recruit_id": rec["recruit_id"]},
            {"$set": {
                "bonus_commission_id": cid,
                "first_job_bonus_amount": bonus,
                "first_job_acceptance_id": acceptance.get("acceptance_id"),
                "first_job_paid_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }},
        )
        await _notify_va(
            rec["va_user_id"],
            f"First-job bonus earned: ${bonus:.2f}",
            f"{masked} completed their first paid job — your 5% bonus was added to your commissions.",
        )
    except Exception:
        logger.exception("on_first_job_paid failed (non-fatal)")


# ---------------------------------------------------------------------------
# VP-facing routes
# ---------------------------------------------------------------------------
@router.get("/va/recruiting/overview")
async def recruiting_overview(user: dict = Depends(require_va_active)):
    code = user.get("recruit_code") or await _ensure_unique_code(user["user_id"])
    recs = await db.vp_recruits.find(
        {"va_user_id": user["user_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)
    uids = [r["worker_user_id"] for r in recs]
    workers = {}
    async for u in db.users.find({"user_id": {"$in": uids}}):
        workers[u["user_id"]] = u

    items = []
    signups = activated = 0
    earned_total = 0.0
    for r in recs:
        w = workers.get(r["worker_user_id"])
        state = _derive_state(r, w)
        earned = _recruit_earned(r)
        if state not in ("blocked", "already_in_network"):
            signups += 1
        if r.get("activated_at"):
            activated += 1
        earned_total += earned
        items.append({
            "recruit_id": r["recruit_id"],
            "name": _mask_name(r.get("worker_name")),
            "state": state,
            "tier": r.get("tier"),
            "bounty_amount": r.get("bounty_amount"),
            "upgrade_total": r.get("upgrade_total") or 0,
            "bonus_amount": r.get("first_job_bonus_amount"),
            "earned": earned,
            "created_at": r.get("created_at"),
            "activated_at": r.get("activated_at"),
        })
    return {
        "recruit_code": code,
        "paused": bool(user.get("recruiting_paused")),
        "items": items,
        "totals": {
            "signups": signups,
            "activated": activated,
            "earned": round(earned_total, 2),
        },
    }


@router.get("/recruit-codes/{code}")
async def check_recruit_code(code: str):
    """Public — validates a recruit code for the signup form prefill."""
    va = await db.users.find_one(
        {"recruit_code": code.strip().upper(), "role": "va"}
    )
    ok = bool(
        va
        and (va.get("va_status") or "pending") == "approved"
        and not va.get("recruiting_paused")
    )
    first = ((va or {}).get("name") or "").strip().split(" ")[0] if ok else None
    return {"valid": ok, "vp_first_name": first}


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------
class PauseIn(BaseModel):
    paused: bool


class ClawbackIn(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


@router.get("/admin/recruiting/report")
async def admin_recruiting_report(admin: dict = Depends(require_admin)):
    recs = await db.vp_recruits.find({}, {"_id": 0}).to_list(5000)
    by_va: dict = {}
    for r in recs:
        by_va.setdefault(r["va_user_id"], []).append(r)
    vas = {}
    async for u in db.users.find({"user_id": {"$in": list(by_va.keys())}}):
        vas[u["user_id"]] = u

    rows = []
    for va_id, lst in by_va.items():
        va = vas.get(va_id, {})
        valid = [
            r for r in lst
            if r.get("closed_reason") not in ("self_referral_blocked", "already_in_network")
        ]
        signups = len(valid)
        activated = len([r for r in lst if r.get("activated_at")])
        rate = round(activated / signups, 3) if signups else 0.0
        tier_mix = {"1": 0, "2": 0, "3": 0}
        for r in lst:
            if r.get("tier"):
                tier_mix[str(r["tier"])] += 1
        bounty_total = round(sum(
            float(r.get("bounty_amount") or 0) + float(r.get("upgrade_total") or 0)
            for r in lst if not r.get("clawed_back_at")
        ), 2)
        bonus_total = round(sum(
            float(r.get("first_job_bonus_amount") or 0)
            for r in lst if not r.get("clawed_back_at")
        ), 2)
        flags = []
        if signups >= VELOCITY_MIN_SIGNUPS and rate < VELOCITY_MIN_ACTIVATION_RATE:
            flags.append("velocity")
        blocked = len(lst) - signups
        if blocked:
            flags.append("blocked_signups")
        clawbacks = len([r for r in lst if r.get("clawed_back_at")])
        rows.append({
            "va_user_id": va_id,
            "va_name": va.get("name"),
            "va_email": va.get("email"),
            "recruit_code": va.get("recruit_code"),
            "paused": bool(va.get("recruiting_paused")),
            "signups": signups,
            "blocked": blocked,
            "activated": activated,
            "activation_rate": rate,
            "tier_mix": tier_mix,
            "bounty_total": bounty_total,
            "bonus_total": bonus_total,
            "clawbacks": clawbacks,
            "flags": flags,
        })
    rows.sort(key=lambda r: r["signups"], reverse=True)
    return {"rows": rows}


@router.get("/admin/recruiting/vps/{va_id}/recruits")
async def admin_vp_recruits(va_id: str, admin: dict = Depends(require_admin)):
    recs = await db.vp_recruits.find(
        {"va_user_id": va_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)
    uids = [r["worker_user_id"] for r in recs]
    workers = {}
    async for u in db.users.find({"user_id": {"$in": uids}}):
        workers[u["user_id"]] = u
    items = []
    for r in recs:
        w = workers.get(r["worker_user_id"])
        items.append({
            **r,
            "state": _derive_state(r, w),
            "worker_email": (w or {}).get("email"),
            "earned": _recruit_earned(r),
        })
    return {"items": items}


@router.post("/admin/recruiting/vps/{va_id}/pause")
async def admin_pause_recruiting(
    va_id: str, payload: PauseIn, admin: dict = Depends(require_admin)
):
    va = await db.users.find_one({"user_id": va_id, "role": "va"})
    if not va:
        raise HTTPException(404, "VP not found")
    await db.users.update_one(
        {"user_id": va_id},
        {"$set": {
            "recruiting_paused": payload.paused,
            "recruiting_paused_at": _now_iso() if payload.paused else None,
            "recruiting_paused_by": admin.get("email") if payload.paused else None,
        }},
    )
    return {"ok": True, "paused": payload.paused}


@router.post("/admin/recruiting/recruits/{recruit_id}/clawback")
async def admin_clawback_recruit(
    recruit_id: str, payload: ClawbackIn, admin: dict = Depends(require_admin)
):
    rec = await db.vp_recruits.find_one({"recruit_id": recruit_id})
    if not rec:
        raise HTTPException(404, "Recruit not found")
    if rec.get("clawed_back_at"):
        raise HTTPException(400, "Already clawed back")
    now = _now_iso()
    reason = payload.reason.strip()
    cids = [rec.get("bounty_commission_id"), rec.get("bonus_commission_id")]
    cids += rec.get("upgrade_commission_ids") or []
    reversed_paid, voided = 0, 0
    for cid in [c for c in cids if c]:
        c = await db.commissions.find_one({"commission_id": cid})
        if not c:
            continue
        if c.get("status") == "paid":
            await _accrue(
                rec, kind="recruit_clawback", amount=-float(c.get("amount") or 0),
                masked=c.get("prospect_name") or _mask_name(rec.get("worker_name")),
                note=f"Clawback ({reason}) — reverses {c.get('kind')} {cid}",
            )
            reversed_paid += 1
        elif c.get("status") != "rejected":
            await db.commissions.update_one(
                {"commission_id": cid},
                {"$set": {
                    "status": "rejected",
                    "pm_action_at": now,
                    "pm_action_note": f"Clawback: {reason}",
                    "pm_action_by": admin.get("user_id"),
                    "updated_at": now,
                }},
            )
            voided += 1
    await db.vp_recruits.update_one(
        {"recruit_id": recruit_id},
        {"$set": {
            "clawed_back_at": now,
            "clawback_reason": reason,
            "clawback_by": admin.get("email"),
            "closed_at": now,
            "closed_reason": "clawback",
            "updated_at": now,
        }},
    )
    await _notify_va(
        rec["va_user_id"],
        "Recruit commissions reversed",
        f"Commissions for recruit {_mask_name(rec.get('worker_name'))} were reversed: {reason}",
    )
    return {"ok": True, "reversed_paid": reversed_paid, "voided": voided}
