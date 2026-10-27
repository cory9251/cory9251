"""Fresh Start Transformation funnel — hcobnetwork.com/fresh-start (spec Oct 2026).

Bundle funnel (Deep Clean + Junk & Clutter Removal + Carpet & Odor). No instant
price — converts to a photo-based free estimate. Submissions land in the
quote_requests inbox tagged FRESH START (+ CRM mirror). Client contact is
EMAIL ONLY until a client-facing A2P campaign is registered.
"""
import asyncio
import io
import re
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, Field
from PIL import Image, ImageOps

from config import db, logger, APP_NAME
from auth_deps import require_admin
from notifications import _public_base, email_admins, notify_admins
from storage import put_object
from routes.cleaning import _resize_and_crop, _send_client_email, GALLERY_ALLOWED_MIME, GALLERY_MAX_BYTES

router = APIRouter(prefix="/fresh-start", tags=["fresh-start-funnel"])

SERVICES = {
    "deep_cleaning": "Deep House Cleaning",
    "junk_removal": "Junk & Clutter Removal",
    "carpet_odor": "Carpet Deep Clean & Odor Treatment",
    "not_sure": "Not sure yet",
}
VOLUMES = {"room_or_two": "A room or two", "most_of_home": "Most of the home",
           "whole_home": "The whole home", "not_sure": "Not sure"}
TIMELINES = {"asap": "ASAP", "two_weeks": "Within 2 weeks", "this_month": "This month", "flexible": "Flexible"}
TRACK_EVENTS = {"page_view", "form_start", "form_complete", "photo_upload", "call_click", "text_click"}

MAX_PHOTOS = 12
PHOTO_MAX_BYTES = 12 * 1024 * 1024
PHOTO_MAX_EDGE = 1600
UPLOAD_WINDOW_MIN = 60

# Operational screen — conditions that trigger the cleanout stop-work review.
FLAG_RE = re.compile(
    r"\b(bio ?hazard\w*|blood|feces|fecal|urine|sewage|sewer|mold|mould|needles?|syringes?|"
    r"hoard\w*|structural|collaps\w*|infest\w*|rodents?|rats?|mice|roach\w*|bed ?bugs?|asbestos|"
    r"animal waste|dead|deceased|no (?:way in|access)|can'?t (?:get in|access)|locked out|flood\w*|unsafe)\b",
    re.I,
)

DEFAULT_CONFIG = {
    "pricing_rows": [
        {"key": "deep", "component": "Deep House Cleaning",
         "how": "By bedrooms and bathrooms — starts at $200"},
        {"key": "junk", "component": "Junk & Clutter Removal",
         "how": "By volume — quoted from your photos"},
        {"key": "carpet", "component": "Carpet Deep Clean & Odor",
         "how": "Per room — quoted from your photos"},
        {"key": "bundle", "component": "Fresh Start Bundle",
         "how": "All three booked together — bundle discount applied on your quote"},
    ],
    "starting_from": "",
    "show_confidentiality": True,
    "show_donation": True,
    "donation_partner": "",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


async def _config() -> dict:
    doc = await db.fresh_start_settings.find_one({"_id": "fresh_start"}) or {}
    cfg = {**DEFAULT_CONFIG}
    for k, v in doc.items():
        if k != "_id":
            cfg[k] = v
    return cfg


async def _pairs_public() -> List[dict]:
    rows = await db.fresh_start_gallery.find(
        {}, {"_id": 0, "pair_id": 1, "before_id": 1, "after_id": 1, "caption": 1, "order": 1}
    ).sort([("order", 1), ("created_at", 1)]).to_list(50)
    return rows


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/config")
async def fresh_start_config():
    cfg = await _config()
    cfg.pop("updated_at", None)
    cfg["pairs"] = await _pairs_public()
    return cfg


@router.get("/gallery/{photo_id}.jpg")
async def fresh_start_gallery_image(photo_id: str):
    doc = await db.fresh_start_gallery.find_one(
        {"$or": [{"before_id": photo_id}, {"after_id": photo_id}]},
        {"before_id": 1, "after_id": 1, "before_data": 1, "after_data": 1},
    )
    if not doc:
        raise HTTPException(404, "Photo not found")
    data = doc.get("before_data") if doc.get("before_id") == photo_id else doc.get("after_data")
    if not data:
        raise HTTPException(404, "Photo not found")
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


class TrackIn(BaseModel):
    event: str
    page: Optional[str] = Field(default=None, max_length=40)


@router.post("/track")
async def fresh_start_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.fresh_start_events.insert_one({
        "page": payload.page or "fresh_start",
        "event": payload.event, "at": _now_iso(),
        "ip": (request.client.host if request.client else "") or "unknown",
    })
    return {"ok": True}


class EstimateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)
    address: Optional[str] = Field(default=None, max_length=300)
    services: List[str] = Field(default_factory=list)
    volume: str = "not_sure"
    notes: Optional[str] = Field(default=None, max_length=2000)
    timeline: str = "flexible"
    sms_consent: bool = False
    website: Optional[str] = None  # honeypot
    service_tag: Optional[str] = Field(default=None, max_length=60)  # e.g. "Hoarding cleanup" from /hoarding-cleanup


