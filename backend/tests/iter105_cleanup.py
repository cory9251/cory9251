# Cleanup for iteration 105: delete only records created by this run (by exact names / ids)
from pymongo import MongoClient
db = MongoClient("mongodb://localhost:27017")["test_database"]
names = ["TEST_Junk Lead", "TEST_Junk Lead2", "TEST_Cleaning Callback", "TEST_MoveOut Callback", "TEST_Deep Callback",
         "TEST_Home Quote", "TEST_PM Quote", "TEST_Checklist", "TEST_UI Spam", "Linda Urgent TESTUI"]
docs = list(db.quote_requests.find({"name": {"$in": names}, "created_at": {"$gte": "2026-11-10T02:50"}}, {"_id": 0, "quote_id": 1, "name": 1, "junk_removal_id": 1, "email": 1}))
ids = [d["quote_id"] for d in docs]
print("deleting", len(ids), [d["name"] for d in docs])
print("va_leads", db.va_leads.delete_many({"quote_request_id": {"$in": ids}}).deleted_count)
jr = [d["junk_removal_id"] for d in docs if d.get("junk_removal_id")]
print("junk", db.junk_removal_requests.delete_many({"request_id": {"$in": jr}}).deleted_count)
ck = [d["email"] for d in docs if d["name"] == "TEST_Checklist" and d.get("email")]
for coll in db.list_collection_names():
    if "checklist" in coll and ck:
        print(coll, db[coll].delete_many({"email": {"$in": ck}}).deleted_count)
print("notifications", db.notifications.delete_many({"title": {"$in": [f"New quote request: {n}" for n in names]}}).deleted_count)
print("quotes", db.quote_requests.delete_many({"quote_id": {"$in": ids}}).deleted_count)
