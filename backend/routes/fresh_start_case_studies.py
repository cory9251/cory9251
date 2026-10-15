"""Fresh Start — "Real Work" anonymized case studies (spec Oct 2026).

Admin-editable records rendered on /fresh-start below the Before & After
gallery. The page is a static file, so the current published set is also
BAKED into the HTML between <!-- CASE_STUDIES:START/END --> markers whenever
staff save — the static source stays crawlable with JS disabled, and the
browser re-hydrates from the API so edits show instantly without a deploy.
No Review/AggregateRating schema by design (quotes are anonymized).
"""
import asyncio
import html
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import require_admin
from routes.cleaning import _resize_and_crop, GALLERY_ALLOWED_MIME, GALLERY_MAX_BYTES

router = APIRouter(prefix="/fresh-start", tags=["fresh-start-case-studies"])

STATIC_PAGE = Path(__file__).resolve().parents[2] / "frontend" / "public" / "fresh-start" / "index.html"
START, END = "<!-- CASE_STUDIES:START -->", "<!-- CASE_STUDIES:END -->"
PUBLIC_FIELDS = {"_id": 0, "before_data": 0, "after_data": 0}

# Launch record — bracketed values in the spec were filled with safe,
# non-identifying placeholders for Cory to confirm/edit in the admin.
SEED = {
    "case_id": "cs_launch_room",
    "title": "The Room Nobody Wanted to Walk Into",
    "area": "West Baltimore rowhome",
    "duration": "One day",
    "services": ["Junk & Clutter Removal", "Deep Cleaning", "Carpet & Odor Treatment"],
    "stats": [{"value": "3", "label": "truckloads removed"},
              {"value": "1", "label": "day on site"},
              {"value": "4", "label": "rooms reset"}],
    "situation": "A back bedroom and the hallway beside it had been closed off for a couple of years. "
                 "What started as storage became floor-to-ceiling, and the door stayed shut because opening it "
                 "meant explaining it. The rest of the home was lived in and loved — this one room was the weight.",
    "approach": "We cleared first, with the homeowner pointing out what stayed before anything left the house. "
                "Keepsakes, paperwork and anything that looked like it mattered went into labeled bins by the front door. "
                "Once the floor was visible, the deep clean started: walls, baseboards, window tracks, closet shelving. "
                "Carpet extraction and odor treatment ran last, so the room dried while we swept the hallway.",
    "outcome": "By late afternoon the door was open and the light was on. The homeowner moved a reading chair in "
               "that evening. Nothing identifiable left the property, and nobody on the block knew a crew had been there.",
    "quote": "",
    "quote_attribution": "",
    "published": True,
    "order": 1,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def ensure_case_study_seed() -> None:
    if await db.fresh_start_case_studies.count_documents({}) == 0:
        await db.fresh_start_case_studies.insert_one({**SEED, "created_at": _now_iso(), "updated_at": _now_iso()})


async def _published() -> List[dict]:
    return await db.fresh_start_case_studies.find(
        {"published": True}, PUBLIC_FIELDS).sort([("order", 1), ("created_at", 1)]).to_list(50)


# ---------------------------------------------------------------------------
# Shared renderer (mirrored in the page's JS) — markup baked into the static HTML
# ---------------------------------------------------------------------------
def _e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def render_case_study_html(cs: dict, idx: int) -> str:
    imgs = ""
    before, after = cs.get("before_id"), cs.get("after_id")
    if before or after:
        parts = []
        for role, pid in (("before", before), ("after", after)):
            if not pid:
                continue
            alt = f"{'Cluttered room before' if role == 'before' else 'Cleared and cleaned room after'} HCOB Property Services cleanout"
            parts.append(
                f'<figure class="cs-img {role}"><img src="/api/fresh-start/case-studies/{_e(pid)}.jpg" alt="{alt}" '
                f'loading="lazy" decoding="async" /><figcaption>{role.upper()}</figcaption></figure>')
        imgs = f'<div class="cs-imgs {"single" if len(parts) == 1 else ""}">{"".join(parts)}</div>'
    pills = "".join(f'<span class="cs-pill">{_e(s)}</span>' for s in cs.get("services") or [])
    stats = "".join(
        f'<div class="cs-stat"><div class="v">{_e(st.get("value"))}</div><div class="l">{_e(st.get("label"))}</div></div>'
        for st in (cs.get("stats") or [])[:4] if st.get("value"))
    stats_html = f'<div class="cs-stats">{stats}</div>' if stats else ""
    meta = " &middot; ".join(_e(x) for x in (cs.get("area"), cs.get("duration")) if x)
    quote = ""
    if (cs.get("quote") or "").strip():
        attr = f'<cite>{_e(cs.get("quote_attribution"))}</cite>' if (cs.get("quote_attribution") or "").strip() else ""
        quote = f'<blockquote class="cs-quote"><p>&ldquo;{_e(cs["quote"].strip())}&rdquo;</p>{attr}</blockquote>'
    blocks = "".join(
        f'<div class="cs-block"><h4>{label}</h4><p>{_e(cs.get(key))}</p></div>'
        for key, label in (("situation", "The situation"), ("approach", "What we did"), ("outcome", "The result"))
        if (cs.get(key) or "").strip())
    return (
        f'<article class="cs" data-testid="fs-case-study-{idx}">{imgs}'
        f'<div class="cs-body"><div class="cs-eyebrow">Case study</div>'
        f'<h3 class="cs-title">{_e(cs.get("title"))}</h3>'
        + (f'<div class="cs-meta">{meta}</div>' if meta else "")
        + (f'<div class="cs-pills">{pills}</div>' if pills else "")
        + stats_html + f'<div class="cs-text">{blocks}</div>' + quote + "</div></article>"
    )


def _bake_sync(published: List[dict]) -> bool:
    if not STATIC_PAGE.exists():
        return False
    original = text = STATIC_PAGE.read_text(encoding="utf-8")
    if START not in text or END not in text:
        return False
    body = "\n      ".join(render_case_study_html(cs, i + 1) for i, cs in enumerate(published))
    s, e = text.index(START) + len(START), text.index(END)
    text = text[:s] + "\n      " + body + "\n      " + text[e:]
    text = re.sub(r'<section id="real-work" class="real-work( hide)?"',
                  '<section id="real-work" class="real-work%s"' % ("" if published else " hide"), text, count=1)
    if text != original:  # skip no-op writes (dev server live-reloads on any public/ change)
        STATIC_PAGE.write_text(text, encoding="utf-8")
    return True


async def bake_static_page() -> bool:
    try:
        return await asyncio.to_thread(_bake_sync, await _published())
    except Exception as exc:  # production image may be read-only — the API hydration still applies
        logger.info(f"case study static bake skipped: {exc}")
        return False


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
@router.get("/case-studies")
async def case_studies_public():
    return {"items": await _published()}


@router.get("/case-studies/{photo_id}.jpg")
async def case_study_image(photo_id: str):
    doc = await db.fresh_start_case_studies.find_one(
        {"$or": [{"before_id": photo_id}, {"after_id": photo_id}]},
        {"before_id": 1, "after_id": 1, "before_data": 1, "after_data": 1})
    if not doc:
        raise HTTPException(404, "Photo not found")
    data = doc.get("before_data") if doc.get("before_id") == photo_id else doc.get("after_data")
    if not data:
        raise HTTPException(404, "Photo not found")
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
class StatIn(BaseModel):
    value: str = Field(default="", max_length=12)
    label: str = Field(default="", max_length=40)


class CaseStudyIn(BaseModel):
    title: str = Field(min_length=2, max_length=90)
    area: str = Field(default="", max_length=60)
    duration: str = Field(default="", max_length=40)
    services: List[str] = Field(default_factory=list)
    stats: List[StatIn] = Field(default_factory=list)
    situation: str = Field(default="", max_length=900)
    approach: str = Field(default="", max_length=1200)
    outcome: str = Field(default="", max_length=900)
    quote: str = Field(default="", max_length=500)
    quote_attribution: str = Field(default="", max_length=80)
    published: bool = False
    order: int = Field(default=1, ge=0, le=999)


def _clean(payload: CaseStudyIn) -> dict:
    d = payload.model_dump()
    d["services"] = [s.strip()[:40] for s in d["services"] if s.strip()][:6]
    d["stats"] = [s for s in d["stats"] if s["value"].strip()][:4]
    for k in ("title", "area", "duration", "situation", "approach", "outcome", "quote", "quote_attribution"):
        d[k] = d[k].strip()
    return d


@router.get("/admin/case-studies")
async def case_studies_admin_list(admin: dict = Depends(require_admin)):
    items = await db.fresh_start_case_studies.find({}, PUBLIC_FIELDS).sort([("order", 1), ("created_at", 1)]).to_list(100)
    return {"items": items, "static_bake_available": STATIC_PAGE.exists()}


@router.post("/admin/case-studies")
async def case_study_create(payload: CaseStudyIn, admin: dict = Depends(require_admin)):
    doc = {**_clean(payload), "case_id": f"cs_{uuid.uuid4().hex[:10]}", "created_at": _now_iso(), "updated_at": _now_iso()}
    await db.fresh_start_case_studies.insert_one(doc)
    await bake_static_page()
    doc.pop("_id", None)
    return {"ok": True, "item": doc}


@router.put("/admin/case-studies/{case_id}")
async def case_study_update(case_id: str, payload: CaseStudyIn, admin: dict = Depends(require_admin)):
    res = await db.fresh_start_case_studies.update_one(
        {"case_id": case_id}, {"$set": {**_clean(payload), "updated_at": _now_iso()}})
    if not res.matched_count:
        raise HTTPException(404, "Case study not found")
    await bake_static_page()
    return {"ok": True, "item": await db.fresh_start_case_studies.find_one({"case_id": case_id}, PUBLIC_FIELDS)}


@router.delete("/admin/case-studies/{case_id}")
async def case_study_delete(case_id: str, admin: dict = Depends(require_admin)):
    res = await db.fresh_start_case_studies.delete_one({"case_id": case_id})
    if not res.deleted_count:
        raise HTTPException(404, "Case study not found")
    await bake_static_page()
    return {"ok": True}


@router.post("/admin/case-studies/{case_id}/image")
async def case_study_image_upload(
    case_id: str,
    role: str = Form(...),
    file: UploadFile = File(...),
    admin: dict = Depends(require_admin),
):
    if role not in ("before", "after"):
        raise HTTPException(400, "role must be before or after")
    if not await db.fresh_start_case_studies.find_one({"case_id": case_id}, {"_id": 1}):
        raise HTTPException(404, "Case study not found")
    if file.content_type not in GALLERY_ALLOWED_MIME:
        raise HTTPException(400, f"Unsupported type {file.content_type or 'unknown'}")
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Empty file")
    if len(raw) > GALLERY_MAX_BYTES:
        raise HTTPException(413, "Photo too large — keep it under 15 MB")
    try:
        data = await asyncio.to_thread(_resize_and_crop, raw)
    except Exception as exc:
        logger.error(f"case study image resize failed: {exc}")
        raise HTTPException(400, "Could not process that photo — try a different file.")
    # Opaque id — original filename is deliberately never stored (could identify a household).
    photo_id = f"csp_{uuid.uuid4().hex[:12]}"
    await db.fresh_start_case_studies.update_one(
        {"case_id": case_id}, {"$set": {f"{role}_id": photo_id, f"{role}_data": data, "updated_at": _now_iso()}})
    await bake_static_page()
    return {"ok": True, "photo_id": photo_id}


@router.delete("/admin/case-studies/{case_id}/image/{role}")
async def case_study_image_delete(case_id: str, role: str, admin: dict = Depends(require_admin)):
    if role not in ("before", "after"):
        raise HTTPException(400, "role must be before or after")
    res = await db.fresh_start_case_studies.update_one(
        {"case_id": case_id}, {"$unset": {f"{role}_id": "", f"{role}_data": ""}, "$set": {"updated_at": _now_iso()}})
    if not res.matched_count:
        raise HTTPException(404, "Case study not found")
    await bake_static_page()
    return {"ok": True}


@router.post("/admin/case-studies/bake")
async def case_study_bake(admin: dict = Depends(require_admin)):
    return {"ok": await bake_static_page()}
