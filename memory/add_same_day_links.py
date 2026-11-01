import glob, os, re
os.chdir('/app/frontend/public')
OLD = '<li><a href="/move-out-cleaning" data-testid="site-nav-link-move-out-cleaning">Move-Out Cleaning</a></li>\n'
NEW = OLD + '              <li><a href="/same-day-cleaning" data-testid="site-nav-link-same-day-cleaning">Same-Day Cleaning</a></li>\n'
for p in sorted(glob.glob('*/index.html') + glob.glob('*/thanks/index.html')):
    s = open(p, encoding='utf-8').read()
    if 'class="site-nav"' not in s or 'site-nav-link-same-day-cleaning' in s:
        continue
    assert s.count(OLD) == 1, p
    open(p, 'w', encoding='utf-8').write(s.replace(OLD, NEW))
    print('nav ok', p)

# "Need it today?" inbound line under each hero trust strip
BANNER = '<p class="sd-today" data-testid="need-it-today"><a href="/same-day-cleaning">Need it today? Same-day cleaning in Baltimore &mdash; request by noon</a></p>'
CSS = '.sd-today{margin:12px 0 0;font-size:13.5px;font-weight:bold}.sd-today a{display:inline-block;padding:10px 0;color:#9A4512}\n'
TARGETS = {
    'cleaning/index.html': '<div class="trust" id="trust-strip">Vetted local cleaners &bull; Custom checklist for every job &bull; Serving all of Maryland</div>',
    'deep-cleaning/index.html': None,
    'move-out-cleaning/index.html': '<div class="trust" data-testid="mo-trust-strip">Real prices, no walkthrough &nbsp;&bull;&nbsp; Supplies included &nbsp;&bull;&nbsp; Junk removal available same visit</div>',
    'junk-removal/index.html': '<div class="trust" data-testid="jr-trust-strip">Vetted local crews &nbsp;&bull;&nbsp; We do all the lifting &nbsp;&bull;&nbsp; Prices published, not negotiated &nbsp;&bull;&nbsp; All of Maryland</div>',
}
for p, anchor in TARGETS.items():
    s = open(p, encoding='utf-8').read()
    if 'need-it-today' in s:
        continue
    if anchor is None:
        m = re.search(r'<div class="trust">.*?</div>', s, flags=re.S)
        assert m, p
        anchor = m.group(0)
    assert s.count(anchor) == 1, p
    s = s.replace(anchor, anchor + '\n      ' + BANNER)
    s = s.replace('</style>', CSS + '  </style>', 1)
    open(p, 'w', encoding='utf-8').write(s)
    print('banner ok', p)

# sitemap
sm = open('sitemap.xml', encoding='utf-8').read()
if 'same-day-cleaning' not in sm:
    m = re.search(r'(  <url>\n    <loc>https://hcobnetwork.com/estate-cleanout</loc>.*?</url>\n)', sm, flags=re.S)
    assert m
    entry = m.group(1).replace('estate-cleanout', 'same-day-cleaning')
    sm = sm.replace(m.group(1), m.group(1) + entry)
    open('sitemap.xml', 'w', encoding='utf-8').write(sm)
    print('sitemap ok')

# homepage schema makesOffer
ix = open('index.html', encoding='utf-8').read()
if 'same-day-cleaning' not in ix:
    old = '{ "@type": "Offer", "itemOffered": { "@type": "Service", "name": "Move-Out Cleaning", "url": "https://hcobnetwork.com/move-out-cleaning" } },'
    assert ix.count(old) == 1
    ix = ix.replace(old, old + '\n                { "@type": "Offer", "itemOffered": { "@type": "Service", "name": "Same-Day & Emergency Cleaning", "url": "https://hcobnetwork.com/same-day-cleaning" } },')
    open('index.html', 'w', encoding='utf-8').write(ix)
    print('schema ok')
