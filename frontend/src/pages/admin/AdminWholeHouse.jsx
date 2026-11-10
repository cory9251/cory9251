import React, { useEffect, useState } from "react";
import { api, getErr } from "@/lib/api";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ArrowSquareOut, Plus, Trash, UploadSimple } from "@phosphor-icons/react";

const Card = ({ title, note, testid, children }) => (
  <div className="border border-[#E5E7EB] bg-white p-5" data-testid={testid}>
    <div className="font-display text-base font-black tracking-tight">{title}</div>
    {note && <p className="mt-1 text-xs text-[#6B7280]">{note}</p>}
    <div className="mt-4 space-y-3">{children}</div>
  </div>
);
const Field = ({ label, children }) => (
  <label className="block">
    <span className="text-[11px] font-bold text-[#6B7280]">{label}</span>
    <div className="mt-1">{children}</div>
  </label>
);
const TA = (props) => <textarea {...props} className="w-full rounded-sm border border-[#E5E7EB] p-2 text-sm" />;

const PhotoInput = ({ value, onChange, testid }) => {
  const [busy, setBusy] = useState(false);
  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const { data } = await api.post("/whole-house/admin/photo", fd);
      onChange(data.url);
      toast.success("Photo uploaded — save to publish");
    } catch (e) { toast.error(getErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="flex items-center gap-2">
      <Input value={value || ""} onChange={(e) => onChange(e.target.value)} placeholder="/path/to/photo.webp" data-testid={`${testid}-url`} />
      <label className="inline-flex h-9 cursor-pointer items-center gap-1 rounded-sm border border-[#E5E7EB] px-3 text-xs font-bold" data-testid={`${testid}-upload`}>
        <UploadSimple size={14} />{busy ? "…" : "Upload"}
        <input type="file" accept="image/*,.heic" className="hidden" onChange={(e) => upload(e.target.files[0])} />
      </label>
    </div>
  );
};

const JobEditor = ({ job, onChange, onRemove, i }) => {
  const set = (k, v) => onChange({ ...job, [k]: v });
  return (
    <div className="border border-[#E5E7EB] p-3 space-y-2" data-testid={`whc-admin-job-${i}`}>
      <div className="grid gap-2 md:grid-cols-2">
        <Field label="Neighborhood (no address)"><Input value={job.neighborhood} onChange={(e) => set("neighborhood", e.target.value)} data-testid={`whc-admin-job-${i}-hood`} /></Field>
        <Field label="Time on site"><Input value={job.time_on_site} onChange={(e) => set("time_on_site", e.target.value)} /></Field>
      </div>
      <Field label="What the job was"><TA rows={2} value={job.what} onChange={(e) => set("what", e.target.value)} /></Field>
      <div className="grid gap-2 md:grid-cols-2">
        <Field label="Before photo"><PhotoInput value={job.before_url} onChange={(v) => set("before_url", v)} testid={`whc-admin-job-${i}-before`} /></Field>
        <Field label="After photo"><PhotoInput value={job.after_url} onChange={(v) => set("after_url", v)} testid={`whc-admin-job-${i}-after`} /></Field>
      </div>
      <div className="flex flex-wrap items-center gap-4 text-xs">
        <label className="flex items-center gap-1"><input type="checkbox" checked={!!job.consent} onChange={(e) => set("consent", e.target.checked)} data-testid={`whc-admin-job-${i}-consent`} />Owner gave written consent</label>
        <label className="flex items-center gap-1"><input type="checkbox" checked={!!job.published} onChange={(e) => set("published", e.target.checked)} data-testid={`whc-admin-job-${i}-published`} />Show on page</label>
        <button type="button" className="ml-auto inline-flex items-center gap-1 text-[#B3261E]" onClick={onRemove} data-testid={`whc-admin-job-${i}-remove`}><Trash size={14} />Remove</button>
      </div>
    </div>
  );
};

const zipText = (m) => Object.entries(m || {}).map(([z, t]) => `${z} ${t}`).join("\n");

