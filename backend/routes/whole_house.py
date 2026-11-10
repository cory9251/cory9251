"""Whole House Cleanout service page — hcobnetwork.com/whole-house-cleanout.

Static page, admin-editable regions (prices, travel/payment terms, jobs, donation
FAQ, owner photo, reviews slot, JSON-LD) rendered here once, BAKED into the static
HTML between <!--WHC:key--> markers and re-hydrated by the page JS from /config.
4-step photo-first intake → quote_requests (source whole_house) + CRM mirror.
"""
import asyncio
import html
import json
import re
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from lead_triage import triage_quote
from config import db, logger, APP_NAME, client_ip
from auth_deps import require_admin
from notifications import _public_base, email_admins, notify_admins
from storage import put_object, get_object
from routes.cleaning import _send_client_email
from routes.fresh_start import _process_photo
from routes.same_day import register_chunked_uploads, MAX_FILES, UPLOAD_WINDOW_MIN
from routes.service_area import MD_ZIP_MIN, MD_ZIP_MAX, MD_FEDERAL_ZIPS

router = APIRouter(prefix="/whole-house", tags=["whole-house-cleanout"])

SETTINGS_ID = "whole_house"
STATIC_PAGE = Path(__file__).resolve().parents[2] / "frontend" / "public" / "whole-house-cleanout" / "index.html"
CORE_ZIPS = json.loads((Path(__file__).resolve().parents[1] / "data" / "whc_core_zips.json").read_text())
PAGE_URL = "https://hcobnetwork.com/whole-house-cleanout"
BG_IMG = "/basement-garage-cleanout/img/west-baltimore-basement-cleanout-"

DEFAULT_CONFIG = {
    "price_rows": [
        {"name": "Lightly furnished", "sub": "2–3 bedroom", "low": 550, "high": 1050,
         "desc": "A home already mostly packed out. One truckload.", "hoarding_link": False},
        {"name": "Fully furnished", "sub": "3–4 bedroom", "low": 1250, "high": 2250,
         "desc": "The normal case. Furniture in every room, full basement or attic. Two to three loads.", "hoarding_link": False},
        {"name": "Packed, or decades of accumulation", "sub": "", "low": 2650, "high": None,
         "desc": "Hand-sorting, narrow paths, four or more loads.", "hoarding_link": True},
    ],
    "travel_rate": 4,
    "travel_free_miles": 25,
    "travel_basis": "one-way",
    "deposit_pct": 50,
    "card_fee": "3.5% + $0.30",
    "quote_turnaround": "the same day",
    "lead_time_text": "Most whole-house cleanouts take one or two days on site once they're scheduled, and we size the crew "
                      "to your deadline. Put your date in the form and we'll tell you straight whether we can hit it.",
    "donation_partner": "",
    "core_zips": CORE_ZIPS,
    "jobs": [{
        "id": "job_wb_basement", "neighborhood": "Basement, West Baltimore",
        "what": "Basement and stairs cleared: two truckloads out, then the floor scraped and cleaned.",
        "time_on_site": "5 hours", "before_url": BG_IMG + "before.webp", "after_url": BG_IMG + "after.webp",
        "before_alt": "West Baltimore basement piled with bins, boxes, bags and furniture before a cleanout",
        "after_alt": "Same West Baltimore basement cleared, with the floor scraped and cleaned",
        "published": True, "consent": True,
    }],
    "owner_photo_url": "",
    "reviews": [],
    "rating_text": "",
    "gbp_url": "",
}

PROPERTY_TYPES = {"rowhome": "Rowhome", "single_family": "Single-family", "apartment": "Apartment or condo",
                  "multi_unit": "Multi-unit", "commercial": "Commercial", "other": "Other"}
FULLNESS = {"mostly_empty": "Mostly empty already", "normal": "Normally furnished",
            "full": "Full, hard to walk through", "packed": "Packed, years of accumulation"}
