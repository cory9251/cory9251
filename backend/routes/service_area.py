"""Service Area page: admin-editable core ZIP groups, ZIP checker (server-side
classification + logging), and CSV export of every ZIP entered."""
import csv
import io
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import db, logger
from auth_deps import require_admin

router = APIRouter(prefix="/service-area", tags=["service-area"])

SETTINGS_ID = "service_area"
MD_ZIP_MIN, MD_ZIP_MAX = 20601, 21930
# Federal facilities carrying 203xx–205xx codes but physically in Maryland.
MD_FEDERAL_ZIPS = {"20331", "20335", "20395", "20588", "20597"}

DEFAULT_GROUPS = [
    {"name": "Gwynn Oak & Woodlawn", "communities": "Gwynn Oak, Windsor Mill, Woodlawn", "zips": ["21207", "21244"]},
    {"name": "Pikesville & Northwest", "communities": "Pikesville, Randallstown, Stevenson, Mount Washington, Park Heights", "zips": ["21208", "21209", "21215", "21133", "21153"]},
    {"name": "Catonsville & Southwest", "communities": "Catonsville, Halethorpe, Irvington, Arbutus", "zips": ["21228", "21227", "21229"]},
    {"name": "Ellicott City & Howard County", "communities": "Ellicott City", "zips": ["21043"]},
    {"name": "West Baltimore", "communities": "Walbrook, Sandtown, Franklin Square, Edmondson", "zips": ["21216", "21217", "21223"]},
    {"name": "North & Central Baltimore", "communities": "Roland Park, Hampden, Govans, Charles Village, Remington", "zips": ["21210", "21211", "21212", "21218"]},
    {"name": "Downtown & South Baltimore", "communities": "Downtown, Inner Harbor, Federal Hill, Locust Point", "zips": ["21201", "21202", "21230"]},
]

RESULT_COPY = {
    "core": "Yes — you're in our core service area. We work your neighborhood every week, so we can usually get to you fast.",
    "maryland": "Yes — we serve your area. Scheduling takes a little more lead time outside our core ring, but you get the same crews and the same prices.",
    "outside": "We're Maryland only right now — sorry we can't help with this one.",
}


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    communities: str = Field(default="", max_length=300)
    zips: List[str] = Field(default_factory=list)


class ConfigIn(BaseModel):
    groups: List[GroupIn]


class CheckIn(BaseModel):
    zip: str = Field(max_length=16)
    source: Optional[str] = Field(default=None, max_length=64)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def get_config() -> dict:
    doc = await db.service_area_settings.find_one({"_id": SETTINGS_ID}, {"_id": 0})
    groups = (doc or {}).get("groups") or DEFAULT_GROUPS
    return {"groups": groups, "updated_at": (doc or {}).get("updated_at")}


def core_zips(groups: list) -> set:
    return {z for g in groups for z in (g.get("zips") or [])}


def classify(zip_code: str, core: set) -> Optional[str]:
    """'core' | 'maryland' | 'outside' | None (invalid)."""
    z = (zip_code or "").strip()
    if not re.fullmatch(r"\d{5}", z):
        return None
    if z in core:
        return "core"
    if MD_ZIP_MIN <= int(z) <= MD_ZIP_MAX or z in MD_FEDERAL_ZIPS:
        return "maryland"
    return "outside"


# ── Public ────────────────────────────────────────────────────────────────────

@router.get("/config")
async def public_config():
    cfg = await get_config()
    groups = [{"name": g["name"], "communities": g.get("communities", ""), "zips": g.get("zips", [])} for g in cfg["groups"]]
    return {"groups": groups, "core_zips": sorted(core_zips(groups)), "md_range": [MD_ZIP_MIN, MD_ZIP_MAX], "md_federal_zips": sorted(MD_FEDERAL_ZIPS)}


@router.post("/check")
async def check_zip(payload: CheckIn, request: Request):
    cfg = await get_config()
    result = classify(payload.zip, core_zips(cfg["groups"]))
    if result is None:
        raise HTTPException(status_code=422, detail="Enter a 5-digit ZIP code.")
    z = payload.zip.strip()
    try:
        await db.service_area_checks.insert_one({
            "id": f"zc_{uuid.uuid4().hex[:12]}",
            "zip": z,
            "result": result,
            "in_core": result == "core",
            "in_md": result in ("core", "maryland"),
            "source": payload.source or "service-area",
            "referrer": (request.headers.get("referer") or "")[:300],
            "created_at": _now_iso(),
        })
    except Exception as e:  # logging must never block the answer
        logger.warning("service-area check log failed: %s", e)
    group = next((g["name"] for g in cfg["groups"] if z in (g.get("zips") or [])), None)
    return {"zip": z, "result": result, "serviceable": result != "outside", "group": group, "message": RESULT_COPY[result]}


# ── Admin ─────────────────────────────────────────────────────────────────────

@router.get("/admin/overview")
async def admin_overview(admin: dict = Depends(require_admin)):
    cfg = await get_config()
    core = core_zips(cfg["groups"])
    total = await db.service_area_checks.count_documents({})
    by_result = {r["_id"]: r["n"] async for r in db.service_area_checks.aggregate([{"$group": {"_id": "$result", "n": {"$sum": 1}}}])}
    top_non_core = [
        {"zip": r["_id"], "count": r["n"], "result": r["result"]}
        async for r in db.service_area_checks.aggregate([
            {"$match": {"result": {"$ne": "core"}}},
            {"$group": {"_id": "$zip", "n": {"$sum": 1}, "result": {"$first": "$result"}}},
            {"$sort": {"n": -1, "_id": 1}},
            {"$limit": 25},
        ])
    ]
    recent = await db.service_area_checks.find({}, {"_id": 0}).sort("created_at", -1).to_list(length=100)
    return {"config": cfg, "core_zip_count": len(core), "stats": {"total": total, "by_result": by_result, "top_non_core": top_non_core}, "recent": recent}


@router.put("/admin/config")
async def admin_update_config(payload: ConfigIn, admin: dict = Depends(require_admin)):
    groups = []
    for g in payload.groups:
        zips = []
        for raw in g.zips:
            for z in re.split(r"[\s,;]+", raw.strip()):
                if not z:
                    continue
                if not re.fullmatch(r"\d{5}", z):
                    raise HTTPException(status_code=422, detail=f"'{z}' is not a 5-digit ZIP code ({g.name}).")
                if z not in zips:
                    zips.append(z)
        groups.append({"name": g.name.strip(), "communities": g.communities.strip(), "zips": zips})
    if not groups:
        raise HTTPException(status_code=422, detail="At least one area group is required.")
    await db.service_area_settings.update_one(
        {"_id": SETTINGS_ID},
        {"$set": {"groups": groups, "updated_at": _now_iso(), "updated_by": admin.get("user_id")}},
        upsert=True,
    )
    return await get_config()


@router.get("/admin/log.csv")
async def admin_log_csv(admin: dict = Depends(require_admin)):
    rows = await db.service_area_checks.find({}, {"_id": 0}).sort("created_at", -1).to_list(length=50000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["timestamp_utc", "zip", "result", "in_core", "in_maryland", "source", "referrer"])
    for r in rows:
        w.writerow([r.get("created_at"), r.get("zip"), r.get("result"), r.get("in_core"), r.get("in_md"), r.get("source"), r.get("referrer")])
    buf.seek(0)
    fname = f"service-area-zip-checks-{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
