"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import { Inbox, ArrowLeft, ArrowRight, Loader2 } from "lucide-react";
import { API_BASE, apiGet, getToken } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { cn } from "@/lib/utils";
import { cat, sev, stat } from "@/lib/i18n";

// Backend status enum values (English) — display labels via stat().
const STATUSES = ["open", "in_review", "escalated", "closed"] as const;
type Status = (typeof STATUSES)[number];

interface CaseBrief {
  id: string;
  risk_score: number;
  category: string;
  severity: string;
  status: string;
  title: string;
}

interface CaseList {
  items: CaseBrief[];
  total?: number;
}

const COLUMN_ACCENT: Record<Status, string> = {
  open: "border-t-accent",
  in_review: "border-t-warning",
  escalated: "border-t-danger",
  closed: "border-t-success",
};

// PATCH /cases/{id}/status?status=<value> — status передаётся query-параметром.
async function patchStatus(id: string, status: Status): Promise<void> {
  const t = getToken();
  const res = await fetch(
    `${API_BASE}/cases/${id}/status?status=${encodeURIComponent(status)}`,
    {
      method: "PATCH",
      headers: t ? { Authorization: `Bearer ${t}` } : undefined,
    }
  );
  if (!res.ok) throw new Error(`PATCH /cases/${id}/status failed: ${res.status}`);
}

function severityVariant(s: string) {
  return (["critical", "high", "medium", "low"].includes(s) ? s : "default") as
    | "critical"
    | "high"
    | "medium"
    | "low"
    | "default";
}

/** Канбан-вид кейсов по статусам с перемещением между этапами. */
export function CaseBoardView() {
  const [columns, setColumns] = useState<Record<Status, CaseBrief[]>>({
    open: [],
    in_review: [],
    escalated: [],
    closed: [],
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const results = await Promise.all(
        STATUSES.map((s) => apiGet<CaseList>(`/cases?status=${s}&page_size=50`))
      );
      const next = {} as Record<Status, CaseBrief[]>;
      STATUSES.forEach((s, i) => {
        next[s] = results[i].items || [];
      });
      setColumns(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить дела");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function move(c: CaseBrief, to: Status) {
    setBusy(c.id);
    try {
      await patchStatus(c.id, to);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось изменить статус");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      {error && <ErrorState message={error} />}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {STATUSES.map((s, colIdx) => {
          const items = columns[s];
          const prev = colIdx > 0 ? STATUSES[colIdx - 1] : null;
          const next = colIdx < STATUSES.length - 1 ? STATUSES[colIdx + 1] : null;
          return (
            <motion.div
              key={s}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: colIdx * 0.05, duration: 0.3 }}
              className={cn(
                "flex flex-col rounded-xl border border-t-2 border-border bg-card/60 p-3 shadow-card backdrop-blur-sm",
                COLUMN_ACCENT[s]
              )}
            >
              <div className="mb-3 flex items-center justify-between px-1">
                <h2 className="text-sm font-semibold tracking-tight text-slate-100">{stat(s)}</h2>
                <span className="rounded-md bg-surface px-2 py-0.5 text-xs font-medium tabular-nums text-muted ring-1 ring-border">
                  {loading ? "·" : items.length}
                </span>
              </div>

              <div className="flex flex-1 flex-col gap-2">
                {loading &&
                  Array.from({ length: 3 }).map((_, i) => (
                    <Skeleton key={i} className="h-28 w-full rounded-lg" />
                  ))}

                {!loading && items.length === 0 && (
                  <EmptyState title="Нет дел" description="В этой колонке пока пусто." icon={Inbox} />
                )}

                <AnimatePresence>
                  {!loading &&
                    items.map((c) => (
                      <motion.div
                        key={c.id}
                        layout
                        initial={{ opacity: 0, scale: 0.96 }}
                        animate={{ opacity: 1, scale: 1 }}
                        exit={{ opacity: 0, scale: 0.96 }}
                        transition={{ duration: 0.2 }}
                      >
                        <Card className="flex flex-col gap-2 p-3">
                          <div className="flex items-start justify-between gap-2">
                            <Link href={`/cases/${c.id}`} className="font-mono text-[11px] text-accent hover:underline">
                              {c.id}
                            </Link>
                            <RiskPill score={c.risk_score} />
                          </div>

                          <p className="line-clamp-2 text-sm font-medium text-slate-200">{c.title || c.id}</p>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge variant={severityVariant(c.severity)} className="uppercase">
                              {sev(c.severity)}
                            </Badge>
                            <Badge variant="outline">{cat(c.category)}</Badge>
                          </div>

                          <div className="mt-1 flex items-center justify-between border-t border-border pt-2">
                            {busy === c.id ? (
                              <Loader2 className="h-4 w-4 animate-spin text-muted" />
                            ) : (
                              <>
                                <button
                                  onClick={() => prev && move(c, prev)}
                                  disabled={!prev}
                                  title={prev ? `← ${stat(prev)}` : "Нет предыдущего этапа"}
                                  className={cn(
                                    "grid h-7 w-7 place-items-center rounded-md border border-border text-muted transition-colors",
                                    prev ? "hover:bg-surface hover:text-slate-200" : "cursor-not-allowed opacity-30"
                                  )}
                                >
                                  <ArrowLeft className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  onClick={() => next && move(c, next)}
                                  disabled={!next}
                                  title={next ? `${stat(next)} →` : "Нет следующего этапа"}
                                  className={cn(
                                    "grid h-7 w-7 place-items-center rounded-md border border-border text-muted transition-colors",
                                    next ? "hover:bg-surface hover:text-slate-200" : "cursor-not-allowed opacity-30"
                                  )}
                                >
                                  <ArrowRight className="h-3.5 w-3.5" />
                                </button>
                              </>
                            )}
                          </div>
                        </Card>
                      </motion.div>
                    ))}
                </AnimatePresence>
              </div>
            </motion.div>
          );
        })}
      </div>
    </div>
  );
}