AREAS = {"main": "Main floors", "basement": "Basement", "attic": "Attic", "garage": "Garage",
         "shed_yard": "Shed or yard", "whole": "Whole property"}
HAZARDS = {"paint_chem": "Paint or chemicals", "fuel": "Fuel or propane", "tires": "Tires",
           "asbestos": "Suspected asbestos", "not_sure": "Not sure", "none": "None of these"}
DEADLINES = {"this_week": "This week", "two_weeks": "Within 2 weeks", "this_month": "This month", "flexible": "Flexible"}
ROLES = {"self": "Myself", "relative": "A parent or relative", "owner_pm": "A property I own or manage",
         "client": "A client (realtor, attorney, executor)"}
TRACK_EVENTS = {"page_view", "click_call", "click_text", "form_view", "form_start", "form_step_complete", "form_submit",
                "form_error", "field_abandon", "zip_result", "file_upload_attempt", "file_upload_success",
                "file_upload_fail", "scroll_pricing", "scroll_form", "click_out", "faq_open"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _money(n) -> str:
    return f"${int(n):,}"


async def get_config() -> dict:
    doc = await db.whole_house_settings.find_one({"_id": SETTINGS_ID}, {"_id": 0}) or {}
    cfg = {**DEFAULT_CONFIG, **{k: v for k, v in doc.items() if v is not None}}
    if "CONFIRM" in (cfg.get("travel_basis") or "").upper():
        cfg["travel_basis"] = DEFAULT_CONFIG["travel_basis"]
    return cfg


def classify(zip_code: str, cfg: dict) -> Optional[str]:
    z = (zip_code or "").strip()
    if not re.fullmatch(r"\d{5}", z):
        return None
    if z in cfg["core_zips"]:
        return "core"
    if MD_ZIP_MIN <= int(z) <= MD_ZIP_MAX or z in MD_FEDERAL_ZIPS:
        return "travel"
    return "outside"


# ── Region renderers (single source for bake + hydration) ─────────────────────

def _range(r: dict) -> str:
    return f"{_money(r['low'])}+" if not r.get("high") else f"{_money(r['low'])} – {_money(r['high'])}"


def travel_phrase(cfg: dict) -> str:
    basis = (cfg.get("travel_basis") or "").strip()
    miles = cfg["travel_free_miles"]
    return (f"Travel fee: up to ${cfg['travel_rate']} per mile beyond the first {miles} miles"
            + (f", measured {basis} from our base on Windsor Mill Rd" if basis else "")
            + f". No travel fee within {miles} miles.")


def cost_answer(cfg: dict) -> str:
    rows = cfg["price_rows"]
    return (f"Most whole house cleanouts in Baltimore run {_range(rows[0])} for a lightly furnished 2–3 bedroom, "
            f"{_range(rows[1])} for a fully furnished 3–4 bedroom, and {_range(rows[2])} for a packed house. "
            "It's priced on volume, not square footage. Send photos and we'll send back an exact number "
            f"{cfg['quote_turnaround']}.")


def render_regions(cfg: dict) -> dict:
    rows = "".join(
        f'<tr data-testid="whc-price-row-{i + 1}"><th scope="row"><b>{_e(r["name"])}</b>'
        + (f'<small>{_e(r["sub"])}</small>' if r.get("sub") else "")
        + f'</th><td class="amt">{_e(_range(r))}</td><td>{_e(r["desc"])}'
        + (' <a href="/hoarding-cleanup" class="js-out" data-out="hoarding">See our hoarding cleanup page</a>' if r.get("hoarding_link") else "")
        + "</td></tr>" for i, r in enumerate(cfg["price_rows"]))
    pricing = ('<table class="ptable" data-testid="whc-price-table"><thead><tr><th scope="col">Home</th>'
               '<th scope="col">Typical range</th><th scope="col">What that looks like</th></tr></thead>'
               f"<tbody>{rows}</tbody></table>")
    payment = (f"{_e(cfg['deposit_pct'])}% deposit holds your date; the balance is due on completion. Electronic payment "
               f"only &mdash; we don't take checks. ACH is free; card adds {_e(cfg['card_fee'])}.")
    donate = ""
    if (cfg.get("donation_partner") or "").strip():
        donate = (f'<details data-testid="whc-faq-donate"><summary>Do you donate anything?</summary><p>Yes. Usable furniture '
                  f"and household goods go to {_e(cfg['donation_partner'].strip())}. Anything that can't be donated goes "
                  "to a permitted disposal facility.</p></details>")
    jobs = [j for j in cfg.get("jobs") or [] if j.get("published") and j.get("consent") and j.get("before_url") and j.get("after_url")][:5]
    jobs_html = ""
    if jobs:
        arts = "".join(
            f'<article class="job" data-testid="whc-job-{i + 1}"><div class="ba">'
            f'<figure><img src="{_e(j["before_url"])}" alt="Before: {_e(j.get("before_alt") or j["neighborhood"])}" width="1600" height="1200" loading="lazy" decoding="async" /><figcaption>BEFORE</figcaption></figure>'
            f'<figure><img src="{_e(j["after_url"])}" alt="After: {_e(j.get("after_alt") or j["neighborhood"])}" width="1600" height="1200" loading="lazy" decoding="async" /><figcaption>AFTER</figcaption></figure>'
            f'</div><h3>{_e(j["neighborhood"])}</h3><p>{_e(j.get("what"))}</p>'
            + (f'<p class="meta">Time on site: {_e(j["time_on_site"])}</p>' if j.get("time_on_site") else "")
            + "</article>" for i, j in enumerate(jobs))
        jobs_html = ('<section id="jobs" aria-labelledby="h-jobs" data-testid="whc-jobs"><div class="wrap">'
                     '<h2 id="h-jobs">Recent Whole House Cleanouts</h2>'
                     '<p class="lead">Real HCOB jobs, shared with the owner\'s permission. No addresses, no names.</p>'
                     f'<div class="jobs">{arts}</div></div></section>')
    revs = [r for r in cfg.get("reviews") or [] if (r.get("text") or "").strip() and (r.get("name") or "").strip()][:5]
    reviews = ""
    if revs:
        qs = "".join(f'<blockquote data-testid="whc-review-{i + 1}"><p>{_e(r["text"])}</p><footer>{_e(r["name"])}'
                     + (f' &middot; {_e(r["neighborhood"])}' if r.get("neighborhood") else "") + "</footer></blockquote>"
                     for i, r in enumerate(revs))
        link = f'<p><a href="{_e(cfg["gbp_url"])}" rel="noopener" target="_blank">Read our reviews on Google</a></p>' if cfg.get("gbp_url") else ""
        reviews = ('<section id="reviews" aria-labelledby="h-rev" data-testid="whc-reviews"><div class="wrap">'
                   f'<h2 id="h-rev">What Customers Say</h2><div class="rev">{qs}</div>{link}</div></section>')
    rating = (f'<div class="tile" data-testid="whc-proof-rating"><b>Google reviews</b><span>{_e(cfg["rating_text"])}</span></div>'
              if (cfg.get("rating_text") or "").strip() else "")
    owner = (f'<img src="{_e(cfg["owner_photo_url"])}" alt="Cory Clarke, owner of HCOB Property Services" width="400" height="400" loading="lazy" data-testid="whc-owner-photo" />'
             if (cfg.get("owner_photo_url") or "").strip() else "")
    return {
        "pricing": pricing, "payment": payment, "travel": _e(travel_phrase(cfg)), "faq_cost": _e(cost_answer(cfg)),
        "faq_fast": _e(cfg["lead_time_text"]), "faq_donate": donate, "jobs": jobs_html, "reviews": reviews,
        "rating": rating, "owner": owner, "turnaround": _e(cfg["quote_turnaround"]),
    }


FAQ_STATIC = [
    ("Do I have to be there?", "No. We run cleanouts for people in other states regularly. We need someone authorized to approve "
     "the scope and give us access, and we send photos before anything leaves and after we're done."),
    ("What if you find something valuable?", "Anything that looks like a document, a valuable or a keepsake gets set aside in a "
     "marked box and handed to you, not binned. You get a photo of the keep-pile before anything leaves the property."),
    ("Is the house clean when you're done?", "Broom-clean as standard. If the house is being listed or handed back, the Fresh "
     "Start bundle adds a deep clean and carpet treatment."),
    ("Who can authorize a cleanout on a house that isn't mine?", "The owner, or someone legally acting for them. For a house in "
     "an estate, that's usually the personal representative (executor) appointed by the Register of Wills. Our estate cleanout "
     "page covers this in full. This is general information, not legal advice."),
    ("Can't I just use city bulk trash?", "Baltimore City collects up to three bulk items a month on a scheduled Saturday. You "
     "book through 311 at least four working days ahead and set the items out by 7 a.m. That does not empty a house. Check 311 "
     "for current details."),
    ("What if there's more than we thought?", "Your quote is the price for the scope we quoted. If we open a basement door and "
     "find twice what was in the photos, we stop and talk to you before doing anything. We don't load first and invoice after."),
]


def render_ld(cfg: dict) -> str:
    rows = cfg["price_rows"]
    lows = [r["low"] for r in rows]
    highs = [r["high"] for r in rows if r.get("high")]
    faqs = [("How much does it cost to clean out a whole house in Baltimore?", cost_answer(cfg)),
            ("How fast can you do it?", cfg["lead_time_text"])] + FAQ_STATIC
    if (cfg.get("donation_partner") or "").strip():
        faqs.append(("Do you donate anything?", f"Yes. Usable furniture and household goods go to {cfg['donation_partner'].strip()}."))
    offer = {"@type": "AggregateOffer", "priceCurrency": "USD", "lowPrice": min(lows), "url": PAGE_URL + "#pricing",
             "seller": {"@id": "https://hcobnetwork.com/#localbusiness"}}
    if len(highs) == len(rows):
        offer["highPrice"] = max(highs)
    area = [{"@type": "City", "name": "Baltimore"}, {"@type": "AdministrativeArea", "name": "Baltimore County"}]
    graph = [
        {"@type": ["LocalBusiness", "HomeAndConstructionBusiness"], "@id": "https://hcobnetwork.com/#localbusiness",
         "name": "HCOB Property Services", "url": "https://hcobnetwork.com/", "telephone": "+1-410-870-9347",
         "image": "https://hcobnetwork.com" + BG_IMG + "after.webp", "priceRange": "$$",
         "address": {"@type": "PostalAddress", "streetAddress": "7126 Windsor Mill Rd", "addressLocality": "Gwynn Oak",
                     "addressRegion": "MD", "postalCode": "21207", "addressCountry": "US"},
         "geo": {"@type": "GeoCoordinates", "latitude": 39.3228, "longitude": -76.7282},
         "openingHoursSpecification": [{"@type": "OpeningHoursSpecification", "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], "opens": "00:00", "closes": "23:59"}],
         "areaServed": area + [{"@type": "State", "name": "Maryland"}],
         "sameAs": [cfg["gbp_url"]] if cfg.get("gbp_url") else []},
        {"@type": "Service", "@id": PAGE_URL + "#service", "name": "Whole House Cleanout", "serviceType": "Whole House Cleanout",
         "url": PAGE_URL, "description": "Whole house cleanouts in Baltimore: every room, closet, attic, basement, garage and shed emptied, then broom-cleaned.",
         "provider": {"@id": "https://hcobnetwork.com/#localbusiness"}, "areaServed": area, "offers": offer},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": "https://hcobnetwork.com/"},
            {"@type": "ListItem", "position": 2, "name": "Cleanouts & Junk", "item": "https://hcobnetwork.com/junk-removal"},
            {"@type": "ListItem", "position": 3, "name": "Whole House Cleanout", "item": PAGE_URL}]},
        {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]},
    ]
    return json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("</", "<\\/")


