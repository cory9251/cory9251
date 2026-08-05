"""Iter86 helper: verify abandoned-quote followup flag gets set (h1)."""
import asyncio, os, sys
from datetime import datetime, timezone, timedelta
import requests
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
fe = dotenv_values("/app/frontend/.env")
API = fe["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
cli = AsyncIOMotorClient(be["MONGO_URL"])
db = cli[be["DB_NAME"]]


async def main():
    s = requests.Session()
    q = s.post(f"{API}/cleaning/quote", json={"service_type": "routine", "bedrooms": 2,
        "full_baths": 1, "half_baths": 0, "addons": [], "zip": "21201"}).json()
    qid = q["quote_id"]
    s.post(f"{API}/cleaning/quote/{qid}/email", json={"email": "TEST_abandon@example.com"})
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    await db.cleaning_quotes.update_one({"quote_id": qid}, {"$set": {"created_at": old}})

    la = s.post(f"{API}/auth/login", json={"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"})
    assert la.status_code == 200, la.text[:200]
    r = s.post(f"{API}/cleaning/admin/followups/run")
    print("followups run ->", r.status_code, r.json())
    doc = await db.cleaning_quotes.find_one({"quote_id": qid})
    print("followups flags:", doc.get("followups"))
    ok = bool((doc.get("followups") or {}).get("h1"))
    print("H1 FLAG SET:", ok)
    await db.cleaning_quotes.delete_one({"quote_id": qid})
    return 0 if ok else 1


sys.exit(asyncio.run(main()))
