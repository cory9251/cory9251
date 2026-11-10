"""Jev lead triage: urgency score, spam yes/no and hazard flags for every quote request.

Runs once per lead right after insert (short timeout, never blocks the form). A confident
spam verdict suppresses staff alerts for the rest of that request via SUPPRESS_ALERTS.
"""
import asyncio
from contextvars import ContextVar
from datetime import datetime, timezone

from typesafe_sdk import Noul, Score, TypeSafeAPIError, TypeSafeError

from config import db, logger
from jev import get_jev_client, jev_error_code

SUPPRESS_ALERTS: ContextVar[bool] = ContextVar("suppress_lead_alerts", default=False)

URGENCY_LEVELS = ["low", "medium", "high", "urgent"]
SPAM_THRESHOLD = 0.9
HAZARD_THRESHOLD = 0.6
HAZARDS = {
    "asbestos": "Does the request mention asbestos, or old insulation, pipe wrap, floor tile or popcorn ceiling suspected to contain it?",
    "chemicals": "Does the request mention paint, solvents, pesticides, pool chemicals or other household chemicals that need disposal?",
    "fuel": "Does the request mention motor oil, gasoline, fuel, propane tanks or other pressurized gas cylinders?",
    "biohazard": "Does the request mention needles, medical waste, bodily fluids, sewage, mold, a death scene or dead animals?",
}
HAZARD_LABELS = {"asbestos": "Asbestos", "chemicals": "Chemicals", "fuel": "Fuel / propane", "biohazard": "Biohazard"}


def _state(doc: dict) -> dict:
    return {
        "service_requested": doc.get("service") or "",
        "timeline": doc.get("timeline") or "",
        "message": (doc.get("message") or "")[:1800],
        "name": (doc.get("name") or "")[:80],
        "has_email": bool(doc.get("email")),
    }


async def _classify(doc: dict) -> dict:
    questions = {
        "urgency": Score(
            instructions="How time-pressured is this home-services request? Weigh stated deadlines such as a settlement, "
                         "closing, listing date, move-out, eviction or turnover date, and phrases like today, this week or ASAP.",
            criteria=URGENCY_LEVELS,
        ),
        "spam": Noul(
            instructions="Is this NOT a genuine customer asking for cleaning, cleanout, junk removal or property work? "
                         "Yes for sales pitches, SEO or marketing offers, job seekers, vendor solicitations or gibberish. A short or "
                         "sparse request from a real person is still a genuine customer."
        ),
        **{f"hz_{k}": Noul(instructions=v) for k, v in HAZARDS.items()},
    }
    r = await get_jev_client().system_one(model="jev-latest", state=_state(doc), questions=questions)
    u = r.scores["urgency"]
    level = max(u.probabilities, key=u.probabilities.get)
    spam_p = float(r.nouls["spam"].noul)
    hz = {k: round(float(r.nouls[f"hz_{k}"].noul), 3) for k in HAZARDS}
    return {
        "ai_classified": True, "model": r.model if hasattr(r, "model") else "jev-latest",
        "urgency": URGENCY_LEVELS[int(level)], "urgency_score": round(float(u.score), 3),
        "urgency_confidence": round(float(u.confidence), 3),
        "spam_probability": round(spam_p, 3), "is_spam": spam_p >= SPAM_THRESHOLD,
        "hazards": [k for k, p in hz.items() if p >= HAZARD_THRESHOLD], "hazard_probabilities": hz,
    }


async def triage_quote(doc: dict, timeout: float = 4.0) -> dict:
    """Classify a just-inserted quote_requests doc, persist ai_triage, and gate staff alerts if spam."""
    try:
        res = await asyncio.wait_for(_classify(doc), timeout=timeout)
    except TypeSafeAPIError as exc:
        res = {"ai_classified": False, "error": f"{exc.status} {jev_error_code(exc)}"[:120]}
    except (TypeSafeError, asyncio.TimeoutError) as exc:
        res = {"ai_classified": False, "error": f"unavailable: {type(exc).__name__}"}
    except Exception as exc:
        logger.exception("Jev triage failed")
        res = {"ai_classified": False, "error": str(exc)[:120]}
    if not res.get("ai_classified"):
        logger.warning("Jev triage fallback for %s: %s", doc.get("quote_id"), res.get("error"))
    res["at"] = datetime.now(timezone.utc).isoformat()
    try:
        await db.quote_requests.update_one({"quote_id": doc["quote_id"]}, {"$set": {"ai_triage": res}})
    except Exception:
        logger.exception("Saving ai_triage failed")
    if res.get("is_spam"):
        SUPPRESS_ALERTS.set(True)
        logger.info("Lead %s flagged as spam (p=%s) — staff alerts suppressed", doc.get("quote_id"), res.get("spam_probability"))
    return res
