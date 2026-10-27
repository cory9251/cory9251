import React, { useCallback, useEffect, useRef, useState } from "react";
import { CaretDown } from "@phosphor-icons/react";

// "NEW" badge on Fresh Start for the first 60 days after launch.
const FRESH_START_LAUNCH = new Date("2026-10-10T00:00:00Z");
export const isFreshStartNew = () =>
  Date.now() - FRESH_START_LAUNCH.getTime() < 60 * 24 * 60 * 60 * 1000;

// Shared "Services" menu — mirrored in public/site-nav.js markup for the static funnel pages.
export const CLEANING_LINKS = [
  { href: "/", label: "Home", testid: "nav-services-home" },
  { href: "/cleaning", label: "All Cleaning Services", testid: "nav-cleaning-all" },
  { href: "/deep-cleaning", label: "Deep Cleaning", testid: "nav-cleaning-deep" },
  { href: "/carpet-cleaning", label: "Carpet Cleaning", testid: "nav-cleaning-carpet" },
  { href: "/move-out-cleaning", label: "Move-Out Cleaning", testid: "nav-cleaning-move-out" },
  { href: "/landlord-turnover", label: "Rental Turnovers", testid: "nav-cleaning-landlord-turnover" },
  { href: "/fresh-start", label: "Fresh Start Transformation", testid: "nav-cleaning-fresh-start", isNew: true },
  { href: "/hoarding-cleanup", label: "Hoarding Cleanup", testid: "nav-cleaning-hoarding-cleanup" },
  { href: "/junk-removal", label: "Junk Removal", testid: "nav-cleaning-junk-removal" },
  { href: "/basement-garage-cleanout", label: "Basement & Garage Cleanouts", testid: "nav-cleaning-basement-garage" },
  { href: "/digital", label: "Digital Services", testid: "nav-services-digital", sep: true },
];

export const NewBadge = () => (
  <span
    data-testid="nav-fresh-start-new-badge"
    className="ml-2 rounded-sm px-1.5 py-0.5 font-mono-label text-[9px] font-bold tracking-[0.18em]"
    style={{ backgroundColor: "#C84B31", color: "#F5F4F0" }}
  >
    NEW
  </span>
);

