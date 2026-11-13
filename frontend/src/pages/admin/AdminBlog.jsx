import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Plus, MagnifyingGlass, ArrowSquareOut } from "@phosphor-icons/react";
import { api, getErr } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { STATUS_STYLE, RemoveDialog, PromptDialog } from "@/components/admin/blog/BlogPublish";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

function CategoriesDialog({ open, onClose, cats, onChanged }) {
  const [ask, setAsk] = useState(null);
  const run = async (fn, msg) => { try { await fn(); toast.success(msg); onChanged(); } catch (e) { toast.error(getErr(e)); } };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md" data-testid="blog-categories-dialog">
        <DialogHeader><DialogTitle>Categories</DialogTitle></DialogHeader>
        <ul className="divide-y divide-[#E5E7EB] text-sm">
          {cats.map((c) => (
            <li key={c} className="flex items-center justify-between gap-2 py-2" data-testid={`blog-category-row-${c}`}>
              <span className="font-bold">{c}</span>
              <span className="flex gap-3 text-xs">
                <button type="button" className="underline" onClick={() => setAsk({ title: "Rename category", initial: c, submit: (v) => run(() => api.put("/admin/blog/categories", { old: c, new: v }), "Category renamed") })} data-testid={`blog-category-rename-${c}`}>Rename</button>
                <button type="button" className="text-[#B91C1C] underline" onClick={() => run(() => api.delete("/admin/blog/categories", { params: { name: c } }), "Category removed")} data-testid={`blog-category-delete-${c}`}>Delete</button>
              </span>
            </li>
          ))}
        </ul>
        <Button variant="outline" onClick={() => setAsk({ title: "New category", initial: "", submit: (v) => run(() => api.post("/admin/blog/categories", { name: v }), "Category added") })} data-testid="blog-category-add">Add category</Button>
        <PromptDialog open={!!ask} title={ask?.title} label="Category name" required initial={ask?.initial || ""} onClose={() => setAsk(null)} onSubmit={(v) => { const a = ask; setAsk(null); a.submit(v); }} testid="blog-category" />
      </DialogContent>
    </Dialog>
  );
}

const d = (iso) => (iso ? new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "—");
const scoreTone = (s) => (s >= 80 ? "text-[#15803D]" : s >= 55 ? "text-[#B45309]" : "text-[#B91C1C]");

function PostRow({ p, onOpen, onDuplicate, onRemove, onPreview }) {
  return (
    <tr className="border-t border-[#E5E7EB] hover:bg-[#F9FAFB]" data-testid={`blog-row-${p.slug}`}>
      <td className="p-2">
        <button type="button" onClick={onOpen} className="text-left font-bold hover:underline" data-testid={`blog-row-edit-${p.slug}`}>{p.title}</button>
        <div className="text-xs text-[#6B7280]">{p.path}</div>
      </td>
      <td className="p-2"><span className={`px-2 py-0.5 text-[10px] font-bold uppercase tracking-widest ${STATUS_STYLE[p.status]}`}>{p.status === "review" ? "In review" : p.status}</span></td>
      <td className="p-2 text-xs">{p.category}</td>
      <td className="p-2 text-xs">{p.focus_keyword || "—"}</td>
      <td className={`p-2 font-black ${scoreTone(p.seo_score)}`} data-testid={`blog-row-score-${p.slug}`}>{p.seo_score}</td>
      <td className="p-2 text-xs">{d(p.status === "scheduled" ? p.publish_at : p.published_at)}</td>
      <td className="p-2 text-xs">{d(p.updated_at)}</td>
      <td className="whitespace-nowrap p-2 text-xs">
        <button type="button" onClick={onOpen} className="mr-2 font-bold underline">Edit</button>
        <button type="button" onClick={onDuplicate} className="mr-2 underline" data-testid={`blog-row-duplicate-${p.slug}`}>Duplicate</button>
        <button type="button" onClick={onPreview} className="mr-2 underline" data-testid={`blog-row-preview-${p.slug}`}>Preview</button>
        {p.status === "published" && <a href={p.path} target="_blank" rel="noreferrer" className="mr-2 inline-flex items-center gap-0.5 underline">View <ArrowSquareOut size={11} /></a>}
        {p.status === "published" && <button type="button" onClick={() => onRemove("unpublish")} className="mr-2 underline" data-testid={`blog-row-unpublish-${p.slug}`}>Unpublish</button>}
        <button type="button" onClick={() => onRemove("delete")} className="text-[#B91C1C] underline" data-testid={`blog-row-delete-${p.slug}`}>Delete</button>
      </td>
    </tr>
  );
}

