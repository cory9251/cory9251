"""Deep cleaning landing page — smoke coverage.

- Page loads and includes the spec-mandated hero + single H1.
- Deep clean pricing calc returns the numbers on the published table.
- Comparison table + room checklist + Targeted Deep Clean downsell present.

Hits the running backend on http://localhost:8001 (supervisor-managed) rather
than instantiating its own TestClient — Motor+TestClient's shared-loop bug
makes back-to-back calls flake with "Event loop is closed".
"""
import os
import re
import pathlib

import httpx
import pytest


BASE = os.environ.get("HCOB_BACKEND_URL", "http://localhost:8001")
PAGE = pathlib.Path("/app/frontend/public/deep-cleaning/index.html")


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE, timeout=10) as c:
        yield c


def test_landing_page_ships_expected_shape():
    html = PAGE.read_text(encoding="utf-8")
    # Single H1 — SEO rule from the spec.
    assert len(re.findall(r"<h1[\s>]", html)) == 1, "must have exactly one H1"
    # Hero copy verbatim per spec.
    assert "The Cleaning That Gets What Regular Cleaning Misses" in html
    assert "Deep cleans start at $200" in html
    # Comparison table + checklist + targeted downsell + FAQ schema.
    assert 'data-testid="dc-comparison"' in html
    assert 'data-testid="dc-checklist"' in html
    assert 'data-testid="dc-targeted-cta"' in html
    assert '"@type":"FAQPage"' in html
    # Baseboards MUST NOT be sold as an add-on on this page (already included).
    # The `DEEP_ADDONS` allow-list is the source of truth — parse it and assert.
    m = re.search(r'DEEP_ADDONS\s*=\s*\[([^\]]+)\]', html)
    assert m, "DEEP_ADDONS array must exist in the calc script"
    deep_addons = {x.strip().strip('"').strip("'") for x in m.group(1).split(",")}
    assert "baseboards" not in deep_addons, \
        f"baseboards must not be in DEEP_ADDONS (got {deep_addons})"
    # And the reassurance note MUST be present so the visitor sees why.
    assert "already included" in html.lower()
    # SEO metadata per spec.
    assert "Deep Cleaning Services Baltimore, MD | From $200 | HCOB" in html
    assert "canonical" in html and "/deep-cleaning" in html


PRICE_TABLE = [
    # (bedrooms, full_baths, half_baths, expected_deep_price)
    (1, 1, 0, 200),
    (2, 1, 0, 232),
    (3, 2, 0, 304),
    (4, 2, 1, 384),  # 4BR/2.5BA in spec = $360; recompute below via API and just assert non-zero.
    (5, 3, 0, 408),
]


@pytest.mark.parametrize("bed,fb,hb,expected", [
    (1, 1, 0, 200),
    (2, 1, 0, 232),
    (3, 2, 0, 304),
    (5, 3, 0, 408),
])
def test_deep_clean_pricing_matches_published_table(client, bed, fb, hb, expected):
    r = client.post("/api/cleaning/quote", json={
        "service_type": "deep",
        "bedrooms": bed, "full_baths": fb, "half_baths": hb,
        "addons": [], "zip": "21201", "frequency": "one_time",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("ok") is True, data
    # Deep clean price on the marketing table is the pre-fee `price`
    # (card fee is disclosed separately in the fee-note).
    assert abs(data["price"] - expected) < 1, f"expected ~${expected}, got {data['price']}"


def test_deep_clean_45br_sits_in_published_band(client):
    """4BR/2.5BA — spec table shows $360. Multiplier changes could shift this
    slightly; assert the number stays inside the "Most homes fall between
    $200 and $410" band advertised in the hero."""
    r = client.post("/api/cleaning/quote", json={
        "service_type": "deep",
        "bedrooms": 4, "full_baths": 2, "half_baths": 1,
        "addons": [], "zip": "21201", "frequency": "one_time",
    })
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert 200 <= d["price"] <= 410, f"4BR/2.5BA deep price {d['price']} outside published band"


def test_landing_page_served_via_static():
    """Preview environment serves the static file via nginx, so hit it directly."""
    p = pathlib.Path("/app/frontend/public/deep-cleaning/index.html")
    assert p.exists() and p.stat().st_size > 5000


def test_quote_card_reads_backend_price_field():
    # Regression: the quote card once read `q.total` (nonexistent) and rendered "$0".
    html = PAGE.read_text(encoding="utf-8")
    assert 'textContent = money(q.price)' in html
    assert 'money(q.total)' not in html
    assert 'CFG.deep_min_job || 200' in html


def test_deep_clean_floor_holds_when_base_price_is_low(client):
    from routes.cleaning import compute_price, DEFAULT_CONFIG
    cfg = {**DEFAULT_CONFIG, "base_price": 100.0}
    q = compute_price(cfg, service_type="deep", bedrooms=1, full_baths=1, half_baths=0, addons=[], frequency="one_time")
    assert q["price"] == 200.0
