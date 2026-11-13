import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, getErr } from "@/lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/admin/blog/BlogPanels";

export const STATUS_STYLE = {
  draft: "bg-[#F3F4F6] text-[#374151]", review: "bg-[#EDE9FE] text-[#5B21B6]",
  scheduled: "bg-[#FEF3C7] text-[#92400E]", published: "bg-[#DCFCE7] text-[#166534]",
};
const fmt = (iso) => (iso ? new Date(iso).toLocaleString("en-US", { timeZone: "America/New_York", dateStyle: "medium", timeStyle: "short" }) + " ET" : "");

export function RemoveDialog({ mode, open, onClose, onDone, postId }) {
  const [rep, setRep] = useState("");
  const go = async () => {
    try {
      if (mode === "delete") await api.delete(`/admin/blog/${postId}`, { params: rep ? { replacement: rep } : {} });
      else await api.post(`/admin/blog/${postId}/unpublish`, { replacement: rep || null });
      toast.success(mode === "delete" ? "Post deleted" : "Unpublished");
      onDone(mode);
    } catch (e) { toast.error(getErr(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid={`blog-${mode}-dialog`}>
        <DialogHeader><DialogTitle>{mode === "delete" ? "Delete this post?" : "Unpublish this post?"}</DialogTitle></DialogHeader>
        <p className="text-sm text-[#4B5563]">It will be removed from the blog, sitemap and RSS. Visitors see a "removed" page, or are sent to a replacement URL if you add one.{mode === "delete" && " This can't be undone."}</p>
        <Field label="Replacement URL (optional)"><Input value={rep} onChange={(e) => setRep(e.target.value)} placeholder="/resources/hoarding-help" data-testid={`blog-${mode}-replacement`} /></Field>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant={mode === "delete" ? "destructive" : "default"} onClick={go} data-testid={`blog-${mode}-confirm`}>{mode === "delete" ? "Delete" : "Unpublish"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function PublishCard({ p, saving, blockers, onChange, onSave, onRemoved, postId, setP }) {
  const [remove, setRemove] = useState(null);
  const live = p.status === "published";
  return (
    <div className="space-y-3 border border-[#030712] bg-white p-4" data-testid="blog-publish-card">
      <div className="flex items-center justify-between">
        <span className="text-xs font-bold uppercase tracking-wider text-[#6B7280]">Status</span>
        <span className={`px-2 py-0.5 text-[10px] font-bold uppercase tracking-widest ${STATUS_STYLE[p.status]}`} data-testid="blog-status-badge">{p.status === "review" ? "In review" : p.status}</span>
      </div>
      {live && <div className="text-xs text-[#4B5563]">Live since {fmt(p.published_at)} · <a href={`/${p.type === "resource" ? "resources" : "blog"}/${p.slug}`} target="_blank" rel="noreferrer" className="font-bold underline" data-testid="blog-view-live">View live</a></div>}
      {p.status === "scheduled" && <div className="text-xs text-[#92400E]" data-testid="blog-scheduled-for">Goes live {fmt(p.publish_at)}</div>}
      {blockers.length > 0 && <div className="text-[11px] font-bold text-[#B91C1C]">Fix before publishing: {blockers.join(", ")}</div>}
      {live ? (
        <div className="grid gap-2">
          <Button onClick={() => onSave("published")} disabled={saving} className="bg-[#EE7623] hover:bg-[#D9641A]" data-testid="blog-update-btn">Update live post</Button>
          <Button variant="outline" onClick={() => setRemove("unpublish")} data-testid="blog-unpublish-btn">Unpublish</Button>
        </div>
      ) : (
        <div className="grid gap-2">
          <Button variant="outline" onClick={() => onSave("draft")} disabled={saving} data-testid="blog-save-draft-btn">Save draft</Button>
          <Button variant="outline" onClick={() => onSave("review")} disabled={saving} data-testid="blog-review-btn">Submit for review</Button>
          <Field label="Schedule (America/New_York)">
            <Input type="datetime-local" value={p.publish_at_local || ""} onChange={(e) => onChange({ publish_at_local: e.target.value })} data-testid="blog-schedule-input" />
          </Field>
          <Button variant="outline" onClick={() => onSave("scheduled")} disabled={saving || !p.publish_at_local} data-testid="blog-schedule-btn">Schedule</Button>
          <Button onClick={() => onSave("published")} disabled={saving || blockers.length > 0} className="bg-[#EE7623] hover:bg-[#D9641A]" data-testid="blog-publish-btn">Publish now</Button>
        </div>
      )}
      <button type="button" onClick={() => setRemove("delete")} className="text-xs text-[#B91C1C] underline" data-testid="blog-delete-btn">Delete post</button>
      <RemoveDialog mode={remove} open={!!remove} onClose={() => setRemove(null)} postId={postId}
        onDone={(m) => { setRemove(null); if (m === "delete") onRemoved(); else setP((x) => ({ ...x, status: "draft" })); }} />
    </div>
  );
}

export function PreviewDialog({ open, onClose, post, postId }) {
  const [html, setHtml] = useState("");
  const [mobile, setMobile] = useState(false);
  useEffect(() => {
    if (!open) return;
    api.post("/admin/blog/preview", post, { params: { post_id: postId }, responseType: "text" }).then((r) => setHtml(r.data)).catch((e) => toast.error(getErr(e)));
  }, [open, post, postId]);
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex h-[92vh] max-w-[96vw] flex-col" data-testid="blog-preview-dialog">
        <DialogHeader><DialogTitle className="flex items-center gap-3">Preview
          {["Desktop", "Mobile"].map((k) => <button key={k} type="button" onClick={() => setMobile(k === "Mobile")} className={`border px-2 py-1 text-xs font-bold ${mobile === (k === "Mobile") ? "border-[#030712] bg-[#030712] text-white" : "border-[#E5E7EB]"}`} data-testid={`blog-preview-${k.toLowerCase()}`}>{k}</button>)}
        </DialogTitle></DialogHeader>
        <div className="flex flex-1 justify-center overflow-hidden bg-[#F3F4F6]">
          <iframe title="Post preview" srcDoc={html} className="h-full border-0 bg-white" style={{ width: mobile ? 390 : "100%" }} data-testid="blog-preview-frame" />
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function RevisionsDialog({ open, onClose, postId, onRestore }) {
  const [items, setItems] = useState([]);
  useEffect(() => { if (open) api.get(`/admin/blog/${postId}/revisions`).then((r) => setItems(r.data.items)).catch(() => {}); }, [open, postId]);
  const restore = async (rid) => {
    try { const r = await api.post(`/admin/blog/${postId}/revisions/${rid}/restore`); onRestore(r.data.post); } catch (e) { toast.error(getErr(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="blog-revisions-dialog">
        <DialogHeader><DialogTitle>Revision history</DialogTitle></DialogHeader>
        <ul className="max-h-[60vh] divide-y divide-[#E5E7EB] overflow-y-auto text-sm">
          {items.map((r) => (
            <li key={r.revision_id} className="flex items-center justify-between gap-2 py-2" data-testid={`blog-revision-${r.revision_id}`}>
              <span>{new Date(r.created_at).toLocaleString()}<span className="block text-xs text-[#6B7280]">{r.autosave ? "Auto-save" : "Saved"} · {r.title}</span></span>
              <Button size="sm" variant="outline" onClick={() => restore(r.revision_id)} data-testid={`blog-restore-${r.revision_id}`}>Restore</Button>
            </li>
          ))}
          {!items.length && <li className="py-2 text-[#6B7280]">No revisions yet.</li>}
        </ul>
      </DialogContent>
    </Dialog>
  );
}

export function RelatedPicker({ value, self, onChange }) {
  const [opts, setOpts] = useState([]);
  useEffect(() => { api.get("/admin/blog/link-targets").then((r) => setOpts(r.data.items.filter((x) => x.kind === "post" || x.kind === "resource"))).catch(() => {}); }, []);
  const set = (i, v) => { const n = [...value]; n[i] = v; onChange(n.filter(Boolean)); };
  return (
    <Field label="Related reading (up to 3)" hint="Leave empty to auto-fill with the newest posts in the same category. Unpublished picks are skipped until they go live." testid="blog-related-picker">
      <div className="grid gap-2">
        {[0, 1, 2].map((i) => (
          <select key={i} value={value[i] || ""} onChange={(e) => set(i, e.target.value)} className="h-10 border border-[#E5E7EB] bg-white px-2 text-sm" data-testid={`blog-related-${i}`}>
            <option value="">Auto</option>
            {opts.filter((o) => o.path !== self).map((o) => <option key={o.path} value={o.path}>{o.title}{o.status !== "published" ? ` (${o.status})` : ""}</option>)}
          </select>
        ))}
      </div>
    </Field>
  );
}

export function PromptDialog({ open, title, label, initial = "", required, onClose, onSubmit, testid = "blog-prompt" }) {
  const [v, setV] = useState(initial);
  useEffect(() => { if (open) setV(initial); }, [open, initial]);
  const ok = !required || v.trim();
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid={`${testid}-dialog`}>
        <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); if (ok) onSubmit(v.trim()); }} className="space-y-3">
          <Field label={label}><Input autoFocus value={v} onChange={(e) => setV(e.target.value)} data-testid={`${testid}-input`} /></Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={!ok} data-testid={`${testid}-save`}>Save</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
