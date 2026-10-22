#!/usr/bin/env node
// Build-time pre-render (SSG) of the homepage into build/index.html so its full
// text is present in the raw HTML with JavaScript disabled. Runs after `craco build`.
// Deliberately NON-FATAL: any failure logs and exits 0 so a deploy can never break here.
const path = require("path");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..");
const BUILD = path.join(ROOT, "build");
const OUT = path.join(ROOT, "node_modules", ".cache", "prerender", "ssr.cjs");
const ROUTES = [{ path: "/", file: "index.html" }];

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
  const { render } = require(OUT);

  for (const r of ROUTES) {
    const file = path.join(BUILD, r.file);
    if (!fs.existsSync(file)) throw new Error(`missing ${file}`);
    let html = fs.readFileSync(file, "utf8");
    if (!html.includes('<div id="root"></div>')) throw new Error("root placeholder not found (already pre-rendered?)");
    const markup = render(r.path);
    if (!markup || markup.length < 2000) throw new Error("render produced too little markup");
    // 1) Pre-rendered markup. 2) Guard: index.html is also the SPA fallback for every other route, so
    //    clear the homepage markup synchronously when the path isn't "/" (no flash on /ops, /crew, ...).
    // 3) With JS off, framer-motion's initial "hidden" inline styles would hide the hero — undo them.
    const injected =
      `<div id="root" data-prerendered="/">${markup}</div>` +
      `<script>(function(){var p=location.pathname.replace(/\\/+$/,"");if(p!==""){var r=document.getElementById("root");r.textContent="";r.removeAttribute("data-prerendered");}})();</script>` +
      `<noscript><style>#root [style*="opacity:0"],#root [style*="opacity: 0"]{opacity:1!important;transform:none!important}</style></noscript>`;
    html = html.replace('<div id="root"></div>', injected);
    fs.writeFileSync(file, html);
    console.log(`[prerender] ${r.path} → ${path.relative(ROOT, file)} (${(markup.length / 1024).toFixed(1)} KB of markup)`);
  }
}

main().catch((err) => {
  console.warn(`[prerender] skipped — homepage stays client-rendered. Reason: ${err && err.message ? err.message : err}`);
  process.exit(0);
});
