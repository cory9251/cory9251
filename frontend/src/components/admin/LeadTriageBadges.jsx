import React from "react";
import { Fire, ShieldWarning, Prohibit } from "@phosphor-icons/react";

const URGENCY = {
  urgent: { label: "URGENT", cls: "bg-[#B91C1C] text-white" },
  high: { label: "HIGH PRIORITY", cls: "bg-[#EE7623] text-[#182848]" },
};
const HAZARD_LABELS = { asbestos: "Asbestos", chemicals: "Chemicals", fuel: "Fuel / propane", biohazard: "Biohazard" };

export const TriageBadges = ({ q }) => {
  const t = q.ai_triage;
  if (!t || !t.ai_classified) return null;
  const u = URGENCY[t.urgency];
  return (
    <>
      {u && !t.is_spam && (
        <span data-testid={`quote-urgency-${q.quote_id}`} title={`Jev urgency ${t.urgency_score} (confidence ${t.urgency_confidence})`}
          className={`inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-bold tracking-widest ${u.cls}`}>
          <Fire size={11} weight="fill" /> {u.label}
        </span>
      )}
      {t.is_spam && (
        <span data-testid={`quote-spam-${q.quote_id}`} title={`Jev spam probability ${t.spam_probability}`}
          className="inline-flex items-center gap-1 bg-[#4B5563] px-2 py-0.5 text-[10px] font-bold tracking-widest text-white">
          <Prohibit size={11} /> LIKELY SPAM
        </span>
      )}
      {(t.hazards || []).map((h) => (
        <span key={h} data-testid={`quote-hazard-${h}-${q.quote_id}`} title="Mentioned in the notes — sort disposal before quoting"
          className="inline-flex items-center gap-1 bg-[#FEF3C7] px-2 py-0.5 text-[10px] font-bold text-[#92400E]">
          <ShieldWarning size={11} weight="fill" /> {HAZARD_LABELS[h] || h}
        </span>
      ))}
    </>
  );
};