def _bake_sync(cfg: dict) -> bool:
    if not STATIC_PAGE.exists():
        return False
    original = text = STATIC_PAGE.read_text(encoding="utf-8")
    for key, val in render_regions(cfg).items():
        text = re.sub(r"(<!--WHC:%s-->).*?(<!--/WHC:%s-->)" % (key, key), lambda m: m.group(1) + val + m.group(2), text, flags=re.S)
    text = re.sub(r'(<script type="application/ld\+json" id="ld-main">).*?(</script>)',
                  lambda m: m.group(1) + "\n  " + render_ld(cfg) + "\n  " + m.group(2), text, count=1, flags=re.S)
    if text != original:
        STATIC_PAGE.write_text(text, encoding="utf-8")
    return True


async def bake_static_page() -> bool:
    try:
        return await asyncio.to_thread(_bake_sync, await get_config())
    except Exception as exc:  # production image may be read-only — the API hydration still applies
        logger.info(f"whole-house static bake skipped: {exc}")
        return False


# ── Public ────────────────────────────────────────────────────────────────────

@router.get("/config")
async def whc_config():
    cfg = await get_config()
    return {"regions": render_regions(cfg), "core_zips": cfg["core_zips"], "md_range": [MD_ZIP_MIN, MD_ZIP_MAX],
            "md_federal_zips": sorted(MD_FEDERAL_ZIPS), "travel_rate": cfg["travel_rate"],
            "travel_free_miles": cfg["travel_free_miles"], "quote_turnaround": cfg["quote_turnaround"]}


