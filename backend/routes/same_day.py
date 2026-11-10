"""Same-Day / Emergency Cleaning funnel — hcobnetwork.com/same-day-cleaning.

Quote-only page: 3-step photo-first form → quote_requests tagged SAME-DAY
(priority high) + CRM mirror; three-tier ZIP check; admin-editable
availability line, tier ZIP lists, premium wording, dispatch fee, guarantee,
reviews; chunked/resumable photo+video uploads (HEIC/MOV ok) to object storage.
"""
import asyncio
import re
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from lead_triage import triage_quote
from config import db, logger, APP_NAME, client_ip
from auth_deps import require_admin
from notifications import _public_base, email_admins, notify_admins
from storage import put_object
from routes.cleaning import _send_client_email
from routes.fresh_start import _process_photo
from routes.service_area import MD_ZIP_MIN, MD_ZIP_MAX, MD_FEDERAL_ZIPS

try:  # iPhone HEIC photos
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:  # pragma: no cover
    pass

router = APIRouter(prefix="/same-day", tags=["same-day-funnel"])

SETTINGS_ID = "same_day"
ET = ZoneInfo("America/New_York")

TIER1_ZIPS = ["21207", "21244", "21208", "21209", "21215", "21133", "21153", "21228", "21227", "21229", "21043",
              "21216", "21217", "21223", "21210", "21211", "21212", "21218", "21201", "21202", "21230"]
# Rest of Baltimore City/County + Howard, Anne Arundel, Carroll, Harford.
_BALT = [str(z) for z in range(21201, 21299)] + ["21013", "21020", "21022", "21023", "21027", "21030", "21031", "21052",
         "21053", "21057", "21071", "21092", "21093", "21094", "21105", "21117", "21120", "21128", "21131", "21136",
         "21139", "21152", "21155", "21156", "21162", "21163"]
_HOWARD = ["21029", "21036", "21041", "21042", "21044", "21045", "21046", "21075", "21150", "21723", "21737", "21738",
           "21765", "21794", "21797"]
_AA = ["20701", "20711", "20714", "20724", "20733", "20751", "20755", "20758", "20764", "20765", "20776", "20778",
       "20779", "21012", "21032", "21035", "21037", "21054", "21056", "21060", "21061", "21062", "21076", "21077",
       "21090", "21106", "21108", "21113", "21114", "21122", "21123", "21140", "21144", "21146", "21240", "21401",
       "21402", "21403", "21404", "21405", "21409", "21411", "21412"]
_CARROLL = ["21048", "21074", "21088", "21102", "21104", "21157", "21158", "21776", "21784", "21787", "21791"]
_HARFORD = ["21001", "21005", "21009", "21010", "21014", "21015", "21017", "21018", "21028", "21034", "21040", "21047",
            "21050", "21051", "21078", "21082", "21084", "21085", "21087", "21111", "21130", "21132", "21154", "21160",
            "21161"]
TIER2_ZIPS = sorted({z for z in _BALT + _HOWARD + _AA + _CARROLL + _HARFORD} - set(TIER1_ZIPS))

TIER_COPY = {
    "tier1": "✓ Same-day available. Request by 12 PM and we'll be there today.",
    "tier2": "✓ We serve you. Same-day when a crew is free — otherwise first slot tomorrow. We'll tell you which before you commit.",
    "tier3": "✓ We come to you. Next-day priority rather than same-day at this distance — we'll confirm a time with your quote.",
    "outside": "We're Maryland only — sorry we can't help with this one.",
}
AVAILABILITY_PRESETS = {
    "open": "Today: same-day crews open in Baltimore County — request by 12 PM.",
    "limited": "Today: limited same-day slots left — call to check.",
    "full": "Today's same-day slots are full. Next-day priority available — send photos and we'll hold tomorrow's first slot.",
}
DEFAULT_CONFIG = {
    "availability_preset": "open",
    "availability_custom": "",
    "tier1_zips": TIER1_ZIPS,
    "tier2_zips": TIER2_ZIPS,
    "premium_text": "Same-day work is priced at our published standard rate plus a priority premium. That premium is real cost, "
                    "not opportunism: we pull crews off scheduled jobs, pay them to drop everything, and reshuffle the day around you.",
    "dispatch_fee": 50,
    "guarantee_enabled": True,
    "guarantee_line1": "If we miss something on the checklist, tell us within 24 hours and we come back free.",
    "guarantee_line2": "If we miss the arrival window we confirmed with you, the $50 dispatch fee is waived.",
    "reviews": [],
    "gbp_url": "",
}

