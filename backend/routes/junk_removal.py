"""Junk Removal funnel — hcobnetwork.com/junk-removal (spec Oct 14 2026).

Published rate card (admin-editable, never hard-coded), photo-to-quote flow
(no instant calculator by design), city bulk-trash comparison with an
admin-editable city column. Submissions land in the quote_requests inbox
tagged JUNK REMOVAL (+ CRM mirror). Client contact is EMAIL ONLY until a
client-facing A2P campaign is registered — SMS consent is captured anyway
because the page invites texting.
"""
import asyncio
import re
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from pydantic import BaseModel, Field

from config import db, logger, APP_NAME
from auth_deps import require_admin
from notifications import _public_base, email_admins, notify_admins
from storage import put_object
from routes.cleaning import _send_client_email
from routes.fresh_start import _process_photo, MAX_PHOTOS, PHOTO_MAX_BYTES, UPLOAD_WINDOW_MIN

router = APIRouter(prefix="/junk-removal", tags=["junk-removal-funnel"])

ITEMS = {
    "furniture": "Furniture",
    "appliances": "Appliances",
    "garage_basement_attic": "Garage, basement or attic",
    "yard_debris": "Yard debris",
    "construction_debris": "Construction debris",
    "whole_property": "Whole property",
    "other": "Other",
}
VOLUMES = {"few_items": "A few items", "half_truck": "About half a truckload",
           "full_truck": "A full truckload", "more": "More than that", "not_sure": "Not sure"}
TIMELINES = {"asap": "ASAP", "this_week": "This week", "two_weeks": "Within 2 weeks", "flexible": "Flexible"}
TRACK_EVENTS = {"page_view", "pricing_view", "form_start", "form_complete", "photo_upload",
                "call_click", "text_click", "xlink_fresh_start", "xlink_deep_cleaning"}

DEFAULT_CONFIG = {
    "load_tiers": [
        {"key": "min", "label": "Minimum / small load", "looks_like": "A few items — a mattress and a chair", "price": "$125", "fill": 10},
        {"key": "quarter", "label": "Quarter load", "looks_like": "A small room's worth", "price": "$225", "fill": 25},
        {"key": "half", "label": "Half load", "looks_like": "A garage bay or a full bedroom", "price": "$375", "fill": 50},
        {"key": "three_quarter", "label": "Three-quarter load", "looks_like": "A packed basement", "price": "$525", "fill": 75},
        {"key": "full", "label": "Full load", "looks_like": "A full garage or small apartment", "price": "$695", "fill": 100},
    ],
    "single_items": [
        {"item": "Mattress or box spring", "price": "$75 each"},
        {"item": "Appliance (washer, dryer, stove, dishwasher)", "price": "from $95"},
        {"item": "Refrigerator, freezer or AC unit", "price": "from $125"},
        {"item": "Couch or sectional", "price": "from $125"},
        {"item": "Hot tub", "price": "from $400 — quoted from photos"},
        {"item": "Shed teardown and haul", "price": "from $400 — quoted from photos"},
        {"item": "Piano, safe, or anything unusually heavy", "price": "Quoted from photos"},
        {"item": "Labor only (we load what you've stacked)", "price": "$150/hr, 1 hour minimum"},
    ],
    "price_anchor": "Single items from $75. Truckloads from $125. Most jobs land between $225 and $395.",
    "low_price": 125,
    "high_price": 695,
    "plus_tax": False,
    "city_rows": [
        {"label": "Cost", "city": "Free", "hcob": "Paid — from $125"},
        {"label": "How much", "city": "3 items per month", "hcob": "As much as you have"},
        {"label": "When", "city": "One assigned Saturday a month", "hcob": "Most days, often same week"},
        {"label": "Booking", "city": "Call 311 at least 4 working days ahead", "hcob": "Text photos, get a price back today"},
        {"label": "Who carries it out", "city": "You do — to the curb by 7 a.m.", "hcob": "We do — from wherever it sits"},
        {"label": "Construction debris", "city": "Not accepted", "hcob": "Accepted"},
        {"label": "Wood, siding, drywall, roofing", "city": "Not accepted", "hcob": "Accepted"},
        {"label": "Paint, chemicals, hazardous", "city": "Not accepted", "hcob": "Ask us — we'll tell you honestly"},
        {"label": "Tires", "city": "Up to 4, rims removed", "hcob": "Accepted"},
    ],
    "city_as_of": "City rules as of October 2026 — check 311 for current details.",
    "show_same_day": True,
    "show_donation": True,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


async def _config() -> dict:
    doc = await db.junk_removal_settings.find_one({"_id": "junk_removal"}) or {}
    cfg = {**DEFAULT_CONFIG}
    for k, v in doc.items():
        if k not in ("_id", "updated_at"):
            cfg[k] = v
    return cfg


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/config")
async def junk_config():
    return await _config()


class TrackIn(BaseModel):
    event: str
    page: Optional[str] = Field(default=None, max_length=40)


@router.post("/track")
async def junk_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.junk_removal_events.insert_one({
        "event": payload.event, "at": _now_iso(), "page": payload.page or "junk_removal",
        "ip": (request.client.host if request.client else "") or "unknown",
    })
    return {"ok": True}


class QuoteIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)
    location: str = Field(min_length=3, max_length=300)
    items: List[str] = Field(default_factory=list)
    volume: str = "not_sure"
    timeline: str = "flexible"
    access_notes: Optional[str] = Field(default=None, max_length=2000)
    sms_consent: bool = False
    website: Optional[str] = None  # honeypot
    service_tag: Optional[str] = Field(default=None, max_length=60)  # e.g. "Basement / garage cleanout"
    # Carpet-cleaning funnel extras (/carpet-cleaning)
    rooms: Optional[int] = Field(default=None, ge=0, le=50)
    stairs_flights: Optional[int] = Field(default=None, ge=0, le=20)
    pets_odor: Optional[bool] = None
    carpet_removal: Optional[bool] = None
    extra_services: Optional[bool] = None


