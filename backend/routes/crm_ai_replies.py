"""CRM — AI Quick Reply Drafts.

Given a lead + its VA activity/notes history, fan out to Claude / Gemini /
OpenAI in parallel via the Emergent universal key and return three ready-to-
send drafts. The VA picks whichever they like and copies / sends it.

- Non-streaming on purpose: the UI shows three side-by-side result cards,
  each of which is small (SMS-length). Parallel `asyncio.gather` gives us the
  perceived speed; streaming three sources into three columns is not worth
  the complexity here.
- Per-model failures are isolated so one provider outage never breaks the
  other two.
"""
import asyncio
import os
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from config import db, logger
from routes.crm import _get_lead_guarded, _crm_user

router = APIRouter(tags=["crm-ai"])

TONES = {
    "warm": "warm, friendly, and human — sounds like a small local business owner texting a neighbor",
    "concise": "concise and professional — no filler, get straight to the point in one or two sentences",
    "salesy": "confident and lightly persuasive — nudge them toward booking without being pushy",
    "apologetic": "empathetic and apologetic — assume something went sideways and we owe them a considerate follow-up",
}
CHANNELS = {"sms", "email"}

# One rotating triad — swap models here to change the whole app.
MODELS = [
    ("claude", "anthropic", "claude-sonnet-4-6"),
    ("gemini", "gemini", "gemini-3.1-pro-preview"),
    ("openai", "openai", "gpt-5.4"),
]
CALL_TIMEOUT = 18.0  # seconds per provider


def _build_prompt(lead: dict, activities: list, *, channel: str, tone: str) -> str:
    tone_desc = TONES[tone]
    prospect = (lead.get("prospect_name") or "there").split(" ")[0]
    service = lead.get("service_type") or lead.get("service") or "the service they asked about"
    source = lead.get("source") or "our website"
    address = lead.get("prospect_address") or ""
    notes = (lead.get("notes") or "").strip()
    stage = lead.get("crm_stage") or "new"

    activity_lines: list[str] = []
    for a in activities[:20]:
        kind = (a.get("kind") or "").replace("activity_", "").replace("_", " ")
        detail = a.get("detail") or {}
        body = (detail.get("body") or detail.get("note") or
                detail.get("text") or detail.get("summary") or "")
        outcome = detail.get("outcome") or detail.get("result")
        parts = [kind]
        if outcome:
            parts.append(f"({outcome})")
        if body:
            parts.append(f"— {str(body).strip()[:280]}")
        activity_lines.append("- " + " ".join(parts))
    if not activity_lines:
        activity_lines = ["- (no VA activity logged yet)"]

    channel_rule = (
        "Reply is an SMS text message. Maximum 320 characters. Plain text, no "
        "markdown, no emojis. Sign off with 'HCOB' only if it fits naturally."
        if channel == "sms" else
        "Reply is an email. Include a friendly one-line greeting, 2-4 short "
        "paragraphs, and a plain-text sign-off ('Thanks, the HCOB team'). "
        "No markdown, no HTML, no subject line."
    )

    return f"""You are drafting the next outbound message a HCOB Network VA will send to a lead. \
Tone: {tone_desc}.

Lead snapshot:
- Name: {lead.get("prospect_name") or "(unknown)"}
- Service asked about: {service}
- Source: {source}
- Address on file: {address or "(none)"}
- Current CRM stage: {stage}
- Original inbound message / notes:
{notes or "(none)"}

Recent VA activity (newest first):
{chr(10).join(activity_lines)}

Draft the single best next message from the VA to {prospect}. {channel_rule}

Return ONLY the message body itself — no preamble, no quotes, no explanation, \
no labels. Do not invent prices, dates, discounts, or promises the VA hasn't \
already made in the activity log."""


