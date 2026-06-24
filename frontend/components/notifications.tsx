"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import { Bell, CheckCheck } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AlertItem } from "@/lib/types";

export function NotificationsBell() {
  const { data, reload } = useApi<{ items: AlertItem[]; unread: number }>("/alerts?limit=12");
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Poll for new alerts (keeps the bell live without page reloads).
  useEffect(() => {
    const t = setInterval(reload, 12000);
    return () => clearInterval(t);
  }, [reload]);

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const unread = data?.unread ?? 0;

  async function readAll() {
    await apiPost("/alerts/read-all", {});
    reload();
  }

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((o) => !o)}
        className="relative grid h-9 w-9 place-items-center rounded-lg border border-border bg-surface text-slate-300 hover:text-slate-100"
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 grid h-4 min-w-4 place-items-center rounded-full bg-danger px-1 text-[9px] font-bold text-white">
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            className="absolute right-0 top-11 z-50 w-80 overflow-hidden rounded-xl border border-border bg-card shadow-glow"
          >
            <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
              <span className="text-xs font-semibold text-slate-100">
                Alerts {unread > 0 && <span className="text-danger">· {unread} new</span>}
              </span>
              <button onClick={readAll} className="flex items-center gap-1 text-[11px] text-accent hover:underline">
                <CheckCheck className="h-3 w-3" /> Read all
              </button>
            </div>
            <div className="max-h-96 overflow-y-auto">
              {(data?.items || []).map((a) => (
                <Link
                  key={a.id}
                  href={a.case_id ? `/cases/${a.case_id}` : "/watchlists"}
                  onClick={() => setOpen(false)}
                  className={cn(
                    "block border-b border-border/60 px-3 py-2.5 transition-colors hover:bg-surface",
                    !a.is_read && "bg-danger/5"
                  )}
                >
                  <div className="flex items-center gap-2">
                    {!a.is_read && <span className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-danger" />}
                    <span className="truncate text-xs font-medium text-slate-200">{a.title}</span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-[11px] text-muted">{a.detail}</p>
                  <p className="mt-0.5 text-[10px] text-muted">{relativeTime(a.created_at)}</p>
                </Link>
              ))}
              {(!data || data.items.length === 0) && (
                <p className="py-8 text-center text-xs text-muted">No alerts</p>
              )}
            </div>
            <Link
              href="/watchlists"
              onClick={() => setOpen(false)}
              className="block border-t border-border px-3 py-2 text-center text-[11px] text-accent hover:underline"
            >
              View all in Watchlists →
            </Link>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
