import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { API } from "@/lib/api";

// /blog and /resources pages are rendered by the backend; this swaps the whole document for that HTML.
export default function BlogShell() {
  const { pathname } = useLocation();
  useEffect(() => {
    let off = false;
    fetch(`${API}/blog/page?path=${encodeURIComponent(pathname)}`)
      .then((r) => r.json())
      .then((d) => {
        if (off) return;
        if (d.status === 301 && d.location) { window.location.replace(d.location); return; }
        document.open(); document.write(d.html); document.close();
      })
      .catch(() => {});
    return () => { off = true; };
  }, [pathname]);
  return <div style={{ minHeight: "100vh", background: "#FBFAF7" }} data-testid="blog-shell-loading" />;
}
