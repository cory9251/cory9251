"""Cleaning Sales Funnel — hcobnetwork.com/cleaning (funnel spec July 2026).

Instant quote calculator (admin-editable pricing), booking into the existing
quote_requests pipeline tagged CLEANING FUNNEL, stage analytics, abandoned-quote
and post-service follow-up emails.

COMPLIANCE: funnel clients get EMAIL ONLY — the Twilio A2P campaign is scoped
to VAs/contractors, never funnel clients. No SMS anywhere in this module.
"""
import asyncio
import io
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, Field
from PIL import Image, ImageOps

from config import db, logger
from auth_deps import require_admin
from notifications import (
    _resolve_email_creds, _send_email_sync, _email_layout, _public_base,
    email_admins, notify_admins, CUSTOMER_BRAND,
)

router = APIRouter(prefix="/cleaning", tags=["cleaning-funnel"])

SERVICE_TYPES = {"routine": "Routine Cleaning", "deep": "Deep Cleaning",
                 "moveout": "Move-In / Move-Out Cleaning", "targeted": "Targeted Deep Clean"}
ADDON_LABELS = {"fridge": "Inside fridge", "oven": "Inside oven",
                "baseboards": "Detailed baseboards", "walls": "Wall spot cleaning"}
FREQUENCIES = {"one_time", "weekly", "biweekly", "monthly"}
TRACK_EVENTS = {"page_view", "quote_start", "quote_complete", "booking", "cross_sell_click"}

