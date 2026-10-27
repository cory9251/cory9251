import re, glob, os
os.chdir('/app/frontend/public')
OLD = '<li><a href="/basement-garage-cleanout" data-testid="site-nav-link-basement-garage-cleanout">Basement &amp; Garage</a></li>\n'
NEW = OLD + '              <li><a href="/estate-cleanout" data-testid="site-nav-link-estate-cleanout">Estate Cleanouts</a></li>\n'
for p in sorted(glob.glob('*/index.html') + glob.glob('*/thanks/index.html')):
    s = open(p, encoding='utf-8').read()
    if 'class="site-nav"' not in s or 'site-nav-link-estate-cleanout' in s:
        continue
    assert s.count(OLD) == 1, p
    open(p, 'w', encoding='utf-8').write(s.replace(OLD, NEW))
    print('ok', p)