SERVICES = {"move_out": "Move-out clean", "deep": "Deep clean", "regular": "Regular clean", "carpet": "Carpet",
            "junk": "Junk or cleanout", "not_sure": "Not sure"}
DEADLINES = {"today": "Today", "tomorrow": "Tomorrow", "date": "Specific date"}
PROPERTY_TYPES = {"apartment": "Apartment", "rowhouse": "Rowhouse or townhouse", "single_family": "Single-family",
                  "office": "Office or other"}
CONDITIONS = {"light": "Light mess", "lived_in": "Lived-in", "very_dirty": "Very dirty",
              "heavy": "Heavy (trash, stains or clutter on floors)"}
EXTRAS = {"fridge": "Inside fridge", "oven": "Inside oven", "carpets": "Carpets", "trash": "Trash haul-away",
          "pet": "Pet mess", "mold_odor": "Mold or odor", "walls": "Walls", "windows": "Windows"}
SITUATIONS = {"move_out": "Move-out or key handover", "inspection": "Inspection or walkthrough",
              "str": "Airbnb / short-term rental turnover", "showing": "Showing or listing photos",
              "guests": "Guests coming / after a party", "illness_loss": "After an illness or a loss",
              "pm": "Property manager — one unit or several"}
ROLES = {"Tenant", "Owner", "Landlord or property manager", "Realtor", "Host", "Family member"}
TRACK_EVENTS = {"page_view", "click_call", "click_text", "situation_card_select", "form_start", "form_step_complete",
                "form_submit", "form_error", "zip_tier_result", "file_upload_start", "file_upload_success",
                "file_upload_fail", "faq_open"}

