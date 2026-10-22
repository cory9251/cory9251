"""Iteration 92 — Service Area page: config, ZIP checker classification/logging, admin edit + CSV export."""
import os
import pathlib
import re

import pytest
import requests

BASE = os.environ.get("HCOB_BACKEND_URL")
if not BASE:  # session cookie is Secure → tests must go through the HTTPS preview URL
    for line in pathlib.Path("/app/frontend/.env").read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE = line.strip().split("=", 1)[1]
assert BASE
API = f"{BASE}/api"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
PUBLIC = pathlib.Path("/app/frontend/public")


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return s


def test_public_config_has_default_groups_and_21_core_zips():
    d = requests.get(f"{API}/service-area/config", timeout=30).json()
    assert len(d["groups"]) >= 7
    assert "21207" in d["core_zips"] and "21043" in d["core_zips"]
    assert d["md_range"] == [20601, 21930]


@pytest.mark.parametrize("zip_code,expected,serviceable", [
    ("21207", "core", True),       # Gwynn Oak
    ("21228", "core", True),       # Catonsville
    ("21401", "maryland", True),   # Annapolis — MD, outside core
    ("20331", "maryland", True),   # federal-facility exception
    ("19104", "outside", False),   # Philadelphia
    ("20001", "outside", False),   # DC
])
def test_check_classifies_zip(zip_code, expected, serviceable):
    r = requests.post(f"{API}/service-area/check", json={"zip": zip_code, "source": "pytest"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["result"] == expected and d["serviceable"] is serviceable
    if expected == "core":
        assert d["group"]


@pytest.mark.parametrize("bad", ["2120", "abcde", "", "212070"])
def test_check_rejects_invalid(bad):
    r = requests.post(f"{API}/service-area/check", json={"zip": bad}, timeout=30)
    assert r.status_code == 422
    assert "5-digit" in r.text


def test_checks_are_logged_and_exportable(admin):
    requests.post(f"{API}/service-area/check", json={"zip": "21701", "source": "pytest"}, timeout=30)  # Frederick, non-core
    ov = admin.get(f"{API}/service-area/admin/overview", timeout=30).json()
    assert ov["stats"]["total"] >= 1
    assert any(r["zip"] == "21701" for r in ov["recent"])
    assert any(r["zip"] == "21701" for r in ov["stats"]["top_non_core"])
    csv = admin.get(f"{API}/service-area/admin/log.csv", timeout=30)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0] == "timestamp_utc,zip,result,in_core,in_maryland,source,referrer"
    assert ",21701,maryland," in csv.text


def test_admin_endpoints_require_admin():
    assert requests.get(f"{API}/service-area/admin/overview", timeout=30).status_code in (401, 403)
    assert requests.get(f"{API}/service-area/admin/log.csv", timeout=30).status_code in (401, 403)


def test_admin_can_edit_core_zips_and_it_takes_effect_live(admin):
    before = admin.get(f"{API}/service-area/admin/overview", timeout=30).json()["config"]["groups"]
    try:
        edited = [dict(g, zips=list(g["zips"])) for g in before] + [{"name": "Pytest Ring", "communities": "Testville", "zips": ["21701, 21702"]}]
        r = admin.put(f"{API}/service-area/admin/config", json={"groups": edited}, timeout=30)
        assert r.status_code == 200, r.text
        assert "21701" in requests.get(f"{API}/service-area/config", timeout=30).json()["core_zips"]
        d = requests.post(f"{API}/service-area/check", json={"zip": "21701"}, timeout=30).json()
        assert d["result"] == "core" and d["group"] == "Pytest Ring"
        bad = admin.put(f"{API}/service-area/admin/config", json={"groups": [{"name": "X", "communities": "", "zips": ["2170"]}]}, timeout=30)
        assert bad.status_code == 422
    finally:
        admin.put(f"{API}/service-area/admin/config", json={"groups": before}, timeout=30)
    assert "21701" not in requests.get(f"{API}/service-area/config", timeout=30).json()["core_zips"]


def test_static_pages_link_to_service_area():
    for f in ["cleaning/index.html", "deep-cleaning/index.html", "fresh-start/index.html", "junk-removal/index.html", "fresh-start/thanks/index.html", "junk-removal/thanks/index.html"]:
        html = (PUBLIC / f).read_text(encoding="utf-8")
        assert 'href="/service-area"' in html, f
    for f in ["cleaning/index.html", "fresh-start/index.html", "junk-removal/index.html"]:
        assert 'data-testid="faq-service-area-link"' in (PUBLIC / f).read_text(encoding="utf-8"), f
    assert "https://hcobnetwork.com/service-area" in (PUBLIC / "sitemap.xml").read_text()


def test_service_area_page_copy_constraints():
    src = pathlib.Path("/app/frontend/src/pages/ServiceArea.jsx").read_text(encoding="utf-8")
    for banned in ("licensed", "bonded", "insured", "trip fee", "surcharge", "FAQPage"):
        assert banned.lower() not in src.lower(), banned
    assert 'name: "HCOB Property Services"' in src
    assert len(re.findall(r"<h1", src)) == 1
