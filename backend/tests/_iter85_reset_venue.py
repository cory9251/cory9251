"""Reset buildday venue/announcement flag to launch state (test helper)."""
import asyncio
import sys
sys.path.insert(0, "/app/backend")
from config import db  # noqa: E402


async def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "venue"
    if mode == "venue":
        await db.buildday_settings.update_one(
            {"_id": "buildday"},
            {"$set": {"venue_name": "", "venue_address": "", "location_email_sent_at": None}},
        )
    else:  # full cleanup
        await db.buildday_settings.update_one(
            {"_id": "buildday"},
            {"$set": {"venue_name": "", "venue_address": "", "location_email_sent_at": None,
                      "bags_stocked": 0, "dropoff_locations": [],
                      "contact_email": "Cory@hcobnetwork.com", "volunteer_link": "/login",
                      "event_time_label": "Saturday, August 15 | 10 AM - 1 PM"},
             "$unset": {"onepager_b64": "", "onepager_filename": ""}},
        )
        from routes.buildday import DEFAULT_FAQS
        await db.buildday_settings.update_one({"_id": "buildday"}, {"$set": {"faqs": DEFAULT_FAQS}})
        r1 = await db.buildday_registrations.delete_many({"email": {"$regex": "^test_", "$options": "i"}})
        r2 = await db.buildday_sponsors.delete_many({"name": {"$regex": "^TEST ", "$options": "i"}})
        r3 = await db.quote_requests.delete_many({"name": {"$regex": "^TEST ", "$options": "i"}})
        print("deleted regs", r1.deleted_count, "sponsors", r2.deleted_count, "quotes", r3.deleted_count)
    print("settings:", await db.buildday_settings.find_one({"_id": "buildday"}, {"onepager_b64": 0}))
    print("regs:", await db.buildday_registrations.count_documents({}),
          "sponsors:", await db.buildday_sponsors.count_documents({}))


asyncio.run(main())