def _flag_reasons(volume: str, notes: str) -> List[str]:
    reasons = []
    if volume == "whole_home":
        reasons.append("Whole-home volume — scope before dispatch")
    hits = sorted({m.group(0).lower() for m in FLAG_RE.finditer(notes or "")})
    if hits:
        reasons.append("Notes mention: " + ", ".join(hits[:6]))
    return reasons


@router.post("/estimate")
async def fresh_start_estimate(payload: EstimateIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "request_id": None, "upload_token": None, "photos_max": 0}
    email = (payload.email or "").strip().lower() or None
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address, or leave it blank.")
    services = [s for s in payload.services if s in SERVICES]
    if not services:
        services = ["not_sure"]
    if payload.volume not in VOLUMES:
        raise HTTPException(400, "Pick how much of the home we're looking at.")
    if payload.timeline not in TIMELINES:
        raise HTTPException(400, "Pick a timeline.")

    ip = (request.client.host if request.client else "") or "unknown"
    recent = await db.quote_requests.count_documents(
        {"ip": ip, "source": "fresh_start", "created_at": {"$gte": _ago(1)}})
    if recent >= 5:
        raise HTTPException(429, "Too many requests. Please call or text 410-870-9347 directly.")

    now = _now_iso()
    notes = (payload.notes or "").strip()
    reasons = _flag_reasons(payload.volume, notes)
    svc_labels = [SERVICES[s] for s in services]
    _tag = (payload.service_tag or "").strip().lower()
    funnel = {"hoarding cleanup": "HOARDING CLEANUP", "estate cleanout": "ESTATE CLEANOUT"}.get(_tag, "FRESH START")
    request_id = f"fs_{uuid.uuid4().hex[:12]}"
    quote_req_id = f"qr_{uuid.uuid4().hex[:12]}"
    upload_token = secrets.token_urlsafe(24)

    detail_lines = [
        f"{funnel} estimate request (photo-based — no walkthrough)",
        f"Services: {', '.join(svc_labels)}",
        f"How much: {VOLUMES[payload.volume]}",
        f"Timeline: {TIMELINES[payload.timeline]}",
        f"Anything we should know: {notes or '—'}",
        f"SMS consent: {'YES' if payload.sms_consent else 'NO'} (client contact is EMAIL ONLY until a client A2P campaign is registered)",
    ]
    if reasons:
        detail_lines.insert(1, "⚠ REVIEW BEFORE DISPATCH — " + " · ".join(reasons))

    qr_doc = {
        "quote_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": email,
        "service": f"{funnel} — " + " + ".join(svc_labels),
        "timeline": TIMELINES[payload.timeline],
        "message": "\n".join(detail_lines),
        "address": (payload.address or "").strip() or None,
        "status": "new",
        "admin_note": None,
        "source": "fresh_start",
        "fresh_start_id": request_id,
        "fs_flagged": bool(reasons),
        "fs_flag_reasons": reasons,
        "fs_photos": [],
        "sms_consent": payload.sms_consent,
        "ip": ip,
        "user_agent": (request.headers.get("user-agent") or "")[:200],
        "created_at": now,
        "notify_sent": False,
        "notify_error": None,
        "customer_sms_sent": False,
        "customer_sms_error": "funnel_email_only",
        "customer_email_sent": False,
        "customer_email_error": None,
    }
    await db.quote_requests.insert_one(qr_doc)
    await db.fresh_start_requests.insert_one({
        "request_id": request_id,
        "quote_request_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": email,
        "address": qr_doc["address"],
        "services": services,
        "service_tag": {"HOARDING CLEANUP": "Hoarding cleanup", "ESTATE CLEANOUT": "Estate cleanout"}.get(funnel),
        "volume": payload.volume,
        "timeline": payload.timeline,
        "notes": notes,
        "sms_consent": payload.sms_consent,
        "flagged": bool(reasons),
        "flag_reasons": reasons,
        "photos": [],
        "upload_token": upload_token,
        "upload_until": (datetime.now(timezone.utc) + timedelta(minutes=UPLOAD_WINDOW_MIN)).isoformat(),
        "followups": {},
        "completed_at": None,
        "created_at": now,
    })

    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(qr_doc)
    except Exception:
        logger.exception("CRM mirror for fresh start request failed (non-fatal)")

    flag_txt = " · ⚠ REVIEW" if reasons else ""
    await notify_admins(
        f"{funnel} estimate: {payload.name.strip()}{flag_txt}",
        f"{' + '.join(svc_labels)} · {VOLUMES[payload.volume]} · {payload.phone.strip()}",
        url="/ops/quotes",
    )
    owner_html = "<br>".join(detail_lines) + (
        f"<p style='margin-top:12px'>Client: {payload.name.strip()} · "
        f"<a href='tel:{payload.phone.strip()}'>{payload.phone.strip()}</a>"
        + (f" · {email}" if email else "")
        + (f"<br>Address: {qr_doc['address']}" if qr_doc["address"] else "")
        + "<br>Photos: uploading now — open the lead inbox to view them.</p>"
    )
    notify_sent = await email_admins(
        f"[FRESH START]{' ⚠ REVIEW —' if reasons else ''} {payload.name.strip()} — {VOLUMES[payload.volume]}",
        "New Fresh Start estimate request", owner_html,
        cta_label="Open lead inbox", cta_url=f"{_public_base()}/ops/quotes",
    )
    email_sent = False
    if email:
        email_sent = await _send_client_email(
            email, "We've got your request — a real number is on the way",
            "We'll have a number back to you today.",
            "<p style='margin:0 0 14px'>Thanks for reaching out. We're looking at what you sent now and "
            "will have a real number back to you today — free, no obligation.</p>"
            "<p style='margin:0 0 14px'>Nobody comes to your door until you say so. You don't need to tidy "
            "anything, and you don't need to explain how it got this way.</p>"
            "<p style='margin:0'>If you'd rather talk it through, call or text "
            "<a href='tel:4108709347'>(410) 870-9347</a>.</p>",
        )
    await db.quote_requests.update_one(
        {"quote_id": quote_req_id},
        {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}},
    )
    await db.fresh_start_events.insert_one({"event": "form_complete", "at": now, "ip": ip})
    return {"ok": True, "request_id": request_id, "upload_token": upload_token, "photos_max": MAX_PHOTOS}