class ZipIn(BaseModel):
    zip: str = Field(max_length=16)


@router.post("/zip")
async def whc_zip(payload: ZipIn, request: Request):
    cfg = await get_config()
    bucket = classify(payload.zip, cfg)
    if bucket is None:
        raise HTTPException(422, "Enter a 5-digit ZIP code.")
    z = payload.zip.strip()
    try:
        await db.service_area_checks.insert_one({
            "id": f"zc_{uuid.uuid4().hex[:12]}", "zip": z, "result": {"core": "core", "travel": "maryland", "outside": "outside"}[bucket],
            "in_core": bucket == "core", "in_md": bucket != "outside", "source": "whole-house-cleanout",
            "referrer": (request.headers.get("referer") or "")[:300], "created_at": _now_iso()})
        await db.whole_house_events.insert_one({"event": "zip_result", "meta": bucket, "at": _now_iso(), "ip": client_ip(request)})
    except Exception as e:
        logger.warning("whole-house zip log failed: %s", e)
    return {"zip": z, "bucket": bucket, "town": cfg["core_zips"].get(z) if bucket == "core" else None,
            "serviceable": bucket != "outside"}


class TrackIn(BaseModel):
    event: str
    meta: Optional[str] = Field(default=None, max_length=80)
    sid: Optional[str] = Field(default=None, max_length=40)


