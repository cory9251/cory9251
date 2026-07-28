import React, { useEffect, useState } from "react";
import { api, getErr } from "@/lib/api";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Trash, DownloadSimple, Plus, ArrowSquareOut } from "@phosphor-icons/react";

const TIERS = [
  { v: "presenting", label: "Presenting ($1,000+)" },
  { v: "station", label: "Station ($500)" },
  { v: "banner", label: "Banner ($250)" },
  { v: "community", label: "Community ($100)" },
];

const Card = ({ title, children, testid }) => (
  <div className="border border-[#E5E7EB] bg-white p-5" data-testid={testid}>
    <div className="font-display text-base font-black tracking-tight">{title}</div>
    <div className="mt-4">{children}</div>
  </div>
);

const Label = ({ children }) => (
  <div className="mb-1 mt-3 text-xs font-bold text-[#030712]">{children}</div>
);

export default function AdminBuildDay() {
  const [data, setData] = useState(null);
  const [s, setS] = useState({});
  const [regs, setRegs] = useState([]);
  const [inquiries, setInquiries] = useState([]);
  const [saving, setSaving] = useState(false);
  const [sponsor, setSponsor] = useState({ name: "", tier: "community", logo_b64: null });

  const load = async () => {
    try {
      const [{ data: ov }, { data: rg }, { data: inq }] = await Promise.all([
        api.get("/buildday/admin/overview"),
        api.get("/buildday/admin/registrations"),
        api.get("/buildday/admin/sponsor-inquiries"),
      ]);
      setData(ov);
      setS(ov.settings);
      setRegs(rg.items || []);
      setInquiries(inq.items || []);
    } catch (e) {
      toast.error(getErr(e));
    }
  };
  useEffect(() => { load(); }, []);

  const saveSettings = async () => {
    setSaving(true);
    try {
      const { data: res } = await api.put("/buildday/admin/settings", {
        venue_name: s.venue_name ?? "",
        venue_address: s.venue_address ?? "",
        event_time_label: s.event_time_label ?? "",
        bags_stocked: Number(s.bags_stocked) || 0,
        contact_email: s.contact_email ?? "",
        volunteer_link: s.volunteer_link ?? "",
        dropoff_locations: s.dropoff_locations || [],
        faqs: s.faqs || [],
      });
      setS(res.settings);
      toast.success(
        res.announcement_queued
          ? "Saved — location announcement email is being sent to all registrants."
          : "Saved."
      );
    } catch (e) {
      toast.error(getErr(e));
    }
    setSaving(false);
  };

  const readFile = (file, cb, maxKB = 800) => {
    if (file.size > maxKB * 1024) return toast.error(`File too large — max ${maxKB}KB`);
    const r = new FileReader();
    r.onload = () => cb(r.result);
    r.readAsDataURL(file);
  };

  const addSponsor = async () => {
    if (!sponsor.name.trim()) return toast.error("Sponsor name required");
    try {
      await api.post("/buildday/admin/sponsors", sponsor);
      setSponsor({ name: "", tier: "community", logo_b64: null });
      toast.success("Sponsor added");
      load();
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  const delSponsor = async (id) => {
    try {
      await api.delete(`/buildday/admin/sponsors/${id}`);
      load();
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  const uploadOnepager = (file) => {
    if (file.size > 8 * 1024 * 1024) return toast.error("PDF too large — max 8MB");
    const r = new FileReader();
    r.onload = async () => {
      try {
        await api.post("/buildday/admin/onepager", { filename: file.name, pdf_b64: r.result });
        toast.success("One-pager uploaded — live at /api/buildday/onepager.pdf");
        load();
      } catch (e) {
        toast.error(getErr(e));
      }
    };
    r.readAsDataURL(file);
  };

  const exportCsv = async () => {
    try {
      const res = await api.get("/buildday/admin/registrations.csv", { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = "buildday-registrations.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  if (!data) return <div className="px-5 py-10 text-sm text-[#4B5563]">Loading…</div>;
  const an = data.analytics || {};

  return (
    <div className="px-5 py-8 md:px-10 md:py-10" data-testid="admin-buildday-page">
      <div className="font-mono-label">Community Build Day</div>
      <h1 className="font-display text-3xl font-black tracking-tight md:text-4xl">Build Day — Aug 15</h1>
      <p className="mt-2 max-w-2xl text-sm text-[#4B5563]">
        Everything on <a className="font-bold text-[#0044FF]" href="/buildday" target="_blank" rel="noreferrer">hcobnetwork.com/buildday <ArrowSquareOut className="inline" size={12} /></a> updates
        instantly from here — no deploy needed. Setting the venue for the first time emails the announcement to every registrant.
      </p>

      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-6">
        {[
          ["Registrations", data.registrations_count],
          ["Sponsor inquiries", inquiries.length],
          ["RSVP submits", an.register_submit || 0],
          ["Sponsor clicks", an.sponsor_click || 0],
          ["Volunteer clicks", an.volunteer_click || 0],
          ["Donate views", an.donate_view || 0],
        ].map(([label, n]) => (
          <div key={label} className="border border-[#E5E7EB] bg-white p-4" data-testid={`bd-stat-${label}`}>
            <div className="font-display text-2xl font-black">{n}</div>
            <div className="text-[11px] font-bold uppercase tracking-wider text-[#4B5563]">{label}</div>
          </div>
        ))}
      </div>

      <div className="mt-6 grid gap-5 lg:grid-cols-2">
        <Card title="Event settings" testid="bd-settings-card">
          <Label>Venue name {!s.venue_name && <span className="font-normal text-[#D97706]">(TBD — page shows "announced soon")</span>}</Label>
          <Input data-testid="bd-venue-name" value={s.venue_name || ""} onChange={(e) => setS({ ...s, venue_name: e.target.value })} placeholder="e.g. Patterson Park Pavilion" />
          <Label>Venue address</Label>
          <Input data-testid="bd-venue-address" value={s.venue_address || ""} onChange={(e) => setS({ ...s, venue_address: e.target.value })} placeholder="Street, Baltimore, MD" />
          <Label>Date / time line</Label>
          <Input value={s.event_time_label || ""} onChange={(e) => setS({ ...s, event_time_label: e.target.value })} />
          <Label>Bags stocked counter</Label>
          <Input data-testid="bd-bags-input" type="number" min="0" value={s.bags_stocked ?? 0} onChange={(e) => setS({ ...s, bags_stocked: e.target.value })} />
          <Label>Contact email (volunteer / donate links)</Label>
          <Input value={s.contact_email || ""} onChange={(e) => setS({ ...s, contact_email: e.target.value })} />
          <Label>"Claim a station" link</Label>
          <Input value={s.volunteer_link || ""} onChange={(e) => setS({ ...s, volunteer_link: e.target.value })} placeholder="/login or a gig deep link" />
          {s.location_email_sent_at && (
            <div className="mt-3 bg-[#ECFDF5] p-2 text-xs font-bold text-[#15803D]">
              Location announcement emailed {new Date(s.location_email_sent_at).toLocaleString()}
            </div>
          )}
          <Button data-testid="bd-save-settings" className="mt-4" disabled={saving} onClick={saveSettings}>
            {saving ? "Saving…" : "Save settings"}
          </Button>
        </Card>

        <Card title={`Sponsor logo wall (${(data.sponsors || []).length})`} testid="bd-sponsors-card">
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-[160px] flex-1">
              <Label>Business name</Label>
              <Input data-testid="bd-sponsor-name" value={sponsor.name} onChange={(e) => setSponsor({ ...sponsor, name: e.target.value })} />
            </div>
            <div>
              <Label>Tier</Label>
              <select data-testid="bd-sponsor-tier" className="h-9 border border-[#E5E7EB] bg-white px-2 text-sm" value={sponsor.tier} onChange={(e) => setSponsor({ ...sponsor, tier: e.target.value })}>
                {TIERS.map((t) => <option key={t.v} value={t.v}>{t.label}</option>)}
              </select>
            </div>
            <div>
              <Label>Logo (optional, &lt;800KB)</Label>
              <input type="file" accept="image/*" className="text-xs" onChange={(e) => e.target.files[0] && readFile(e.target.files[0], (b64) => setSponsor({ ...sponsor, logo_b64: b64 }))} />
            </div>
            <Button data-testid="bd-add-sponsor" onClick={addSponsor}><Plus size={14} /> Add</Button>
          </div>
          <ul className="mt-4 space-y-2">
            {(data.sponsors || []).map((sp) => (
              <li key={sp.sponsor_id} className="flex items-center gap-3 border border-[#E5E7EB] p-2 text-sm" data-testid={`bd-sponsor-row-${sp.sponsor_id}`}>
                {sp.logo_b64 && <img src={sp.logo_b64} alt="" className="h-8 w-12 object-contain" />}
                <span className="font-bold">{sp.name}</span>
                <span className="bg-[#FFF7ED] px-2 py-0.5 text-[10px] font-bold uppercase text-[#EA580C]">{sp.tier}</span>
                <button className="ml-auto text-[#EF4444]" onClick={() => delSponsor(sp.sponsor_id)} data-testid={`bd-del-sponsor-${sp.sponsor_id}`}><Trash size={16} /></button>
              </li>
            ))}
            {!(data.sponsors || []).length && <li className="text-xs text-[#4B5563]">No sponsors yet — the public wall stays hidden until the first one is added.</li>}
          </ul>
          <div className="mt-4 border-t border-[#E5E7EB] pt-3">
            <Label>Sponsor one-pager PDF {s.onepager_available ? <span className="text-[#15803D]">— uploaded ({s.onepager_filename})</span> : <span className="font-normal text-[#D97706]">(placeholder page shown until uploaded)</span>}</Label>
            <input data-testid="bd-onepager-upload" type="file" accept="application/pdf" className="text-xs" onChange={(e) => e.target.files[0] && uploadOnepager(e.target.files[0])} />
          </div>
        </Card>

        <Card title={`Donation drop-off locations (${(s.dropoff_locations || []).length})`} testid="bd-dropoffs-card">
          {(s.dropoff_locations || []).map((d, i) => (
            <div key={i} className="mb-2 flex gap-2">
              <Input placeholder="Business name" value={d.name} onChange={(e) => { const l = [...s.dropoff_locations]; l[i] = { ...l[i], name: e.target.value }; setS({ ...s, dropoff_locations: l }); }} />
              <Input placeholder="Address" value={d.address} onChange={(e) => { const l = [...s.dropoff_locations]; l[i] = { ...l[i], address: e.target.value }; setS({ ...s, dropoff_locations: l }); }} />
              <button className="text-[#EF4444]" onClick={() => setS({ ...s, dropoff_locations: s.dropoff_locations.filter((_, j) => j !== i) })}><Trash size={16} /></button>
            </div>
          ))}
          <Button data-testid="bd-add-dropoff" variant="outline" size="sm" onClick={() => setS({ ...s, dropoff_locations: [...(s.dropoff_locations || []), { name: "", address: "" }] })}><Plus size={14} /> Add location</Button>
          <div className="mt-2 text-[11px] text-[#4B5563]">Remember to hit "Save settings" (left card) after editing.</div>
        </Card>

        <Card title={`FAQ (${(s.faqs || []).length})`} testid="bd-faq-card">
          {(s.faqs || []).map((f, i) => (
            <div key={i} className="mb-3 border border-[#E5E7EB] p-2">
              <div className="flex gap-2">
                <Input className="font-bold" placeholder="Question" value={f.q} onChange={(e) => { const l = [...s.faqs]; l[i] = { ...l[i], q: e.target.value }; setS({ ...s, faqs: l }); }} />
                <button className="text-[#EF4444]" onClick={() => setS({ ...s, faqs: s.faqs.filter((_, j) => j !== i) })}><Trash size={16} /></button>
              </div>
              <textarea className="mt-1 w-full border border-[#E5E7EB] p-2 text-sm" rows={2} placeholder="Answer" value={f.a} onChange={(e) => { const l = [...s.faqs]; l[i] = { ...l[i], a: e.target.value }; setS({ ...s, faqs: l }); }} />
            </div>
          ))}
          <Button data-testid="bd-add-faq" variant="outline" size="sm" onClick={() => setS({ ...s, faqs: [...(s.faqs || []), { q: "", a: "" }] })}><Plus size={14} /> Add FAQ</Button>
          <div className="mt-2 text-[11px] text-[#4B5563]">Remember to hit "Save settings" after editing.</div>
        </Card>
      </div>

      <div className="mt-6">
        <div className="flex items-center justify-between">
          <div className="font-display text-lg font-black">Sponsor inquiries ({inquiries.length})</div>
          <a className="text-xs font-bold text-[#0044FF]" href="/buildday/sponsor" target="_blank" rel="noreferrer">View sponsor page</a>
        </div>
        <div className="mt-3 overflow-x-auto border border-[#E5E7EB] bg-white">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-[#E5E7EB] text-[11px] uppercase tracking-wider text-[#4B5563]">
                <th className="p-3">Business</th><th className="p-3">Contact</th><th className="p-3">Phone</th>
                <th className="p-3">Email</th><th className="p-3">Tier</th><th className="p-3">Message</th>
                <th className="p-3">Received</th><th className="p-3">Status</th>
              </tr>
            </thead>
            <tbody>
              {inquiries.map((q) => (
                <tr key={q.inquiry_id} className="border-b border-[#F3F4F6]" data-testid={`bd-inquiry-row-${q.inquiry_id}`}>
                  <td className="p-3 font-bold">{q.business_name}</td>
                  <td className="p-3">{q.contact_name}</td>
                  <td className="p-3"><a className="font-bold text-[#0044FF]" href={`tel:${q.phone}`}>{q.phone}</a></td>
                  <td className="p-3"><a className="text-[#0044FF]" href={`mailto:${q.email}`}>{q.email}</a></td>
                  <td className="p-3 font-bold uppercase text-[#EA580C]">{q.tier?.replace("_", " ")}</td>
                  <td className="p-3 max-w-[220px] text-xs text-[#4B5563]">{q.message || "—"}</td>
                  <td className="p-3 text-xs text-[#4B5563]">{q.created_at ? new Date(q.created_at).toLocaleDateString() : "—"}</td>
                  <td className="p-3">
                    <select
                      data-testid={`bd-inquiry-status-${q.inquiry_id}`}
                      className="border border-[#E5E7EB] bg-white px-2 py-1 text-xs font-bold"
                      value={q.status || "new"}
                      onChange={async (e) => {
                        try {
                          await api.patch(`/buildday/admin/sponsor-inquiries/${q.inquiry_id}`, { status: e.target.value });
                          load();
                        } catch (err) { toast.error(getErr(err)); }
                      }}
                    >
                      <option value="new">New</option>
                      <option value="contacted">Contacted</option>
                      <option value="confirmed">Confirmed</option>
                      <option value="closed">Closed</option>
                    </select>
                  </td>
                </tr>
              ))}
              {!inquiries.length && <tr><td colSpan={8} className="p-6 text-center text-xs text-[#4B5563]">No sponsor inquiries yet — the form is live at /buildday/sponsor.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div className="mt-6">
        <div className="flex items-center justify-between">
          <div className="font-display text-lg font-black">Registrations ({regs.length})</div>
          <Button data-testid="bd-export-csv" variant="outline" onClick={exportCsv}><DownloadSimple size={14} /> Export CSV</Button>
        </div>
        <div className="mt-3 overflow-x-auto border border-[#E5E7EB] bg-white">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-[#E5E7EB] text-[11px] uppercase tracking-wider text-[#4B5563]">
                <th className="p-3">Parent</th><th className="p-3">Email</th><th className="p-3">Phone</th>
                <th className="p-3">Kids</th><th className="p-3">Ages</th><th className="p-3">Photo OK</th>
                <th className="p-3">Heard via</th><th className="p-3">Registered</th>
              </tr>
            </thead>
            <tbody>
              {regs.map((r) => (
                <tr key={r.reg_id} className="border-b border-[#F3F4F6]" data-testid={`bd-reg-row-${r.reg_id}`}>
                  <td className="p-3 font-bold">{r.parent_name}</td>
                  <td className="p-3">{r.email}</td>
                  <td className="p-3">{r.phone || "—"}</td>
                  <td className="p-3">{r.num_children}</td>
                  <td className="p-3">{(r.age_ranges || []).join(", ") || "—"}</td>
                  <td className="p-3">{r.photo_consent ? <span className="font-bold text-[#15803D]">YES</span> : "NO"}</td>
                  <td className="p-3">{r.heard_about?.replace(/_/g, " ") || "—"}</td>
                  <td className="p-3 text-xs text-[#4B5563]">{r.created_at ? new Date(r.created_at).toLocaleDateString() : "—"}</td>
                </tr>
              ))}
              {!regs.length && <tr><td colSpan={8} className="p-6 text-center text-xs text-[#4B5563]">No registrations yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