MAX_FILES = 12
FILE_MAX_BYTES = 250 * 1024 * 1024
CHUNK_MAX_BYTES = 8 * 1024 * 1024
UPLOAD_WINDOW_MIN = 90
CHUNK_TTL_SEC = 6 * 3600
_chunk_index_ready = False
IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "heic", "heif", "gif", "bmp", "tif", "tiff"}
VIDEO_EXT = {"mov", "mp4", "m4v", "3gp", "webm", "mkv", "avi", "hevc"}
VIDEO_MIME = {"mov": "video/quicktime", "mp4": "video/mp4", "m4v": "video/x-m4v", "3gp": "video/3gpp",
              "webm": "video/webm", "mkv": "video/x-matroska", "avi": "video/x-msvideo", "hevc": "video/mp4"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def get_config() -> dict:
    doc = await db.same_day_settings.find_one({"_id": SETTINGS_ID}, {"_id": 0}) or {}
    cfg = {**DEFAULT_CONFIG, **{k: v for k, v in doc.items() if v is not None}}
    cfg["updated_at"] = doc.get("updated_at")
    return cfg


def availability_text(cfg: dict) -> str:
    if cfg.get("availability_preset") == "custom":
        return (cfg.get("availability_custom") or "").strip() or AVAILABILITY_PRESETS["open"]
    return AVAILABILITY_PRESETS.get(cfg.get("availability_preset") or "open", AVAILABILITY_PRESETS["open"])


def classify(zip_code: str, cfg: dict) -> Optional[str]:
    z = (zip_code or "").strip()
    if not re.fullmatch(r"\d{5}", z):
        return None
    if z in set(cfg["tier1_zips"]):
        return "tier1"
    if z in set(cfg["tier2_zips"]):
        return "tier2"
    if MD_ZIP_MIN <= int(z) <= MD_ZIP_MAX or z in MD_FEDERAL_ZIPS:
        return "tier3"
    return "outside"


def _public_cfg(cfg: dict) -> dict:
    reviews = [r for r in (cfg.get("reviews") or []) if (r.get("text") or "").strip() and (r.get("name") or "").strip()][:5]
    return {
        "availability": availability_text(cfg),
        "availability_preset": cfg.get("availability_preset"),
        "tier1_zips": cfg["tier1_zips"], "tier2_zips": cfg["tier2_zips"],
        "md_range": [MD_ZIP_MIN, MD_ZIP_MAX], "md_federal_zips": sorted(MD_FEDERAL_ZIPS),
        "tier_copy": TIER_COPY,
        "premium_text": cfg["premium_text"], "dispatch_fee": cfg["dispatch_fee"],
        "guarantee": {"enabled": bool(cfg.get("guarantee_enabled")), "line1": cfg["guarantee_line1"], "line2": cfg["guarantee_line2"]},
        "reviews": reviews, "gbp_url": cfg.get("gbp_url") or "",
    }


def eta_text(now: Optional[datetime] = None) -> str:
    """Honest reply-time promise: ~30 min during 7am–9pm ET, otherwise by 8 AM."""
    n = (now or datetime.now(timezone.utc)).astimezone(ET)
    if 7 <= n.hour < 21:
        t = n + timedelta(minutes=30)
        return t.strftime("%-I:%M %p").lstrip("0")
    return "8:00 AM"


# ── Public ────────────────────────────────────────────────────────────────────

@router.get("/config")
async def same_day_config():
    return _public_cfg(await get_config())


class ZipIn(BaseModel):
    zip: str = Field(max_length=16)


@router.post("/zip")
async def same_day_zip(payload: ZipIn, request: Request):
    cfg = await get_config()
    tier = classify(payload.zip, cfg)
    if tier is None:
        raise HTTPException(422, "Enter a 5-digit ZIP code.")
    z = payload.zip.strip()
    try:
        await db.service_area_checks.insert_one({
            "id": f"zc_{uuid.uuid4().hex[:12]}", "zip": z,
            "result": {"tier1": "core", "tier2": "maryland", "tier3": "maryland", "outside": "outside"}[tier],
            "same_day_tier": tier, "in_core": tier == "tier1", "in_md": tier != "outside",
            "source": "same-day-cleaning", "referrer": (request.headers.get("referer") or "")[:300],
            "created_at": _now_iso(),
        })
        await db.same_day_events.insert_one({"event": "zip_tier_result", "meta": tier, "at": _now_iso(),
                                             "ip": client_ip(request)})
    except Exception as e:
        logger.warning("same-day zip log failed: %s", e)
    return {"zip": z, "tier": tier, "serviceable": tier != "outside", "message": TIER_COPY[tier]}


class TrackIn(BaseModel):
    event: str
    meta: Optional[str] = Field(default=None, max_length=80)
    sid: Optional[str] = Field(default=None, max_length=40)


@router.post("/track")
async def same_day_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.same_day_events.insert_one({
        "event": payload.event, "meta": payload.meta, "sid": payload.sid, "at": _now_iso(),
        "ip": client_ip(request),
    })
    return {"ok": True}


class QuoteIn(BaseModel):
    service: str
    deadline: str
    deadline_date: Optional[str] = Field(default=None, max_length=40)
    zip: str = Field(min_length=5, max_length=10)
    property_type: str
    bedrooms: int = Field(ge=0, le=6)
    bathrooms: int = Field(ge=0, le=6)
    condition: str
    extras: List[str] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=2000)
    first_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=7, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)
    address: Optional[str] = Field(default=None, max_length=300)
    address_later: bool = False
    role: Optional[str] = Field(default=None, max_length=60)
    contact_pref: Optional[str] = Field(default="Text", max_length=10)
    sms_consent: bool = False
    situation: Optional[str] = Field(default=None, max_length=40)
    website: Optional[str] = None  # honeypot
    sid: Optional[str] = Field(default=None, max_length=40)


