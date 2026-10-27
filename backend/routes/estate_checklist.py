"""Executor checklist lead magnet — hcobnetwork.com/estate-cleanout#checklist.

Email-gated PDF: "Clearing a Parent's Home in Maryland". Captures the email,
lands it in the quote inbox (source=estate_checklist) + CRM mirror, emails the
download link, and serves the PDF (built once with reportlab, cached in memory).
"""
import io
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from config import db, logger
from notifications import _public_base, email_admins, notify_admins
from routes.cleaning import _send_client_email

router = APIRouter(prefix="/estate-cleanout", tags=["estate-checklist"])

PDF_PATH = "/api/estate-cleanout/checklist.pdf"
PDF_FILENAME = "Clearing-a-Parents-Home-in-Maryland-Checklist.pdf"
ROLES = {"Family member", "Executor / personal representative", "Attorney", "Realtor", "Other"}

# (section title, intro, [items]) — general information, not legal advice.
CHECKLIST = [
    ("1. First 48 hours: secure the home", "Before anyone sorts a single box.",
     ["Lock every door and window; collect spare keys from neighbors, caregivers and lockboxes.",
      "Forward the mail at USPS.com so statements, bills and checks reach the right person.",
      "Keep heat, electric and water on for now (pipes, mold, alarms); cancel cable, internet and subscriptions.",
      "Remove or secure cash, jewelry, firearms, medications and anything obviously valuable.",
      "Photograph every room as it is. The photos help the estate inventory, insurance and your cleanout quote.",
      "Tell the homeowner's insurer the home is vacant; many policies change terms after 30 to 60 days empty."]),
    ("2. Before anything of value leaves", "Maryland's probate rules, in plain language.",
     ["Find the will (home safe, attorney, safe deposit box) and ask who is named personal representative.",
      "In Maryland the personal representative (executor) is appointed by the Register of Wills. Nothing that belongs to the estate should be sold, donated or thrown out before that appointment.",
      "An inventory of the estate's property has to be filed. Ask the estate's attorney about the timing before you clear furniture, jewelry, vehicles or collections.",
      "Obvious trash, spoiled food and hazardous items can go early. Everything else stays until the personal representative says so.",
      "If siblings or heirs disagree about items, write down who gets what before the cleanout day. Crews work from your list."]),
    ("3. Paperwork to find and keep", "Set up one box or bin labeled KEEP and put these in it.",
     ["Certified death certificates (order 10 or more; banks, insurers and the MVA each want an original).",
      "Will, trust documents, powers of attorney and any letters of instruction.",
      "Deed, mortgage statements, property tax bills and homeowner's insurance policy.",
      "Vehicle titles and registrations.",
      "Bank, brokerage, retirement and pension statements; checkbooks; unopened mail.",
      "Life insurance policies and the last three years of tax returns.",
      "Safe deposit box keys, passwords, phone PINs and the location of any storage units.",
      "Photos, letters, military records, diplomas and anything the family will want later."]),
    ("4. Who to notify", "Work down the list over the first two weeks.",
     ["Social Security Administration and any pension or retirement plan.",
      "Banks, credit unions and credit card companies (ask them to freeze or close accounts).",
      "Life, health, home and auto insurers.",
      "Maryland MVA for vehicle titles and the driver's license.",
      "Utilities and the home's trash collection (Baltimore City 311 or Baltimore County 311).",
      "The three credit bureaus (Equifax, Experian, TransUnion) to prevent identity fraud.",
      "Doctors, pharmacies, the landlord or HOA, and any recurring deliveries or subscriptions."]),
    ("5. The sort plan: six piles, room by room", "Start in the least emotional room (usually the garage or basement) and work toward bedrooms.",
     ["KEEP: anything in the paperwork list above, plus the heirlooms on your family list.",
      "FAMILY: items promised to a specific person. Label them with painter's tape and a name.",
      "SELL: furniture, tools, collections and jewelry with real resale value. An estate sale company usually wants 30 to 50 percent and a house that is still full, so decide this early.",
      "DONATE: usable furniture, clothing, kitchenware and books. We handle donation runs as part of the cleanout where possible.",
      "SHRED: statements, medical records, anything with an account or Social Security number.",
      "HAUL: everything left. This is the part we price from your photos."]),
    ("6. Where valuables hide", "Check these before the haul pile leaves the house.",
     ["Coat and pants pockets, purses, wallets and the backs of picture frames.",
      "Inside books and Bibles, under mattresses and drawer liners, and taped under drawers.",
      "Freezers, coffee cans, flour and sugar canisters, and the back of the medicine cabinet.",
      "Closet shelves, hat boxes, shoe boxes and suitcases.",
      "Basement and garage: tool boxes, paint cans that feel too light, old cars and sheds.",
      "Our crews set aside cash, jewelry, documents and photos they find during the cleanout. Nothing leaves without your say-so."]),
    ("7. Things a hauler can't take", "Plan a separate trip for these.",
     ["Paint, stains, solvents, fuel, pesticides and pool chemicals: Baltimore City and Baltimore County household hazardous waste drop-off days.",
      "Prescription medications: pharmacy or police take-back boxes, not the trash or toilet.",
      "Propane tanks, fire extinguishers and car batteries: hardware store or county drop-off.",
      "Asbestos tile, pipe wrap or siding: leave in place and ask before anyone disturbs it.",
      "Firearms and ammunition: a licensed dealer or the local police department."]),
    ("8. Getting the house emptied and listing-ready", "The part we do.",
     ["Take doorway photos of every room, closet, basement, attic and garage. Nothing needs to be moved first.",
      "Send the photos to hcobnetwork.com/estate-cleanout or text them to (410) 870-9347 for one price covering sorting, donation, hauling and cleaning.",
      "Mark KEEP and FAMILY items with painter's tape, or leave us your list. Crews work around them.",
      "Arrange access: meet the crew, or use a lockbox or a key with your realtor or a neighbor.",
      "Choose the finish: haul only, or haul plus deep cleaning (from $200), carpet cleaning or removal, and touch-up paint and small repairs.",
      "Do a final walkthrough in person or by photo, then hand the keys to your realtor."]),
    ("9. Maryland bulk trash: why it rarely covers a whole house", "Rules as of October 2026; check baltimorecity.gov and baltimorecountymd.gov.",
     ["Baltimore City: up to 3 bulk items per month on an assigned Saturday, booked through 311 at least 4 working days ahead, out by 7 a.m.; no construction debris.",
      "Baltimore County: two scheduled bulk collections per year for single-family homes and townhomes, 3 items each, nothing over 8 feet. County drop-off centers are free to residents.",
      "A full house is usually dozens of items. Our published junk loads run $125 (small) to $695 (full truck), stairs included."]),
]

