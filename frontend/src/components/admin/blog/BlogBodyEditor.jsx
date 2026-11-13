import React, { useEffect, useState } from "react";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Link from "@tiptap/extension-link";
import Image from "@tiptap/extension-image";
import Placeholder from "@tiptap/extension-placeholder";
import { TextB, TextItalic, TextHTwo, TextHThree, ListBullets, ListNumbers, LinkSimple, Quotes, ImageSquare, Paragraph, MarkdownLogo } from "@phosphor-icons/react";
import { toast } from "sonner";
import { api, getErr } from "@/lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { PromptDialog } from "@/components/admin/blog/BlogPublish";

const Btn = ({ on, onClick, title, children, testid }) => (
  <button type="button" title={title} aria-label={title} data-testid={testid} onMouseDown={(e) => e.preventDefault()} onClick={onClick}
    className={`inline-flex h-9 w-9 items-center justify-center border transition-colors ${on ? "border-[#030712] bg-[#030712] text-white" : "border-[#E5E7EB] bg-white text-[#374151] hover:border-[#030712]"}`}>
    {children}
  </button>
);

function LinkDialog({ open, onClose, onPick, initial }) {
  const [q, setQ] = useState("");
  const [url, setUrl] = useState(initial || "");
  const [items, setItems] = useState([]);
  useEffect(() => { if (open) setUrl(initial || ""); }, [open, initial]);
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => api.get("/admin/blog/link-targets", { params: { q } }).then((r) => setItems(r.data.items)).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q, open]);
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid="blog-link-dialog">
        <DialogHeader><DialogTitle>Insert link</DialogTitle></DialogHeader>
        <div className="flex gap-2">
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://… or /blog/…" data-testid="blog-link-url" />
          <Button onClick={() => onPick(url)} data-testid="blog-link-apply">Apply</Button>
        </div>
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search posts and service pages" data-testid="blog-link-search" />
        <ul className="max-h-64 overflow-y-auto border border-[#E5E7EB] text-sm">
          {items.map((it) => (
            <li key={it.path}>
              <button type="button" onClick={() => onPick(it.path)} className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-[#F9FAFB]" data-testid={`blog-link-target-${it.path.replace(/\//g, "-")}`}>
                <span>{it.title}<span className="block text-xs text-[#6B7280]">{it.path}</span></span>
                <span className="text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">{it.status && it.status !== "published" ? it.status : it.kind}</span>
              </button>
            </li>
          ))}
        </ul>
        <button type="button" className="text-left text-xs text-[#B91C1C] underline" onClick={() => onPick("")} data-testid="blog-link-remove">Remove link</button>
      </DialogContent>
    </Dialog>
  );
}