@router.post("/quote")
async def same_day_quote(payload: QuoteIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "request_id": None, "upload_token": None, "files_max": 0, "eta": eta_text()}
    if payload.service not in SERVICES:
        raise HTTPException(400, "Pick what you need.")
    if payload.deadline not in DEADLINES:
        raise HTTPException(400, "Pick when you need it done by.")
    if payload.deadline == "date" and not (payload.deadline_date or "").strip():
        raise HTTPException(400, "Pick the date you need it done by.")
    if payload.property_type not in PROPERTY_TYPES:
        raise HTTPException(400, "Pick the property type.")
    if payload.condition not in CONDITIONS:
        raise HTTPException(400, "Pick how it looks right now.")
    if not payload.sms_consent:
        raise HTTPException(400, "Please tick the box so we can text you your price.")
    email = (payload.email or "").strip().lower() or None
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address, or leave it blank.")
    address = (payload.address or "").strip()
    if not address and not payload.address_later:
        raise HTTPException(400, "Add the property address, or tick \"I'll send this later\".")
    cfg = await get_config()
    tier = classify(payload.zip, cfg)
    if tier is None:
        raise HTTPException(400, "Enter a 5-digit ZIP code.")
    if tier == "outside":
        raise HTTPException(400, TIER_COPY["outside"])

    ip = client_ip(request)
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    if await db.quote_requests.count_documents({"ip": ip, "source": "same_day", "created_at": {"$gte": since}}) >= 5:
        raise HTTPException(429, "Too many requests. Please call or text 410-870-9347 directly.")

    now = _now_iso()
    request_id = f"sd_{uuid.uuid4().hex[:12]}"
    quote_id = f"qr_{uuid.uuid4().hex[:12]}"
    upload_token = secrets.token_urlsafe(24)
    extras = [EXTRAS[e] for e in payload.extras if e in EXTRAS]
    role = payload.role if payload.role in ROLES else None
    deadline_label = DEADLINES[payload.deadline] + (f" — {payload.deadline_date.strip()}" if payload.deadline == "date" and payload.deadline_date else "")
    tier_label = {"tier1": "Tier 1 core (same-day guaranteed by noon)", "tier2": "Tier 2 best effort", "tier3": "Tier 3 next-day"}[tier]
    notes = (payload.notes or "").strip()
    lines = [
        "⚡ SAME-DAY request — HIGH PRIORITY — reply with a written all-in price before dispatch",
        f"Needs: {SERVICES[payload.service]} · Done by: {deadline_label}",
        f"ZIP {payload.zip.strip()} · {tier_label}",
        f"Property: {PROPERTY_TYPES[payload.property_type]} · {payload.bedrooms}{'+' if payload.bedrooms == 6 else ''} bed / {payload.bathrooms}{'+' if payload.bathrooms == 6 else ''} bath",
        f"Condition: {CONDITIONS[payload.condition]}",
        f"Extras: {', '.join(extras) if extras else '—'}",
        f"Situation: {SITUATIONS.get(payload.situation or '', '—')}",
        f"Role: {role or '—'} · Reach by: {payload.contact_pref or 'Text'}",
        f"Address: {address or 'will send later'}",
        f"Notes: {notes or '—'}",
        "SMS consent: YES",
    ]
    qr_doc = {
        "quote_id": quote_id, "name": payload.first_name.strip(), "phone": payload.phone.strip(), "email": email,
        "service": f"SAME-DAY — {SERVICES[payload.service]}",
        "timeline": deadline_label, "message": "\n".join(lines), "address": address or None,
        "zip": payload.zip.strip(), "status": "new", "admin_note": None, "source": "same_day", "priority": "high",
        "same_day_id": request_id, "same_day_tier": tier, "photos": [], "videos": [],
        "sms_consent": True, "ip": ip, "user_agent": (request.headers.get("user-agent") or "")[:200],
        "created_at": now, "notify_sent": False, "notify_error": None,
        "customer_sms_sent": False, "customer_sms_error": "funnel_email_only",
        "customer_email_sent": False, "customer_email_error": None,
    }
    await db.quote_requests.insert_one(qr_doc)
    await triage_quote(qr_doc)
    await db.same_day_requests.insert_one({
        "request_id": request_id, "quote_request_id": quote_id, "sid": payload.sid,
        "service": payload.service, "deadline": payload.deadline, "deadline_date": payload.deadline_date,
        "zip": payload.zip.strip(), "tier": tier, "property_type": payload.property_type,
        "bedrooms": payload.bedrooms, "bathrooms": payload.bathrooms, "condition": payload.condition,
        "extras": payload.extras, "notes": notes, "first_name": payload.first_name.strip(),
        "phone": payload.phone.strip(), "email": email, "address": address or None, "address_later": payload.address_later,
        "role": role, "contact_pref": payload.contact_pref, "situation": payload.situation,
        "files": [], "upload_token": upload_token,
        "upload_until": (datetime.now(timezone.utc) + timedelta(minutes=UPLOAD_WINDOW_MIN)).isoformat(),
        "created_at": now,
    })
    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(qr_doc)
    except Exception:
        logger.exception("CRM mirror for same-day request failed (non-fatal)")

    eta = eta_text()
    await notify_admins(f"⚡ SAME-DAY: {payload.first_name.strip()} · {SERVICES[payload.service]} · {deadline_label}",
                        f"ZIP {payload.zip.strip()} · {CONDITIONS[payload.condition]} · {payload.phone.strip()}", url="/ops/quotes")
    notify_sent = await email_admins(
        f"[SAME-DAY ⚡] {payload.first_name.strip()} — {SERVICES[payload.service]} — {deadline_label}",
        "New same-day request — price it now", "<br>".join(lines) +
        f"<p style='margin-top:12px'>Client: {payload.first_name.strip()} · <a href='tel:{payload.phone.strip()}'>{payload.phone.strip()}</a>"
        + (f" · {email}" if email else "") + f"<br>Promised a texted price by {eta} ET. Photos/video: uploading now — open the lead inbox.</p>",
        cta_label="Open lead inbox", cta_url=f"{_public_base()}/ops/quotes",
    )
    email_sent = False
    if email:
        email_sent = await _send_client_email(
            email, "Got it — your same-day price is on the way", f"We'll text you a price by {eta}.",
            "<p style='margin:0 0 14px'>Thanks — we have your request and we're pricing it now. You'll get an exact, "
            "all-in written price by text. Nothing is charged and nobody is dispatched until you reply YES.</p>"
            "<p style='margin:0'>Need us faster? Call <a href='tel:4108709347'>(410) 870-9347</a>.</p>",
        )
    await db.quote_requests.update_one({"quote_id": quote_id}, {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}})
    await db.same_day_events.insert_one({"event": "form_submit", "meta": tier, "sid": payload.sid, "at": now, "ip": ip})
    return {"ok": True, "request_id": request_id, "upload_token": upload_token, "files_max": MAX_FILES,
            "eta": eta, "tier": tier}


