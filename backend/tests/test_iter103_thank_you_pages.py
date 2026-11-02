# Thank-you pages (iteration 103): static HTML checks for each /<slug>/thanks/ page
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")

PAGES = {
    "/junk-removal/thanks/": ("junk-removal", "/junk-removal/", True),
    "/basement-garage-cleanout/thanks/": ("basement-garage-cleanout", "/basement-garage-cleanout/", True),
    "/carpet-cleaning/thanks/": ("carpet-cleaning", "/carpet-cleaning/", True),
    "/fresh-start/thanks/": ("fresh-start", "/fresh-start/", True),
    "/hoarding-cleanup/thanks/": ("hoarding-cleanup", "/hoarding-cleanup/", True),
    "/estate-cleanout/thanks/": ("estate-cleanout", "/estate-cleanout/", True),
    "/same-day-cleaning/thanks/": ("same-day-cleaning", "/same-day-cleaning/", True),
    "/cleaning/thanks/": ("cleaning", "/cleaning/", False),
    "/deep-cleaning/thanks/": ("deep-cleaning", "/deep-cleaning/", False),
    "/move-out-cleaning/thanks/": ("move-out-cleaning", "/move-out-cleaning/", False),
    "/thank-you/": ("thank-you", "/", False),
    "/property-managers/thanks/": ("property-managers", "/property-managers/", False),
    "/landlord-turnover/thanks/": ("landlord-turnover", "/landlord-turnover/", False),
}


@pytest.mark.parametrize("path", list(PAGES.keys()))
def test_thanks_page_static(path):
    slug, back, has_photos = PAGES[path]
    r = requests.get(f"{BASE_URL}{path}", timeout=20)
    assert r.status_code == 200
    h = r.text
    assert f'data-testid="ty-page-{slug}"' in h, "wrong page served (SPA fallback?)"
    assert 'name="robots" content="noindex,nofollow"' in h
    assert 'data-testid="ty-heading"' in h and "<h1" in h
    assert "What happens next" in h
    for i in (1, 2, 3):
        assert f'data-testid="ty-step-{i}"' in h
    assert 'href="tel:+14108709347" data-testid="ty-call"' in h
    assert 'href="sms:+14108709347" data-testid="ty-text"' in h
    assert re.search(rf'href="{re.escape(back)}" data-testid="ty-back"', h)
    assert 'class="site-nav"' in h
    assert ('data-testid="ty-photos"' in h) == has_photos


def test_back_links_resolve():
    for path, (_, back, _) in PAGES.items():
        r = requests.get(f"{BASE_URL}{back}", timeout=20)
        assert r.status_code == 200, f"{back} -> {r.status_code}"
