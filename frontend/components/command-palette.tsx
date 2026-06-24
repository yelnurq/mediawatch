"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import {
  Search,
  LayoutDashboard,
  Radio,
  ListChecks,
  Inbox,
  Eye,
  Radar,
  Network,
  Fingerprint,
  Link2,
  Users,
  Share2,
  Globe2,
  BarChart3,
  Bot,
  SlidersHorizontal,
  CornerDownLeft,
} from "lucide-react";
import { cn } from "@/lib/utils";

const DESTINATIONS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/collection", label: "Continuous Collection", icon: Radio },
  { href: "/investigations", label: "Investigations", icon: ListChecks },
  { href: "/investigations?view=queue", label: "Review Queue", icon: Inbox },
  { href: "/watchlists", label: "Watchlists & Alerts", icon: Eye },
  { href: "/threats", label: "Threat Intelligence", icon: Radar },
  { href: "/campaigns", label: "Campaigns", icon: Network },
  { href: "/patterns", label: "Detection Patterns", icon: Fingerprint },
  { href: "/entities", label: "Entities", icon: Link2 },
  { href: "/accounts", label: "Accounts", icon: Users },
  { href: "/graph", label: "Investigation Graph", icon: Share2 },
  { href: "/geo", label: "Geographic Intelligence", icon: Globe2 },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/copilot", label: "AI Copilot", icon: Bot },
  { href: "/settings", label: "System & Settings", icon: SlidersHorizontal },
];

export function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!open) setQ("");
  }, [open]);

  const filtered = DESTINATIONS.filter((d) => d.label.toLowerCase().includes(q.toLowerCase()));
  const looksLikeQuery = q.trim().length > 0 && filtered.length === 0;

  function go(href: string) {
    setOpen(false);
    router.push(href);
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (filtered.length > 0) go(filtered[0].href);
    else if (q.trim()) {
      setOpen(false);
      router.push(`/investigations?q=${encodeURIComponent(q.trim())}`);
    }
  }

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="hidden items-center gap-2 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-muted hover:text-slate-300 md:flex"
      >
        <Search className="h-3.5 w-3.5" />
        <span>Search…</span>
        <kbd className="rounded border border-border bg-bg px-1 text-[10px]">⌘K</kbd>
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[100] grid place-items-start justify-center bg-black/60 pt-[12vh] backdrop-blur-sm"
            onClick={() => setOpen(false)}
          >
            <motion.div
              initial={{ scale: 0.97, y: -8 }}
              animate={{ scale: 1, y: 0 }}
              exit={{ scale: 0.97, y: -8 }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-lg overflow-hidden rounded-xl border border-border bg-card shadow-glow"
            >
              <form onSubmit={submit} className="flex items-center gap-2 border-b border-border px-3">
                <Search className="h-4 w-4 text-muted" />
                <input
                  autoFocus
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Jump to… or search cases / entities / accounts"
                  className="h-12 flex-1 bg-transparent text-sm text-slate-200 placeholder:text-muted focus:outline-none"
                />
              </form>
              <div className="max-h-80 overflow-y-auto p-2">
                {filtered.map((d) => {
                  const Icon = d.icon;
                  return (
                    <button
                      key={d.href}
                      onClick={() => go(d.href)}
                      className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-300 hover:bg-surface hover:text-slate-100"
                    >
                      <Icon className="h-4 w-4 text-muted" />
                      {d.label}
                    </button>
                  );
                })}
                {looksLikeQuery && (
                  <button
                    onClick={() => submit(new Event("submit") as unknown as React.FormEvent)}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-accent hover:bg-surface"
                  >
                    <Search className="h-4 w-4" />
                    Search investigations for “{q.trim()}”
                    <CornerDownLeft className="ml-auto h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