# ── Chunked / resumable uploads ───────────────────────────────────────────────

def _ext(filename: str) -> str:
    return (filename.rsplit(".", 1)[-1].lower() if "." in filename else "")


class UploadInit(BaseModel):
    token: str
    filename: str = Field(max_length=200)
    size: int = Field(gt=0)
    content_type: Optional[str] = Field(default=None, max_length=80)


class UploadComplete(BaseModel):
    token: str
    total_chunks: int = Field(gt=0, le=200)


async def _assemble(upload_id: str, total: int) -> bytes:
    parts = {}
    async for c in db.same_day_chunks.find({"upload_id": upload_id}, {"_id": 0, "index": 1, "data": 1}):
        parts[c["index"]] = bytes(c["data"])
    if any(i not in parts for i in range(total)):
        raise KeyError("missing chunk")
    return b"".join(parts[i] for i in range(total))


def register_chunked_uploads(rt: APIRouter, req_coll: str, events_coll: str, folder: str, ref_field: str) -> None:
    """Chunked/resumable photo+video upload endpoints for a funnel's request collection."""

    async def _req_for_upload(request_id: str, token: str) -> dict:
        req = await db[req_coll].find_one({"request_id": request_id})
        if not req or not secrets.compare_digest(req.get("upload_token") or "", token or ""):
            raise HTTPException(403, "Upload link is not valid.")
        if (req.get("upload_until") or "") < _now_iso():
            raise HTTPException(410, "Upload window closed — text your photos to (410) 870-9347.")
        return req

    @rt.post("/quote/{request_id}/upload/init")
    async def upload_init(request_id: str, payload: UploadInit):
        req = await _req_for_upload(request_id, payload.token)
        if len(req.get("files") or []) >= MAX_FILES:
            raise HTTPException(400, f"Up to {MAX_FILES} files per request.")
        if payload.size > FILE_MAX_BYTES:
            raise HTTPException(413, "That file is over 250 MB — text it to (410) 870-9347 instead.")
        ext = _ext(payload.filename)
        ct = (payload.content_type or "").lower()
        kind = "image" if (ext in IMAGE_EXT or ct.startswith("image/")) else "video" if (ext in VIDEO_EXT or ct.startswith("video/")) else None
        if not kind:
            raise HTTPException(400, "Photos and videos only (JPG, PNG, HEIC, MP4, MOV).")
        upload_id = f"up_{uuid.uuid4().hex[:16]}"
        global _chunk_index_ready
        if not _chunk_index_ready:
            await db.same_day_chunks.create_index("expires_at", expireAfterSeconds=0)
            await db.same_day_chunks.create_index([("upload_id", 1), ("index", 1)], unique=True)
            _chunk_index_ready = True
        await db.same_day_uploads.insert_one({
            "upload_id": upload_id, "request_id": request_id, "filename": payload.filename, "size": payload.size,
            "content_type": ct, "kind": kind, "ext": ext, "received": [], "done": False, "created_at": _now_iso(),
        })
        return {"ok": True, "upload_id": upload_id, "chunk_bytes": 4 * 1024 * 1024, "kind": kind}

    @rt.get("/quote/{request_id}/upload/{upload_id}/status")
    async def upload_status(request_id: str, upload_id: str, token: str):
        await _req_for_upload(request_id, token)
        up = await db.same_day_uploads.find_one({"upload_id": upload_id, "request_id": request_id}, {"_id": 0})
        if not up:
            raise HTTPException(404, "Upload not found.")
        return {"ok": True, "received": sorted(up.get("received") or []), "done": bool(up.get("done"))}

    @rt.post("/quote/{request_id}/upload/{upload_id}/chunk")
    async def upload_chunk(request_id: str, upload_id: str, index: int, token: str = Form(...), chunk: UploadFile = File(...)):
        await _req_for_upload(request_id, token)
        up = await db.same_day_uploads.find_one({"upload_id": upload_id, "request_id": request_id})
        if not up or up.get("done"):
            raise HTTPException(404, "Upload not found.")
        data = await chunk.read()
        if not data or len(data) > CHUNK_MAX_BYTES:
            raise HTTPException(400, "Bad chunk.")
        # Chunks are parked in Mongo (pod-agnostic) until the file is assembled and pushed to object storage.
        await db.same_day_chunks.update_one(
            {"upload_id": upload_id, "index": index},
            {"$set": {"data": data, "expires_at": datetime.now(timezone.utc) + timedelta(seconds=CHUNK_TTL_SEC)}}, upsert=True)
        await db.same_day_uploads.update_one({"upload_id": upload_id}, {"$addToSet": {"received": index}})
        return {"ok": True, "index": index}

    @rt.post("/quote/{request_id}/upload/{upload_id}/complete")
    async def upload_complete(request_id: str, upload_id: str, payload: UploadComplete, request: Request):
        req = await _req_for_upload(request_id, payload.token)
        up = await db.same_day_uploads.find_one({"upload_id": upload_id, "request_id": request_id})
        if not up or up.get("done"):
            raise HTTPException(404, "Upload not found.")
        received = set(up.get("received") or [])
        missing = [i for i in range(payload.total_chunks) if i not in received]
        if missing:
            return {"ok": False, "missing": missing[:50]}
        try:
            raw = await _assemble(upload_id, payload.total_chunks)
        except KeyError:
            await db.same_day_uploads.update_one({"upload_id": upload_id}, {"$set": {"received": []}})
            raise HTTPException(409, "Upload parts expired — please retry this file.")
        if len(raw) > FILE_MAX_BYTES:
            raise HTTPException(413, "File over 250 MB.")
        kind = up["kind"]
        if kind == "image":
            try:
                body = await asyncio.to_thread(_process_photo, raw)
            except Exception as e:
                logger.warning(f"{folder} photo rejected: {e}")
                raise HTTPException(400, "That file isn't a photo we can read — try a JPG, PNG or HEIC.")
            ct, ext = "image/jpeg", "jpg"
        else:
            body, ext = raw, (up.get("ext") or "mp4")
            ct = VIDEO_MIME.get(ext, up.get("content_type") or "video/mp4")
        path = f"{APP_NAME}/{folder}/{request_id}/{uuid.uuid4().hex}.{ext}"
        result = await asyncio.to_thread(put_object, path, body, ct)
        stored = result["path"]
        await db.same_day_chunks.delete_many({"upload_id": upload_id})
        now = _now_iso()
        await db.files.insert_one({
            "file_id": str(uuid.uuid4()), "storage_path": stored, "original_filename": up["filename"],
            "content_type": ct, "size": len(body), "owner_id": None, "kind": f"{folder.replace('-', '_')}_{kind}",
            ref_field: request_id, "created_at": now,
        })
        await db.same_day_uploads.update_one({"upload_id": upload_id}, {"$set": {"done": True, "storage_path": stored}})
        await db[req_coll].update_one({"request_id": request_id}, {"$push": {"files": {"path": stored, "kind": kind, "content_type": ct}}})
        await db.quote_requests.update_one({"quote_id": req["quote_request_id"]}, {"$push": {("photos" if kind == "image" else "videos"): stored}})
        await db[events_coll].insert_one({"event": "file_upload_success", "meta": kind, "sid": req.get("sid"), "at": now,
                                          "ip": client_ip(request)})
        return {"ok": True, "kind": kind, "count": len(req.get("files") or []) + 1, "max": MAX_FILES}


