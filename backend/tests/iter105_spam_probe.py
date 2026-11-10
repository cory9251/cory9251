# Probe: spam probability for genuine-looking minimal leads (callback / short forms)
import asyncio, sys
sys.path.insert(0, "/app/backend")
from lead_triage import _classify

CASES = [
    {"service": "Callback request — Cleaning", "timeline": "Call me back", "message": None, "name": "Maria Lopez", "email": None},
    {"service": "Deep cleaning", "timeline": "This week", "message": "", "name": "John Smith", "email": "j@x.com"},
    {"service": "Move-out cleaning", "timeline": "Flexible", "message": "2 bed apartment, moving out end of month", "name": "Ana B", "email": None},
    {"service": "JUNK REMOVAL — Furniture", "timeline": "Flexible", "message": "JUNK REMOVAL quote request (photo-based — no site visit)\nWhat needs to go: Furniture\nRoughly how much: Not sure\nHow soon: Flexible\nLocation: 21201\nAccess notes: —\nSMS consent: YES (client contact is EMAIL ONLY until a client A2P campaign is registered)", "name": "Kim Lee", "email": None},
    {"service": "Property manager turnover", "timeline": "Ongoing", "message": "We manage 40 units in Towson and need a turnover vendor", "name": "Dave R", "email": "d@pm.com"},
]

async def main():
    for c in CASES:
        r = await _classify(c)
        print(c["service"][:40], "| spam_p", r["spam_probability"], "| urgency", r["urgency"], "| hazards", r["hazards"])

asyncio.run(main())
