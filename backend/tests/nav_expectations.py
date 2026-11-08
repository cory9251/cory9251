"""Canonical Services-menu structure (iter 99 regroup). Shared by the per-page regression tests."""
import re

STATIC_ORDER = [
    "deep-cleaning", "carpet-cleaning", "move-out-cleaning", "same-day-cleaning", "cleaning",
    "junk-removal", "whole-house-cleanout", "fresh-start", "hoarding-cleanup", "basement-garage-cleanout", "estate-cleanout",
    "landlord-turnover", "property-managers",
    "service-area", "how-it-works", "digital",
]
STATIC_HREFS = {
    "deep-cleaning": "/deep-cleaning", "carpet-cleaning": "/carpet-cleaning", "move-out-cleaning": "/move-out-cleaning",
    "same-day-cleaning": "/same-day-cleaning",
    "cleaning": "/cleaning", "junk-removal": "/junk-removal", "whole-house-cleanout": "/whole-house-cleanout", "fresh-start": "/fresh-start",
    "hoarding-cleanup": "/hoarding-cleanup", "basement-garage-cleanout": "/basement-garage-cleanout", "estate-cleanout": "/estate-cleanout",
    "landlord-turnover": "/landlord-turnover", "property-managers": "/property-managers",
    "service-area": "/service-area", "how-it-works": "/#how-it-works", "digital": "/digital",
}
GROUP_HEADINGS = ["Cleaning", "Cleanouts &amp; Junk", "For Landlords &amp; Property Managers"]
LABELS = {"whole-house-cleanout": "Whole House Cleanout", "fresh-start": "Fresh Start Bundle", "basement-garage-cleanout": "Basement &amp; Garage", "property-managers": "Property Manager Services"}


def assert_static_nav(html: str, path: str = ""):
    menu = re.search(r'<ul class="menu" data-testid="site-nav-menu".*?</ul>\s*</li>\s*</ul>', html, flags=re.S)
    assert menu, (path, "menu block missing")
    block = menu.group(0)
    ids = re.findall(r'data-testid="site-nav-link-([a-z-]+)"', block)
    assert ids == STATIC_ORDER, (path, ids)
    assert "site-nav-link-home" not in block, path
    for key, href in STATIC_HREFS.items():
        assert f'href="{href}" data-testid="site-nav-link-{key}"' in block, (path, key)
    for h in GROUP_HEADINGS:
        assert f'<span class="rule" aria-hidden="true"></span>{h}</div>' in block, (path, h)
    for key, label in LABELS.items():
        assert label in block, (path, label)
    assert re.search(r'site-nav-link-whole-house-cleanout"><span>Whole House Cleanout <span class="new">NEW</span>', block), path
