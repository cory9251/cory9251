"""Iteration 101 — Executor checklist lead magnet on /estate-cleanout: email-gated PDF, inbox + CRM mirror."""
import io
import os
import re

import pytest
import requests
from pymongo import MongoClient
from pypdf import PdfReader


def _env(path, key):
    for line in open(path):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')


BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _env("/app/frontend/.env", "REACT_APP_BACKEND_URL")).rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL") or _env("/app/backend/.env", "MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or _env("/app/backend/.env", "DB_NAME")
EMAIL = "test_iter101_checklist@example.com"


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    d = c[DB_NAME]
    d.quote_requests.delete_many({"email": EMAIL})
    d.va_leads.delete_many({"prospect_email_norm": EMAIL})
    yield d
    d.quote_requests.delete_many({"email": EMAIL})
    d.va_leads.delete_many({"prospect_email_norm": EMAIL})


@pytest.fixture(scope="module")
def page():
    r = requests.get(f"{BASE_URL}/estate-cleanout", timeout=30)
    assert r.status_code == 200
    return r.text


@pytest.fixture(scope="module")
def pdf():
    r = requests.get(f"{BASE_URL}/api/estate-cleanout/checklist.pdf", timeout=30)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert "Clearing-a-Parents-Home-in-Maryland" in r.headers.get("content-disposition", "")
    assert "noindex" in r.headers.get("x-robots-tag", "")
    return PdfReader(io.BytesIO(r.content))


def test_pdf_has_four_pages_with_maryland_content(pdf):
    assert len(pdf.pages) == 4
    text = "\n".join(p.extract_text() for p in pdf.pages)
    for needle in ["Clearing a Parent's Home in Maryland", "Register of Wills", "personal representative",
                   "Maryland MVA", "Baltimore City", "Baltimore County", "(410) 870-9347",
                   "hcobnetwork.com/estate-cleanout", "not legal advice"]:
        assert needle in text, needle


def test_pdf_prices_match_page(pdf):
    text = "\n".join(p.extract_text() for p in pdf.pages)
    assert "$125" in text and "$695" in text and "$150/hr" in text and "from $200" in text
    assert not re.search(r"\{[a-zA-Z_ ]+\}|\[[A-Z][A-Z _]+\]", text)


def test_pdf_is_cached_and_stable():
    a = requests.get(f"{BASE_URL}/api/estate-cleanout/checklist.pdf", timeout=30).content
    b = requests.get(f"{BASE_URL}/api/estate-cleanout/checklist.pdf", timeout=30).content
    assert a == b and len(a) > 5000


def test_page_has_checklist_section_and_form(page):
    for tid in ["ec-checklist", "ec-checklist-form", "ec-checklist-email", "ec-checklist-name", "ec-checklist-role",
                "ec-checklist-submit", "ec-checklist-done", "ec-checklist-download", "ec-hero-checklist-link"]:
        assert f'data-testid="{tid}"' in page, tid
    assert 'href="#checklist"' in page and 'id="checklist"' in page
    assert "Clearing a Parent's Home in Maryland" in page
    assert '<form class="ck-form" id="ck-form"' in page
    assert '<button type="submit" class="btn" id="ck-submit"' in page
    assert '<select id="ck-role"' in page
    assert "/api/estate-cleanout/checklist" in page
    assert page.count("<h1") == 1 and page.count("<h2") == 13


def test_checklist_lead_creates_inbox_row_and_crm_mirror(db):
    r = requests.post(f"{BASE_URL}/api/estate-cleanout/checklist", json={
        "email": EMAIL.upper(), "name": "Iter101 Tester", "role": "Executor / personal representative"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True
    assert d["download_url"] == "/api/estate-cleanout/checklist.pdf"
    assert isinstance(d["emailed"], bool)
    qr = db.quote_requests.find_one({"email": EMAIL, "source": "estate_checklist"})
    assert qr, "inbox row missing"
    assert qr["name"] == "Iter101 Tester"
    assert qr["service"].startswith("ESTATE CLEANOUT")
    assert qr["checklist_role"] == "Executor / personal representative"
    assert qr["status"] == "new"
    assert "Executor / personal representative" in qr["message"]
    lead = db.va_leads.find_one({"prospect_email_norm": EMAIL})
    assert lead and lead["source"] == "web_form"


def test_checklist_email_only_defaults_name_and_drops_unknown_role(db):
    db.quote_requests.delete_many({"email": EMAIL})
    db.va_leads.delete_many({"prospect_email_norm": EMAIL})
    r = requests.post(f"{BASE_URL}/api/estate-cleanout/checklist", json={"email": EMAIL, "role": "Martian"}, timeout=30)
    assert r.status_code == 200, r.text
    qr = db.quote_requests.find_one({"email": EMAIL, "source": "estate_checklist"})
    assert qr["name"] == "test_iter101_checklist"
    assert qr["checklist_role"] is None
    assert "Role: —" in qr["message"]


def test_checklist_rejects_bad_email():
    r = requests.post(f"{BASE_URL}/api/estate-cleanout/checklist", json={"email": "not-an-email"}, timeout=30)
    assert r.status_code == 400
    assert "valid email" in r.json()["detail"]
    r = requests.post(f"{BASE_URL}/api/estate-cleanout/checklist", json={"email": "x"}, timeout=30)
    assert r.status_code == 422


def test_checklist_honeypot_is_silently_dropped(db):
    r = requests.post(f"{BASE_URL}/api/estate-cleanout/checklist",
                      json={"email": "bot_iter101@example.com", "website": "http://spam"}, timeout=30)
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["emailed"] is False
    assert db.quote_requests.find_one({"email": "bot_iter101@example.com"}) is None


def test_checklist_event_logged(db):
    assert db.fresh_start_events.find_one({"page": "estate_cleanout", "event": "checklist_download"})
