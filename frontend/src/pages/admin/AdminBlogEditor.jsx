import React, { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams, Link as RLink } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, Eye, ClockCounterClockwise } from "@phosphor-icons/react";
import { api, getErr } from "@/lib/api";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";
import { BlogBodyEditor } from "@/components/admin/blog/BlogBodyEditor";
import { Field, Counter, SeoChecklist, SerpPreview, SocialPreview, ImageField, FaqEditor, CtaEditor, LinkSelect } from "@/components/admin/blog/BlogPanels";
import { PublishCard, PreviewDialog, RevisionsDialog, RelatedPicker } from "@/components/admin/blog/BlogPublish";

const STOP = new Set("a an the and or of to in on for with at by is it your you how what do does be from its".split(" "));
const autoSlug = (t) => (t || "").toLowerCase().split(/[^a-z0-9]+/).filter((w) => w && !STOP.has(w)).join("-").slice(0, 70).replace(/-+$/, "");
const list = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);

export default function AdminBlogEditor() {
  const { postId } = useParams();
  const nav = useNavigate();
  const [p, setP] = useState(null);
  const [cats, setCats] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const [slugOk, setSlugOk] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(null);
  const [search] = useSearchParams();
  const [preview, setPreview] = useState(search.get("preview") === "1");
  const [revs, setRevs] = useState(false);
  const slugTouched = useRef(false);
  const pRef = useRef(null);
  pRef.current = p;

  useEffect(() => {
    Promise.all([api.get(`/admin/blog/${postId}`), api.get("/admin/blog/categories")])
      .then(([a, b]) => { setP(a.data); setCats(b.data.categories); slugTouched.current = a.data.status === "published" || !!a.data.published_at || a.data.slug !== autoSlug(a.data.title); })
      .catch((e) => toast.error(getErr(e)));
  }, [postId]);

  const upd = (patch) => {
    setP((cur) => {
      const next = { ...cur, ...patch };
      if ("title" in patch && !slugTouched.current) next.slug = autoSlug(patch.title);
      return next;
    });
    setDirty(true);
  };

  useEffect(() => {
    if (!p) return;
    const t = setTimeout(() => {
      api.post("/admin/blog/analyze", p, { params: { post_id: postId } }).then((r) => setAnalysis(r.data)).catch(() => {});
      api.get("/admin/blog/slug-check", { params: { slug: p.slug, type: p.type, exclude: postId } }).then((r) => setSlugOk(r.data.available)).catch(() => {});
    }, 600);
    return () => clearTimeout(t);
  }, [p, postId]);

  const save = useCallback(async (status, extra = {}) => {
    const cur = pRef.current;
    setSaving(true);
    try {
      const r = await api.put(`/admin/blog/${postId}`, { ...cur, status, ...extra });
      if (!extra.autosave) {
        setP((x) => ({ ...x, status: r.data.status, published_at: r.data.published_at, publish_at: r.data.publish_at, slug: r.data.slug }));
        toast.success({ published: "Published", scheduled: "Scheduled", review: "Submitted for review", draft: "Draft saved" }[r.data.status]);
      }
      setDirty(false);
      setSavedAt(new Date());
      return true;
    } catch (e) {
      if (!extra.autosave) toast.error(getErr(e));
      return false;
    } finally { setSaving(false); }
  }, [postId]);

  useEffect(() => {
    const t = setInterval(() => { const cur = pRef.current; if (cur && dirty && (cur.status === "draft" || cur.status === "review")) save(cur.status, { autosave: true }); }, 30000);
    return () => clearInterval(t);
  }, [dirty, save]);

  const upload = async (file) => {
    const fd = new FormData(); fd.append("file", file);
    try { const r = await api.post("/admin/blog/upload-image", fd); toast.success(`Image optimized (${r.data.kb} KB)`); return r.data; }
    catch (e) { toast.error(getErr(e)); return null; }
  };

  if (!p) return <div className="p-6 text-sm text-[#6B7280]">Loading…</div>;
  const seoTitle = p.seo_title || `${p.title} | HCOB`;
  const url = analysis?.url || "";
  const img = p.featured_image || {};

  return (
    <div className="p-4 md:p-6" data-testid="admin-blog-editor">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <RLink to="/ops/blog" className="inline-flex items-center gap-1 text-xs font-bold" data-testid="blog-editor-back"><ArrowLeft size={14} /> All posts</RLink>
        <span className="text-xs text-[#6B7280]" data-testid="blog-editor-save-state">{saving ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? `Saved ${savedAt.toLocaleTimeString()}` : "Up to date"}{(p.status === "draft" || p.status === "review") && " · auto-saves every 30s"}</span>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" size="sm" onClick={() => setRevs(true)} data-testid="blog-editor-revisions"><ClockCounterClockwise size={14} className="mr-1" /> History</Button>
          <Button variant="outline" size="sm" onClick={() => setPreview(true)} data-testid="blog-editor-preview"><Eye size={14} className="mr-1" /> Preview</Button>
        </div>
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Tabs defaultValue="content">
          <TabsList className="mb-4" data-testid="blog-editor-tabs">
            <TabsTrigger value="content" data-testid="blog-tab-content">Content</TabsTrigger>
            <TabsTrigger value="seo" data-testid="blog-tab-seo">SEO</TabsTrigger>
            <TabsTrigger value="social" data-testid="blog-tab-social">Social</TabsTrigger>
          </TabsList>
          <TabsContent value="content" className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-[180px_1fr]">
              <Field label="Post type">
                <select value={p.type} onChange={(e) => upd({ type: e.target.value })} className="h-10 w-full border border-[#E5E7EB] bg-white px-2 text-sm" data-testid="blog-type">
                  <option value="post">Blog Post (/blog/)</option><option value="resource">Resource Page (/resources/)</option>
                </select>
              </Field>
              <Field label="Title (the page's only H1)"><Input value={p.title} onChange={(e) => upd({ title: e.target.value })} className="text-base font-bold" data-testid="blog-title-input" /></Field>
            </div>
            <Field label="Slug" hint={p.status === "published" ? "Changing the slug of a published page adds a redirect from the old URL automatically." : "Generated from the title. Edit to override."}>
              <div className="flex items-center gap-2">
                <span className="text-xs text-[#6B7280]">/{p.type === "resource" ? "resources" : "blog"}/</span>
                <Input value={p.slug} onChange={(e) => { slugTouched.current = true; upd({ slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "-") }); }} data-testid="blog-slug-input" />
              </div>
              {!slugOk && <div className="text-xs font-bold text-[#B91C1C]" data-testid="blog-slug-taken">That slug is already used.</div>}
            </Field>
            <Field label="Excerpt (blog cards, 1–2 sentences)"><Textarea rows={2} value={p.excerpt} onChange={(e) => upd({ excerpt: e.target.value })} data-testid="blog-excerpt" /></Field>
            <BlogBodyEditor value={p.body_html} onChange={(h) => upd({ body_html: h })} onUploadImage={upload} />
            <section className="space-y-2 border border-[#E5E7EB] bg-white p-4"><div className="text-sm font-black">CTA box</div><CtaEditor cta={p.cta || {}} onChange={(cta) => upd({ cta })} /></section>
            <section className="space-y-2 border border-[#E5E7EB] bg-white p-4"><div className="text-sm font-black">FAQ block</div><FaqEditor faq={p.faq || []} onChange={(faq) => upd({ faq })} /></section>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Category">
                <select value={p.category} onChange={(e) => upd({ category: e.target.value })} className="h-10 w-full border border-[#E5E7EB] bg-white px-2 text-sm" data-testid="blog-category">
                  {cats.map((c) => <option key={c}>{c}</option>)}
                </select>
              </Field>
              <Field label="Tags (comma separated)"><Input defaultValue={(p.tags || []).join(", ")} onBlur={(e) => upd({ tags: list(e.target.value) })} data-testid="blog-tags" /></Field>
              <Field label="Footer CTA button target"><LinkSelect value={p.footer_cta_href} onChange={(v) => upd({ footer_cta_href: v })} testid="blog-footer-cta" /></Field>
              <Field label="Author"><Input value={p.author} onChange={(e) => upd({ author: e.target.value })} data-testid="blog-author" /></Field>
            </div>
            <RelatedPicker value={p.related || []} self={analysis?.path} onChange={(related) => upd({ related })} />
            <Field label="Small print (optional)"><Textarea rows={2} value={p.disclaimer || ""} onChange={(e) => upd({ disclaimer: e.target.value })} data-testid="blog-disclaimer" /></Field>
          </TabsContent>
          <TabsContent value="seo" className="space-y-4">
            <Field label="Focus keyword"><Input value={p.focus_keyword} onChange={(e) => upd({ focus_keyword: e.target.value })} data-testid="blog-focus-kw" /></Field>
            <Field label="Secondary keywords (up to 5, comma separated)"><Input defaultValue={(p.secondary_keywords || []).join(", ")} onBlur={(e) => upd({ secondary_keywords: list(e.target.value).slice(0, 5) })} data-testid="blog-secondary-kw" /></Field>
            <Field label={<span className="flex justify-between">SEO title <Counter value={seoTitle} green={[50, 60]} yellow={[40, 65]} testid="blog-seo-title-count" /></span>} hint={`Leave blank to use "${p.title} | HCOB"`}>
              <Input value={p.seo_title} onChange={(e) => upd({ seo_title: e.target.value })} placeholder={`${p.title} | HCOB`} data-testid="blog-seo-title" />
            </Field>
            <Field label={<span className="flex justify-between">Meta description <Counter value={p.meta_description} green={[140, 160]} yellow={[120, 170]} testid="blog-meta-count" /></span>}>
              <Textarea rows={3} value={p.meta_description} onChange={(e) => upd({ meta_description: e.target.value })} data-testid="blog-meta-desc" />
            </Field>
            <SerpPreview title={seoTitle} url={url} description={p.meta_description} />
            <Field label="Canonical URL" hint={`Defaults to ${url}`}><Input value={p.canonical_url} onChange={(e) => upd({ canonical_url: e.target.value })} placeholder={url} data-testid="blog-canonical" /></Field>
            <label className="flex items-center gap-3 text-sm" data-testid="blog-index-toggle"><Switch checked={!p.noindex} onCheckedChange={(v) => upd({ noindex: !v })} data-testid="blog-index-switch" /> {p.noindex ? "Noindex (hidden from Google and the sitemap)" : "Index (default)"}</label>
            <Field label="Generated schema (read-only)"><pre className="max-h-72 overflow-auto bg-[#0B1220] p-3 text-[11px] text-[#D1E7FF]" data-testid="blog-schema-json">{analysis ? JSON.stringify(analysis.schema, null, 2) : "…"}</pre></Field>
          </TabsContent>
          <TabsContent value="social" className="space-y-4">
            <ImageField image={img} onChange={(featured_image) => upd({ featured_image })} onUpload={upload} />
            <Field label="OG title" hint="Defaults to the SEO title"><Input value={p.og_title} onChange={(e) => upd({ og_title: e.target.value })} placeholder={seoTitle} data-testid="blog-og-title" /></Field>
            <Field label="OG description" hint="Defaults to the meta description"><Textarea rows={2} value={p.og_description} onChange={(e) => upd({ og_description: e.target.value })} placeholder={p.meta_description} data-testid="blog-og-desc" /></Field>
            <SocialPreview image={img.og_url || img.url} title={p.og_title || seoTitle} description={p.og_description || p.meta_description} />
          </TabsContent>
        </Tabs>
        <aside className="space-y-4 lg:sticky lg:top-4 lg:self-start">
          <PublishCard p={p} saving={saving} blockers={analysis?.blockers || []} onChange={upd} onSave={save} onRemoved={() => nav("/ops/blog")} postId={postId} setP={setP} />
          <div className="border border-[#E5E7EB] bg-white p-4"><SeoChecklist analysis={analysis} /></div>
        </aside>
      </div>
      <PreviewDialog open={preview} onClose={() => setPreview(false)} post={p} postId={postId} />
      <RevisionsDialog open={revs} onClose={() => setRevs(false)} postId={postId} onRestore={(post) => { setP(post); setDirty(true); setRevs(false); toast.success("Revision restored. Save to keep it."); }} />
    </div>
  );
}