_PDF_CACHE: Optional[bytes] = None


def _build_pdf() -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    char, forest, terra, mut, line = (colors.HexColor("#1C1A17"), colors.HexColor("#1B2A22"),
                                      colors.HexColor("#C84B31"), colors.HexColor("#5C6470"),
                                      colors.HexColor("#DEDAD2"))
    st_eyebrow = ParagraphStyle("eyebrow", fontName="Courier-Bold", fontSize=8.5, leading=11, textColor=terra)
    st_h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=24, leading=27, textColor=char, spaceAfter=6)
    st_lead = ParagraphStyle("lead", fontName="Helvetica", fontSize=10.5, leading=15, textColor=char, spaceAfter=4)
    st_small = ParagraphStyle("small", fontName="Helvetica", fontSize=8.5, leading=12, textColor=mut)
    st_h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13.5, leading=16, textColor=forest, spaceBefore=8, spaceAfter=2)
    st_intro = ParagraphStyle("intro", fontName="Helvetica-Oblique", fontSize=9.5, leading=13, textColor=mut, spaceAfter=4)
    st_item = ParagraphStyle("item", fontName="Helvetica", fontSize=9.5, leading=13, textColor=char, alignment=TA_LEFT)

    def header_footer(canvas, doc):
        canvas.saveState()
        w, h = letter
        canvas.setFillColor(forest)
        canvas.rect(0, h - 0.45 * inch, w, 0.45 * inch, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 9.5)
        canvas.drawString(0.75 * inch, h - 0.29 * inch, "HCOB Property Services")
        canvas.setFont("Courier-Bold", 8)
        canvas.drawRightString(w - 0.75 * inch, h - 0.29 * inch, "ESTATE CLEANOUTS  ·  BALTIMORE, MD")
        canvas.setFillColor(mut)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(0.75 * inch, 0.5 * inch, "General information, not legal advice. Ask the estate's attorney about your situation.")
        canvas.drawRightString(w - 0.75 * inch, 0.5 * inch, f"(410) 870-9347  ·  hcobnetwork.com/estate-cleanout  ·  Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.85 * inch, bottomMargin=0.8 * inch,
                            title="Clearing a Parent's Home in Maryland — Executor Checklist",
                            author="HCOB Property Services", subject="Estate cleanout checklist for Maryland families")
    story = [
        Paragraph("EXECUTOR CHECKLIST", st_eyebrow),
        Paragraph("Clearing a Parent's Home in Maryland", st_h1),
        Paragraph("A step-by-step list for families and personal representatives: what to secure first, what to keep, "
                  "who to call, how to sort a full house, and how to get it emptied, cleaned and ready to list.", st_lead),
        Paragraph("Print it, tape it to the fridge in the house, and check items off as you go. Pages 1 to 3 are the "
                  "paperwork; pages 3 and 4 are the sort and the cleanout.", st_small),
        Spacer(1, 10),
    ]
    box_style = TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (0, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, line),
    ])
    for idx, (title, intro, items) in enumerate(CHECKLIST):
        rows = []
        for it in items:
            box = Table([[""]], colWidths=[11], rowHeights=[11])
            box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.9, forest)]))
            rows.append([box, Paragraph(it, st_item)])
        t = Table(rows, colWidths=[22, None])
        t.setStyle(box_style)
        block = [Paragraph(title, st_h2), Paragraph(intro, st_intro), t, Spacer(1, 8)]
        if len(items) <= 6:
            story.append(KeepTogether(block))
        else:
            story.extend(block)
        if idx == 3:
            story.append(PageBreak())
    story += [
        Spacer(1, 6),
        Paragraph("WHEN YOU'RE READY", st_eyebrow),
        Paragraph("One quote. Emptied and cleaned.", st_h2),
        Paragraph("Send doorway photos of every room to <b>hcobnetwork.com/estate-cleanout</b> or text them to "
                  "<b>(410) 870-9347</b>. You get a real price with no walkthrough, and the quote is the price. Published "
                  "junk loads $125 to $695, labor $150/hr, deep cleaning from $200. Vetted crews, GPS-verified arrival, "
                  "confidentiality agreement on every job. Nothing leaves without your say-so.", st_item),
    ]
    doc.build(story, onFirstPage=header_footer, onLaterPages=header_footer)
    return buf.getvalue()