register_chunked_uploads(router, "same_day_requests", "same_day_events", "same-day", "same_day_id")


# ── Admin ─────────────────────────────────────────────────────────────────────

class ReviewIn(BaseModel):
    name: str = Field(max_length=60)
    neighborhood: str = Field(default="", max_length=60)
    text: str = Field(max_length=600)
    rating: int = Field(default=5, ge=1, le=5)


class ConfigIn(BaseModel):
    availability_preset: str = Field(pattern="^(open|limited|full|custom)$")
    availability_custom: str = Field(default="", max_length=200)
    tier1_zips: List[str]
    tier2_zips: List[str]
    premium_text: str = Field(min_length=10, max_length=800)
    dispatch_fee: int = Field(ge=0, le=500)
    guarantee_enabled: bool = True
    guarantee_line1: str = Field(default="", max_length=300)
    guarantee_line2: str = Field(default="", max_length=300)
    reviews: List[ReviewIn] = Field(default_factory=list, max_length=5)
    gbp_url: str = Field(default="", max_length=300)


def _clean_zips(items: List[str]) -> List[str]:
    out = []
    for item in items:
        for z in re.split(r"[\s,;]+", item or ""):
            if re.fullmatch(r"\d{5}", z) and z not in out:
                out.append(z)
    return sorted(out)


