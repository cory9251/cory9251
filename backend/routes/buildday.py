"""Community Build Day — event landing page backend (FRD Aug 2026).

Public: content JSON (hydrates the static /buildday page), RSVP register,
CTA analytics tracking, sponsor one-pager download.
Admin: settings (venue triggers one-time location announcement email),
sponsor logo wall CRUD, one-pager upload, registrations list + CSV export.
EMAIL ONLY to families — never SMS (outside Twilio A2P campaign scope).
"""
import asyncio
import base64
import csv
import io
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import require_admin
from notifications import _resolve_email_creds, _send_email_sync, _email_layout, email_admins, notify_admins

router = APIRouter(prefix="/buildday", tags=["buildday"])

TIERS = ["presenting", "station", "banner", "community"]
TIER_LABELS = {"presenting": "Presenting", "station": "Station", "banner": "Banner", "community": "Community"}
AGE_RANGES = {"4-6", "7-9", "10-12", "13+"}
HEARD_OPTIONS = {"facebook", "flyer", "sponsor_business", "word_of_mouth", "other"}
TRACK_EVENTS = {"register_submit", "sponsor_click", "volunteer_click", "donate_view"}

DEFAULT_FAQS = [
    {"q": "Is it really free?", "a": "Yes. Free entry, free stations, free backpacks while supplies last."},
    {"q": "What ages?", "a": "Best for ages 5-12. All ages welcome with a parent or guardian."},
    {"q": "Do I have to register?", "a": "No, but pre-registered kids get bag priority and you'll get the location announcement by email."},
    {"q": "Do parents stay?", "a": "Yes. A parent or guardian stays on site with their kids."},
    {"q": "Are the tools safe?", "a": "Kid-safe hand tools only, run by trade professionals. The pressure washer is pros-only — kids watch the reveal."},
    {"q": "Where is it?", "a": "Baltimore area — venue announcement coming. Register and we'll email you the moment it's locked."},
]

