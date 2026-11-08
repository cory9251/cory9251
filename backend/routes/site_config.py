"""Homepage content config: six core service cards (editable destination URLs/prices) and the
single shared services list that drives BOTH the capability strip and the quote-form dropdown."""
import re
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from config import db
from auth_deps import require_admin

router = APIRouter(prefix="/site", tags=["site"])
SETTINGS_ID = "homepage"


def slugify(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:60]


DEFAULT_SERVICES = [
    ("Junk Removal", False), ("Deep Cleaning", False), ("Move-Out Cleaning", False), ("Carpet Cleaning", False),
    ("Whole House Cleanout", False), ("Declutter", False),
    ("Routine Cleaning", True), ("Commercial Cleaning", True), ("Estate Cleanouts", True), ("Pressure Washing", True),
    ("Painting", True), ("Handyman Services", True), ("Flooring", True), ("Drywall", True), ("Carpentry", True),
    ("Landscaping", True), ("Property Maintenance", True), ("Roofing & Windows", True), ("Virtual & Admin Services", True),
    ("Other (I'll explain in notes)", False),
]

DEFAULT_CONFIG = {
    "services": [{"slug": "other" if l.startswith("Other") else slugify(l), "label": l, "strip": s} for l, s in DEFAULT_SERVICES],
    "core_services": [
        {"slug": "junk-removal", "title": "Junk Removal", "desc": "Furniture, appliances, garage and basement cleanouts, construction debris. We do all the lifting.", "price": "From $125", "href": "/junk-removal"},
        {"slug": "deep-cleaning", "title": "Deep Cleaning", "desc": "Baseboards, grout, fixtures, cabinet fronts, window tracks — the buildup routine cleaning never reaches.", "price": "From $200", "href": "/deep-cleaning"},
        {"slug": "move-out-cleaning", "title": "Move-Out Cleaning", "desc": "Deposit-ready. Inside cabinets, inside appliances, every surface, top to bottom.", "price": "", "href": "/move-out-cleaning"},
        {"slug": "carpet-cleaning", "title": "Carpet Cleaning", "desc": "Deep extraction, stain treatment, and odor elimination — including pet and smoke odor.", "price": "", "href": "/carpet-cleaning"},
        {"slug": "whole-house-cleanout", "title": "Whole House Cleanout", "desc": "Clear it out, deep clean it, treat the carpets. One crew, usually one day.", "price": "", "href": "/whole-house-cleanout"},
        {"slug": "declutter", "title": "Declutter", "desc": "Judgment-free help getting a space back. You decide what stays, we handle the rest.", "price": "", "href": "/hoarding-cleanup"},
    ],
}

# One-time link migration for configs saved before /hoarding-cleanup existed.
LINK_MIGRATIONS = {"declutter": ("/fresh-start", "/hoarding-cleanup"), "move-out-cleaning": ("/cleaning", "/move-out-cleaning"), "carpet-cleaning": ("/fresh-start", "/carpet-cleaning"), "whole-house-cleanout": ("/fresh-start", "/whole-house-cleanout")}


class ServiceIn(BaseModel):
    label: str = Field(min_length=2, max_length=60)
    strip: bool = False


class CoreServiceIn(BaseModel):
    slug: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=2, max_length=60)
    desc: str = Field(min_length=2, max_length=240)
    price: str = Field(default="", max_length=40)
    href: str = Field(min_length=1, max_length=300)


class HomepageConfigIn(BaseModel):
    services: List[ServiceIn]
    core_services: List[CoreServiceIn]


async def get_homepage_config() -> dict:
    doc = await db.site_settings.find_one({"_id": SETTINGS_ID}, {"_id": 0})
    if not doc:
        return {**DEFAULT_CONFIG, "updated_at": None}
    cards = doc.get("core_services") or DEFAULT_CONFIG["core_services"]
    migrated = False
    for c in cards:
        old, new = LINK_MIGRATIONS.get(c.get("slug"), (None, None))
        if old and c.get("href") == old:
            c["href"] = new
            migrated = True
    if migrated:
        await db.site_settings.update_one({"_id": SETTINGS_ID}, {"$set": {"core_services": cards}})
    return {"services": doc.get("services") or DEFAULT_CONFIG["services"], "core_services": cards, "updated_at": doc.get("updated_at")}


@router.get("/homepage")
async def public_homepage_config():
    return await get_homepage_config()


@router.put("/admin/homepage")
async def admin_update_homepage(payload: HomepageConfigIn, admin: dict = Depends(require_admin)):
    services, seen = [], set()
    for s in payload.services:
        label = s.label.strip()
        slug = "other" if label.lower().startswith("other") else slugify(label)
        if not slug or slug in seen:
            raise HTTPException(status_code=422, detail=f"Duplicate or invalid service: '{label}'")
        seen.add(slug)
        services.append({"slug": slug, "label": label, "strip": bool(s.strip)})
    if len(services) < 2:
        raise HTTPException(status_code=422, detail="At least two services are required.")
    cards = []
    for c in payload.core_services:
        href = c.href.strip()
        if not (href.startswith("/") or href.startswith("https://") or href.startswith("http://")):
            raise HTTPException(status_code=422, detail=f"Card '{c.title}': link must start with / or https://")
        if c.slug not in seen:
            raise HTTPException(status_code=422, detail=f"Card '{c.title}': service '{c.slug}' is not in the services list.")
        cards.append({"slug": c.slug, "title": c.title.strip(), "desc": c.desc.strip(), "price": c.price.strip(), "href": href})
    if len(cards) != 6:
        raise HTTPException(status_code=422, detail="Exactly six core service cards are required.")
    await db.site_settings.update_one(
        {"_id": SETTINGS_ID},
        {"$set": {"services": services, "core_services": cards, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": admin.get("user_id")}},
        upsert=True,
    )
    return await get_homepage_config()