SERVICE_TAGS = {"basement / garage cleanout": "BASEMENT / GARAGE CLEANOUT", "carpet cleaning": "CARPET CLEANING"}


def _carpet_summary(p: "QuoteIn") -> List[str]:
    parts = []
    if p.rooms:
        parts.append(f"{p.rooms}{'+' if p.rooms >= 6 else ''} room{'s' if p.rooms != 1 else ''}")
    if p.stairs_flights:
        parts.append(f"{p.stairs_flights}{'+' if p.stairs_flights >= 3 else ''} flight{'s' if p.stairs_flights != 1 else ''} of stairs")
    if p.pets_odor:
        parts.append("pet/odor treatment")
    if p.carpet_removal:
        parts.append("carpet removal")
    if p.extra_services:
        parts.append("junk removal / deep clean too")
    return parts or ["scope from photos"]


@router.post("/quote")
async def junk_quote(payload: QuoteIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "request_id": None, "upload_token": None, "photos_max": 0}
    if not payload.sms_consent:
        raise HTTPException(400, "Please tick the text-message consent box so we can send your price.")
    email = (payload.email or "").strip().lower() or None
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address, or leave it blank.")
    items = [i for i in payload.items if i in ITEMS] or ["other"]
    if payload.volume not in VOLUMES:
        raise HTTPException(400, "Pick roughly how much there is.")
    if payload.timeline not in TIMELINES:
        raise HTTPException(400, "Pick how soon you need it gone.")

    ip = (request.client.host if request.client else "") or "unknown"
    recent = await db.quote_requests.count_documents(
        {"ip": ip, "source": "junk_removal", "created_at": {"$gte": _ago(1)}})
    if recent >= 5:
        raise HTTPException(429, "Too many requests. Please call or text 410-870-9347 directly.")

    now = _now_iso()
    request_id = f"jr_{uuid.uuid4().hex[:12]}"
    quote_req_id = f"qr_{uuid.uuid4().hex[:12]}"
    upload_token = secrets.token_urlsafe(24)
    item_labels = [ITEMS[i] for i in items]
    notes = (payload.access_notes or "").strip()
    heavy = any(k in items for k in ("construction_debris", "whole_property")) or payload.volume == "more"
    funnel = SERVICE_TAGS.get((payload.service_tag or "").strip().lower(), "JUNK REMOVAL")
    is_carpet = funnel == "CARPET CLEANING"
    scope_labels = _carpet_summary(payload) if is_carpet else item_labels

    detail_lines = [
        f"{funnel} quote request (photo-based — no site visit)",
        (f"Carpet scope: {', '.join(scope_labels)}" if is_carpet else f"What needs to go: {', '.join(item_labels)}"),
        f"Roughly how much: {VOLUMES[payload.volume]}",
        f"How soon: {TIMELINES[payload.timeline]}",
        f"Location: {payload.location.strip()}",
        f"{'Notes' if is_carpet else 'Access notes'}: {notes or '—'}",
        "SMS consent: YES (client contact is EMAIL ONLY until a client A2P campaign is registered)",
    ]
    if is_carpet:
        detail_lines.pop(2)
    if heavy and not is_carpet:
        detail_lines.insert(1, "⚠ QUOTE BY WEIGHT/SCOPE — construction load, whole property or oversized volume")

    qr_doc = {
        "quote_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": email,
        "service": f"{funnel} — " + " + ".join(scope_labels),
        "timeline": TIMELINES[payload.timeline],
        "message": "\n".join(detail_lines),
        "address": payload.location.strip(),
        "status": "new",
        "admin_note": None,
        "source": "junk_removal",
        "junk_removal_id": request_id,
        "fs_flagged": heavy,
        "fs_flag_reasons": ["Quote by weight/scope before dispatch"] if heavy else [],
        "photos": [],
        "sms_consent": True,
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
    await db.junk_removal_requests.insert_one({
        "request_id": request_id,
        "quote_request_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": email,
        "location": payload.location.strip(),
        "items": items,
        "volume": payload.volume,
        "timeline": payload.timeline,
        "access_notes": notes,
        "service_tag": funnel if funnel != "JUNK REMOVAL" else None,
        "carpet": ({"rooms": payload.rooms, "stairs_flights": payload.stairs_flights, "pets_odor": bool(payload.pets_odor),
                    "carpet_removal": bool(payload.carpet_removal), "extra_services": bool(payload.extra_services)} if is_carpet else None),
        "sms_consent": True,
        "heavy": heavy,
        "photos": [],
        "upload_token": upload_token,
        "upload_until": (datetime.now(timezone.utc) + timedelta(minutes=UPLOAD_WINDOW_MIN)).isoformat(),
        "created_at": now,
    })

    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(qr_doc)
    except Exception:
        logger.exception("CRM mirror for junk removal request failed (non-fatal)")

    await notify_admins(
        f"{funnel} quote: {payload.name.strip()}",
        f"{' + '.join(scope_labels)} · {payload.phone.strip()}" if is_carpet else f"{' + '.join(item_labels)} · {VOLUMES[payload.volume]} · {payload.phone.strip()}",
        url="/ops/quotes",
    )
    owner_html = "<br>".join(detail_lines) + (
        f"<p style='margin-top:12px'>Client: {payload.name.strip()} · "
        f"<a href='tel:{payload.phone.strip()}'>{payload.phone.strip()}</a>"
        + (f" · {email}" if email else "")
        + "<br>Photos: uploading now — open the lead inbox to view them.</p>"
    )
    notify_sent = await email_admins(
        f"[{funnel}] {payload.name.strip()} — {', '.join(scope_labels) if is_carpet else VOLUMES[payload.volume]}",
        f"New {funnel.lower()} quote request", owner_html,
        cta_label="Open lead inbox", cta_url=f"{_public_base()}/ops/quotes",
    )
    email_sent = False
    if email:
        email_sent = await _send_client_email(
            email, "We've got your photos — a price is on the way",
            "We'll have a price back to you today.",
            "<p style='margin:0 0 14px'>Thanks for reaching out. We're looking at what you sent now and will "
            "send back a firm number and the next available dates — usually the same day, no obligation.</p>"
            "<p style='margin:0 0 14px'>Your quote is the price. If the load turns out genuinely bigger than the "
            "photos showed, we tell you before we touch anything — you decide then.</p>"
            "<p style='margin:0'>If you'd rather talk it through, call or text "
            "<a href='tel:4108709347'>(410) 870-9347</a>.</p>",
        )
    await db.quote_requests.update_one(
        {"quote_id": quote_req_id},
        {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}},
    )
    await db.junk_removal_events.insert_one({"event": "form_complete", "at": now, "ip": ip})
    return {"ok": True, "request_id": request_id, "upload_token": upload_token, "photos_max": MAX_PHOTOS}