DEFAULT_CONFIG = {
    "base_price": 125.0,
    "per_bedroom": 20.0,
    "per_full_bath": 25.0,
    "per_half_bath": 15.0,
    "addons": {"fridge": 40.0, "oven": 40.0, "baseboards": 50.0, "walls": 40.0},
    "deep_multiplier": 1.6,
    "moveout_multiplier": 1.75,
    "targeted_per_bath": 40.0,
    "min_job": 125.0,
    "deep_min_job": 200.0,
    "recurring_discounts": {"weekly": 15.0, "biweekly": 10.0, "monthly": 5.0},
    "deposit_pct": 25.0,
    "card_fee_pct": 3.5,
    "card_fee_flat": 0.30,
    "show_insured": False,
    "reviews": [],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _config() -> dict:
    doc = await db.cleaning_settings.find_one({"_id": "cleaning"}) or {}
    cfg = {**DEFAULT_CONFIG}
    for k, v in doc.items():
        if k == "_id":
            continue
        if k in ("addons", "recurring_discounts") and isinstance(v, dict):
            cfg[k] = {**DEFAULT_CONFIG[k], **v}
        else:
            cfg[k] = v
    return cfg


def _md_zip(zip_code: str) -> bool:
    z = (zip_code or "").strip()
    if not re.match(r"^\d{5}$", z):
        return False
    return 20588 <= int(z) <= 21930


def compute_price(cfg: dict, *, service_type: str, bedrooms: int, full_baths: int,
                  half_baths: int, addons: List[str], frequency: str) -> dict:
    addon_total = sum(float(cfg["addons"].get(a, 0)) for a in addons)
    if service_type == "targeted":
        per_bath = float(cfg["targeted_per_bath"])
        core = addon_total + full_baths * per_bath + half_baths * (per_bath / 2)
        subtotal = core
    else:
        base = (float(cfg["base_price"])
                + max(0, bedrooms - 1) * float(cfg["per_bedroom"])
                + max(0, full_baths - 1) * float(cfg["per_full_bath"])
                + half_baths * float(cfg["per_half_bath"]))
        mult = 1.0
        if service_type == "deep":
            mult = float(cfg["deep_multiplier"])
        elif service_type == "moveout":
            mult = float(cfg["moveout_multiplier"])
        subtotal = base * mult + addon_total
    discount_pct = 0.0
    if service_type == "routine" and frequency in cfg["recurring_discounts"]:
        discount_pct = float(cfg["recurring_discounts"].get(frequency, 0))
    price = subtotal * (1 - discount_pct / 100)
    price = max(price, float(cfg["min_job"]))
    if service_type == "deep":
        price = max(price, float(cfg.get("deep_min_job", 200.0)))
    price = round(price, 2)
    deposit = round(price * float(cfg["deposit_pct"]) / 100, 2)
    card_fee = round(price * float(cfg["card_fee_pct"]) / 100 + float(cfg["card_fee_flat"]), 2)
    return {"subtotal": round(subtotal, 2), "discount_pct": discount_pct, "price": price,
            "deposit": deposit, "card_fee": card_fee, "addon_total": round(addon_total, 2)}


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/config")
async def cleaning_config():
    cfg = await _config()
    return cfg


class QuoteIn(BaseModel):
    service_type: str
    bedrooms: int = Field(ge=1, le=5)
    full_baths: int = Field(ge=1, le=6)
    half_baths: int = Field(ge=0, le=4)
    addons: List[str] = Field(default_factory=list)
    zip: str = Field(min_length=5, max_length=10)
    frequency: str = "one_time"


@router.post("/quote")
async def cleaning_quote(payload: QuoteIn, request: Request):
    if payload.service_type not in SERVICE_TYPES:
        raise HTTPException(400, "Unknown service type")
    if payload.frequency not in FREQUENCIES:
        raise HTTPException(400, "Unknown frequency")
    if not _md_zip(payload.zip):
        return {"ok": False, "route": "callback", "reason": "out_of_area"}
    cfg = await _config()
    ip = (request.client.host if request.client else "") or "unknown"
    hour_ago_iso = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    if await db.cleaning_quotes.count_documents({"ip": ip, "created_at": {"$gte": hour_ago_iso}}) >= 20:
        raise HTTPException(429, "Too many quotes. Please call 410-870-9347 directly.")
    addons = [a for a in payload.addons if a in cfg["addons"]]
    calc = compute_price(cfg, service_type=payload.service_type, bedrooms=payload.bedrooms,
                         full_baths=payload.full_baths, half_baths=payload.half_baths,
                         addons=addons, frequency=payload.frequency)
    now = _now_iso()
    quote_id = f"clq_{uuid.uuid4().hex[:12]}"
    await db.cleaning_quotes.insert_one({
        "quote_id": quote_id,
        "service_type": payload.service_type,
        "bedrooms": payload.bedrooms,
        "full_baths": payload.full_baths,
        "half_baths": payload.half_baths,
        "addons": addons,
        "zip": payload.zip.strip(),
        "frequency": payload.frequency,
        **calc,
        "email": None,
        "booked": False,
        "completed_at": None,
        "followups": {},
        "ip": ip,
        "created_at": now,
    })
    await db.cleaning_events.insert_one({"event": "quote_complete", "at": now, "ip": ip})
    return {"ok": True, "quote_id": quote_id, "service_label": SERVICE_TYPES[payload.service_type], **calc}


@router.get("/quote/{quote_id}")
async def cleaning_get_quote(quote_id: str):
    q = await db.cleaning_quotes.find_one({"quote_id": quote_id}, {"_id": 0, "ip": 0, "email": 0, "followups": 0})
    if not q:
        raise HTTPException(404, "Quote not found")
    q["service_label"] = SERVICE_TYPES.get(q["service_type"], q["service_type"])
    return q


class SaveEmailIn(BaseModel):
    email: str = Field(min_length=5, max_length=160)


@router.post("/quote/{quote_id}/email")
async def cleaning_save_email(quote_id: str, payload: SaveEmailIn):
    email = payload.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    q = await db.cleaning_quotes.find_one({"quote_id": quote_id})
    if not q:
        raise HTTPException(404, "Quote not found")
    await db.cleaning_quotes.update_one({"quote_id": quote_id}, {"$set": {"email": email}})
    # Send the saved-quote email immediately; mark h1 so the sweep doesn't duplicate.
    svc = SERVICE_TYPES.get(q["service_type"], "cleaning")
    link = f"{_public_base()}/cleaning?quote={quote_id}"
    sent = await _send_client_email(
        email, f"Your ${q['price']:.2f} cleaning price is saved",
        "Your price is saved.",
        f"<p style='margin:0 0 14px'>Your <strong>{svc}</strong> quote came out to "
        f"<strong>${q['price']:.2f}</strong>. It's saved and ready whenever you are — "
        "one click takes you right back to it.</p>",
        cta_label="Return to my quote", cta_url=link,
    )
    if sent:
        await db.cleaning_quotes.update_one({"quote_id": quote_id},
                                            {"$set": {"followups.h1": _now_iso()}})
    return {"ok": True, "email_sent": sent}


class TrackIn(BaseModel):
    event: str
    page: Optional[str] = Field(default=None, max_length=40)


@router.post("/track")
async def cleaning_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.cleaning_events.insert_one({
        "event": payload.event, "at": _now_iso(), "page": payload.page or "cleaning",
        "ip": (request.client.host if request.client else "") or "unknown",
    })
    return {"ok": True}


async def _send_client_email(to: str, subject: str, title: str, body_html: str,
                             cta_label: Optional[str] = None, cta_url: Optional[str] = None) -> bool:
    """EMAIL ONLY to funnel clients — never SMS (A2P campaign scope)."""
    try:
        creds = await _resolve_email_creds()
        if not (creds.get("api_key") and creds.get("sender")):
            return False
        html = _email_layout(title, body_html, cta_label=cta_label, cta_url=cta_url, brand=CUSTOMER_BRAND)
        await asyncio.to_thread(_send_email_sync, creds["api_key"], creds["sender"], to, subject, html)
        return True
    except Exception as e:
        logger.error(f"cleaning funnel email failed for {to}: {e}")
        return False


class BookIn(BaseModel):
    quote_id: str
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=40)
    email: str = Field(min_length=5, max_length=160)
    address: str = Field(min_length=5, max_length=300)
    preferred_date: str = Field(min_length=4, max_length=40)
    access_instructions: Optional[str] = Field(default=None, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=1000)
    payment_method: str = "card"
    updates_optin: bool = True
    marketing_optin: bool = False
    website: Optional[str] = None  # honeypot


