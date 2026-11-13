import re, pathlib

ROOT = pathlib.Path("/app/frontend/public")
PAGES = ["basement-garage-cleanout", "carpet-cleaning", "cleaning", "deep-cleaning", "estate-cleanout",
         "hoarding-cleanup", "junk-removal", "move-out-cleaning", "same-day-cleaning", "whole-house-cleanout", "fresh-start"]

CHIP = re.compile(r'<div class="(chip|pill pay)( on)?"([^>]*)>(.*?)</div>')

def chip_repl(m):
    cls, on, attrs, inner = m.groups()
    pressed = "true" if on else "false"
    return f'<button type="button" class="{cls}{on or ""}" aria-pressed="{pressed}"{attrs}>{inner}</button>'

ATTRS = [
    (r'type="tel"', 'autocomplete="tel" inputmode="tel"'),
    (r'type="email"', 'autocomplete="email" inputmode="email" autocapitalize="off" spellcheck="false"'),
    (r'id="(?:b|cb|f)-name"', 'autocomplete="name" autocapitalize="words"'),
    (r'id="(?:b|f)-(?:address|addr)"', 'autocomplete="street-address"'),
    (r'id="(?:f-)?zip"', 'autocomplete="postal-code" pattern="[0-9]*"'),
]

def add_input_attrs(html):
    def fix(m):
        tag = m.group(0)
        if 'type="hidden"' in tag or 'display:none' in tag:
            return tag
        for key, extra in ATTRS:
            if re.search(key, tag):
                for pair in extra.split(" "):
                    name = pair.split("=")[0]
                    if f"{name}=" not in tag:
                        tag = tag.replace("<input ", f"<input {pair} ", 1)
        return tag
    return re.sub(r"<input [^>]*>", fix, html)

def link_labels(html):
    # <label class="fld">X</label>\n <input ... id="y">  ->  add for="y"
    return re.sub(r'<label class="fld">(.*?)</label>(\s*)<(input|textarea|select)([^>]*?)id="([^"]+)"',
                  lambda m: f'<label class="fld" for="{m.group(5)}">{m.group(1)}</label>{m.group(2)}<{m.group(3)}{m.group(4)}id="{m.group(5)}"',
                  html)

def chk_spans(html):
    return re.sub(r'<div class="chk"><input([^>]*?)id="([^"]+)"([^>]*)/><span>(.*?)</span></div>',
                  r'<div class="chk"><input\1id="\2"\3/><label for="\2">\4</label></div>', html)

for p in PAGES:
    f = ROOT / p / "index.html"
    html = f.read_text()
    orig = html
    html = CHIP.sub(chip_repl, html)
    html = html.replace('document.createElement("div");\n        d.className = "pill"', 'document.createElement("button"); d.type = "button";\n        d.className = "pill"')
    html = html.replace('document.createElement("div");\n            p.className = "pill"', 'document.createElement("button"); p.type = "button";\n            p.className = "pill"')
    html = html.replace('document.createElement("div");\n          d.className = "addon"', 'document.createElement("button"); d.type = "button";\n          d.className = "addon"')
    html = add_input_attrs(html)
    html = link_labels(html)
    html = chk_spans(html)
    if "hcob-forms-mobile.css" not in html:
        html = html.replace("</head>", '  <link rel="stylesheet" href="/hcob-forms-mobile.css" />\n</head>', 1)
        html = html.replace("</body>", '  <script src="/hcob-forms-mobile.js" defer></script>\n</body>', 1)
    if html != orig:
        f.write_text(html)
    print(p, "buttons:", html.count('<button type="button" class="chip') + html.count('class="pill pay'),
          "createButton:", html.count('createElement("button")'))