// Desktop dropdown: hover + click + keyboard, 200ms close delay, parent is a toggle (not a link).
export const CleaningNavDropdown = ({ linkClass, align = "left" }) => {
  const [open, setOpen] = useState(false);
  const closeTimer = useRef(null);
  const hoverOpened = useRef(false);
  const btnRef = useRef(null);
  const path = typeof window !== "undefined" ? window.location.pathname.replace(/\/+$/, "") || "/" : "";
  const itemRefs = useRef([]);

  const cancelClose = () => {
    if (closeTimer.current) clearTimeout(closeTimer.current);
  };
  const scheduleClose = () => {
    cancelClose();
    closeTimer.current = setTimeout(() => setOpen(false), 200);
  };
  useEffect(() => cancelClose, []);

  const focusItem = useCallback((i) => {
    const n = CLEANING_LINKS.length;
    const el = itemRefs.current[((i % n) + n) % n];
    if (el) el.focus();
  }, []);

  const onButtonKey = (e) => {
    if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setTimeout(() => focusItem(0), 0);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      setTimeout(() => focusItem(CLEANING_LINKS.length - 1), 0);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const onItemKey = (e, i) => {
    if (e.key === "ArrowDown") { e.preventDefault(); focusItem(i + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); focusItem(i - 1); }
    else if (e.key === "Home") { e.preventDefault(); focusItem(0); }
    else if (e.key === "End") { e.preventDefault(); focusItem(CLEANING_LINKS.length - 1); }
    else if (e.key === "Escape") { e.preventDefault(); setOpen(false); btnRef.current?.focus(); }
    else if (e.key === "Tab") { setOpen(false); }
  };

  return (
    <div
      className="relative"
      onMouseEnter={() => { cancelClose(); if (!open) { setOpen(true); hoverOpened.current = true; } }}
      onMouseLeave={() => { hoverOpened.current = false; scheduleClose(); }}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}
      data-testid="nav-cleaning-dropdown"
    >
      <button
        ref={btnRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="cleaning-menu"
        data-testid="nav-cleaning-toggle"
        onClick={() => { if (open && hoverOpened.current) { hoverOpened.current = false; return; } setOpen((v) => !v); }}
        onKeyDown={onButtonKey}
        className={`${linkClass} inline-flex items-center gap-1 bg-transparent`}
      >
        Services
        <CaretDown size={12} weight="bold" className={`transition-transform duration-200 ${open ? "rotate-180" : ""}`} />
      </button>
      <div
        id="cleaning-menu"
        role="menu"
        aria-label="Services"
        aria-hidden={!open}
        data-testid="nav-cleaning-menu"
        onMouseEnter={cancelClose}
        onMouseLeave={scheduleClose}
        className={`absolute top-full z-50 mt-2 min-w-[300px] border ${align === "right" ? "right-0 origin-top-right" : "left-0 origin-top-left"} border-[#1C1A17]/15 bg-[#FBFAF6] p-1.5 shadow-[0_18px_40px_-16px_rgba(28,26,23,0.45)] transition-[opacity,transform] duration-150 ${
          open ? "pointer-events-auto scale-100 opacity-100" : "pointer-events-none scale-95 opacity-0"
        }`}
      >
        <div className="whitespace-nowrap px-3 pb-1 pt-2 font-mono-label text-[9px] tracking-[0.24em] text-[#1C1A17]/50">
          HCOB Property Services · Maryland
        </div>
        {CLEANING_LINKS.map((l, i) => (
          <a
            key={l.href}
            ref={(el) => (itemRefs.current[i] = el)}
            href={l.href}
            role="menuitem"
            tabIndex={open ? 0 : -1}
            aria-current={l.href === path ? "page" : undefined}
            data-testid={l.testid}
            onKeyDown={(e) => onItemKey(e, i)}
            className={`flex items-center justify-between gap-3 px-3 py-2.5 text-[13px] font-semibold text-[#1C1A17]/80 outline-none transition-colors hover:bg-[#1B2A22] hover:text-[#F5F4F0] focus-visible:bg-[#1B2A22] focus-visible:text-[#F5F4F0] ${l.sep ? "mt-1 border-t border-[#1C1A17]/10 pt-3" : ""} ${l.href === path ? "text-[#C84B31]" : ""}`}
          >
            <span className="whitespace-nowrap">{l.label}</span>
            {l.isNew && isFreshStartNew() && <NewBadge />}
            {l.href === path && <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#C84B31]" />}
          </a>
        ))}
      </div>
    </div>
  );
};

// Mobile: Services rendered as a non-tappable group heading with its links always visible.
export const MobileNavMenu = ({ open, onClose, anchors }) => {
  const path = typeof window !== "undefined" ? window.location.pathname.replace(/\/+$/, "") || "/" : "";
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div
      id="mobile-nav"
      data-testid="mobile-nav-panel"
      className="border-t border-[#1C1A17]/12 bg-[#F5F4F0] px-5 pb-6 pt-3 md:hidden"
    >
      <div className="font-mono-label px-1 pb-2 pt-2 text-[10px] tracking-[0.24em] text-[#1C1A17]/55" data-testid="mobile-nav-cleaning-heading">
        Services
      </div>
      <ul className="mb-3 border-l-2 border-[#C84B31] pl-3">
        {CLEANING_LINKS.map((l) => (
          <li key={l.href}>
            <a
              href={l.href}
              data-testid={`mobile-${l.testid}`}
              className="flex items-center justify-between py-2.5 text-[15px] font-semibold text-[#1C1A17]"
            >
              <span>{l.label}</span>
              {l.isNew && isFreshStartNew() && <NewBadge />}
            </a>
          </li>
        ))}
      </ul>
      {anchors.length > 0 && <ul className="border-t border-[#1C1A17]/12 pt-2">
        {anchors.map((a) => (
          <li key={a.href}>
            <a
              href={a.href}
              onClick={onClose}
              data-testid={`mobile-nav-${a.href.replace(/[#/]/g, "")}`}
              aria-current={a.href === path ? "page" : undefined}
              className={`block py-2.5 text-[15px] font-semibold ${a.href === path ? "text-[#C84B31]" : "text-[#1C1A17]/80"}`}
            >
              {a.label}
            </a>
          </li>
        ))}
      </ul>}
    </div>
  );
};
