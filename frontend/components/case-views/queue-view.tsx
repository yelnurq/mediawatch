"use client";

import { useState } from "react";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import { Inbox, Check, X, ArrowUpCircle, Loader2 } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { compactNumber, relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { cat, sev, verdict } from "@/lib/i18n";
import type { QueueItem } from "@/lib/types";

const TABS = [
  { key: "unreviewed", label: verdict("unreviewed") },
  { key: "confirmed", label: verdict("confirmed") },
  { key: "escalated", label: verdict("escalated") },
  { key: "dismissed", label: verdict("dismissed") },
  { key: "all", label: "Все" },
];

/** Вид «Очередь проверки»: сортировка по риску, вкладки по вердикту, одиночная проверка. */
export function CaseQueueView() {
  const [tab, setTab] = useState("unreviewed");
  const { data, loading, error, reload } = useApi<{ items: QueueItem[]; counts: Record<string, number>; total: number }>(
    `/queue?verdict=${tab}&limit=80`
  );
  const [busy, setBusy] = useState<string | null>(null);

  async function review(id: string, verdict: string) {
    setBusy(id);
    try {
      await apiPost(`/cases/${id}/review`, { verdict, assignee: "Ведущий аналитик" });
      reload();
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      {error && <ErrorState message={error} />}

      <div className="mb-4 inline-flex flex-wrap gap-1 rounded-lg border border-border bg-surface p-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={cn(
              "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
              tab === t.key ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200"
            )}
          >
            {t.label}
            {data?.counts?.[t.key] !== undefined && (
              <span className={cn("ml-1.5", tab === t.key ? "text-slate-800" : "text-muted")}>
                {data.counts[t.key]}
              </span>
            )}
          </button>
        ))}
      </div>

      <div className="space-y-2">
        {loading && Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)}
        {!loading && data && data.items.length === 0 && (
          <EmptyState title="Очередь пуста" description="Нет дел в этом состоянии." icon={Inbox} />
        )}
        <AnimatePresence>
          {!loading &&
            data?.items.map((c) => (
              <motion.div
                key={c.id}
                layout
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0, x: 30 }}
                transition={{ duration: 0.2 }}
              >
                <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
                  <RiskPill score={c.risk_score} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`/cases/${c.id}`} className="font-mono text-xs text-accent hover:underline">
                        {c.id}
                      </Link>
                      <Badge
                        variant={
                          (["critical", "high", "medium", "low"].includes(c.severity)
                            ? c.severity
                            : "default") as "critical" | "high" | "medium" | "low" | "default"
                        }
                        className="uppercase"
                      >
                        {sev(c.severity)}
                      </Badge>
                      <Badge variant="outline">{cat(c.category)}</Badge>
                      {c.analyst_verdict !== "unreviewed" && (
                        <Badge
                          variant={
                            c.analyst_verdict === "confirmed"
                              ? "low"
                              : c.analyst_verdict === "escalated"
                              ? "high"
                              : "default"
                          }
                        >
                          {verdict(c.analyst_verdict)}
                        </Badge>
                      )}
                    </div>
                    <p className="mt-1 truncate text-sm text-slate-200">{c.title}</p>
                    <p className="truncate text-[11px] text-muted">
                      {c.platform} · @{c.author} · {compactNumber(c.views)} просмотров · {relativeTime(c.created_at)}
                      {c.indicators.length > 0 && <> · {c.indicators.join(", ")}</>}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {busy === c.id ? (
                      <Loader2 className="h-4 w-4 animate-spin text-muted" />
                    ) : (
                      <>
                        <button
                          onClick={() => review(c.id, "confirmed")}
                          className="grid h-8 w-8 place-items-center rounded-lg border border-success/30 text-success transition-colors hover:bg-success/10"
                          title="Подтвердить мошенничество"
                        >
                          <Check className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => review(c.id, "escalated")}
                          className="grid h-8 w-8 place-items-center rounded-lg border border-warning/30 text-warning transition-colors hover:bg-warning/10"
                          title="Эскалировать"
                        >
                          <ArrowUpCircle className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => review(c.id, "dismissed")}
                          className="grid h-8 w-8 place-items-center rounded-lg border border-border text-muted transition-colors hover:bg-surface hover:text-slate-300"
                          title="Отклонить"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </>
                    )}
                  </div>
                </Card>
              </motion.div>
            ))}
        </AnimatePresence>
      </div>
    </div>
  );
}