def _process_photo(raw: bytes) -> bytes:
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True, progressive=True)
        return buf.getvalue()


@router.post("/estimate/{request_id}/photos")
async def fresh_start_photo_upload(
    request_id: str,
    request: Request,
    file: UploadFile = File(...),
    token: str = Form(...),
):
    req = await db.fresh_start_requests.find_one({"request_id": request_id})
    if not req or not secrets.compare_digest(req.get("upload_token") or "", token or ""):
        raise HTTPException(403, "Upload link is not valid.")
    if (req.get("upload_until") or "") < _now_iso():
        raise HTTPException(410, "Upload window closed — reply to our email to send more photos.")
    if len(req.get("photos") or []) >= MAX_PHOTOS:
        raise HTTPException(400, f"Up to {MAX_PHOTOS} photos per request.")
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Empty file")
    if len(raw) > PHOTO_MAX_BYTES:
        raise HTTPException(413, "Photo too large — keep each under 12 MB.")
    try:
        jpeg = await asyncio.to_thread(_process_photo, raw)
    except Exception as e:
        logger.warning(f"fresh start photo rejected: {e}")
        raise HTTPException(400, "That file isn't a photo we can read — try a JPG or PNG.")

    path = f"{APP_NAME}/fresh-start/{request_id}/{uuid.uuid4().hex}.jpg"
    result = await asyncio.to_thread(put_object, path, jpeg, "image/jpeg")
    stored = result["path"]
    now = _now_iso()
    await db.files.insert_one({
        "file_id": str(uuid.uuid4()),
        "storage_path": stored,
        "original_filename": file.filename,
        "content_type": "image/jpeg",
        "size": len(jpeg),
        "owner_id": None,
        "kind": "fresh_start_photo",
        "fresh_start_id": request_id,
        "created_at": now,
    })
    await db.fresh_start_requests.update_one({"request_id": request_id}, {"$push": {"photos": stored}})
    await db.quote_requests.update_one({"quote_id": req["quote_request_id"]}, {"$push": {"fs_photos": stored}})
    if not req.get("photos"):
        await db.fresh_start_events.insert_one({
            "event": "photo_upload", "at": now,
            "ip": (request.client.host if request.client else "") or "unknown",
        })
    return {"ok": True, "count": len(req.get("photos") or []) + 1, "max": MAX_PHOTOS}


