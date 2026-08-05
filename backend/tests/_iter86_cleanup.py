"""Iter86 cleanup: remove test data created by the cleaning funnel test run."""
import asyncio
from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

be = dotenv_values("/app/backend/.env")
db = AsyncIOMotorClient(be["MONGO_URL"])[be["DB_NAME"]]

START = "2026-08-05T19:40:00"  # test window start (UTC ISO prefix compare)
KEEP = {"clq_59d38c8ca851", "clq_15e0c0e7e97a"}  # pre-existing main-agent quotes


async def main():
    # report saved email from UI save flow
    ui = await db.cleaning_quotes.find_one({"email": "TEST_uisave@example.com"})
    print("UI save-quote email stored:", bool(ui))

    cfg = await db.cleaning_settings.find_one({"_id": "cleaning"}) or {}
    print("config now:", {k: v for k, v in cfg.items() if k in ("base_price", "show_insured", "reviews")})

    # quote_requests + CRM mirrors
    qrs = await db.quote_requests.find({"name": {"$regex": "^TEST_"}}).to_list(500)
    print("quote_requests to delete:", len(qrs))
    for qr in qrs:
        await db.va_leads.delete_many({"prospect_name": qr["name"]})
    r = await db.quote_requests.delete_many({"name": {"$regex": "^TEST_"}})
    print("quote_requests deleted:", r.deleted_count)
    r = await db.va_leads.delete_many({"prospect_name": {"$regex": "^TEST_"}})
    print("va_leads deleted:", r.deleted_count)

    r = await db.cleaning_quotes.delete_many({
        "created_at": {"$gte": START}, "quote_id": {"$nin": list(KEEP)}})
    print("cleaning_quotes deleted:", r.deleted_count)
    r = await db.cleaning_events.delete_many({"at": {"$gte": START}})
    print("cleaning_events deleted:", r.deleted_count)

    print("remaining cleaning_quotes:", await db.cleaning_quotes.count_documents({}))
    print("remaining cleaning_events:", await db.cleaning_events.count_documents({}))
    print("remaining TEST_ quote_requests:", await db.quote_requests.count_documents({"name": {"$regex": "^TEST_"}}))


asyncio.run(main())
