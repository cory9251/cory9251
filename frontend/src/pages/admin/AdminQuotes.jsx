import React, { useEffect, useState } from "react";
import { api, getErr, BACKEND_URL } from "@/lib/api";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { TriageBadges } from "@/components/admin/LeadTriageBadges";
import {
  Phone,
  EnvelopeSimple,
  MapPin,
  CheckCircle,
  Trash,
  ArrowsClockwise,
  ChatCircle,
  Sparkle,
  Warning,
} from "@phosphor-icons/react";

const STATUS_OPTIONS = [
  { v: "new", label: "New" },
  { v: "contacted", label: "Contacted" },
  { v: "won", label: "Won" },
  { v: "lost", label: "Lost" },
  { v: "dismissed", label: "Dismissed" },
];

export default function AdminQuotes() {
  const [items, setItems] = useState([]);
  const [counts, setCounts] = useState({});
  const [filter, setFilter] = useState("new");
  const [sort, setSort] = useState("newest");

  const load = async () => {
    try {
      const params = new URLSearchParams();
      if (filter === "spam") params.set("spam", "true");
      else if (filter !== "all") params.set("status", filter);
      params.set("sort", sort);
      const { data } = await api.get(`/admin/quote-requests?${params}`);
      setItems(data?.items || []);
      setCounts(data?.counts || {});
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter, sort]);

  const notSpam = async (quote_id) => {
    try {
      await api.post(`/admin/quote-requests/${quote_id}/not-spam`);
      toast.success("Moved back to the inbox");
      load();
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  const setStatus = async (quote_id, status) => {
    try {
      await api.patch(`/admin/quote-requests/${quote_id}`, { status });
      toast.success(`Marked ${status}`);
      load();
    } catch (e) {
      toast.error(getErr(e));
    }
  };

  return (
    <div className="px-5 py-8 md:px-10 md:py-10" data-testid="admin-quotes-page">
      <div className="font-mono-label">Lead inbox</div>
      <h1 className="mt-1 font-display text-4xl md:text-5xl font-black tracking-tight">
        Quote requests
      </h1>
      <p className="mt-2 max-w-2xl text-sm text-[#4B5563]">
        Customer leads from the <code>/customers</code> page and the cleaning funnel. New leads are
        emailed to the HCOB owner. Web-form customers also get an automated confirmation text + email;
        cleaning-funnel clients are contacted by <b>email only</b> (A2P compliance).
      </p>

      <div className="mt-6 flex flex-wrap gap-2">
        {[{ v: "all", label: "All" }, ...STATUS_OPTIONS, { v: "spam", label: "Spam" }].map((opt) => (
          <button
            key={opt.v}
            data-testid={`quote-filter-${opt.v}`}
            onClick={() => setFilter(opt.v)}
            className={`flex items-center gap-2 border px-3 py-2 text-xs font-semibold ${
              filter === opt.v
                ? "border-[#030712] bg-[#030712] text-white"
                : "border-[#E5E7EB] bg-white text-[#030712] hover:bg-[#F9FAFB]"
            }`}
          >
            {opt.label}
            {opt.v !== "all" && (
              <span
                className={`rounded-sm px-1.5 py-0.5 text-[10px] font-bold ${
                  filter === opt.v ? "bg-white/15 text-white" : "bg-[#F3F4F6] text-[#4B5563]"
                }`}
              >
                {counts[opt.v] ?? 0}
              </span>
            )}
          </button>
        ))}
        <button
          data-testid="quote-sort-urgency"
          onClick={() => setSort(sort === "urgency" ? "newest" : "urgency")}
          className={`ml-auto border px-3 py-2 text-xs font-semibold ${sort === "urgency" ? "border-[#B91C1C] bg-[#B91C1C] text-white" : "border-[#E5E7EB] bg-white text-[#030712]"}`}
        >
          {sort === "urgency" ? "Sorted: most urgent first" : "Sort: most urgent first"}
        </button>
        <Button
          variant="outline"
          onClick={load}
          className="rounded-none border-[#030712]"
          data-testid="quote-refresh"
        >
          <ArrowsClockwise size={14} className="mr-1" /> Refresh
        </Button>
      </div>

      {items.length === 0 ? (
        <div className="mt-10 border border-dashed border-[#E5E7EB] bg-[#F9FAFB] p-10 text-center">
          <Sparkle size={20} className="mx-auto text-[#4B5563]" />
          <div className="mt-3 font-display text-lg font-black">
            No {filter === "all" ? "" : filter} quote requests yet.
          </div>
          <div className="mt-1 text-xs text-[#4B5563]">
            New leads from the customers page will appear here.
          </div>
        </div>
      ) : (
        <ul className="mt-6 space-y-3">
          {items.map((q) => (
            <li
              key={q.quote_id}
              data-testid={`quote-row-${q.quote_id}`}
              className="border border-[#E5E7EB] bg-white p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="font-display text-lg font-black tracking-tight">
                      {q.name}
                    </div>
                    <StatusPill status={q.status} />
                    <TriageBadges q={q} />
                    {["fresh_start", "junk_removal"].includes(q.source) && (
                      <span
                        data-testid={`quote-funnel-badge-${q.quote_id}`}
                        className="inline-flex items-center gap-1 bg-[#1B2A22] px-2 py-0.5 text-[10px] font-bold tracking-widest text-white"
                      >
                        {q.source === "junk_removal" ? "JUNK REMOVAL" : "FRESH START"}
                      </span>
                    )}
                    {q.fs_flagged && (
                      <span
                        data-testid={`quote-review-flag-${q.quote_id}`}
                        title={(q.fs_flag_reasons || []).join(" · ")}
                        className="inline-flex items-center gap-1 bg-[#FEF2F2] px-2 py-0.5 text-[10px] font-bold text-[#B91C1C]"
                      >
                        <Warning size={10} weight="fill" /> REVIEW BEFORE DISPATCH
                      </span>
                    )}
                    {q.notify_sent ? (
                      <span
                        title="HCOB owner was notified by email"
                        className="inline-flex items-center gap-1 bg-[#ECFDF5] px-2 py-0.5 text-[10px] font-bold text-[#22C55E]"
                      >
                        <CheckCircle size={10} weight="fill" /> Owner emailed
                      </span>
                    ) : (
                      <span
                        title={q.notify_error || "Owner email not sent"}
                        className="inline-flex items-center gap-1 bg-[#FEF2F2] px-2 py-0.5 text-[10px] font-bold text-[#EF4444]"
                      >
                        Owner email · not sent
                      </span>
                    )}
                    {q.customer_sms_error === "funnel_email_only" ? (
                      <span
                        title="Cleaning funnel clients are contacted by email only (A2P compliance) — this is intentional"
                        className="inline-flex items-center gap-1 bg-[#EFF6FF] px-2 py-0.5 text-[10px] font-bold text-[#1D4ED8]"
                      >
                        Email only (funnel)
                      </span>
                    ) : (
                      q.customer_sms_sent !== undefined &&
                      (q.customer_sms_sent ? (
                        <span
                          data-testid={`quote-customer-sms-badge-${q.quote_id}`}
                          title="Automated confirmation text sent to the customer"
                          className="inline-flex items-center gap-1 bg-[#ECFDF5] px-2 py-0.5 text-[10px] font-bold text-[#22C55E]"
                        >
                          <CheckCircle size={10} weight="fill" /> Customer texted
                        </span>
                      ) : (
                        <span
                          title={q.customer_sms_error || "Customer text not sent"}
                          className="inline-flex items-center gap-1 bg-[#FFFBEB] px-2 py-0.5 text-[10px] font-bold text-[#D97706]"
                        >
                          Customer text · not sent
                        </span>
                      ))
                    )}
                    {q.customer_email_sent !== undefined &&
                      q.email &&
                      (q.customer_email_sent ? (
                        <span
                          data-testid={`quote-customer-email-badge-${q.quote_id}`}
                          title="Automated confirmation email sent to the customer"
                          className="inline-flex items-center gap-1 bg-[#ECFDF5] px-2 py-0.5 text-[10px] font-bold text-[#22C55E]"
                        >
                          <CheckCircle size={10} weight="fill" /> Customer emailed
                        </span>
                      ) : (
                        <span
                          title={q.customer_email_error || "Customer email not sent"}
                          className="inline-flex items-center gap-1 bg-[#FFFBEB] px-2 py-0.5 text-[10px] font-bold text-[#D97706]"
                        >
                          Customer email · not sent
                        </span>
                      ))}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-4 text-xs text-[#030712]">
                    <a
                      href={`tel:${q.phone}`}
                      className="inline-flex items-center gap-1 font-bold hover:text-[#0044FF]"
                    >
                      <Phone size={12} weight="fill" /> {q.phone}
                    </a>
                    {q.email && (
                      <a
                        href={`mailto:${q.email}`}
                        className="inline-flex items-center gap-1 hover:text-[#0044FF]"
                      >
                        <EnvelopeSimple size={12} /> {q.email}
                      </a>
                    )}
                    {q.address && (
                      <span className="inline-flex items-center gap-1 text-[#4B5563]">
                        <MapPin size={12} /> {q.address}
                      </span>
                    )}
                  </div>
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 text-xs">
                    <div>
                      <span className="font-mono-label text-[10px] text-[#4B5563]">
                        Service
                      </span>
                      <div className="font-semibold">{q.service}</div>
                    </div>
                    <div>
                      <span className="font-mono-label text-[10px] text-[#4B5563]">
                        Timeline
                      </span>
                      <div className="font-semibold">{q.timeline}</div>
                    </div>
                  </div>
                  {q.message && (
                    <div className="mt-3 whitespace-pre-line border-l-2 border-[#E5E7EB] pl-3 text-sm text-[#030712]">
                      <ChatCircle
                        size={12}
                        className="mr-1 inline text-[#4B5563]"
                      />
                      {q.message}
                    </div>
                  )}
                  {!![...(q.photos || []), ...(q.fs_photos || [])].length && (
                    <div className="mt-3" data-testid={`quote-photos-${q.quote_id}`}>
                      <span className="font-mono-label text-[10px] text-[#4B5563]">
                        Client photos ({[...(q.photos || []), ...(q.fs_photos || [])].length})
                      </span>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {[...(q.photos || []), ...(q.fs_photos || [])].map((p) => (
                          <a key={p} href={`${BACKEND_URL}/api/files/${p}`} target="_blank" rel="noreferrer">
                            <img
                              src={`${BACKEND_URL}/api/files/${p}`}
                              alt="Client-submitted photo"
                              className="h-20 w-20 border border-[#E5E7EB] object-cover"
                              loading="lazy"
                            />
                          </a>
                        ))}
                      </div>
                    </div>
                  )}
                  {!!(q.videos || []).length && (
                    <div className="mt-3" data-testid={`quote-videos-${q.quote_id}`}>
                      <span className="font-mono-label text-[10px] text-[#4B5563]">Client videos ({q.videos.length})</span>
                      <div className="mt-1 flex flex-wrap gap-2">
                        {q.videos.map((v, i) => (
                          <div key={v} className="w-56">
                            <video src={`${BACKEND_URL}/api/files/${v}`} controls preload="metadata" playsInline className="h-32 w-56 border border-[#E5E7EB] bg-black" />
                            <a href={`${BACKEND_URL}/api/files/${v}`} target="_blank" rel="noreferrer" className="text-[11px] font-semibold underline" data-testid={`quote-video-link-${q.quote_id}-${i}`}>Open / download video {i + 1}</a>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="mt-3 font-mono-label text-[10px] text-[#4B5563]">
                    Received {formatDate(q.created_at)}
                  </div>
                </div>
              </div>
              <div className="mt-4 flex flex-wrap gap-2 border-t border-[#F3F4F6] pt-3">
                {q.ai_triage?.is_spam && (
                  <button
                    data-testid={`quote-not-spam-${q.quote_id}`}
                    onClick={() => notSpam(q.quote_id)}
                    className="border border-[#030712] bg-[#030712] px-3 py-1.5 text-[11px] font-semibold text-white"
                  >
                    Not spam
                  </button>
                )}
                {STATUS_OPTIONS.filter((o) => o.v !== q.status).map((o) => (
                  <button
                    key={o.v}
                    data-testid={`quote-mark-${o.v}-${q.quote_id}`}
                    onClick={() => setStatus(q.quote_id, o.v)}
                    className="border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-semibold hover:border-[#030712]"
                  >
                    Mark {o.label.toLowerCase()}
                  </button>
                ))}
                <button
                  data-testid={`quote-dismiss-${q.quote_id}`}
                  onClick={() => setStatus(q.quote_id, "dismissed")}
                  className="ml-auto inline-flex items-center gap-1 border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-semibold text-[#9CA3AF] hover:border-[#EF4444] hover:text-[#EF4444]"
                  title="Dismiss (hide spam / duplicate)"
                >
                  <Trash size={11} /> Dismiss
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function StatusPill({ status }) {
  const map = {
    new: { bg: "bg-[#0044FF]", text: "text-white", label: "NEW" },
    contacted: { bg: "bg-[#F59E0B]", text: "text-white", label: "CONTACTED" },
    won: { bg: "bg-[#22C55E]", text: "text-white", label: "WON" },
    lost: { bg: "bg-[#9CA3AF]", text: "text-white", label: "LOST" },
    dismissed: { bg: "bg-[#F3F4F6]", text: "text-[#4B5563]", label: "DISMISSED" },
  };
  const m = map[status] || map.new;
  return (
    <span
      className={`${m.bg} ${m.text} px-2 py-0.5 text-[10px] font-bold tracking-widest`}
    >
      {m.label}
    </span>
  );
}

function formatDate(iso) {
  try {
    const d = new Date(iso);
    return d.toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return iso || "";
  }
}