# ---------------------------------------------------------------------------
# Follow-up sequence (EMAIL ONLY — patient, no urgency tactics)
# ---------------------------------------------------------------------------
async def run_fresh_start_followups() -> dict:
    counts = {"nudge_d1": 0, "review_d1": 0, "recurring_d60": 0}
    base = _public_base()
    reqs = await db.fresh_start_requests.find(
        {"email": {"$nin": [None, ""]}}, {"_id": 0, "upload_token": 0}).limit(500).to_list(500)
    if not reqs:
        return counts
    qr_ids = [r["quote_request_id"] for r in reqs]
    statuses = {}
    async for q in db.quote_requests.find({"quote_id": {"$in": qr_ids}},
                                          {"_id": 0, "quote_id": 1, "status": 1, "updated_at": 1}):
        statuses[q["quote_id"]] = q
    for r in reqs:
        f = r.get("followups") or {}
        em = r["email"]
        q = statuses.get(r["quote_request_id"]) or {}
        sent_key = None
        ok = False
        if (not f.get("nudge_d1") and q.get("status") == "contacted"
                and (q.get("updated_at") or r["created_at"]) <= _ago(24) and not r.get("completed_at")):
            sent_key = "nudge_d1"
            ok = await _send_client_email(
                em, "Your Fresh Start estimate — no rush",
                "Checking in, gently.",
                "<p style='margin:0 0 14px'>Just making sure your estimate came through. There's no deadline "
                "on it — whenever you're ready, reply to this email or call or text "
                "<a href='tel:4108709347'>(410) 870-9347</a> and we'll find a day that works.</p>"
                "<p style='margin:0'>If now isn't the time, that's completely fine too. The number stands.</p>")
        elif r.get("completed_at"):
            if not f.get("review_d1") and r["completed_at"] <= _ago(20):
                sent_key = "review_d1"
                ok = await _send_client_email(
                    em, "How does it feel?",
                    "Thanks for trusting us with your space.",
                    "<p style='margin:0 0 14px'>We hope walking back in felt the way you wanted it to. "
                    "Two small asks, only if you're comfortable:</p>"
                    "<ol style='margin:0 0 14px;padding-left:20px'>"
                    "<li>Reply with a sentence or two about the experience that we can share (first name only).</li>"
                    "<li>May we use the before-and-after photos — with nothing identifying your home or household — "
                    "to show others what's possible? Reply <strong>YES PHOTOS</strong> and we'll take that as permission. "
                    "Reply <strong>NO PHOTOS</strong> and they stay private. Either answer is the right one.</li></ol>"
                    "<p style='margin:0'>Anything not right? Call <a href='tel:4108709347'>(410) 870-9347</a> "
                    "and we'll make it right.</p>")
            elif not f.get("recurring_d60") and f.get("review_d1") and r["completed_at"] <= _ago(24 * 60):
                sent_key = "recurring_d60"
                ok = await _send_client_email(
                    em, "Keeping it this way",
                    "The hard part is done.",
                    "<p style='margin:0 0 14px'>It's been about two months since your Fresh Start. The reset was the "
                    "hard part — a light recurring clean keeps it that way for a fraction of the effort, and it's "
                    "the same vetted crews you've already met.</p>"
                    "<p style='margin:0'>Weekly, biweekly, or monthly — see your price in 30 seconds, no call required.</p>",
                    cta_label="See my recurring price", cta_url=f"{base}/cleaning")
        if sent_key and ok:
            counts[sent_key] += 1
            await db.fresh_start_requests.update_one(
                {"request_id": r["request_id"]}, {"$set": {f"followups.{sent_key}": _now_iso()}})
    return counts