@router.get("/admin/overview")
async def same_day_admin_overview(admin: dict = Depends(require_admin)):
    cfg = await get_config()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    ev = {}
    async for row in db.same_day_events.aggregate([{"$match": {"at": {"$gte": since}}}, {"$group": {"_id": {"e": "$event", "m": "$meta"}, "n": {"$sum": 1}}}]):
        ev.setdefault(row["_id"]["e"], {})[row["_id"]["m"] or ""] = row["n"]
    total = lambda e: sum(ev.get(e, {}).values())  # noqa: E731
    submits = await db.same_day_requests.count_documents({"created_at": {"$gte": since}})
    with_files = await db.same_day_requests.count_documents({"created_at": {"$gte": since}, "files.0": {"$exists": True}})
    recent = []
    async for r in db.same_day_requests.find({}, {"_id": 0, "upload_token": 0}).sort("created_at", -1).limit(25):
        recent.append(r)
    return {
        "config": {k: v for k, v in cfg.items()},
        "presets": AVAILABILITY_PRESETS,
        "availability_text": availability_text(cfg),
        "stats": {
            "page_views": total("page_view"), "form_starts": total("form_start"),
            "step1_complete": ev.get("form_step_complete", {}).get("1", 0),
            "step2_complete": ev.get("form_step_complete", {}).get("2", 0),
            "submits": submits, "with_files": with_files,
            "photo_upload_rate": round(with_files / submits * 100) if submits else 0,
            "step2_dropoff": round((1 - ev.get("form_step_complete", {}).get("2", 0) / ev["form_step_complete"]["1"]) * 100)
            if ev.get("form_step_complete", {}).get("1") else 0,
            "zip_tiers": ev.get("zip_tier_result", {}), "call_clicks": total("click_call"), "text_clicks": total("click_text"),
            "situations": ev.get("situation_card_select", {}),
        },
        "recent": recent,
    }


@router.put("/admin/config")
async def same_day_admin_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    t1 = _clean_zips(payload.tier1_zips)
    t2 = [z for z in _clean_zips(payload.tier2_zips) if z not in t1]
    if not t1:
        raise HTTPException(400, "Tier 1 needs at least one ZIP.")
    doc = {
        "availability_preset": payload.availability_preset, "availability_custom": payload.availability_custom.strip(),
        "tier1_zips": t1, "tier2_zips": t2, "premium_text": payload.premium_text.strip(),
        "dispatch_fee": payload.dispatch_fee, "guarantee_enabled": payload.guarantee_enabled,
        "guarantee_line1": payload.guarantee_line1.strip(), "guarantee_line2": payload.guarantee_line2.strip(),
        "reviews": [r.model_dump() for r in payload.reviews], "gbp_url": payload.gbp_url.strip(),
        "updated_at": _now_iso(), "updated_by": admin.get("email") or admin.get("user_id"),
    }
    await db.same_day_settings.update_one({"_id": SETTINGS_ID}, {"$set": doc}, upsert=True)
    return {"ok": True, "config": {**doc}, "availability_text": availability_text(doc)}