@router.post("/quote/{request_id}/photos")
async def junk_photo_upload(
    request_id: str,
    request: Request,
    file: UploadFile = File(...),
    token: str = Form(...),
):
    req = await db.junk_removal_requests.find_one({"request_id": request_id})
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
        logger.warning(f"junk removal photo rejected: {e}")
        raise HTTPException(400, "That file isn't a photo we can read — try a JPG or PNG.")

    path = f"{APP_NAME}/junk-removal/{request_id}/{uuid.uuid4().hex}.jpg"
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
        "kind": "junk_removal_photo",
        "junk_removal_id": request_id,
        "created_at": now,
    })
    await db.junk_removal_requests.update_one({"request_id": request_id}, {"$push": {"photos": stored}})
    await db.quote_requests.update_one({"quote_id": req["quote_request_id"]}, {"$push": {"photos": stored}})
    if not req.get("photos"):
        await db.junk_removal_events.insert_one({
            "event": "photo_upload", "at": now,
            "ip": (request.client.host if request.client else "") or "unknown",
        })
    return {"ok": True, "count": len(req.get("photos") or []) + 1, "max": MAX_PHOTOS}


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
@router.get("/admin/overview")
async def junk_admin_overview(admin: dict = Depends(require_admin)):
    cfg = await _config()
    counts = {e: 0 for e in TRACK_EVENTS}
    async for row in db.junk_removal_events.aggregate([{"$group": {"_id": "$event", "n": {"$sum": 1}}}]):
        if row["_id"] in counts:
            counts[row["_id"]] = row["n"]
    reqs = await db.junk_removal_requests.find(
        {}, {"_id": 0, "upload_token": 0}).sort("created_at", -1).to_list(200)
    statuses = {}
    async for q in db.quote_requests.find({"quote_id": {"$in": [r["quote_request_id"] for r in reqs]}},
                                          {"_id": 0, "quote_id": 1, "status": 1}):
        statuses[q["quote_id"]] = q["status"]
    for r in reqs:
        r["status"] = statuses.get(r["quote_request_id"], "new")
        r["item_labels"] = [ITEMS.get(i, i) for i in r.get("items") or []]
        r["volume_label"] = VOLUMES.get(r.get("volume"), r.get("volume"))
        r["timeline_label"] = TIMELINES.get(r.get("timeline"), r.get("timeline"))
    return {"config": cfg, "analytics": counts, "requests": reqs}