@router.post("/track")
async def whc_track(payload: TrackIn, request: Request):
    if payload.event not in TRACK_EVENTS:
        raise HTTPException(400, "Unknown event")
    await db.whole_house_events.insert_one({"event": payload.event, "meta": payload.meta, "sid": payload.sid,
                                            "at": _now_iso(), "ip": client_ip(request)})
    return {"ok": True}


class QuoteIn(BaseModel):
    zip: str = Field(min_length=5, max_length=10)
    property_type: str
    bedrooms: int = Field(ge=0, le=6)
    fullness: str
    areas: List[str] = Field(default_factory=list)
    hazards: List[str] = Field(default_factory=list)
    deadline: str
    notes: Optional[str] = Field(default=None, max_length=2000)
    first_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=7, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)
    role: Optional[str] = Field(default=None, max_length=20)
    sms_consent: bool = False
    website: Optional[str] = None  # honeypot
    sid: Optional[str] = Field(default=None, max_length=40)


@router.post("/quote")
async def whc_quote(payload: QuoteIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "request_id": None, "upload_token": None, "files_max": 0}
    if payload.property_type not in PROPERTY_TYPES:
        raise HTTPException(400, "Pick the property type.")
    if payload.fullness not in FULLNESS:
        raise HTTPException(400, "Pick how much is in the house.")
    areas = [a for a in payload.areas if a in AREAS]
    if not areas:
        raise HTTPException(400, "Pick which areas we're emptying.")
    if payload.deadline not in DEADLINES:
        raise HTTPException(400, "Pick your deadline.")
    if not payload.sms_consent:
        raise HTTPException(400, "Please tick the box so we can text you your quote.")
    if len(re.sub(r"\D", "", payload.phone)) < 7:
        raise HTTPException(400, "Add the mobile number we should text your quote to.")
    email = (payload.email or "").strip().lower() or None
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address, or leave it blank.")
    cfg = await get_config()
    bucket = classify(payload.zip, cfg)
    if bucket is None:
        raise HTTPException(400, "Enter a 5-digit ZIP code.")
    if bucket == "outside":
        raise HTTPException(400, "We only work in Maryland.")

    ip = client_ip(request)
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    if await db.quote_requests.count_documents({"ip": ip, "source": "whole_house", "created_at": {"$gte": since}}) >= 5:
        raise HTTPException(429, "Too many requests. Please call or text 410-870-9347 directly.")

    now = _now_iso()
    request_id = f"whc_{uuid.uuid4().hex[:12]}"
    quote_id = f"qr_{uuid.uuid4().hex[:12]}"
    upload_token = secrets.token_urlsafe(24)
    hazards = [HAZARDS[h] for h in payload.hazards if h in HAZARDS]
    role = ROLES.get(payload.role or "")
    notes = (payload.notes or "").strip()
    z = payload.zip.strip()
    beds = f"{payload.bedrooms}{'+' if payload.bedrooms == 6 else ''}"
    lines = [
        "WHOLE HOUSE CLEANOUT request — text a written quote " + cfg["quote_turnaround"],
        f"Deadline: {DEADLINES[payload.deadline]}",
        f"ZIP {z} · {'core (no travel fee)' if bucket == 'core' else 'beyond 25 mi — travel fee applies'}",
        f"Property: {PROPERTY_TYPES[payload.property_type]} · {beds} bed",
        f"How full: {FULLNESS[payload.fullness]}",
        f"Areas: {', '.join(AREAS[a] for a in areas)}",
        f"Can't-take items: {', '.join(hazards) if hazards else '—'}",
        f"Handling for: {role or '—'}",
        f"Notes: {notes or '—'}",
        "SMS consent: YES",
    ]
    qr_doc = {
        "quote_id": quote_id, "name": payload.first_name.strip(), "phone": payload.phone.strip(), "email": email,
        "service": "Whole House Cleanout", "timeline": DEADLINES[payload.deadline], "message": "\n".join(lines),
        "address": None, "zip": z, "status": "new", "admin_note": None, "source": "whole_house",
        "whole_house_id": request_id, "photos": [], "videos": [], "sms_consent": True, "ip": ip,
        "user_agent": (request.headers.get("user-agent") or "")[:200], "created_at": now,
        "notify_sent": False, "notify_error": None, "customer_sms_sent": False, "customer_sms_error": "funnel_email_only",
        "customer_email_sent": False, "customer_email_error": None,
    }
    await db.quote_requests.insert_one(qr_doc)
    await triage_quote(qr_doc)
    await db.whole_house_requests.insert_one({
        "request_id": request_id, "quote_request_id": quote_id, "sid": payload.sid, "zip": z, "bucket": bucket,
        "property_type": payload.property_type, "bedrooms": payload.bedrooms, "fullness": payload.fullness,
        "areas": areas, "hazards": payload.hazards, "deadline": payload.deadline, "notes": notes,
        "first_name": payload.first_name.strip(), "phone": payload.phone.strip(), "email": email, "role": payload.role,
        "files": [], "upload_token": upload_token,
        "upload_until": (datetime.now(timezone.utc) + timedelta(minutes=UPLOAD_WINDOW_MIN)).isoformat(), "created_at": now,
    })
    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(qr_doc)
    except Exception:
        logger.exception("CRM mirror for whole-house request failed (non-fatal)")

    await notify_admins(f"Whole house cleanout: {payload.first_name.strip()} · {DEADLINES[payload.deadline]}",
                        f"ZIP {z} · {FULLNESS[payload.fullness]} · {payload.phone.strip()}", url="/ops/quotes")
    notify_sent = await email_admins(
        f"[WHOLE HOUSE] {payload.first_name.strip()} — {beds} bed {PROPERTY_TYPES[payload.property_type]} — {DEADLINES[payload.deadline]}",
        "New whole house cleanout request", "<br>".join(html.escape(x) for x in lines) +
        f"<p style='margin-top:12px'>Client: {html.escape(payload.first_name.strip())} · {html.escape(payload.phone.strip())}"
        + (f" · {html.escape(email)}" if email else "") + "<br>Photos/video uploading now — open the lead inbox.</p>",
        cta_label="Open lead inbox", cta_url=f"{_public_base()}/ops/quotes",
    )
    email_sent = False
    if email:
        email_sent = await _send_client_email(
            email, "Got it — your cleanout quote is on the way", f"We'll text you a real number {cfg['quote_turnaround']}.",
            "<p style='margin:0 0 14px'>Thanks — we have your request. You'll get a written price for the whole property by "
            "text, with what's included spelled out. Nothing leaves the house without your say-so.</p>"
            "<p style='margin:0'>Rather talk it through? Call <a href='tel:4108709347'>(410) 870-9347</a>.</p>",
        )
    await db.quote_requests.update_one({"quote_id": quote_id}, {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}})
    await db.whole_house_events.insert_one({"event": "form_submit", "meta": bucket, "sid": payload.sid, "at": now, "ip": ip})
    return {"ok": True, "request_id": request_id, "upload_token": upload_token, "files_max": MAX_FILES, "bucket": bucket}


