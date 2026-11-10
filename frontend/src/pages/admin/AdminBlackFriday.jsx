import React, { useEffect, useState } from "react";
import { api, getErr } from "@/lib/api";
import { toast } from "sonner";
import { ArrowSquareOut } from "@phosphor-icons/react";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const src = (a = {}) => [a.utm_source, a.utm_medium, a.utm_campaign, a.utm_content].filter(Boolean).join(" / ") || (a.fbclid ? "facebook (fbclid)" : a.gclid ? "google (gclid)" : "direct");

const LeadRow = ({ l }) => (
  <tr className="border-t border-[#E5E7EB]" data-testid={`bf-admin-lead-${l.lead_id}`}>
    <td className="p-2 font-bold">{l.name}<div className="text-xs font-normal text-[#6B7280]">{fmt(l.created_at)}</div></td>
    <td className="p-2"><a href={`tel:${l.phone}`} className="underline">{l.phone}</a><div className="text-xs"><a href={`mailto:${l.email}`} className="underline">{l.email}</a></div></td>
    <td className="p-2">{l.business_label}<div className="text-xs text-[#6B7280]">Website: {l.website_label}</div></td>
    <td className="p-2 text-xs">{src(l.attribution)}</td>
    <td className="p-2"><span className={`px-2 py-0.5 text-[10px] font-bold tracking-widest ${l.status === "scheduled" ? "bg-[#DCFCE7] text-[#166534]" : "bg-[#FEF3C7] text-[#92400E]"}`}>{l.status === "scheduled" ? "CALL BOOKED" : "NOT BOOKED YET"}</span></td>
  </tr>
);

export default function AdminBlackFriday() {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/black-friday/admin/leads").then((r) => setD(r.data)).catch((e) => toast.error(getErr(e))); }, []);
  if (!d) return <div className="p-6 text-sm text-[#6B7280]">Loading…</div>;
  return (
    <div className="space-y-5 p-4 md:p-6" data-testid="admin-black-friday">
      <div>
        <h1 className="font-display text-2xl font-black tracking-tight">Black Friday leads</h1>
        <a href="/black-friday/" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-bold text-[#8F3F0E]">Open page <ArrowSquareOut size={12} /></a>
        <p className="mt-1 text-xs text-[#6B7280]">Spots, deadline, Calendly, deposit link, phone and tracking IDs are set in frontend/public/black-friday/config.js.</p>
      </div>
      <div className="grid grid-cols-3 gap-3 text-sm" data-testid="bf-admin-counts">
        {[["Leads", d.counts.leads], ["Calls booked", d.counts.scheduled], ["Waitlist", d.counts.waitlist]].map(([k, v]) => (
          <div key={k} className="border border-[#E5E7EB] bg-white p-4"><div className="text-[11px] font-bold text-[#6B7280]">{k}</div><div className="text-2xl font-black">{v}</div></div>
        ))}
      </div>
      <div className="overflow-x-auto border border-[#E5E7EB] bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-[#F9FAFB] text-[11px] uppercase tracking-wider text-[#6B7280]"><tr><th className="p-2">Name</th><th className="p-2">Contact</th><th className="p-2">Business</th><th className="p-2">Source</th><th className="p-2">Status</th></tr></thead>
          <tbody>{d.leads.length ? d.leads.map((l) => <LeadRow key={l.lead_id} l={l} />) : <tr><td colSpan={5} className="p-4 text-[#6B7280]">No leads yet.</td></tr>}</tbody>
        </table>
      </div>
      <div className="border border-[#E5E7EB] bg-white p-4" data-testid="bf-admin-waitlist">
        <div className="font-bold">Waitlist</div>
        {d.waitlist.length ? (
          <ul className="mt-2 space-y-1 text-sm">{d.waitlist.map((w) => <li key={w.email}>{w.name} · <a className="underline" href={`mailto:${w.email}`}>{w.email}</a> · <span className="text-xs text-[#6B7280]">{fmt(w.created_at)}</span></li>)}</ul>
        ) : <p className="mt-2 text-sm text-[#6B7280]">No one on the waitlist yet.</p>}
      </div>
    </div>
  );
}