@router.post("/book")
async def cleaning_book(payload: BookIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True}
    email = payload.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    if payload.payment_method not in ("card", "ach"):
        raise HTTPException(400, "Payment method must be card or ACH.")
    q = await db.cleaning_quotes.find_one({"quote_id": payload.quote_id})
    if not q:
        raise HTTPException(404, "Quote not found — please re-run your price.")

    ip = (request.client.host if request.client else "") or "unknown"
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    recent = await db.quote_requests.count_documents(
        {"ip": ip, "source": "cleaning_funnel", "created_at": {"$gte": hour_ago}})
    if recent >= 5:
        raise HTTPException(429, "Too many requests. Please call 410-870-9347 directly.")

    now = _now_iso()
    cfg = await _config()
    svc_label = SERVICE_TYPES.get(q["service_type"], q["service_type"])
    addon_names = ", ".join(ADDON_LABELS.get(a, a) for a in (q.get("addons") or [])) or "None"
    freq = q.get("frequency", "one_time").replace("_", "-")
    detail_lines = [
        f"BOOKED via cleaning funnel — ${q['price']:.2f} ({svc_label})",
        f"Home: {q['bedrooms']} BR · {q['full_baths']} full bath · {q['half_baths']} half bath · ZIP {q['zip']}",
        f"Add-ons: {addon_names}",
        f"Frequency: {freq}" + (f" ({q['discount_pct']:.0f}% recurring discount applied)" if q.get("discount_pct") else ""),
        f"Deposit due (25%): ${q['deposit']:.2f} · Payment: {payload.payment_method.upper()}"
        + (f" (card fee ~${q['card_fee']:.2f})" if payload.payment_method == "card" else ""),
        f"Access: {(payload.access_instructions or '').strip() or '—'}",
        f"Notes: {(payload.notes or '').strip() or '—'}",
        f"Booking updates opt-in: {'YES' if payload.updates_optin else 'NO'} · Marketing opt-in: {'YES' if payload.marketing_optin else 'NO'}",
    ]
    quote_req_id = f"qr_{uuid.uuid4().hex[:12]}"
    doc = {
        "quote_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": email,
        "service": f"CLEANING FUNNEL — {svc_label}",
        "timeline": payload.preferred_date.strip(),
        "message": "\n".join(detail_lines),
        "address": payload.address.strip(),
        "status": "new",
        "admin_note": None,
        "source": "cleaning_funnel",
        "cleaning_quote_id": q["quote_id"],
        "ip": ip,
        "user_agent": (request.headers.get("user-agent") or "")[:200],
        "created_at": now,
        "notify_sent": False,
        "notify_error": None,
        # Funnel clients are EMAIL ONLY — SMS deliberately never attempted.
        "customer_sms_sent": False,
        "customer_sms_error": "funnel_email_only",
        "customer_email_sent": False,
        "customer_email_error": None,
    }
    await db.quote_requests.insert_one(doc)

    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(doc)
    except Exception:
        logger.exception("CRM mirror for cleaning booking failed (non-fatal)")

    await notify_admins(
        f"CLEANING FUNNEL booking: {payload.name.strip()}",
        f"{svc_label} · ${q['price']:.2f} · {payload.preferred_date.strip()} · {payload.phone.strip()}",
        url="/ops/quotes",
    )
    owner_html = "<br>".join(detail_lines) + (
        f"<p style='margin-top:12px'>Client: {payload.name.strip()} · "
        f"<a href='tel:{payload.phone.strip()}'>{payload.phone.strip()}</a> · {email}<br>"
        f"Address: {payload.address.strip()} · Date: {payload.preferred_date.strip()}</p>"
    )
    notify_sent = await email_admins(
        f"[CLEANING FUNNEL] {payload.name.strip()} — {svc_label} ${q['price']:.2f}",
        "New funnel booking", owner_html,
        cta_label="Open lead inbox", cta_url="https://hcobnetwork.com/ops/quotes",
    )

    # Client confirmation — transactional, EMAIL ONLY.
    conf_body = (
        f"<p style='margin:0 0 14px'>Your <strong>{svc_label}</strong> is booked.</p>"
        f"<p style='margin:0 0 14px'><strong>Date:</strong> {payload.preferred_date.strip()}<br>"
        f"<strong>Address:</strong> {payload.address.strip()}<br>"
        f"<strong>Price:</strong> ${q['price']:.2f}"
        + (f" ({q['discount_pct']:.0f}% recurring discount applied)" if q.get("discount_pct") else "")
        + f"<br><strong>Deposit due:</strong> ${q['deposit']:.2f} — we'll send a secure payment link.</p>"
        "<p style='margin:0 0 14px'>A vetted cleaner will arrive with their own supplies and a custom "
        "checklist built from exactly what you booked. Not right? Tell us within 24 hours and we'll "
        "come back and make it right.</p>"
        "<p style='margin:0'>Changes? Call <a href='tel:4108709347'>410-870-9347</a>.</p>"
    )
    email_sent = await _send_client_email(
        email, "You're booked — HCOB cleaning confirmation",
        "You're booked. Here's what happens next.", conf_body,
    )
    await db.quote_requests.update_one(
        {"quote_id": quote_req_id},
        {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}},
    )

    await db.cleaning_quotes.update_one(
        {"quote_id": q["quote_id"]},
        {"$set": {"booked": True, "booked_at": now, "email": email,
                  "booking": {"name": payload.name.strip(), "phone": payload.phone.strip(),
                              "address": payload.address.strip(), "date": payload.preferred_date.strip(),
                              "payment_method": payload.payment_method,
                              "marketing_optin": payload.marketing_optin,
                              "quote_request_id": quote_req_id}}},
    )
    await db.cleaning_events.insert_one({"event": "booking", "at": now, "ip": ip})
    return {"ok": True, "price": q["price"], "deposit": q["deposit"], "service_label": svc_label}


class CallbackIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)
    zip: Optional[str] = Field(default=None, max_length=10)
    details: Optional[str] = Field(default=None, max_length=1500)
    reason: str = "custom"
    website: Optional[str] = None


@router.post("/callback")
async def cleaning_callback(payload: CallbackIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True}
    reason_labels = {"commercial": "Commercial / Multi-unit", "large_home": "6+ bedrooms",
                     "out_of_area": "Outside core area", "custom": "Custom quote"}
    reason = reason_labels.get(payload.reason, "Custom quote")
    ip = (request.client.host if request.client else "") or "unknown"
    now = _now_iso()
    quote_req_id = f"qr_{uuid.uuid4().hex[:12]}"
    doc = {
        "quote_id": quote_req_id,
        "name": payload.name.strip(),
        "phone": payload.phone.strip(),
        "email": (payload.email or "").strip().lower() or None,
        "service": f"CLEANING FUNNEL — Custom Quote ({reason})",
        "timeline": "Callback requested",
        "message": ((payload.details or "").strip() or "—") + (f"\nZIP: {payload.zip}" if payload.zip else ""),
        "address": None,
        "status": "new",
        "admin_note": None,
        "source": "cleaning_funnel",
        "ip": ip,
        "user_agent": (request.headers.get("user-agent") or "")[:200],
        "created_at": now,
        "notify_sent": False, "notify_error": None,
        "customer_sms_sent": False, "customer_sms_error": "funnel_email_only",
        "customer_email_sent": False, "customer_email_error": None,
    }
    await db.quote_requests.insert_one(doc)
    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(doc)
    except Exception:
        logger.exception("CRM mirror for cleaning callback failed (non-fatal)")
    await notify_admins(f"CLEANING FUNNEL callback: {payload.name.strip()}",
                        f"{reason} · {payload.phone.strip()}", url="/ops/quotes")
    notify_sent = await email_admins(
        f"[CLEANING FUNNEL] Callback — {payload.name.strip()} ({reason})",
        "Custom quote callback requested",
        f"<p>{payload.name.strip()} · <a href='tel:{payload.phone.strip()}'>{payload.phone.strip()}</a>"
        + (f" · {doc['email']}" if doc["email"] else "") + f"</p><p>{doc['message']}</p>",
        cta_label="Open lead inbox", cta_url="https://hcobnetwork.com/ops/quotes",
    )
    await db.quote_requests.update_one({"quote_id": quote_req_id}, {"$set": {"notify_sent": bool(notify_sent)}})
    return {"ok": True, "message": "Got it — we'll call you back to build your custom quote."}