register_chunked_uploads(router, "whole_house_requests", "whole_house_events", "whole-house", "whole_house_id")


@router.get("/img/{photo_id}.jpg")
async def whc_image(photo_id: str):
    doc = await db.whole_house_photos.find_one({"photo_id": photo_id})
    if not doc:
        raise HTTPException(404, "Photo not found")
    data, ct = await asyncio.to_thread(get_object, doc["path"])
    return Response(content=data, media_type=ct, headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ── Admin ─────────────────────────────────────────────────────────────────────

class PriceRowIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    sub: str = Field(default="", max_length=40)
    low: int = Field(ge=0, le=100000)
    high: Optional[int] = Field(default=None, ge=0, le=100000)
    desc: str = Field(default="", max_length=200)
    hoarding_link: bool = False


class JobIn(BaseModel):
    id: Optional[str] = None
    neighborhood: str = Field(min_length=1, max_length=60)
    what: str = Field(default="", max_length=240)
    time_on_site: str = Field(default="", max_length=60)
    before_url: str = Field(default="", max_length=300)
    after_url: str = Field(default="", max_length=300)
    before_alt: str = Field(default="", max_length=160)
    after_alt: str = Field(default="", max_length=160)
    published: bool = False
    consent: bool = False


class ReviewIn(BaseModel):
    name: str = Field(max_length=60)
    neighborhood: str = Field(default="", max_length=60)
    text: str = Field(max_length=600)


class ConfigIn(BaseModel):
    price_rows: List[PriceRowIn] = Field(min_length=3, max_length=3)
    travel_rate: int = Field(ge=0, le=50)
    travel_free_miles: int = Field(ge=0, le=200)
    travel_basis: str = Field(default="", max_length=80)
    deposit_pct: int = Field(ge=0, le=100)
    card_fee: str = Field(min_length=1, max_length=40)
    quote_turnaround: str = Field(min_length=3, max_length=60)
    lead_time_text: str = Field(min_length=10, max_length=500)
    donation_partner: str = Field(default="", max_length=120)
    core_zips: str = Field(max_length=20000)
    jobs: List[JobIn] = Field(default_factory=list, max_length=8)
    owner_photo_url: str = Field(default="", max_length=300)
    reviews: List[ReviewIn] = Field(default_factory=list, max_length=5)
    rating_text: str = Field(default="", max_length=60)
    gbp_url: str = Field(default="", max_length=300)


def _parse_zips(raw: str) -> dict:
    out = {}
    for line in raw.splitlines():
        m = re.match(r"\s*(\d{5})\s*[,:\-–]?\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip() or "your area"
        elif line.strip():
            raise HTTPException(422, f"Can't read ZIP line: '{line.strip()[:40]}'. Use '21207 Gwynn Oak'.")
    if not out:
        raise HTTPException(422, "Add at least one core ZIP.")
    return dict(sorted(out.items()))


@router.get("/admin/overview")
async def whc_admin_overview(admin: dict = Depends(require_admin)):
    cfg = await get_config()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    ev = {}
    async for row in db.whole_house_events.aggregate([{"$match": {"at": {"$gte": since}}}, {"$group": {"_id": {"e": "$event", "m": "$meta"}, "n": {"$sum": 1}}}]):
        ev.setdefault(row["_id"]["e"], {})[row["_id"]["m"] or ""] = row["n"]
    statuses = {r["_id"] or "new": r["n"] async for r in db.quote_requests.aggregate([
        {"$match": {"source": "whole_house", "created_at": {"$gte": since}}}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    recent = await db.whole_house_requests.find({}, {"_id": 0, "upload_token": 0}).sort("created_at", -1).to_list(25)
    return {"config": cfg, "events": ev, "lead_statuses": statuses, "recent": recent, "static_bake_available": STATIC_PAGE.exists()}


@router.put("/admin/config")
async def whc_admin_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    jobs = []
    for j in payload.jobs:
        d = j.model_dump()
        d["id"] = d["id"] or f"job_{uuid.uuid4().hex[:10]}"
        if d["published"] and not d["consent"]:
            raise HTTPException(422, f"'{d['neighborhood']}': tick 'Owner gave written consent' before publishing.")
        jobs.append(d)
    doc = {**payload.model_dump(exclude={"jobs", "core_zips"}), "jobs": jobs, "core_zips": _parse_zips(payload.core_zips),
           "price_rows": [r.model_dump() for r in payload.price_rows], "updated_at": _now_iso(),
           "updated_by": admin.get("email") or admin.get("user_id")}
    for k in ("travel_basis", "donation_partner", "owner_photo_url", "rating_text", "gbp_url", "card_fee", "quote_turnaround", "lead_time_text"):
        doc[k] = doc[k].strip()
    await db.whole_house_settings.update_one({"_id": SETTINGS_ID}, {"$set": doc}, upsert=True)
    baked = await bake_static_page()
    return {"ok": True, "config": await get_config(), "baked": baked}


@router.post("/admin/photo")
async def whc_admin_photo(file: UploadFile = File(...), admin: dict = Depends(require_admin)):
    raw = await file.read()
    if not raw or len(raw) > 25 * 1024 * 1024:
        raise HTTPException(400, "Pick a photo under 25 MB.")
    try:
        body = await asyncio.to_thread(_process_photo, raw)
    except Exception:
        raise HTTPException(400, "That file isn't a photo we can read — try a JPG, PNG or HEIC.")
    photo_id = f"whp_{uuid.uuid4().hex[:12]}"
    res = await asyncio.to_thread(put_object, f"{APP_NAME}/whole-house/site/{photo_id}.jpg", body, "image/jpeg")
    await db.whole_house_photos.insert_one({"photo_id": photo_id, "path": res["path"], "created_at": _now_iso()})
    return {"ok": True, "url": f"/api/whole-house/img/{photo_id}.jpg"}