async def fresh_start_followup_loop() -> None:
    await asyncio.sleep(120)
    while True:
        try:
            counts = await run_fresh_start_followups()
            if any(counts.values()):
                logger.info(f"fresh start followups sent: {counts}")
        except Exception:
            logger.exception("fresh start followup sweep failed")
        await asyncio.sleep(600)


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
@router.get("/admin/overview")
async def fresh_start_admin_overview(admin: dict = Depends(require_admin)):
    cfg = await _config()
    counts = {e: 0 for e in TRACK_EVENTS}
    async for row in db.fresh_start_events.aggregate([{"$group": {"_id": "$event", "n": {"$sum": 1}}}]):
        if row["_id"] in counts:
            counts[row["_id"]] = row["n"]
    reqs = await db.fresh_start_requests.find(
        {}, {"_id": 0, "upload_token": 0}).sort("created_at", -1).to_list(200)
    statuses = {}
    async for q in db.quote_requests.find({"quote_id": {"$in": [r["quote_request_id"] for r in reqs]}},
                                          {"_id": 0, "quote_id": 1, "status": 1}):
        statuses[q["quote_id"]] = q["status"]
    for r in reqs:
        r["status"] = statuses.get(r["quote_request_id"], "new")
        r["service_labels"] = [SERVICES.get(s, s) for s in r.get("services") or []]
        r["volume_label"] = VOLUMES.get(r.get("volume"), r.get("volume"))
        r["timeline_label"] = TIMELINES.get(r.get("timeline"), r.get("timeline"))
    pairs = await db.fresh_start_gallery.find(
        {}, {"_id": 0, "pair_id": 1, "before_id": 1, "after_id": 1, "caption": 1, "order": 1, "created_at": 1}
    ).sort([("order", 1), ("created_at", 1)]).to_list(50)
    return {"config": cfg, "analytics": counts, "requests": reqs, "pairs": pairs,
            "flagged_count": sum(1 for r in reqs if r.get("flagged"))}


class PricingRowIn(BaseModel):
    key: str = Field(min_length=1, max_length=20)
    component: str = Field(min_length=1, max_length=80)
    how: str = Field(min_length=1, max_length=200)


class ConfigIn(BaseModel):
    pricing_rows: Optional[List[PricingRowIn]] = None
    starting_from: Optional[str] = Field(default=None, max_length=40)
    show_confidentiality: Optional[bool] = None
    show_donation: Optional[bool] = None
    donation_partner: Optional[str] = Field(default=None, max_length=120)


@router.put("/admin/config")
async def fresh_start_admin_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    updates = {}
    if payload.pricing_rows is not None:
        updates["pricing_rows"] = [r.model_dump() for r in payload.pricing_rows][:6]
    for k in ("starting_from", "show_confidentiality", "show_donation", "donation_partner"):
        v = getattr(payload, k)
        if v is not None:
            updates[k] = v.strip() if isinstance(v, str) else v
    if not updates:
        return {"config": await _config()}
    updates["updated_at"] = _now_iso()
    await db.fresh_start_settings.update_one({"_id": "fresh_start"}, {"$set": updates}, upsert=True)
    return {"config": await _config()}


