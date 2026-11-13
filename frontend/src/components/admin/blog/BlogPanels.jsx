import React, { useRef, useState } from "react";
import { CheckCircle, WarningCircle, Plus, Trash, UploadSimple } from "@phosphor-icons/react";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";

export const SERVICE_PAGES = [
  ["/hoarding-cleanup", "Hoarding Cleanup"], ["/estate-cleanout", "Estate Cleanouts"], ["/whole-house-cleanout", "Whole House Cleanout"],
  ["/fresh-start", "Fresh Start Bundle"], ["/junk-removal", "Junk Removal"], ["/basement-garage-cleanout", "Basement & Garage"],
];

const tone = (n, [g1, g2], [y1, y2]) => (n >= g1 && n <= g2 ? "text-[#15803D]" : n >= y1 && n <= y2 ? "text-[#B45309]" : "text-[#B91C1C]");

export function Field({ label, hint, children, testid }) {
  return (
    <div className="space-y-1" data-testid={testid}>
      <Label className="text-xs font-bold">{label}</Label>
      {children}
      {hint && <div className="text-[11px] text-[#6B7280]">{hint}</div>}
    </div>
  );
}

export function Counter({ value, green, yellow, testid }) {
  const n = (value || "").length;
  return <span className={`text-[11px] font-bold ${tone(n, green, yellow)}`} data-testid={testid}>{n} characters</span>;
}

export function SeoChecklist({ analysis }) {
  if (!analysis) return <div className="text-xs text-[#6B7280]">Analyzing…</div>;
  const s = analysis.score;
  return (
    <div className="space-y-3" data-testid="blog-seo-checklist">
      <div className="flex items-baseline justify-between">
        <span className="text-xs font-bold uppercase tracking-wider text-[#6B7280]">SEO score</span>
        <span className={`text-3xl font-black ${s >= 80 ? "text-[#15803D]" : s >= 55 ? "text-[#B45309]" : "text-[#B91C1C]"}`} data-testid="blog-seo-score">{s}<span className="text-sm text-[#6B7280]">/100</span></span>
      </div>
      {analysis.blockers.length > 0 && (
        <div className="border border-[#FCA5A5] bg-[#FEF2F2] p-2 text-xs text-[#991B1B]" data-testid="blog-seo-blockers">
          <b>Blocks publishing:</b> {analysis.blockers.join(" · ")}
        </div>
      )}
      <ul className="space-y-1.5 text-xs">
        {analysis.checks.map((c) => (
          <li key={c.key} className="flex gap-2" data-testid={`blog-check-${c.key}`}>
            {c.ok ? <CheckCircle size={16} weight="fill" className="shrink-0 text-[#15803D]" /> : <WarningCircle size={16} weight="fill" className="shrink-0 text-[#D97706]" />}
            <span>{c.label}{c.detail && <span className="block text-[#6B7280]">{c.detail}</span>}</span>
          </li>
        ))}
      </ul>
      <div className="text-[11px] text-[#6B7280]">{analysis.word_count} words · {analysis.reading_time} min read. Warnings don't block publishing.</div>
    </div>
  );
}

const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