function MarkdownDialog({ open, onClose, onConvert }) {
  const [md, setMd] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { const r = await api.post("/admin/blog/markdown", { markdown: md }); onConvert(r.data.html); setMd(""); }
    catch (e) { toast.error(getErr(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl" data-testid="blog-markdown-dialog">
        <DialogHeader><DialogTitle>Import Markdown</DialogTitle></DialogHeader>
        <p className="text-xs text-[#6B7280]">Paste Markdown. ## becomes H2, ### becomes H3; a single # is turned into H2. This replaces the current body.</p>
        <Textarea rows={14} value={md} onChange={(e) => setMd(e.target.value)} className="font-mono text-xs" data-testid="blog-markdown-input" />
        <Button onClick={go} disabled={!md.trim() || busy} data-testid="blog-markdown-convert">{busy ? "Converting…" : "Convert and replace body"}</Button>
      </DialogContent>
    </Dialog>
  );
}

export function BlogBodyEditor({ value, onChange, onUploadImage }) {
  const [linkOpen, setLinkOpen] = useState(false);
  const [mdOpen, setMdOpen] = useState(false);
  const [altAsk, setAltAsk] = useState(null);
  const editor = useEditor({
    extensions: [
      StarterKit.configure({ heading: { levels: [2, 3] }, code: false, codeBlock: false, strike: false, link: false, underline: false }),
      Link.configure({ openOnClick: false, autolink: true, HTMLAttributes: { rel: null, target: null } }),
      Image.configure({ inline: false }),
      Placeholder.configure({ placeholder: "Start writing. Use H2 for sections, H3 for sub-points." }),
    ],
    content: value || "",
    onUpdate: ({ editor: ed }) => { const h = ed.getHTML(); onChange(h === "<p></p>" ? "" : h); },
    editorProps: { attributes: { class: "blog-editor-content", "data-testid": "blog-body-editor" } },
  });
  useEffect(() => {
    if (editor && value !== undefined && value !== editor.getHTML() && !(value === "" && editor.getHTML() === "<p></p>")) {
      editor.commands.setContent(value || "", { emitUpdate: false });
    }
  }, [value, editor]);
  if (!editor) return null;
  const c = () => editor.chain().focus();
  const addImage = () => {
    const input = document.createElement("input");
    input.type = "file"; input.accept = "image/*";
    input.onchange = async () => {
      const f = input.files?.[0]; if (!f) return;
      setAltAsk({ initial: "", onSubmit: async (alt) => { setAltAsk(null); const up = await onUploadImage(f); if (up) c().setImage({ src: up.url, alt }).run(); } });
    };
    input.click();
  };
  const setAlt = () => {
    const cur = editor.getAttributes("image");
    setAltAsk({ initial: cur.alt || "", onSubmit: (alt) => { setAltAsk(null); c().updateAttributes("image", { alt }).run(); } });
  };
  return (
    <div className="border border-[#030712] bg-white">
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-1 border-b border-[#E5E7EB] bg-[#F9FAFB] p-2">
        <Btn title="Paragraph" on={editor.isActive("paragraph")} onClick={() => c().setParagraph().run()} testid="blog-tb-p"><Paragraph size={16} /></Btn>
        <Btn title="Heading 2" on={editor.isActive("heading", { level: 2 })} onClick={() => c().toggleHeading({ level: 2 }).run()} testid="blog-tb-h2"><TextHTwo size={16} /></Btn>
        <Btn title="Heading 3" on={editor.isActive("heading", { level: 3 })} onClick={() => c().toggleHeading({ level: 3 }).run()} testid="blog-tb-h3"><TextHThree size={16} /></Btn>
        <Btn title="Bold" on={editor.isActive("bold")} onClick={() => c().toggleBold().run()} testid="blog-tb-bold"><TextB size={16} /></Btn>
        <Btn title="Italic" on={editor.isActive("italic")} onClick={() => c().toggleItalic().run()} testid="blog-tb-italic"><TextItalic size={16} /></Btn>
        <Btn title="Bulleted list" on={editor.isActive("bulletList")} onClick={() => c().toggleBulletList().run()} testid="blog-tb-ul"><ListBullets size={16} /></Btn>
        <Btn title="Numbered list" on={editor.isActive("orderedList")} onClick={() => c().toggleOrderedList().run()} testid="blog-tb-ol"><ListNumbers size={16} /></Btn>
        <Btn title="Quote" on={editor.isActive("blockquote")} onClick={() => c().toggleBlockquote().run()} testid="blog-tb-quote"><Quotes size={16} /></Btn>
        <Btn title="Link or internal link picker" on={editor.isActive("link")} onClick={() => setLinkOpen(true)} testid="blog-tb-link"><LinkSimple size={16} /></Btn>
        <Btn title="Insert image" onClick={addImage} testid="blog-tb-image"><ImageSquare size={16} /></Btn>
        {editor.isActive("image") && <button type="button" onClick={setAlt} className="h-9 border border-[#E5E7EB] px-2 text-xs font-bold" data-testid="blog-tb-image-alt">Edit alt text</button>}
        <button type="button" onClick={() => setMdOpen(true)} className="ml-auto inline-flex h-9 items-center gap-1 border border-[#E5E7EB] bg-white px-2 text-xs font-bold hover:border-[#030712]" data-testid="blog-tb-markdown"><MarkdownLogo size={16} /> Import Markdown</button>
      </div>
      <EditorContent editor={editor} />
      <LinkDialog open={linkOpen} initial={editor.getAttributes("link").href} onClose={() => setLinkOpen(false)}
        onPick={(href) => { setLinkOpen(false); if (!href) c().extendMarkRange("link").unsetLink().run(); else c().extendMarkRange("link").setLink({ href }).run(); }} />
      <PromptDialog open={!!altAsk} title="Image alt text" label="Describe what the image shows (required)" required initial={altAsk?.initial || ""}
        onClose={() => setAltAsk(null)} onSubmit={(v) => altAsk?.onSubmit(v)} testid="blog-image-alt" />
      <MarkdownDialog open={mdOpen} onClose={() => setMdOpen(false)} onConvert={(html) => { setMdOpen(false); editor.commands.setContent(html); onChange(html); }} />
    </div>
  );
}