# ---------------------------------------------------------------------------
# Follow-up sequence (EMAIL ONLY)
# ---------------------------------------------------------------------------
async def run_cleaning_followups() -> dict:
    now = datetime.now(timezone.utc)
    base = _public_base()
    counts = {"h1": 0, "h24": 0, "d3": 0, "review_d1": 0, "network_d7": 0, "rebook_d30": 0}

    def _ago(hours: float) -> str:
        return (now - timedelta(hours=hours)).isoformat()

    # Abandoned quotes (email captured, never booked)
    async for q in db.cleaning_quotes.find({"email": {"$nin": [None, ""]}, "booked": False}).limit(500):
        f = q.get("followups") or {}
        link = f"{base}/cleaning?quote={q['quote_id']}"
        svc = SERVICE_TYPES.get(q["service_type"], "cleaning")
        sent_key = None
        if not f.get("h1") and q["created_at"] <= _ago(1):
            sent_key = "h1"
            ok = await _send_client_email(
                q["email"], f"Your ${q['price']:.2f} cleaning price is saved",
                "Your price is saved.",
                f"<p style='margin:0 0 14px'>Your <strong>{svc}</strong> quote came out to "
                f"<strong>${q['price']:.2f}</strong>. It's saved and ready whenever you are — "
                "one click takes you right back to it.</p>",
                cta_label="Return to my quote", cta_url=link)
        elif not f.get("h24") and f.get("h1") and q["created_at"] <= _ago(24):
            sent_key = "h24"
            ok = await _send_client_email(
                q["email"], "What's included in your HCOB clean",
                "Everything your clean includes.",
                "<p style='margin:0 0 12px'>Every HCOB clean comes with a <strong>custom checklist</strong> "
                "built from exactly what you booked — nothing skipped, nothing padded.</p>"
                "<ul style='margin:0 0 12px;padding-left:20px'>"
                "<li>Vetted, screened cleaners managed by our operations team</li>"
                "<li>Cleaner brings their own supplies and equipment</li>"
                "<li>24-hour re-clean guarantee — not right? We come back and make it right</li></ul>",
                cta_label="See my saved price", cta_url=link)
        elif not f.get("d3") and f.get("h24") and q["created_at"] <= _ago(72):
            sent_key = "d3"
            ok = await _send_client_email(
                q["email"], "Your cleaning date is still open",
                "Pick the day that works.",
                f"<p style='margin:0 0 12px'>Your ${q['price']:.2f} quote is still saved. Scheduling is "
                "flexible — pick the day that works and we handle the rest.</p>"
                "<p style='margin:0'>And when you need more than cleaning: the same team coordinates junk "
                "removal, painting, pressure washing, landscaping and handyman work across Maryland.</p>",
                cta_label="Book my clean", cta_url=link)
        if sent_key and ok:
            counts[sent_key] += 1
            await db.cleaning_quotes.update_one({"quote_id": q["quote_id"]},
                                                {"$set": {f"followups.{sent_key}": _now_iso()}})

    # Post-service (admin marked completed)
    async for q in db.cleaning_quotes.find({"booked": True, "completed_at": {"$nin": [None, ""]}}).limit(500):
        f = q.get("followups") or {}
        em = q.get("email")
        if not em:
            continue
        sent_key = None
        ok = False
        if not f.get("review_d1") and q["completed_at"] <= _ago(20):
            sent_key = "review_d1"
            ok = await _send_client_email(
                em, "How did we do?",
                "Thanks for having us over.",
                "<p style='margin:0 0 12px'>Thanks for booking with HCOB. If your cleaner did a great job, "
                "would you reply to this email with a sentence or two we can share (first name only)? "
                "It genuinely helps our local team.</p>"
                "<p style='margin:0'>Anything not right? Tell us within 24 hours and we'll come back and make it right — "
                "call <a href='tel:4108709347'>410-870-9347</a>.</p>")
        elif not f.get("network_d7") and f.get("review_d1") and q["completed_at"] <= _ago(24 * 7):
            sent_key = "network_d7"
            ok = await _send_client_email(
                em, "Cleaning is just what we're known for",
                "One team for the whole property.",
                "<p style='margin:0 0 12px'>The same team that handled your clean also coordinates junk removal, "
                "painting, pressure washing, carpet cleaning, landscaping and handyman work — one point of contact "
                "for everything.</p><p style='margin:0'>As a returning client, tell us what else you need and we'll price it together.</p>",
                cta_label="See every service", cta_url=f"{base}/")
        elif (not f.get("rebook_d30") and f.get("network_d7")
              and q.get("frequency", "one_time") == "one_time" and q["completed_at"] <= _ago(24 * 30)):
            sent_key = "rebook_d30"
            ok = await _send_client_email(
                em, "Time for a refresh?",
                "Your next clean, one click away.",
                "<p style='margin:0 0 12px'>It's been about a month since your last clean. Book your next visit — "
                "or set a weekly, biweekly, or monthly schedule and never think about it again.</p>",
                cta_label="Book my next clean", cta_url=f"{base}/cleaning")
        if sent_key and ok:
            counts[sent_key] += 1
            await db.cleaning_quotes.update_one({"quote_id": q["quote_id"]},
                                                {"$set": {f"followups.{sent_key}": _now_iso()}})
    return counts