@router.post("/admin/requests/{request_id}/complete")
async def fresh_start_mark_complete(request_id: str, admin: dict = Depends(require_admin)):
    r = await db.fresh_start_requests.find_one({"request_id": request_id})
    if not r:
        raise HTTPException(404, "Request not found")
    now = _now_iso()
    await db.fresh_start_requests.update_one({"request_id": request_id}, {"$set": {"completed_at": now}})
    await db.quote_requests.update_one({"quote_id": r["quote_request_id"]},
                                       {"$set": {"status": "won", "updated_at": now}})
    return {"ok": True}


@router.post("/admin/followups/run")
async def fresh_start_followups_run(admin: dict = Depends(require_admin)):
    return await run_fresh_start_followups()


# Before & After pairs — stored as resized JPEG bytes in Mongo (same approach as
# the cleaning gallery) so they survive production redeploys.
@router.post("/admin/pairs")
async def fresh_start_pair_upload(
    before: UploadFile = File(...),
    after: UploadFile = File(...),
    caption: str = Form(default=""),
    admin: dict = Depends(require_admin),
):
    out = {}
    for role, f in (("before", before), ("after", after)):
        if f.content_type not in GALLERY_ALLOWED_MIME:
            raise HTTPException(400, f"{role.title()} photo: unsupported type {f.content_type or 'unknown'}")
        raw = await f.read()
        if not raw:
            raise HTTPException(400, f"{role.title()} photo is empty")
        if len(raw) > GALLERY_MAX_BYTES:
            raise HTTPException(413, f"{role.title()} photo too large — keep it under 15 MB")
        try:
            out[role] = await asyncio.to_thread(_resize_and_crop, raw)
        except Exception as e:
            logger.error(f"fresh start pair resize failed ({role}): {e}")
            raise HTTPException(400, f"Could not process the {role} photo — try a different file.")
    max_order = 0
    async for row in db.fresh_start_gallery.aggregate([{"$group": {"_id": None, "m": {"$max": "$order"}}}]):
        max_order = int(row.get("m") or 0)
    doc = {
        "pair_id": f"fsp_{uuid.uuid4().hex[:12]}",
        "before_id": f"fsb_{uuid.uuid4().hex[:12]}",
        "after_id": f"fsa_{uuid.uuid4().hex[:12]}",
        "before_data": out["before"],
        "after_data": out["after"],
        "caption": (caption or "").strip()[:160],
        "order": max_order + 1,
        "created_at": _now_iso(),
    }
    await db.fresh_start_gallery.insert_one(doc)
    return {"ok": True, "pair": {k: doc[k] for k in ("pair_id", "before_id", "after_id", "caption", "order", "created_at")}}


class PairUpdateIn(BaseModel):
    caption: str = Field(default="", max_length=160)


@router.put("/admin/pairs/{pair_id}")
async def fresh_start_pair_update(pair_id: str, payload: PairUpdateIn, admin: dict = Depends(require_admin)):
    res = await db.fresh_start_gallery.update_one({"pair_id": pair_id}, {"$set": {"caption": payload.caption.strip()}})
    if not res.matched_count:
        raise HTTPException(404, "Pair not found")
    return {"ok": True}


class PairReorderIn(BaseModel):
    order: List[str]


@router.post("/admin/pairs/reorder")
async def fresh_start_pair_reorder(payload: PairReorderIn, admin: dict = Depends(require_admin)):
    for i, pid in enumerate(payload.order):
        await db.fresh_start_gallery.update_one({"pair_id": pid}, {"$set": {"order": i + 1}})
    return {"ok": True}


@router.delete("/admin/pairs/{pair_id}")
async def fresh_start_pair_delete(pair_id: str, admin: dict = Depends(require_admin)):
    res = await db.fresh_start_gallery.delete_one({"pair_id": pair_id})
    if not res.deleted_count:
        raise HTTPException(404, "Pair not found")
    return {"ok": True}
