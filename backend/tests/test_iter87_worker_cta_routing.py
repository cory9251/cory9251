"""Regression: worker-facing email/announcement CTAs must deep-link to /crew,
not the marketing homepage. VA recipients must land on /va.

User report: "the button at the bottom takes them to HCOBNETWORK.COM. It
should take all workers only to /crew."
"""
import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, "/app/backend")
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "hcob_test")


def _mk_admin():
    return {"user_id": "adm_test", "name": "Admin Tester", "role": "admin", "email": "adm@x.com"}


def _stub_ann_db(monkeypatch, recipients):
    from routes import announcements as ann_mod

    fake_users = MagicMock()
    fake_users.find.return_value.to_list = AsyncMock(return_value=recipients)
    fake_notifs = MagicMock()
    fake_notifs.insert_many = AsyncMock(return_value=MagicMock(inserted_ids=["a", "b"]))
    fake_ann = MagicMock()
    fake_ann.insert_one = AsyncMock()

    class _DB:
        users = fake_users
        notifications = fake_notifs
        announcements = fake_ann

    monkeypatch.setattr(ann_mod, "db", _DB)
    monkeypatch.setattr(ann_mod, "_log_blast", AsyncMock(return_value="blast_test"))
    monkeypatch.setattr(ann_mod, "_public_base", lambda: "https://hcobnetwork.com")
    return ann_mod


def _capture_fanout(monkeypatch, ann_mod):
    calls = []

    async def fake_fanout(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(ann_mod, "fanout_blast_channels", fake_fanout)
    # Turn asyncio.create_task(fanout(...)) into a directly-awaited call so
    # the test sees the arguments before it returns.
    real_ensure = asyncio.ensure_future
    monkeypatch.setattr(
        ann_mod.asyncio, "create_task", lambda c: real_ensure(c)
    )
    return calls


def test_worker_announcement_cta_goes_to_crew(monkeypatch):
    """Worker-only announcement → CTA url ends with /crew, push url is /crew."""
    recipients = [
        {"user_id": "w1", "name": "W1", "email": "w1@x.com", "phone": "+1", "role": "worker"},
        {"user_id": "w2", "name": "W2", "email": "w2@x.com", "phone": "+2", "role": "worker"},
    ]
    ann_mod = _stub_ann_db(monkeypatch, recipients)
    calls = _capture_fanout(monkeypatch, ann_mod)

    async def go():
        payload = ann_mod.AnnouncementIn(
            title="Test", body="Body body body", audience=["worker"],
            popup=False, channels=["email", "sms", "push"],
        )
        await ann_mod.create_announcement(payload, admin=_mk_admin())
        await asyncio.sleep(0.05)

    asyncio.run(go())

    assert len(calls) == 1, f"expected 1 fanout, got {len(calls)}"
    kwargs = calls[0]
    assert 'href="https://hcobnetwork.com/crew"' in kwargs["html"], kwargs["html"]
    assert "https://hcobnetwork.com/crew" in kwargs["sms_body"]
    assert kwargs["push_payload"]["url"] == "/crew"


def test_mixed_audience_splits_worker_and_va_cta(monkeypatch):
    """Announcement to both workers and VAs → 2 fanouts, one per portal."""
    recipients = [
        {"user_id": "w1", "name": "W1", "email": "w1@x.com", "phone": "+1", "role": "worker"},
        {"user_id": "v1", "name": "V1", "email": "v1@x.com", "phone": "+2", "role": "va"},
    ]
    ann_mod = _stub_ann_db(monkeypatch, recipients)
    calls = _capture_fanout(monkeypatch, ann_mod)

    async def go():
        payload = ann_mod.AnnouncementIn(
            title="Mixed", body="Something for everyone",
            audience=["worker", "va"], popup=False, channels=["email"],
        )
        await ann_mod.create_announcement(payload, admin=_mk_admin())
        await asyncio.sleep(0.05)

    asyncio.run(go())

    assert len(calls) == 2, f"expected 2 role-split fanouts, got {len(calls)}"
    by_recipient = {tuple(sorted(r["user_id"] for r in c["workers"])): c for c in calls}
    worker_call = by_recipient[("w1",)]
    va_call = by_recipient[("v1",)]
    assert 'href="https://hcobnetwork.com/crew"' in worker_call["html"]
    assert 'href="https://hcobnetwork.com/va"' in va_call["html"]


def test_admin_blast_default_cta_coerces_to_crew(monkeypatch):
    """Admin sends an email blast with a label but no cta_path (or "/") →
    the button URL must land on /crew, not the public homepage."""
    from routes import admin_blasts as ab

    monkeypatch.setattr(ab, "is_blast_disabled", AsyncMock(return_value=False))
    monkeypatch.setattr(ab, "_public_base", lambda: "https://hcobnetwork.com")

    captured = {}

    async def fake_send_user_email(admin, **kwargs):
        captured.update(kwargs)
        return True

    monkeypatch.setattr(ab, "_send_user_email", fake_send_user_email)

    async def go():
        payload = ab.BlastSendIn(
            audience=ab.AudienceFilter(),
            subject="Hi",
            body_html="Body",
            cta_label="Open the app",
            cta_path="",  # bug scenario: label present but no path
            channels=["email"],
            test_only=True,
        )
        await ab.send_blast(payload, admin=_mk_admin())
        assert captured.get("cta_url") == "https://hcobnetwork.com/crew", captured

        # Also: cta_path = "/" (root) — same coercion.
        captured.clear()
        payload2 = payload.model_copy(update={"cta_path": "/"})
        await ab.send_blast(payload2, admin=_mk_admin())
        assert captured.get("cta_url") == "https://hcobnetwork.com/crew", captured

        # Explicit deep-link stays untouched.
        captured.clear()
        payload3 = payload.model_copy(update={"cta_path": "/crew/me"})
        await ab.send_blast(payload3, admin=_mk_admin())
        assert captured.get("cta_url") == "https://hcobnetwork.com/crew/me", captured

    asyncio.run(go())