class LoadTierIn(BaseModel):
    key: str = Field(min_length=1, max_length=24)
    label: str = Field(min_length=1, max_length=60)
    looks_like: str = Field(default="", max_length=120)
    price: str = Field(min_length=1, max_length=40)
    fill: int = Field(default=50, ge=0, le=100)


class SingleItemIn(BaseModel):
    item: str = Field(min_length=1, max_length=90)
    price: str = Field(min_length=1, max_length=60)


class CityRowIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    city: str = Field(min_length=1, max_length=120)
    hcob: str = Field(min_length=1, max_length=120)


class ConfigIn(BaseModel):
    load_tiers: Optional[List[LoadTierIn]] = None
    single_items: Optional[List[SingleItemIn]] = None
    price_anchor: Optional[str] = Field(default=None, max_length=200)
    low_price: Optional[int] = Field(default=None, ge=0)
    high_price: Optional[int] = Field(default=None, ge=0)
    plus_tax: Optional[bool] = None
    city_rows: Optional[List[CityRowIn]] = None
    city_as_of: Optional[str] = Field(default=None, max_length=160)
    show_same_day: Optional[bool] = None
    show_donation: Optional[bool] = None


@router.put("/admin/config")
async def junk_admin_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    updates = {}
    for k in ("load_tiers", "single_items", "city_rows"):
        v = getattr(payload, k)
        if v is not None:
            updates[k] = [r.model_dump() for r in v][:12]
    for k in ("price_anchor", "low_price", "high_price", "plus_tax", "city_as_of", "show_same_day", "show_donation"):
        v = getattr(payload, k)
        if v is not None:
            updates[k] = v.strip() if isinstance(v, str) else v
    if not updates:
        return {"config": await _config()}
    updates["updated_at"] = _now_iso()
    await db.junk_removal_settings.update_one({"_id": "junk_removal"}, {"$set": updates}, upsert=True)
    return {"config": await _config()}