async def cleaning_followup_loop() -> None:
    await asyncio.sleep(90)
    while True:
        try:
            counts = await run_cleaning_followups()
            if any(counts.values()):
                logger.info(f"cleaning followups sent: {counts}")
        except Exception:
            logger.exception("cleaning followup sweep failed")
        await asyncio.sleep(600)


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
@router.get("/admin/overview")
async def cleaning_admin_overview(admin: dict = Depends(require_admin)):
    cfg = await _config()
    counts = {e: 0 for e in TRACK_EVENTS}
    async for row in db.cleaning_events.aggregate([{"$group": {"_id": "$event", "n": {"$sum": 1}}}]):
        if row["_id"] in counts:
            counts[row["_id"]] = row["n"]
    quotes = await db.cleaning_quotes.find(
        {}, {"_id": 0, "ip": 0}).sort("created_at", -1).to_list(200)
    for q in quotes:
        q["service_label"] = SERVICE_TYPES.get(q.get("service_type"), q.get("service_type"))
    return {"config": cfg, "analytics": counts, "quotes": quotes,
            "bookings_count": await db.cleaning_quotes.count_documents({"booked": True})}


class ReviewIn(BaseModel):
    name: str = Field(default="", max_length=80)
    neighborhood: str = Field(default="", max_length=120)
    service: str = Field(default="", max_length=120)
    text: str = Field(default="", max_length=600)