def _pdf_bytes() -> bytes:
    global _PDF_CACHE
    if _PDF_CACHE is None:
        _PDF_CACHE = _build_pdf()
    return _PDF_CACHE


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.get("/checklist.pdf")
async def estate_checklist_pdf():
    return Response(
        content=_pdf_bytes(), media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{PDF_FILENAME}"',
                 "Cache-Control": "public, max-age=3600", "X-Robots-Tag": "noindex"},
    )


class ChecklistIn(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    name: Optional[str] = Field(default=None, max_length=120)
    role: Optional[str] = Field(default=None, max_length=60)
    website: Optional[str] = None  # honeypot


@router.post("/checklist")
async def estate_checklist_lead(payload: ChecklistIn, request: Request):
    if (payload.website or "").strip():
        return {"ok": True, "download_url": PDF_PATH, "emailed": False}
    email = payload.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    name = (payload.name or "").strip()[:120]
    role = payload.role if payload.role in ROLES else None
    ip = (request.client.host if request.client else "") or "unknown"
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    if await db.quote_requests.count_documents({"ip": ip, "source": "estate_checklist", "created_at": {"$gte": since}}) >= 5:
        raise HTTPException(429, "Too many requests. Please call or text 410-870-9347 directly.")

    now = _now_iso()
    quote_id = f"qr_{uuid.uuid4().hex[:12]}"
    qr_doc = {
        "quote_id": quote_id,
        "name": name or email.split("@")[0],
        "phone": "",
        "email": email,
        "service": "ESTATE CLEANOUT — Executor checklist download",
        "timeline": None,
        "message": "\n".join([
            "ESTATE CLEANOUT lead magnet: downloaded \"Clearing a Parent's Home in Maryland\" checklist",
            f"Role: {role or '—'}",
            "No phone yet — follow up by email with a photo-quote invite.",
        ]),
        "address": None,
        "status": "new",
        "admin_note": None,
        "source": "estate_checklist",
        "checklist_role": role,
        "sms_consent": False,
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
    try:
        from routes.crm import create_lead_from_quote_request
        await create_lead_from_quote_request(qr_doc)
    except Exception:
        logger.exception("CRM mirror for estate checklist lead failed (non-fatal)")

    download_url = f"{_public_base()}{PDF_PATH}"
    await notify_admins(f"ESTATE CLEANOUT checklist: {qr_doc['name']}", f"{email}{(' · ' + role) if role else ''}", url="/ops/quotes")
    notify_sent = await email_admins(
        f"[ESTATE CLEANOUT] Checklist download — {qr_doc['name']}",
        "New executor checklist lead",
        f"<p>{qr_doc['name']} · <a href='mailto:{email}'>{email}</a>{(' · ' + role) if role else ''}</p>"
        "<p>They downloaded the Maryland estate checklist from /estate-cleanout. No phone yet — follow up by email "
        "and invite them to send photos for a quote.</p>",
        cta_label="Open lead inbox", cta_url=f"{_public_base()}/ops/quotes",
    )
    email_sent = await _send_client_email(
        email, "Your checklist: Clearing a Parent's Home in Maryland",
        "Here's your executor checklist",
        f"<p style='margin:0 0 14px'>{('Hi ' + name.split(' ')[0] + ', t') if name else 'T'}hanks for downloading. "
        "The checklist covers what to secure first, Maryland's personal representative rules in plain language, the "
        "paperwork to keep, who to notify, a six-pile sort plan and how to get the house emptied and listing-ready.</p>"
        "<p style='margin:0 0 14px'>When you're ready for a price, send doorway photos of every room at "
        "<a href='https://hcobnetwork.com/estate-cleanout#quote'>hcobnetwork.com/estate-cleanout</a> or text them to "
        "<a href='tel:4108709347'>(410) 870-9347</a>. No walkthrough, and the quote is the price.</p>"
        "<p style='margin:0'>General information, not legal advice. Ask the estate's attorney about your situation.</p>",
        cta_label="Download the checklist (PDF)", cta_url=download_url,
    )
    await db.quote_requests.update_one(
        {"quote_id": quote_id},
        {"$set": {"notify_sent": bool(notify_sent), "customer_email_sent": bool(email_sent)}},
    )
    await db.fresh_start_events.insert_one({"page": "estate_cleanout", "event": "checklist_download", "at": now, "ip": ip})
    return {"ok": True, "download_url": PDF_PATH, "emailed": bool(email_sent)}