export default function AdminWholeHouse() {
  const [ov, setOv] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [saving, setSaving] = useState(false);
  const load = async () => {
    try {
      const { data } = await api.get("/whole-house/admin/overview");
      setOv(data);
      setCfg({ ...data.config, zipsText: zipText(data.config.core_zips) });
    } catch (e) { toast.error(getErr(e)); }
  };
  useEffect(() => { load(); }, []);
  if (!cfg) return <div className="p-6 text-sm text-[#6B7280]">Loading…</div>;

  const set = (k, v) => setCfg((c) => ({ ...c, [k]: v }));
  const setRow = (i, k, v) => set("price_rows", cfg.price_rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const save = async () => {
    const bad = (cfg.jobs || []).findIndex((j) => !(j.neighborhood || "").trim());
    if (bad >= 0) { toast.error(`Job ${bad + 1}: add the neighborhood (e.g. "Rowhome, West Baltimore") or remove the job.`); return; }
    setSaving(true);
    try {
      const { zipsText, core_zips, updated_at, updated_by, ...rest } = cfg;
      const payload = {
        ...rest, core_zips: zipsText,
        price_rows: cfg.price_rows.map((r) => ({ ...r, low: Number(r.low) || 0, high: r.high === "" || r.high == null ? null : Number(r.high) })),
        travel_rate: Number(cfg.travel_rate) || 0, travel_free_miles: Number(cfg.travel_free_miles) || 0, deposit_pct: Number(cfg.deposit_pct) || 0,
        reviews: (cfg.reviews || []).filter((r) => r.name && r.text),
      };
      const { data } = await api.put("/whole-house/admin/config", payload);
      setCfg({ ...data.config, zipsText: zipText(data.config.core_zips) });
      toast.success("Saved — live on the page now");
    } catch (e) { toast.error(getErr(e)); } finally { setSaving(false); }
  };
  const ev = ov?.events || {};
  const count = (e) => Object.values(ev[e] || {}).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-5 p-4 md:p-6" data-testid="admin-whole-house">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-black tracking-tight">Whole House Cleanout page</h1>
          <a href="/whole-house-cleanout" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-bold text-[#8F3F0E]">Open page <ArrowSquareOut size={12} /></a>
        </div>
        <Button onClick={save} disabled={saving} data-testid="whc-admin-save">{saving ? "Saving…" : "Save changes"}</Button>
      </div>

      <Card title="Last 30 days" testid="whc-admin-stats" note="Judge this page on booked jobs, not lead volume alone.">
        <div className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
          {[["Page views", count("page_view")], ["Form starts", count("form_start")], ["Submits", count("form_submit")], ["Calls tapped", count("click_call")],
            ["Reached pricing", count("scroll_pricing")], ["Uploads OK / failed", `${count("file_upload_success")} / ${count("file_upload_fail")}`],
            ["ZIP core / travel / out", `${ev.zip_result?.core || 0} / ${ev.zip_result?.travel || 0} / ${ev.zip_result?.outside || 0}`], ["To Fresh Start", ev.click_out?.fresh_start || 0]]
            .map(([l, v]) => <div key={l}><div className="text-[11px] font-bold text-[#6B7280]">{l}</div><div className="font-black">{v}</div></div>)}
        </div>
        <div className="text-xs text-[#6B7280]">Leads by status: {Object.entries(ov?.lead_statuses || {}).map(([k, v]) => `${k} ${v}`).join(" · ") || "none yet"}</div>
      </Card>

      <Card title="Price ranges" testid="whc-admin-prices" note="Shown in the pricing table, FAQ and search markup. Leave 'High' empty for a '+' price.">
        {cfg.price_rows.map((r, i) => (
          <div key={i} className="grid gap-2 md:grid-cols-6">
            <Field label="Row"><Input value={r.name} onChange={(e) => setRow(i, "name", e.target.value)} /></Field>
            <Field label="Sub"><Input value={r.sub} onChange={(e) => setRow(i, "sub", e.target.value)} /></Field>
            <Field label="Low $"><Input type="number" value={r.low} onChange={(e) => setRow(i, "low", e.target.value)} data-testid={`whc-admin-low-${i}`} /></Field>
            <Field label="High $"><Input type="number" value={r.high ?? ""} onChange={(e) => setRow(i, "high", e.target.value)} data-testid={`whc-admin-high-${i}`} /></Field>
            <div className="md:col-span-2"><Field label="What it looks like"><Input value={r.desc} onChange={(e) => setRow(i, "desc", e.target.value)} /></Field></div>
          </div>
        ))}
      </Card>

      <Card title="Fees, terms and promises" testid="whc-admin-terms">
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Travel $/mile"><Input type="number" value={cfg.travel_rate} onChange={(e) => set("travel_rate", e.target.value)} /></Field>
          <Field label="Free miles"><Input type="number" value={cfg.travel_free_miles} onChange={(e) => set("travel_free_miles", e.target.value)} /></Field>
          <Field label="Travel measured (e.g. 'one-way')"><Input value={cfg.travel_basis} onChange={(e) => set("travel_basis", e.target.value)} data-testid="whc-admin-travel-basis" /></Field>
          <Field label="Deposit %"><Input type="number" value={cfg.deposit_pct} onChange={(e) => set("deposit_pct", e.target.value)} /></Field>
          <Field label="Card fee"><Input value={cfg.card_fee} onChange={(e) => set("card_fee", e.target.value)} /></Field>
          <Field label="Quote turnaround (e.g. 'the same day')"><Input value={cfg.quote_turnaround} onChange={(e) => set("quote_turnaround", e.target.value)} /></Field>
        </div>
        <Field label="'How fast can you do it?' answer"><TA rows={3} value={cfg.lead_time_text} onChange={(e) => set("lead_time_text", e.target.value)} /></Field>
        <Field label="Donation partner (leave empty to hide the donation question)"><Input value={cfg.donation_partner} onChange={(e) => set("donation_partner", e.target.value)} data-testid="whc-admin-donation" /></Field>
      </Card>

      <Card title="Recent cleanouts (before & after)" testid="whc-admin-jobs" note="Real photos only, no addresses or names, written owner consent before publishing.">
        {(cfg.jobs || []).map((j, i) => (
          <JobEditor key={j.id || i} i={i} job={j} onChange={(nj) => set("jobs", cfg.jobs.map((x, k) => (k === i ? nj : x)))} onRemove={() => set("jobs", cfg.jobs.filter((_, k) => k !== i))} />
        ))}
        <Button variant="outline" onClick={() => set("jobs", [...(cfg.jobs || []), { neighborhood: "", what: "", time_on_site: "", before_url: "", after_url: "", published: false, consent: false }])} data-testid="whc-admin-add-job"><Plus size={14} /> Add job</Button>
      </Card>

      <Card title="No-travel-fee ZIP codes" testid="whc-admin-zips" note="One per line: ZIP then town (e.g. '21207 Gwynn Oak'). Other Maryland ZIPs see the travel-fee message; out-of-state ZIPs can't submit.">
        <TA rows={8} value={cfg.zipsText} onChange={(e) => set("zipsText", e.target.value)} data-testid="whc-admin-zips-text" />
      </Card>

      <Card title="Owner photo, reviews & rating" testid="whc-admin-trust" note="Everything here stays hidden on the page until filled in. Real photo of Cory only.">
        <Field label="Cory's photo"><PhotoInput value={cfg.owner_photo_url} onChange={(v) => set("owner_photo_url", v)} testid="whc-admin-owner" /></Field>
        <Field label="Google Business Profile URL"><Input value={cfg.gbp_url} onChange={(e) => set("gbp_url", e.target.value)} /></Field>
        <Field label="Rating tile (add only at 20+ reviews, 4.5★+ — e.g. '4.8 from 27 Google reviews')"><Input value={cfg.rating_text} onChange={(e) => set("rating_text", e.target.value)} /></Field>
        {(cfg.reviews || []).map((r, i) => (
          <div key={i} className="grid gap-2 md:grid-cols-4">
            <Input placeholder="First name" value={r.name} onChange={(e) => set("reviews", cfg.reviews.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)))} />
            <Input placeholder="Neighborhood" value={r.neighborhood} onChange={(e) => set("reviews", cfg.reviews.map((x, k) => (k === i ? { ...x, neighborhood: e.target.value } : x)))} />
            <div className="md:col-span-2 flex gap-2"><Input placeholder="Review text (real, with permission)" value={r.text} onChange={(e) => set("reviews", cfg.reviews.map((x, k) => (k === i ? { ...x, text: e.target.value } : x)))} /><button type="button" onClick={() => set("reviews", cfg.reviews.filter((_, k) => k !== i))} aria-label="Remove review"><Trash size={14} /></button></div>
          </div>
        ))}
        {(cfg.reviews || []).length < 5 && <Button variant="outline" onClick={() => set("reviews", [...(cfg.reviews || []), { name: "", neighborhood: "", text: "" }])} data-testid="whc-admin-add-review"><Plus size={14} /> Add review</Button>}
      </Card>
    </div>
  );
}