class ConfigIn(BaseModel):
    base_price: Optional[float] = Field(default=None, ge=0)
    per_bedroom: Optional[float] = Field(default=None, ge=0)
    per_full_bath: Optional[float] = Field(default=None, ge=0)
    per_half_bath: Optional[float] = Field(default=None, ge=0)
    addons: Optional[dict] = None
    deep_multiplier: Optional[float] = Field(default=None, ge=0.5, le=5)
    moveout_multiplier: Optional[float] = Field(default=None, ge=0.5, le=5)
    targeted_per_bath: Optional[float] = Field(default=None, ge=0)
    min_job: Optional[float] = Field(default=None, ge=0)
    deep_min_job: Optional[float] = Field(default=None, ge=0)
    recurring_discounts: Optional[dict] = None
    deposit_pct: Optional[float] = Field(default=None, ge=0, le=100)
    card_fee_pct: Optional[float] = Field(default=None, ge=0, le=20)
    card_fee_flat: Optional[float] = Field(default=None, ge=0, le=10)
    show_insured: Optional[bool] = None
    reviews: Optional[List[ReviewIn]] = None


@router.put("/admin/config")
async def cleaning_admin_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    updates = {}
    for k in ("base_price", "per_bedroom", "per_full_bath", "per_half_bath", "deep_multiplier",
              "moveout_multiplier", "targeted_per_bath", "min_job", "deep_min_job", "deposit_pct",
              "card_fee_pct", "card_fee_flat", "show_insured"):
        v = getattr(payload, k)
        if v is not None:
            updates[k] = v
    if payload.addons is not None:
        updates["addons"] = {k: float(v) for k, v in payload.addons.items() if k in ADDON_LABELS}
    if payload.recurring_discounts is not None:
        updates["recurring_discounts"] = {k: float(v) for k, v in payload.recurring_discounts.items()
                                          if k in ("weekly", "biweekly", "monthly")}
    if payload.reviews is not None:
        updates["reviews"] = [r.model_dump() for r in payload.reviews if r.text.strip()]
    if not updates:
        return {"config": await _config()}
    updates["updated_at"] = _now_iso()
    await db.cleaning_settings.update_one({"_id": "cleaning"}, {"$set": updates}, upsert=True)
    return {"config": await _config()}


@router.post("/admin/quotes/{quote_id}/complete")
async def cleaning_mark_complete(quote_id: str, admin: dict = Depends(require_admin)):
    q = await db.cleaning_quotes.find_one({"quote_id": quote_id})
    if not q:
        raise HTTPException(404, "Quote not found")
    if not q.get("booked"):
        raise HTTPException(400, "Only booked jobs can be marked completed")
    await db.cleaning_quotes.update_one({"quote_id": quote_id}, {"$set": {"completed_at": _now_iso()}})
    return {"ok": True}


@router.post("/admin/followups/run")
async def cleaning_followups_run(admin: dict = Depends(require_admin)):
    return await run_cleaning_followups()



# ---------------------------------------------------------------------------
# Gallery — admin upload / manage, public read
# ---------------------------------------------------------------------------
# Photos are stored as JPEG bytes in Mongo (collection: cleaning_gallery) so
# they persist across production redeploys. Uploads are auto-resized and
# cropped to a uniform 4:3 aspect ratio so every tile on the cleaning page
# fits perfectly regardless of the source image.
GALLERY_TARGET_W = 1600
GALLERY_TARGET_H = 1200  # 4:3 landscape — matches the object-fit tiles
GALLERY_MAX_BYTES = 15 * 1024 * 1024  # 15 MB source limit
GALLERY_ALLOWED_MIME = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "image/heif"}


def _resize_and_crop(raw: bytes) -> bytes:
    """Load any orientation, auto-rotate via EXIF, cover-crop to 4:3, output JPEG."""
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        # Cover-fit crop to the target aspect ratio (no distortion, no letterboxing).
        im = ImageOps.fit(im, (GALLERY_TARGET_W, GALLERY_TARGET_H),
                          method=Image.LANCZOS, centering=(0.5, 0.5))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85, optimize=True, progressive=True)
        return buf.getvalue()


@router.get("/gallery")
async def cleaning_gallery_list():
    """Public — list of gallery photos for the marketing page (no bytes)."""
    photos = await db.cleaning_gallery.find(
        {}, {"_id": 0, "photo_id": 1, "alt": 1, "order": 1}
    ).sort([("order", 1), ("created_at", 1)]).to_list(100)
    return {"photos": photos}