export default function AdminBlog() {
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [f, setF] = useState({ status: "", category: "", q: "" });
  const load = () => api.get("/admin/blog", { params: Object.fromEntries(Object.entries(f).filter(([, v]) => v)) }).then((r) => setData(r.data)).catch((e) => toast.error(getErr(e)));
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [f]); // eslint-disable-line react-hooks/exhaustive-deps
  const create = async () => {
    try { const r = await api.post("/admin/blog", { title: "Untitled post", category: data?.categories?.[0] || "Hoarding Help" }); nav(`/ops/blog/${r.data.post_id}`); }
    catch (e) { toast.error(getErr(e)); }
  };
  const dup = async (id) => { try { const r = await api.post(`/admin/blog/${id}/duplicate`); nav(`/ops/blog/${r.data.post_id}`); } catch (e) { toast.error(getErr(e)); } };
  const [catsOpen, setCatsOpen] = useState(false);
  const [remove, setRemove] = useState(null);
  const sel = "h-10 border border-[#E5E7EB] bg-white px-2 text-sm";
  return (
    <div className="space-y-4 p-4 md:p-6" data-testid="admin-blog">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-black tracking-tight">Blog &amp; Resources</h1>
          <div className="flex gap-3 text-xs font-bold text-[#8F3F0E]">
            <a href="/blog" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1">Blog <ArrowSquareOut size={12} /></a>
            <a href="/resources" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1">Resource Center <ArrowSquareOut size={12} /></a>
            <a href="/api/blog/sitemap.xml" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1">Sitemap <ArrowSquareOut size={12} /></a>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setCatsOpen(true)} data-testid="blog-add-category">Categories</Button>
          <Button onClick={create} className="bg-[#030712]" data-testid="blog-new-post"><Plus size={14} className="mr-1" /> New Post</Button>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <div className="relative min-w-[220px] flex-1"><MagnifyingGlass size={14} className="absolute left-3 top-3 text-[#6B7280]" /><Input className="pl-8" placeholder="Search titles" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} data-testid="blog-search" /></div>
        <select className={sel} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} data-testid="blog-filter-status">
          <option value="">All statuses</option><option value="draft">Draft</option><option value="review">In review</option><option value="scheduled">Scheduled</option><option value="published">Published</option>
        </select>
        <select className={sel} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} data-testid="blog-filter-category">
          <option value="">All categories</option>{(data?.categories || []).map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div className="overflow-x-auto border border-[#E5E7EB] bg-white">
        <table className="w-full min-w-[860px] text-left text-sm">
          <thead className="bg-[#F9FAFB] text-[11px] uppercase tracking-wider text-[#6B7280]"><tr>
            <th className="p-2">Title</th><th className="p-2">Status</th><th className="p-2">Category</th><th className="p-2">Focus keyword</th><th className="p-2">SEO</th><th className="p-2">Publish date</th><th className="p-2">Updated</th><th className="p-2" />
          </tr></thead>
          <tbody>
            {!data ? <tr><td colSpan={8} className="p-4 text-[#6B7280]">Loading…</td></tr>
              : data.items.length ? data.items.map((p) => <PostRow key={p.post_id} p={p} onOpen={() => nav(`/ops/blog/${p.post_id}`)} onDuplicate={() => dup(p.post_id)} onPreview={() => nav(`/ops/blog/${p.post_id}?preview=1`)} onRemove={(mode) => setRemove({ mode, id: p.post_id })} />)
              : <tr><td colSpan={8} className="p-4 text-[#6B7280]">No posts match.</td></tr>}
          </tbody>
        </table>
      </div>
      <CategoriesDialog open={catsOpen} onClose={() => setCatsOpen(false)} cats={data?.categories || []} onChanged={load} />
      <RemoveDialog mode={remove?.mode} open={!!remove} postId={remove?.id} onClose={() => setRemove(null)} onDone={() => { setRemove(null); load(); }} />
    </div>
  );
}
