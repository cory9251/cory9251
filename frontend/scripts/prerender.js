#!/usr/bin/env node
// Build-time pre-render (SSG) of the public marketing routes so their full text is in the raw
// HTML with JavaScript disabled. Runs after `craco build`. App routes (/ops, /crew, /va) stay
// client-rendered. Deliberately NON-FATAL: any failure logs and exits 0 so a deploy can never break here.
const path = require("path");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..");
const BUILD = path.join(ROOT, "build");
const OUT = path.join(ROOT, "node_modules", ".cache", "prerender", "ssr.cjs");
// index.html doubles as the SPA fallback; extra routes get their own directory index (served at /route/).
const ROUTES = [
  { path: "/", file: "index.html" },
  { path: "/service-area", file: path.join("service-area", "index.html") },
  { path: "/property-managers", file: path.join("property-managers", "index.html") },
  { path: "/landlord-turnover", file: path.join("landlord-turnover", "index.html") },
];

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");

function applyHead(html, seo) {
  if (!seo) return html;
  html = html.replace(/<title>[\s\S]*?<\/title>/, `<title>${esc(seo.title)}</title>`);
  html = html.replace(/(<meta name="description" content=")[^"]*(")/, `$1${esc(seo.description)}$2`);
  html = html.replace(/(<link rel="canonical" href=")[^"]*(")/, `$1https://hcobnetwork.com${seo.path}$2`);
  for (const [prop, val] of Object.entries(seo.og || {})) {
    const re = new RegExp(`(<meta property="${prop}" content=")[^"]*(")`);
    html = re.test(html) ? html.replace(re, `$1${esc(val)}$2`) : html.replace("</head>", `  <meta property="${prop}" content="${esc(val)}" />\n</head>`);
  }
  // twitter card mirrors og
  html = html.replace(/(<meta name="twitter:title" content=")[^"]*(")/, `$1${esc(seo.og?.["og:title"] || seo.title)}$2`);
  html = html.replace(/(<meta name="twitter:description" content=")[^"]*(")/, `$1${esc(seo.description)}$2`);
  // Replace homepage JSON-LD blocks with this route's own schema.
  html = html.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>\s*/g, "");
  if (seo.jsonLd) html = html.replace("</head>", `  <script type="application/ld+json">${JSON.stringify(seo.jsonLd)}</script>\n</head>`);
  return html;
}

async function main() {
  const esbuild = require("esbuild");
  await esbuild.build({
    entryPoints: [path.join(__dirname, "ssr-entry.jsx")],
    outfile: OUT,
    bundle: true,
    platform: "node",
    format: "cjs",
    target: "node18",
    jsx: "automatic",
    logLevel: "silent",
    alias: { "@": path.join(ROOT, "src") },
    loader: { ".css": "empty", ".png": "dataurl", ".jpg": "dataurl", ".jpeg": "dataurl", ".svg": "dataurl", ".webp": "dataurl", ".gif": "dataurl", ".woff": "empty", ".woff2": "empty" },
    define: {
      "process.env.NODE_ENV": JSON.stringify("production"),
      "process.env.REACT_APP_BACKEND_URL": JSON.stringify(process.env.REACT_APP_BACKEND_URL || ""),
    },
  });
  const { render, seo } = require(OUT);

  const templatePath = path.join(BUILD, "index.html");
  if (!fs.existsSync(templatePath)) throw new Error(`missing ${templatePath}`);
  const template = fs.readFileSync(templatePath, "utf8");
  if (!template.includes('<div id="root"></div>')) throw new Error("root placeholder not found (already pre-rendered?)");

  for (const r of ROUTES) {
    const markup = render(r.path);
    if (!markup || markup.length < 2000) throw new Error(`render of ${r.path} produced too little markup`);
    // 1) Pre-rendered markup. 2) Guard: clear it synchronously when the browser path isn't this route
    //    (index.html is also the SPA fallback for /ops, /crew, ... — no flash of wrong content).
    // 3) With JS off, framer-motion's initial "hidden" inline styles would hide content — undo them.
    const injected =
      `<div id="root" data-prerendered="${r.path}">${markup}</div>` +
      `<script>(function(){var p=location.pathname.replace(/\\/+$/,"")||"/";if(p!==${JSON.stringify(r.path)}){var r=document.getElementById("root");r.textContent="";r.removeAttribute("data-prerendered");}})();</script>` +
      `<noscript><style>#root [style*="opacity:0"],#root [style*="opacity: 0"]{opacity:1!important;transform:none!important}</style></noscript>`;
    const html = applyHead(template, seo(r.path)).replace('<div id="root"></div>', injected);
    const file = path.join(BUILD, r.file);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, html);
    console.log(`[prerender] ${r.path} → ${path.relative(ROOT, file)} (${(markup.length / 1024).toFixed(1)} KB of markup)`);
  }
}

// Blog + Family Resource Center: pull every live page from the API and write it as static HTML.
async function blog() {
  const base = process.env.REACT_APP_BACKEND_URL;
  if (!base) throw new Error("REACT_APP_BACKEND_URL not set");
  const res = await fetch(`${base}/api/blog/export`, { signal: AbortSignal.timeout(30000) });
  if (!res.ok) throw new Error(`export returned ${res.status}`);
  const { files, sitemap } = await res.json();
  for (const f of files) {
    const out = path.join(BUILD, f.path);
    if (!out.startsWith(BUILD + path.sep)) continue;
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, f.content);
  }
  const smPath = path.join(BUILD, "sitemap.xml");
  if (fs.existsSync(smPath)) {
    let sm = fs.readFileSync(smPath, "utf8");
    const add = sitemap.filter((u) => !sm.includes(`<loc>${u.loc}</loc>`))
      .map((u) => `  <url>\n    <loc>${u.loc}</loc>\n    <lastmod>${u.lastmod}</lastmod>\n  </url>\n`).join("");
    sm = sm.replace("</urlset>", `${add}</urlset>`);
    fs.writeFileSync(smPath, sm);
  }
  console.log(`[prerender] blog: ${files.length} files written`);
}

main().catch((err) => {
  console.warn(`[prerender] skipped — routes stay client-rendered. Reason: ${err && err.message ? err.message : err}`);
}).then(() => blog()).catch((err) => {
  console.warn(`[prerender] blog skipped — pages stay API-rendered. Reason: ${err && err.message ? err.message : err}`);
}).finally(() => process.exit(0));
