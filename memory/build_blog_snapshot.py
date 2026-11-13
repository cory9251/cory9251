"""Writes the live blog/resources pages from the API into frontend/public as a static fallback, and adds them to sitemap.xml."""
import json
import pathlib
import urllib.request

PUB = pathlib.Path("/app/frontend/public")
data = json.load(urllib.request.urlopen("http://localhost:8001/api/blog/export", timeout=30))
for f in data["files"]:
    out = PUB / f["path"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f["content"])
    print("wrote", out)
sm_path = PUB / "sitemap.xml"
sm = sm_path.read_text()
add = "".join(f"  <url>\n    <loc>{u['loc']}</loc>\n    <lastmod>{u['lastmod']}</lastmod>\n  </url>\n"
              for u in data["sitemap"] if f"<loc>{u['loc']}</loc>" not in sm)
if add:
    sm_path.write_text(sm.replace("</urlset>", "  <!-- Family Resource Center + blog -->\n" + add + "</urlset>"))
print("sitemap entries added:", add.count("<url>"))