@router.get("/gallery/{photo_id}.jpg")
async def cleaning_gallery_image(photo_id: str):
    """Public — stream the resized JPEG."""
    doc = await db.cleaning_gallery.find_one({"photo_id": photo_id}, {"data": 1})
    if not doc or not doc.get("data"):
        raise HTTPException(404, "Photo not found")
    return Response(
        content=doc["data"],
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/admin/gallery")
async def cleaning_admin_gallery(admin: dict = Depends(require_admin)):
    photos = await db.cleaning_gallery.find(
        {}, {"_id": 0, "photo_id": 1, "alt": 1, "order": 1, "created_at": 1,
             "width": 1, "height": 1, "size_bytes": 1}
    ).sort([("order", 1), ("created_at", 1)]).to_list(200)
    return {"photos": photos}


@router.post("/admin/gallery")
async def cleaning_admin_gallery_upload(
    file: UploadFile = File(...),
    alt: str = Form(default=""),
    admin: dict = Depends(require_admin),
):
    if file.content_type not in GALLERY_ALLOWED_MIME:
        raise HTTPException(400, f"Unsupported image type: {file.content_type or 'unknown'}")
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Empty file")
    if len(raw) > GALLERY_MAX_BYTES:
        raise HTTPException(413, f"Image too large — keep it under {GALLERY_MAX_BYTES // (1024*1024)} MB")
    try:
        jpeg = await asyncio.to_thread(_resize_and_crop, raw)
    except Exception as e:
        logger.error(f"cleaning gallery resize failed: {e}")
        raise HTTPException(400, "Could not process this image — try a different file.")

    max_order = 0
    async for row in db.cleaning_gallery.aggregate([{"$group": {"_id": None, "m": {"$max": "$order"}}}]):
        max_order = int(row.get("m") or 0)
    photo_id = f"clp_{uuid.uuid4().hex[:12]}"
    doc = {
        "photo_id": photo_id,
        "data": jpeg,
        "mime": "image/jpeg",
        "width": GALLERY_TARGET_W,
        "height": GALLERY_TARGET_H,
        "size_bytes": len(jpeg),
        "alt": (alt or "").strip()[:200] or "HCOB cleaning job photo",
        "order": max_order + 1,
        "created_at": _now_iso(),
    }
    await db.cleaning_gallery.insert_one(doc)
    return {"ok": True, "photo": {k: doc[k] for k in ("photo_id", "alt", "order", "width",
                                                       "height", "size_bytes", "created_at")}}


class GalleryUpdateIn(BaseModel):
    alt: Optional[str] = Field(default=None, max_length=200)
    order: Optional[int] = Field(default=None, ge=0, le=10000)


@router.put("/admin/gallery/{photo_id}")
async def cleaning_admin_gallery_update(
    photo_id: str, payload: GalleryUpdateIn, admin: dict = Depends(require_admin)
):
    updates = {}
    if payload.alt is not None:
        updates["alt"] = payload.alt.strip()[:200] or "HCOB cleaning job photo"
    if payload.order is not None:
        updates["order"] = int(payload.order)
    if not updates:
        return {"ok": True}
    res = await db.cleaning_gallery.update_one({"photo_id": photo_id}, {"$set": updates})
    if not res.matched_count:
        raise HTTPException(404, "Photo not found")
    return {"ok": True}


class GalleryReorderIn(BaseModel):
    order: List[str]  # photo_ids in the desired order


@router.post("/admin/gallery/reorder")
async def cleaning_admin_gallery_reorder(
    payload: GalleryReorderIn, admin: dict = Depends(require_admin)
):
    for i, pid in enumerate(payload.order):
        await db.cleaning_gallery.update_one({"photo_id": pid}, {"$set": {"order": i + 1}})
    return {"ok": True}


@router.delete("/admin/gallery/{photo_id}")
async def cleaning_admin_gallery_delete(photo_id: str, admin: dict = Depends(require_admin)):
    res = await db.cleaning_gallery.delete_one({"photo_id": photo_id})
    if not res.deleted_count:
        raise HTTPException(404, "Photo not found")
    return {"ok": True}
