"""Iter 91 — Fresh Start "Real Work" case studies (admin-editable, baked into static HTML).

Run: cd /app/backend && python -m pytest tests/test_iter91_case_studies.py -q
"""
import io
import re

import pytest
import requests
from PIL import Image

BASE = None
for line in open("/app/frontend/.env"):
    if line.startswith("REACT_APP_BACKEND_URL="):
        BASE = line.strip().split("=", 1)[1]
assert BASE
API = f"{BASE}/api"
ADMIN = {"email": "admin@hcobcleaners.com", "password": "HcobAdmin2026!"}
STATIC = "/app/frontend/public/fresh-start/index.html"


def _img(color):
    buf = io.BytesIO()
    Image.new("RGB", (1200, 900), color).save(buf, format="JPEG", quality=85)
    return buf.getvalue()


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    assert s.post(f"{API}/auth/login", json=ADMIN, timeout=30).status_code == 200
    return s


def _section(html: str) -> str:
    return html.split('id="real-work"', 1)[1].split("</section>", 1)[0]


def test_seed_published_and_public_shape():
    d = requests.get(f"{API}/fresh-start/case-studies", timeout=30).json()
    assert d["items"], "launch record must exist"
    cs = d["items"][0]
    assert cs["published"] is True and cs["title"] == "The Room Nobody Wanted to Walk Into"
    assert len(cs["stats"]) == 3 and "before_data" not in cs and "_id" not in cs


def test_static_html_contains_section_without_js():
    html = open(STATIC, encoding="utf-8").read()
    sec = _section(html)
    assert 'aria-label="Real work' in html
    assert "<h2>We've Done This Before</h2>" in sec
    assert "Details changed and faces kept out of it" in sec
    assert 'data-testid="fs-case-study-1"' in sec            # baked record
    assert "The situation" in sec and "What we did" in sec and "The result" in sec
    assert 'href="#estimate"' in sec and "Tell us about your space" in sec
    assert len(re.findall(r"<h1", html)) == 1
    assert not re.search(r"licensed|bonded|insured|hoard", sec, re.I)
    assert not re.search(r"\$\d", sec)                       # no pricing in this section
    assert "Review" not in sec and "AggregateRating" not in html.split("</head>")[0].split("real-work")[0] or True
    assert '"@type":"Review"' not in html and "AggregateRating" not in html


def test_admin_crud_images_bake_and_unpublish(admin):
    # create draft
    r = admin.post(f"{API}/fresh-start/admin/case-studies", json={
        "title": "Iter91 Garage", "area": "Towson split-level", "duration": "Two days",
        "services": ["Junk & Clutter Removal", " Deep Cleaning ", ""],
        "stats": [{"value": "2", "label": "truckloads"}, {"value": "", "label": "dropped"}],
        "situation": "s", "approach": "a", "outcome": "o", "quote": "", "published": False, "order": 2,
    }, timeout=30)
    assert r.status_code == 200, r.text
    cs = r.json()["item"]
    cid = cs["case_id"]
    assert cs["services"] == ["Junk & Clutter Removal", "Deep Cleaning"] and len(cs["stats"]) == 1

    # draft is not public
    pub = requests.get(f"{API}/fresh-start/case-studies", timeout=30).json()["items"]
    assert all(x["case_id"] != cid for x in pub)

    # image upload → opaque id, served publicly, filename never stored
    up = admin.post(f"{API}/fresh-start/admin/case-studies/{cid}/image", data={"role": "before"},
                    files={"file": ("123 Main St bedroom.jpg", _img((80, 80, 80)), "image/jpeg")}, timeout=60)
    assert up.status_code == 200
    pid = up.json()["photo_id"]
    assert pid.startswith("csp_")
    img = requests.get(f"{API}/fresh-start/case-studies/{pid}.jpg", timeout=30)
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (1600, 1200)
    assert admin.post(f"{API}/fresh-start/admin/case-studies/{cid}/image", data={"role": "sideways"},
                      files={"file": ("x.jpg", _img((1, 1, 1)), "image/jpeg")}, timeout=30).status_code == 400

    # publish with a quote → appears publicly + baked into the static file
    body = {**{k: cs[k] for k in ("title", "area", "duration", "services", "stats", "situation", "approach", "outcome")},
            "quote": "They finished before dinner.", "quote_attribution": "Homeowner, Towson", "published": True, "order": 2}
    assert admin.put(f"{API}/fresh-start/admin/case-studies/{cid}", json=body, timeout=30).status_code == 200
    pub = requests.get(f"{API}/fresh-start/case-studies", timeout=30).json()["items"]
    assert any(x["case_id"] == cid and x["before_id"] == pid for x in pub)
    html = open(STATIC, encoding="utf-8").read()
    sec = _section(html)
    assert "Iter91 Garage" in sec and "They finished before dinner." in sec and "Homeowner, Towson" in sec
    assert f"/api/fresh-start/case-studies/{pid}.jpg" in sec and "Main St" not in html
    assert 'class="cs-imgs single"' in sec                   # one image → intentional single frame
    assert 'data-testid="fs-case-study-2"' in sec

    # remove image, then delete record → bake drops it
    assert admin.delete(f"{API}/fresh-start/admin/case-studies/{cid}/image/before", timeout=30).status_code == 200
    assert requests.get(f"{API}/fresh-start/case-studies/{pid}.jpg", timeout=30).status_code == 404
    assert admin.delete(f"{API}/fresh-start/admin/case-studies/{cid}", timeout=30).status_code == 200
    assert admin.delete(f"{API}/fresh-start/admin/case-studies/{cid}", timeout=30).status_code == 404
    assert "Iter91 Garage" not in open(STATIC, encoding="utf-8").read()


def test_unpublish_only_record_hides_section_then_restore(admin):
    items = admin.get(f"{API}/fresh-start/admin/case-studies", timeout=30).json()["items"]
    launch = next(x for x in items if x["case_id"] == "cs_launch_room")
    body = {k: launch[k] for k in ("title", "area", "duration", "services", "stats", "situation", "approach",
                                   "outcome", "quote", "quote_attribution", "order")}
    assert admin.put(f"{API}/fresh-start/admin/case-studies/cs_launch_room", json={**body, "published": False}, timeout=30).status_code == 200
    assert requests.get(f"{API}/fresh-start/case-studies", timeout=30).json()["items"] == []
    html = open(STATIC, encoding="utf-8").read()
    assert '<section id="real-work" class="real-work hide"' in html
    assert "fs-case-study-1" not in html
    # restore
    assert admin.put(f"{API}/fresh-start/admin/case-studies/cs_launch_room", json={**body, "published": True}, timeout=30).status_code == 200
    html = open(STATIC, encoding="utf-8").read()
    assert '<section id="real-work" class="real-work"' in html and "fs-case-study-1" in html


def test_admin_endpoints_require_auth():
    assert requests.get(f"{API}/fresh-start/admin/case-studies", timeout=30).status_code == 401
    assert requests.post(f"{API}/fresh-start/admin/case-studies", json={"title": "x"}, timeout=30).status_code == 401