DEFAULTS = {
    "venue_name": "",
    "venue_address": "",
    "event_time_label": "Saturday, August 15 | 10 AM - 1 PM",
    "bags_stocked": 0,
    "dropoff_locations": [],
    "faqs": DEFAULT_FAQS,
    "contact_email": "Cory@hcobnetwork.com",
    "volunteer_link": "/login",
    "onepager_filename": None,
    "location_email_sent_at": None,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _settings() -> dict:
    doc = await db.buildday_settings.find_one({"_id": "buildday"}) or {}
    merged = {**DEFAULTS, **{k: v for k, v in doc.items() if k not in ("_id", "onepager_b64")}}
    merged["onepager_available"] = bool(doc.get("onepager_b64"))
    return merged


def _venue_line(s: dict) -> str:
    if s.get("venue_name"):
        return s["venue_name"] + (f", {s['venue_address']}" if s.get("venue_address") else "")
    return ""


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/content")
async def buildday_content():
    s = await _settings()
    sponsors = await db.buildday_sponsors.find({}, {"_id": 0}).to_list(200)
    sponsors.sort(key=lambda x: (TIERS.index(x.get("tier")) if x.get("tier") in TIERS else 99, x.get("created_at", "")))
    presenting = next((x for x in sponsors if x.get("tier") == "presenting"), None)
    return {
        "venue_name": s["venue_name"],
        "venue_address": s["venue_address"],
        "event_time_label": s["event_time_label"],
        "bags_stocked": int(s.get("bags_stocked") or 0),
        "dropoff_locations": s["dropoff_locations"],
        "faqs": s["faqs"],
        "contact_email": s["contact_email"],
        "volunteer_link": s["volunteer_link"],
        "onepager_available": s["onepager_available"],
        "sponsors": [
            {"name": x.get("name"), "tier": x.get("tier"), "tier_label": TIER_LABELS.get(x.get("tier"), ""), "logo": x.get("logo_b64")}
            for x in sponsors
        ],
        "presenting_name": presenting.get("name") if presenting else None,
    }


class RegistrationIn(BaseModel):
    parent_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    num_children: int = Field(ge=1, le=10)
    age_ranges: List[str] = Field(default_factory=list)
    photo_consent: bool = False
    heard_about: Optional[str] = None
    website: Optional[str] = None  # honeypot


def _confirmation_email_html(s: dict) -> str:
    venue = _venue_line(s)
    where = (
        f"<strong>{venue}</strong>" if venue
        else "Location announced soon — we'll email you the moment it's locked."
    )
    return (
        "<p style='margin:0 0 14px'>You're registered for <strong>Community Build Day</strong> — "
        "a free, hands-on trade-skills event for kids, plus a back-to-school backpack giveaway.</p>"
        f"<p style='margin:0 0 14px'><strong>{s['event_time_label']}</strong><br>{where}</p>"
        "<p style='margin:0 0 14px'>Pre-registered kids get bag priority. Every station is run by a "
        "real HCOB Network trade professional — birdhouse builds, tool safety, circuits, pipe kazoos, "
        "and the pressure-wash chalk art reveal.</p>"
        "<p style='margin:0'>Questions? Call 410-701-0570.</p>"
    )


@router.post("/register")
async def buildday_register(payload: RegistrationIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True}
    email = payload.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    ages = [a for a in (payload.age_ranges or []) if a in AGE_RANGES]
    heard = payload.heard_about if payload.heard_about in HEARD_OPTIONS else None

    ip = (request.client.host if request.client else "") or "unknown"
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    recent = await db.buildday_registrations.count_documents({"ip": ip, "updated_at": {"$gte": hour_ago}})
    if recent >= 10:
        raise HTTPException(429, "Too many requests. Please try again later or call 410-701-0570.")

    now = _now_iso()
    existing = await db.buildday_registrations.find_one({"email": email})
    fields = {
        "parent_name": payload.parent_name.strip(),
        "phone": (payload.phone or "").strip() or None,
        "num_children": payload.num_children,
        "age_ranges": ages,
        "photo_consent": bool(payload.photo_consent),
        "heard_about": heard,
        "ip": ip,
        "updated_at": now,
    }
    await db.buildday_registrations.update_one(
        {"email": email},
        {"$set": fields, "$setOnInsert": {"reg_id": f"bdr_{uuid.uuid4().hex[:12]}", "email": email, "created_at": now}},
        upsert=True,
    )
    await db.buildday_events.insert_one({"event": "register_submit", "at": now, "ip": ip})

    # Confirmation email — EMAIL ONLY, never SMS to families (A2P scope).
    email_sent = False
    try:
        creds = await _resolve_email_creds()
        if creds.get("api_key") and creds.get("sender"):
            s = await _settings()
            html = _email_layout(
                "You're registered for Community Build Day",
                _confirmation_email_html(s),
                cta_label="Event details",
                cta_url="https://hcobnetwork.com/buildday",
            )
            await asyncio.to_thread(
                _send_email_sync, creds["api_key"], creds["sender"], email,
                "You're registered — Community Build Day, Aug 15", html,
            )
            email_sent = True
    except Exception as e:
        logger.error(f"buildday confirmation email failed for {email}: {e}")
    await db.buildday_registrations.update_one({"email": email}, {"$set": {"confirmation_email_sent": email_sent}})

    return {
        "ok": True,
        "updated": bool(existing),
        "message": "You're registered! Check your email for confirmation — we'll email the venue announcement soon.",
    }


class TrackIn(BaseModel):
    event: str


@router.post("/track")
async def buildday_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.buildday_events.insert_one({
        "event": payload.event,
        "at": _now_iso(),
        "ip": (request.client.host if request.client else "") or "unknown",
    })
    return {"ok": True}


SPONSOR_TIERS = {"community", "banner", "station", "presenting", "not_sure"}
SPONSOR_TIER_LABELS = {
    "community": "Community — $100", "banner": "Banner — $250",
    "station": "Station — $500", "presenting": "Presenting — $1,000+",
    "not_sure": "Not sure yet — contact me",
}

_SPONSOR_THANKS_HTML = (
    "<!DOCTYPE html><html><head><title>Thank you — Community Build Day</title>"
    "<meta name='viewport' content='width=device-width, initial-scale=1'></head>"
    "<body style='font-family:Arial,Helvetica,sans-serif;background:#182848;color:#fff;margin:0;"
    "display:flex;align-items:center;justify-content:center;min-height:100vh;text-align:center;padding:24px'>"
    "<div><div style='font-size:12px;letter-spacing:3px;color:#EE7623;font-weight:bold'>COMMUNITY BUILD DAY</div>"
    "<h1 style='font-family:Georgia,serif;font-size:30px;margin:14px 0'>Thank you</h1>"
    "<p style='color:#C7D0E2;max-width:440px;margin:0 auto 22px'>We&rsquo;ll reach out within one business day "
    "to confirm your sponsorship and payment details. Need us sooner? Call "
    "<a href='tel:4107010570' style='color:#EE7623;font-weight:bold;text-decoration:none'>410-701-0570</a>.</p>"
    "<a href='/buildday/sponsor' style='display:inline-block;background:#EE7623;color:#fff;font-weight:bold;"
    "text-decoration:none;padding:14px 26px'>Back to the sponsor page</a></div></body></html>"
)


@router.post("/sponsor-inquiry")
async def buildday_sponsor_inquiry(
    request: Request,
    business_name: str = Form(...),
    contact_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    tier: str = Form("not_sure"),
    message: str = Form(""),
    website: str = Form(""),  # honeypot
):
    """Sponsor form — accepts plain form POSTs so the page works without JS.
    Returns JSON to fetch() callers (X-Requested-With) and an HTML thank-you
    page to no-JS browser submissions."""
    is_fetch = (request.headers.get("x-requested-with") or "").lower() == "fetch"

    def _reply_ok():
        if is_fetch:
            return {"ok": True}
        return HTMLResponse(_SPONSOR_THANKS_HTML)

    if (website or "").strip():
        return _reply_ok()

    business_name = business_name.strip()
    contact_name = contact_name.strip()
    email = email.strip().lower()
    phone = phone.strip()
    if not (business_name and contact_name and phone):
        raise HTTPException(400, "Business name, contact name, and phone are required.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    if tier not in SPONSOR_TIERS:
        tier = "not_sure"

    ip = (request.client.host if request.client else "") or "unknown"
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    recent = await db.buildday_sponsor_inquiries.count_documents({"ip": ip, "created_at": {"$gte": hour_ago}})
    if recent >= 5:
        raise HTTPException(429, "Too many requests. Please call 410-701-0570 directly.")

    now = _now_iso()
    doc = {
        "inquiry_id": f"bsi_{uuid.uuid4().hex[:12]}",
        "business_name": business_name,
        "contact_name": contact_name,
        "email": email,
        "phone": phone,
        "tier": tier,
        "message": (message or "").strip()[:2000] or None,
        "status": "new",
        "ip": ip,
        "created_at": now,
    }
    await db.buildday_sponsor_inquiries.insert_one(doc)
    await db.buildday_events.insert_one({"event": "sponsor_click", "at": now, "ip": ip})

    await notify_admins(
        f"Build Day sponsor inquiry: {business_name}",
        f"{SPONSOR_TIER_LABELS[tier]} · {contact_name} · {phone}",
        url="/ops/buildday",
    )

    # Email the owner lead inbox + the Build Day contact email.
    body_html = (
        f"<p style='margin:0 0 10px'><strong>{business_name}</strong> wants to sponsor Community Build Day.</p>"
        f"<p style='margin:0 0 10px'>Tier: <strong>{SPONSOR_TIER_LABELS[tier]}</strong><br>"
        f"Contact: {contact_name}<br>Phone: <a href='tel:{phone}'>{phone}</a><br>"
        f"Email: <a href='mailto:{email}'>{email}</a></p>"
        + (f"<div style='background:#F8F6F2;border-left:3px solid #EE7623;padding:12px;font-size:14px'>{doc['message']}</div>" if doc["message"] else "")
        + "<p style='margin:14px 0 0;font-size:13px;color:#5C6470'>Reach out within one business day to confirm payment (ACH, Zelle, Apple Pay, or card).</p>"
    )
    subject = f"[Build Day Sponsor] {business_name} — {SPONSOR_TIER_LABELS[tier]}"
    try:
        await email_admins(subject, "New sponsor inquiry", body_html,
                           cta_label="Open Build Day admin", cta_url="https://hcobnetwork.com/ops/buildday")
        s = await _settings()
        contact = (s.get("contact_email") or "").strip()
        if contact:
            creds = await _resolve_email_creds()
            if creds.get("api_key") and creds.get("sender"):
                html = _email_layout("New sponsor inquiry", body_html,
                                     cta_label="Open Build Day admin", cta_url="https://hcobnetwork.com/ops/buildday")
                await asyncio.to_thread(_send_email_sync, creds["api_key"], creds["sender"], contact, subject, html)
    except Exception as e:
        logger.error(f"sponsor inquiry email failed: {e}")

    return _reply_ok()


@router.get("/admin/sponsor-inquiries")
async def buildday_sponsor_inquiries(admin: dict = Depends(require_admin)):
    rows = await db.buildday_sponsor_inquiries.find({}, {"_id": 0, "ip": 0}).sort("created_at", -1).to_list(2000)
    return {"items": rows, "count": len(rows)}


class InquiryPatch(BaseModel):
    status: str


@router.patch("/admin/sponsor-inquiries/{inquiry_id}")
async def buildday_patch_inquiry(inquiry_id: str, payload: InquiryPatch, admin: dict = Depends(require_admin)):
    if payload.status not in ("new", "contacted", "confirmed", "closed"):
        raise HTTPException(400, "Invalid status")
    r = await db.buildday_sponsor_inquiries.update_one(
        {"inquiry_id": inquiry_id}, {"$set": {"status": payload.status, "updated_at": _now_iso()}}
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Inquiry not found")
    return {"ok": True}


@router.get("/onepager.pdf")
async def buildday_onepager():
    doc = await db.buildday_settings.find_one({"_id": "buildday"}, {"onepager_b64": 1, "onepager_filename": 1})
    if doc and doc.get("onepager_b64"):
        pdf = base64.b64decode(doc["onepager_b64"])
        fname = doc.get("onepager_filename") or "HCOB-Build-Day-Sponsor-One-Pager.pdf"
        return Response(content=pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{fname}"'})
    return HTMLResponse(
        "<!DOCTYPE html><html><head><title>Sponsor One-Pager — Community Build Day</title>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'></head>"
        "<body style='font-family:Arial,Helvetica,sans-serif;background:#0A1F3C;color:#fff;margin:0;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh;text-align:center;padding:24px'>"
        "<div><div style='font-size:12px;letter-spacing:3px;color:#F26A1B;font-weight:bold'>HCOB NETWORK</div>"
        "<h1 style='font-size:28px;margin:12px 0'>Sponsor one-pager coming soon</h1>"
        "<p style='color:#B9C4D4;max-width:420px;margin:0 auto 20px'>The Build Day sponsor one-pager is being finalized. "
        "Email us and we'll send it straight to you.</p>"
        "<a href='mailto:Cory@hcobnetwork.com?subject=Build%20Day%20Sponsor%20One-Pager' "
        "style='display:inline-block;background:#F26A1B;color:#fff;font-weight:bold;text-decoration:none;"
        "padding:14px 26px'>Email Cory@hcobnetwork.com</a></div></body></html>"
    )


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
@router.get("/admin/overview")
async def buildday_admin_overview(admin: dict = Depends(require_admin)):
    s = await _settings()
    sponsors = await db.buildday_sponsors.find({}, {"_id": 0}).to_list(200)
    sponsors.sort(key=lambda x: (TIERS.index(x.get("tier")) if x.get("tier") in TIERS else 99, x.get("created_at", "")))
    counts = {e: 0 for e in TRACK_EVENTS}
    async for row in db.buildday_events.aggregate([{"$group": {"_id": "$event", "n": {"$sum": 1}}}]):
        if row["_id"] in counts:
            counts[row["_id"]] = row["n"]
    reg_count = await db.buildday_registrations.count_documents({})
    return {"settings": s, "sponsors": sponsors, "analytics": counts, "registrations_count": reg_count}


class DropoffIn(BaseModel):
    name: str = Field(default="", max_length=160)
    address: str = Field(default="", max_length=300)


class FaqIn(BaseModel):
    q: str = Field(default="", max_length=300)
    a: str = Field(default="", max_length=1000)


class SettingsIn(BaseModel):
    venue_name: Optional[str] = Field(default=None, max_length=200)
    venue_address: Optional[str] = Field(default=None, max_length=300)
    event_time_label: Optional[str] = Field(default=None, max_length=120)
    bags_stocked: Optional[int] = Field(default=None, ge=0, le=100000)
    contact_email: Optional[str] = Field(default=None, max_length=160)
    volunteer_link: Optional[str] = Field(default=None, max_length=300)
    dropoff_locations: Optional[List[DropoffIn]] = None
    faqs: Optional[List[FaqIn]] = None


async def _send_location_announcement() -> int:
    """One-time email to all registrants when the venue is locked (LP-13)."""
    try:
        creds = await _resolve_email_creds()
        if not (creds.get("api_key") and creds.get("sender")):
            logger.warning("buildday location announcement skipped — no email creds")
            return 0
        s = await _settings()
        venue = _venue_line(s)
        body = (
            "<p style='margin:0 0 14px'>The venue for <strong>Community Build Day</strong> is locked in:</p>"
            f"<p style='margin:0 0 14px;font-size:17px'><strong>{venue}</strong><br>{s['event_time_label']}</p>"
            "<p style='margin:0 0 14px'>Free entry, free stations, and a stocked backpack for pre-registered kids "
            "(while supplies last for walk-ups).</p>"
            "<p style='margin:0'>See you there! Questions? Call 410-701-0570.</p>"
        )
        html = _email_layout("Location announced — Community Build Day", body,
                             cta_label="Event details", cta_url="https://hcobnetwork.com/buildday")
        sent = 0
        async for reg in db.buildday_registrations.find({}, {"email": 1}):
            try:
                await asyncio.to_thread(
                    _send_email_sync, creds["api_key"], creds["sender"], reg["email"],
                    f"Location announced: Community Build Day — {venue}", html,
                )
                sent += 1
                await asyncio.sleep(0.06)
            except Exception as e:
                logger.error(f"buildday announcement failed for {reg.get('email')}: {e}")
        logger.info(f"buildday location announcement sent to {sent} registrants")
        return sent
    except Exception:
        logger.exception("buildday location announcement failed")
        return 0


@router.put("/admin/settings")
async def buildday_admin_settings(payload: SettingsIn, admin: dict = Depends(require_admin)):
    before = await _settings()
    updates = {}
    for k in ("venue_name", "venue_address", "event_time_label", "bags_stocked", "contact_email", "volunteer_link"):
        v = getattr(payload, k)
        if v is not None:
            updates[k] = v.strip() if isinstance(v, str) else v
    if payload.dropoff_locations is not None:
        updates["dropoff_locations"] = [
            {"name": d.name.strip(), "address": d.address.strip()}
            for d in payload.dropoff_locations if d.name.strip()
        ]
    if payload.faqs is not None:
        updates["faqs"] = [
            {"q": f.q.strip(), "a": f.a.strip()}
            for f in payload.faqs if f.q.strip() and f.a.strip()
        ]
    if not updates:
        return {"settings": before, "announcement_queued": False}
    updates["updated_at"] = _now_iso()

    # LP-13: venue set for the first time → one-time announcement to registrants.
    announcement = (
        bool(updates.get("venue_name"))
        and not before.get("venue_name")
        and not before.get("location_email_sent_at")
    )
    if announcement:
        updates["location_email_sent_at"] = _now_iso()

    await db.buildday_settings.update_one({"_id": "buildday"}, {"$set": updates}, upsert=True)
    if announcement:
        asyncio.create_task(_send_location_announcement())
    return {"settings": await _settings(), "announcement_queued": announcement}


class SponsorIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    tier: str
    logo_b64: Optional[str] = Field(default=None, max_length=1_100_000)  # ~800KB image


@router.post("/admin/sponsors")
async def buildday_add_sponsor(payload: SponsorIn, admin: dict = Depends(require_admin)):
    if payload.tier not in TIERS:
        raise HTTPException(400, "Tier must be one of: " + ", ".join(TIERS))
    doc = {
        "sponsor_id": f"bds_{uuid.uuid4().hex[:12]}",
        "name": payload.name.strip(),
        "tier": payload.tier,
        "logo_b64": payload.logo_b64,
        "created_at": _now_iso(),
    }
    await db.buildday_sponsors.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.delete("/admin/sponsors/{sponsor_id}")
async def buildday_delete_sponsor(sponsor_id: str, admin: dict = Depends(require_admin)):
    r = await db.buildday_sponsors.delete_one({"sponsor_id": sponsor_id})
    if r.deleted_count == 0:
        raise HTTPException(404, "Sponsor not found")
    return {"ok": True}


class OnepagerIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    pdf_b64: str = Field(min_length=100, max_length=11_000_000)  # ~8MB PDF


@router.post("/admin/onepager")
async def buildday_upload_onepager(payload: OnepagerIn, admin: dict = Depends(require_admin)):
    b64 = payload.pdf_b64.split(",", 1)[-1]
    try:
        head = base64.b64decode(b64[:100])
    except Exception:
        raise HTTPException(400, "Invalid PDF data")
    if not head.startswith(b"%PDF"):
        raise HTTPException(400, "File is not a PDF")
    await db.buildday_settings.update_one(
        {"_id": "buildday"},
        {"$set": {"onepager_b64": b64, "onepager_filename": payload.filename.strip(), "updated_at": _now_iso()}},
        upsert=True,
    )
    return {"ok": True, "filename": payload.filename.strip()}


@router.get("/admin/registrations")
async def buildday_registrations(admin: dict = Depends(require_admin)):
    rows = await db.buildday_registrations.find({}, {"_id": 0, "ip": 0}).sort("created_at", -1).to_list(5000)
    return {"items": rows, "count": len(rows)}


@router.get("/admin/registrations.csv")
async def buildday_registrations_csv(admin: dict = Depends(require_admin)):
    rows = await db.buildday_registrations.find({}, {"_id": 0}).sort("created_at", 1).to_list(20000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Parent/Guardian", "Email", "Phone", "Children", "Age ranges", "Photo consent",
                "Heard about us", "Registered at", "Updated at", "Confirmation email sent"])
    for r in rows:
        w.writerow([
            r.get("parent_name"), r.get("email"), r.get("phone") or "",
            r.get("num_children"), ", ".join(r.get("age_ranges") or []),
            "YES" if r.get("photo_consent") else "NO",
            r.get("heard_about") or "", r.get("created_at"), r.get("updated_at"),
            "YES" if r.get("confirmation_email_sent") else "NO",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="buildday-registrations.csv"'},
    )