export function SerpPreview({ title, url, description }) {
  const [mobile, setMobile] = useState(false);
  return (
    <div className="space-y-2" data-testid="blog-serp-preview">
      <div className="flex gap-1 text-xs">
        {["Desktop", "Mobile"].map((k) => (
          <button key={k} type="button" onClick={() => setMobile(k === "Mobile")} className={`border px-2 py-1 font-bold ${mobile === (k === "Mobile") ? "border-[#030712] bg-[#030712] text-white" : "border-[#E5E7EB]"}`} data-testid={`blog-serp-${k.toLowerCase()}`}>{k}</button>
        ))}
      </div>
      <div className={`border border-[#E5E7EB] bg-white p-4 font-sans ${mobile ? "max-w-[380px]" : "max-w-[620px]"}`}>
        <div className="text-[12px] text-[#202124]">hcobnetwork.com <span className="text-[#5f6368]">› {url.replace(/^https?:\/\/[^/]+\//, "").split("/").join(" › ")}</span></div>
        <div className={`mt-1 text-[#1a0dab] ${mobile ? "text-[18px]" : "text-[20px]"} leading-snug`}>{cut(title || "", mobile ? 70 : 60)}</div>
        <div className="mt-1 text-[14px] leading-snug text-[#4d5156]">{cut(description || "Add a meta description…", mobile ? 120 : 158)}</div>
      </div>
    </div>
  );
}

export function SocialPreview({ image, title, description }) {
  return (
    <div className="max-w-[500px] overflow-hidden border border-[#DADDE1] bg-white" data-testid="blog-social-preview">
      {image ? <img src={image} alt="" className="aspect-[1200/630] w-full object-cover" /> : <div className="aspect-[1200/630] w-full bg-[#F0F2F5]" />}
      <div className="bg-[#F0F2F5] p-3">
        <div className="text-[12px] uppercase text-[#606770]">hcobnetwork.com</div>
        <div className="text-[16px] font-bold leading-snug text-[#1d2129]">{cut(title || "", 88)}</div>
        <div className="text-[14px] text-[#606770]">{cut(description || "", 110)}</div>
      </div>
    </div>
  );
}

export function ImageField({ image, onChange, onUpload }) {
  const ref = useRef(null);
  const [busy, setBusy] = useState(false);
  const pick = async (f) => {
    if (!f) return;
    setBusy(true);
    const up = await onUpload(f);
    setBusy(false);
    if (up) onChange({ ...image, url: up.url, og_url: up.og_url });
  };
  return (
    <div className="space-y-3" data-testid="blog-featured-image">
      {image.url ? <img src={image.url} alt={image.alt || ""} className="aspect-video w-full max-w-md object-cover" data-testid="blog-featured-preview" /> : <div className="flex aspect-video w-full max-w-md items-center justify-center bg-[#F3F4F6] text-xs text-[#6B7280]">No featured image</div>}
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => ref.current?.click()} disabled={busy} className="inline-flex items-center gap-1 border border-[#030712] px-3 py-2 text-xs font-bold" data-testid="blog-featured-upload">
          <UploadSimple size={14} /> {busy ? "Optimizing…" : image.url ? "Replace image" : "Upload image"}
        </button>
        {image.url && <button type="button" onClick={() => onChange({ url: "", og_url: "", alt: "" })} className="text-xs text-[#B91C1C] underline" data-testid="blog-featured-remove">Remove</button>}
      </div>
      <input ref={ref} type="file" accept="image/*" className="hidden" onChange={(e) => pick(e.target.files?.[0])} data-testid="blog-featured-input" />
      <p className="text-[11px] text-[#6B7280]">Converted to WebP, resized to 1600px wide, kept under 200 KB, plus a 1200×630 crop for social sharing.</p>
      <Field label="Alt text (required to publish)">
        <Input value={image.alt || ""} onChange={(e) => onChange({ ...image, alt: e.target.value })} placeholder="Describe what the photo shows" data-testid="blog-featured-alt" />
      </Field>
    </div>
  );
}

export function FaqEditor({ faq, onChange }) {
  const set = (i, k, v) => onChange(faq.map((f, j) => (j === i ? { ...f, [k]: v } : f)));
  return (
    <div className="space-y-3" data-testid="blog-faq-editor">
      {faq.map((f, i) => (
        <div key={i} className="space-y-2 border border-[#E5E7EB] p-3" data-testid={`blog-faq-item-${i}`}>
          <div className="flex gap-2">
            <Input value={f.q} onChange={(e) => set(i, "q", e.target.value)} placeholder="Question" data-testid={`blog-faq-q-${i}`} />
            <button type="button" aria-label="Remove question" onClick={() => onChange(faq.filter((_, j) => j !== i))} className="border border-[#E5E7EB] px-2 text-[#B91C1C]" data-testid={`blog-faq-remove-${i}`}><Trash size={14} /></button>
          </div>
          <Textarea rows={3} value={f.a} onChange={(e) => set(i, "a", e.target.value)} placeholder="Answer. Links: [text](/blog/slug)" data-testid={`blog-faq-a-${i}`} />
        </div>
      ))}
      <button type="button" onClick={() => onChange([...faq, { q: "", a: "" }])} className="inline-flex items-center gap-1 border border-[#030712] px-3 py-2 text-xs font-bold" data-testid="blog-faq-add"><Plus size={14} /> Add question</button>
      <p className="text-[11px] text-[#6B7280]">Any FAQ automatically adds FAQPage schema.</p>
    </div>
  );
}

export function LinkSelect({ value, onChange, testid }) {
  const known = SERVICE_PAGES.some(([p]) => p === value);
  return (
    <div className="flex flex-col gap-2 sm:flex-row">
      <select value={known ? value : "custom"} onChange={(e) => onChange(e.target.value === "custom" ? "" : e.target.value)} className="h-10 border border-[#E5E7EB] bg-white px-2 text-sm" data-testid={testid}>
        {SERVICE_PAGES.map(([p, n]) => <option key={p} value={p}>{n} ({p})</option>)}
        <option value="custom">Custom URL…</option>
      </select>
      {!known && <Input value={value || ""} onChange={(e) => onChange(e.target.value)} placeholder="/your-page or https://…" data-testid={`${testid}-custom`} />}
    </div>
  );
}

export function CtaEditor({ cta, onChange }) {
  const set = (k, v) => onChange({ ...cta, [k]: v });
  return (
    <div className="grid gap-3 sm:grid-cols-2" data-testid="blog-cta-editor">
      <Field label="Headline"><Input value={cta.headline || ""} onChange={(e) => set("headline", e.target.value)} data-testid="blog-cta-headline" /></Field>
      <Field label="Button label"><Input value={cta.label || ""} onChange={(e) => set("label", e.target.value)} data-testid="blog-cta-label" /></Field>
      <div className="sm:col-span-2"><Field label="Text"><Textarea rows={2} value={cta.text || ""} onChange={(e) => set("text", e.target.value)} data-testid="blog-cta-text" /></Field></div>
      <div className="sm:col-span-2"><Field label="Button link"><LinkSelect value={cta.href || ""} onChange={(v) => set("href", v)} testid="blog-cta-href" /></Field></div>
      <Field label="Secondary link label (optional)"><Input value={cta.secondary_label || ""} onChange={(e) => set("secondary_label", e.target.value)} data-testid="blog-cta-sec-label" /></Field>
      <Field label="Secondary link URL"><Input value={cta.secondary_href || ""} onChange={(e) => set("secondary_href", e.target.value)} data-testid="blog-cta-sec-href" /></Field>
    </div>
  );
}
