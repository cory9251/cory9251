"""Black Friday "Local Business Growth Stack" landing page — leads + waitlist (separate from the lead inbox)."""
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from auth_deps import require_admin
from config import db, client_ip

router = APIRouter(prefix="/black-friday", tags=["black-friday"])

BUSINESS = {"cleaning": "Cleaning", "contracting": "Contracting", "home_services": "Home services", "local_shop": "Local shop", "other": "Other"}
WEBSITE = {"no": "No", "outdated": "Yes, but it's outdated", "fine": "Yes, and it's fine"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Attribution(BaseModel):
    utm_source: Optional[str] = Field(default=None, max_length=120)
    utm_medium: Optional[str] = Field(default=None, max_length=120)
    utm_campaign: Optional[str] = Field(default=None, max_length=160)
    utm_content: Optional[str] = Field(default=None, max_length=160)
    fbclid: Optional[str] = Field(default=None, max_length=400)
    gclid: Optional[str] = Field(default=None, max_length=400)


class LeadIn(BaseModel):
    business_type: str
    has_website: str
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=40)
    email: str = Field(min_length=5, max_length=160)
    attribution: Attribution = Field(default_factory=Attribution)
    website: Optional[str] = None  # honeypot


async def _rate_limited(coll: str, ip: str) -> bool:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    return await db[coll].count_documents({"ip": ip, "created_at": {"$gte": since}}) >= 8


@router.post("/lead")
async def bf_lead(payload: LeadIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "lead_id": None}
    if payload.business_type not in BUSINESS or payload.has_website not in WEBSITE:
        raise HTTPException(400, "Please answer the first two questions.")
    if len(re.sub(r"\D", "", payload.phone)) < 10:
        raise HTTPException(400, "Please enter a 10-digit mobile number.")
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Please enter a valid email address.")
    ip = client_ip(request)
    if await _rate_limited("black_friday_leads", ip):
        raise HTTPException(429, "Too many requests. Please call or text us instead.")
    lead_id = f"bf_{uuid.uuid4().hex[:12]}"
    await db.black_friday_leads.insert_one({
        "lead_id": lead_id, "business_type": payload.business_type, "business_label": BUSINESS[payload.business_type],
        "has_website": payload.has_website, "website_label": WEBSITE[payload.has_website],
        "name": payload.name.strip(), "phone": payload.phone.strip(), "email": email,
        "attribution": payload.attribution.model_dump(), "status": "lead", "scheduled_at": None,
        "ip": ip, "user_agent": (request.headers.get("user-agent") or "")[:200], "created_at": _now(),
    })
    return {"ok": True, "lead_id": lead_id}


class ScheduledIn(BaseModel):
    event_uri: Optional[str] = Field(default=None, max_length=300)
    invitee_uri: Optional[str] = Field(default=None, max_length=300)


@router.post("/lead/{lead_id}/scheduled")
async def bf_scheduled(lead_id: str, payload: ScheduledIn):
    res = await db.black_friday_leads.update_one(
        {"lead_id": lead_id, "status": "lead"},
        {"$set": {"status": "scheduled", "scheduled_at": _now(), "calendly": payload.model_dump()}})
    return {"ok": bool(res.matched_count)}


class WaitlistIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=160)
    attribution: Attribution = Field(default_factory=Attribution)
    website: Optional[str] = None


@router.post("/waitlist")
async def bf_waitlist(payload: WaitlistIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True}
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Please enter a valid email address.")
    ip = client_ip(request)
    if await _rate_limited("black_friday_waitlist", ip):
        raise HTTPException(429, "Too many requests.")
    await db.black_friday_waitlist.update_one(
        {"email": email},
        {"$set": {"name": payload.name.strip(), "attribution": payload.attribution.model_dump(), "ip": ip},
         "$setOnInsert": {"waitlist_id": f"bfw_{uuid.uuid4().hex[:12]}", "created_at": _now()}},
        upsert=True)
    return {"ok": True}


@router.get("/admin/leads")
async def bf_admin_leads(admin: dict = Depends(require_admin)):
    leads = await db.black_friday_leads.find({}, {"_id": 0, "ip": 0, "user_agent": 0}).sort("created_at", -1).to_list(1000)
    waitlist = await db.black_friday_waitlist.find({}, {"_id": 0, "ip": 0}).sort("created_at", -1).to_list(1000)
    return {"leads": leads, "waitlist": waitlist,
            "counts": {"leads": len(leads), "scheduled": sum(1 for x in leads if x.get("status") == "scheduled"), "waitlist": len(waitlist)}}
