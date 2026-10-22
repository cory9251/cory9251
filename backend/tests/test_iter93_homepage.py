"""Iteration 93 — Homepage restructure: shared services config (capability strip + quote dropdown), six core cards, /property-managers."""
import os
import pathlib
import re

import pytest
import requests

BASE = os.environ.get("HCOB_BACKEND_URL")
if not BASE:
    for line in pathlib.Path("/app/frontend/.env").read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE = line.strip().split("=", 1)[1]
assert BASE
API = f"{BASE}/api"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
SRC = pathlib.Path("/app/frontend/src")

SPEC_DROPDOWN = [
    "Junk Removal", "Deep Cleaning", "Move-Out Cleaning", "Carpet Cleaning", "Whole House Cleanout", "Declutter",
    "Routine Cleaning", "Commercial Cleaning", "Estate Cleanouts", "Pressure Washing", "Painting", "Handyman Services",
    "Flooring", "Drywall", "Carpentry", "Landscaping", "Property Maintenance", "Roofing & Windows", "Virtual & Admin Services",
    "Other (I'll explain in notes)",
]
SPEC_STRIP = SPEC_DROPDOWN[6:19]


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return s


def test_public_homepage_config_matches_spec_order():
    d = requests.get(f"{API}/site/homepage", timeout=30).json()
    assert [s["label"] for s in d["services"]] == SPEC_DROPDOWN
    assert [s["label"] for s in d["services"] if s["strip"]] == SPEC_STRIP
    cards = d["core_services"]
    assert [c["title"] for c in cards] == ["Junk Removal", "Deep Cleaning", "Move-Out Cleaning", "Carpet Cleaning", "Whole House Cleanout", "Declutter"]
    assert [c["href"] for c in cards] == ["/junk-removal", "/deep-cleaning", "/cleaning", "/fresh-start", "/fresh-start", "/fresh-start"]
    assert cards[0]["price"] == "From $125" and cards[1]["price"] == "From $200"
    assert all(c["price"] == "" for c in cards[2:])
    slugs = {s["slug"] for s in d["services"]}
    assert all(c["slug"] in slugs for c in cards)


def test_admin_update_requires_auth():
    assert requests.put(f"{API}/site/admin/homepage", json={"services": [], "core_services": []}, timeout=30).status_code in (401, 403)


def test_admin_can_repoint_card_and_edit_services_live(admin):
    before = requests.get(f"{API}/site/homepage", timeout=30).json()
    try:
        edited = {
            "services": [{"label": s["label"], "strip": s["strip"]} for s in before["services"]],
            "core_services": [dict(c) for c in before["core_services"]],
        }
        edited["core_services"][3]["href"] = "/carpet-cleaning"  # repoint Carpet Cleaning without code
        edited["core_services"][0]["price"] = ""  # omit a price
        edited["services"].insert(18, {"label": "Gutter Cleaning", "strip": True})
        r = admin.put(f"{API}/site/admin/homepage", json=edited, timeout=30)
        assert r.status_code == 200, r.text
        live = requests.get(f"{API}/site/homepage", timeout=30).json()
        assert live["core_services"][3]["href"] == "/carpet-cleaning"
        assert live["core_services"][0]["price"] == ""
        assert any(s["slug"] == "gutter-cleaning" and s["strip"] for s in live["services"])
        # validation: bad href, wrong card count, unknown slug
        bad = dict(edited); bad["core_services"] = [dict(c) for c in edited["core_services"]]; bad["core_services"][0]["href"] = "javascript:alert(1)"
        assert admin.put(f"{API}/site/admin/homepage", json=bad, timeout=30).status_code == 422
        bad2 = dict(edited); bad2["core_services"] = edited["core_services"][:5]
        assert admin.put(f"{API}/site/admin/homepage", json=bad2, timeout=30).status_code == 422
    finally:
        restore = {"services": [{"label": s["label"], "strip": s["strip"]} for s in before["services"]], "core_services": before["core_services"]}
        assert admin.put(f"{API}/site/admin/homepage", json=restore, timeout=30).status_code == 200
    after = requests.get(f"{API}/site/homepage", timeout=30).json()
    assert after["core_services"] == before["core_services"] and [s["label"] for s in after["services"]] == SPEC_DROPDOWN


def test_frontend_defaults_mirror_backend_defaults():
    d = requests.get(f"{API}/site/homepage", timeout=30).json()
    cfg = (SRC / "config/homepage.js").read_text(encoding="utf-8")
    for s in d["services"]:
        assert f'"{s["label"]}"' in cfg, s["label"]
    for c in d["core_services"]:
        assert f'href: "{c["href"]}"' in cfg and f'title: "{c["title"]}"' in cfg, c["title"]


def test_quote_form_and_strip_share_one_config():
    form = (SRC / "components/QuoteRequestForm.jsx").read_text(encoding="utf-8")
    home = (SRC / "pages/Customers.jsx").read_text(encoding="utf-8")
    assert "useHomepageConfig" in form and "useHomepageConfig" in home
    assert "const SERVICES = [" not in form  # no hardcoded dropdown list anymore
    assert 'data-testid="quote-service-select"' in form


def test_homepage_copy_constraints_and_structure():
    home = (SRC / "pages/Customers.jsx").read_text(encoding="utf-8")
    pm = (SRC / "pages/PropertyManagers.jsx").read_text(encoding="utf-8")
    for src, name in ((home, "home"), (pm, "pm")):
        low = src.lower()
        for banned in ("licensed", "bonded", "insured", "same-day", "same day", "24-hour", "24/7", "unsplash", "hcob network"):
            assert banned not in low, (name, banned)
        assert len(re.findall(r"<motion\.h1|<h1", src)) == 1, name
    for moved in ("second job", "Three steps. Zero contractor juggling.", "vs. Lead-Gen Sites", "recycling operation"):
        assert moved in pm and moved not in home, moved
    assert "Cleaned Out, Cleaned Up," in home and "Done Right." in home
    assert "What Makes Us Different" in home and "And Everything Else a Property Needs" in home
    assert 'href="/property-managers"' in home and 'href="/service-area"' in home


def test_nav_sitemap_and_prerender_include_property_managers():
    hdr = (SRC / "components/SiteHeader.jsx").read_text(encoding="utf-8")
    assert '"/property-managers"' in hdr and "For Property Managers" in hdr
    assert "https://hcobnetwork.com/property-managers" in pathlib.Path("/app/frontend/public/sitemap.xml").read_text()
    assert '"/property-managers"' in pathlib.Path("/app/frontend/scripts/prerender.js").read_text()
    for f in ("cleaning", "deep-cleaning", "fresh-start", "junk-removal"):
        assert 'href="/property-managers"' in pathlib.Path(f"/app/frontend/public/{f}/index.html").read_text(encoding="utf-8"), f