async def _call_provider(api_key: str, provider: str, model: str,
                         session_id: str, prompt: str) -> str:
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    chat = LlmChat(
        api_key=api_key,
        session_id=session_id,
        system_message=("You draft short outbound messages for a local home-services "
                        "business. You write like a real person, not a bot. Never make "
                        "up facts. Return only the message body."),
    ).with_model(provider, model)
    text = await chat.send_message(UserMessage(text=prompt))
    return (text or "").strip()


async def _one_draft(label: str, provider: str, model: str,
                     api_key: str, prompt: str, lead_id: str) -> dict:
    session_id = f"crm-quickreply::{lead_id}::{label}::{uuid.uuid4().hex[:8]}"
    try:
        text = await asyncio.wait_for(
            _call_provider(api_key, provider, model, session_id, prompt),
            timeout=CALL_TIMEOUT,
        )
        if not text:
            return {"label": label, "model": model, "ok": False, "error": "empty response"}
        return {"label": label, "model": model, "ok": True, "text": text}
    except asyncio.TimeoutError:
        return {"label": label, "model": model, "ok": False,
                "error": f"timed out after {int(CALL_TIMEOUT)}s"}
    except Exception as e:  # noqa: BLE001
        raw = str(e)
        logger.warning(f"AI reply draft ({label}/{model}) failed: {raw}")
        low = raw.lower()
        if "budget has been exceeded" in low or "budget exceeded" in low:
            friendly = ("AI credits exhausted — top up your Emergent Universal Key "
                        "(Profile → Manage plan → Universal Key → Add Balance).")
        elif "rate limit" in low or "429" in low:
            friendly = "Provider rate-limited — try again in a few seconds."
        elif "invalid api key" in low or "unauthorized" in low or "401" in low:
            friendly = "AI key rejected by the provider — check your Universal Key config."
        elif "timeout" in low or "timed out" in low:
            friendly = "Provider took too long to respond — try again."
        else:
            friendly = "Provider error — try again in a minute."
        return {"label": label, "model": model, "ok": False, "error": friendly}


class ReplyIn(BaseModel):
    channel: Literal["sms", "email"] = "sms"
    tone: Literal["warm", "concise", "salesy", "apologetic"] = "warm"
    extra_instruction: Optional[str] = Field(default=None, max_length=400)


@router.post("/crm/leads/{lead_id}/ai-replies")
async def crm_ai_replies(lead_id: str, payload: ReplyIn, user: dict = Depends(_crm_user)):
    if payload.channel not in CHANNELS:
        raise HTTPException(400, "channel must be sms or email")
    if payload.tone not in TONES:
        raise HTTPException(400, "unknown tone")

    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        raise HTTPException(503, "AI drafts are not configured on this environment.")

    lead = await _get_lead_guarded(lead_id, user)
    activities = []
    async for a in db.va_lead_activity.find({"lead_id": lead_id}).sort("created_at", -1).limit(30):
        activities.append({k: v for k, v in a.items() if k != "_id"})

    prompt = _build_prompt(lead, activities, channel=payload.channel, tone=payload.tone)
    if payload.extra_instruction:
        prompt += f"\n\nExtra instruction from the VA: {payload.extra_instruction.strip()}"

    drafts = await asyncio.gather(*[
        _one_draft(label, provider, model, api_key, prompt, lead_id)
        for (label, provider, model) in MODELS
    ])

    # Best-effort audit trail — never blocks the response.
    try:
        await db.crm_ai_reply_log.insert_one({
            "lead_id": lead_id,
            "actor_user_id": user.get("user_id"),
            "actor_role": user.get("role"),
            "channel": payload.channel,
            "tone": payload.tone,
            "activities_count": len(activities),
            "drafts": [{"label": d["label"], "ok": d["ok"], "chars": len(d.get("text", ""))}
                       for d in drafts],
            "created_at": lead.get("_now_iso"),  # None is fine; created_at index optional
        })
    except Exception:
        pass

    return {"ok": True, "channel": payload.channel, "tone": payload.tone,
            "drafts": drafts}
