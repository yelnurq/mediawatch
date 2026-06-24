"use client";

import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { ScrollText, RefreshCw, ShieldCheck, FileSearch, Cog } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import { cn } from "@/lib/utils";

interface AuditItem {
  source: string;
  actor: string | null;
  action: string | null;
  resource: string | null;
  ip: string | null;
  detail: unknown;
  created_at: string | null;
}

// Фильтр по виду события (kind). "audit" — записи журнала безопасности,
// остальные соответствуют ActivityEvent.kind на backend.
const KIND_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "Все события" },
  { value: "review", label: "Проверка" },
  { value: "case", label: "Кейсы" },
  { value: "system", label: "Система" },
];

const KIND_RU: Record<string, string> = {
  review: "Проверка",
  case: "Кейс",
  system: "Система",
  audit: "Безопасность",
};

const KIND_META: Record<string, { icon: React.ComponentType<{ className?: string }>; variant: "medium" | "high" | "low" | "default" }> = {
  review: { icon: FileSearch, variant: "medium" },
  case: { icon: ScrollText, variant: "high" },
  system: { icon: Cog, variant: "default" },
  audit: { icon: ShieldCheck, variant: "low" },
};

function fmtTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function detailText(detail: unknown): string {
  if (detail === null || detail === undefined) return "—";
  if (typeof detail === "string") return detail;
  if (typeof detail === "object") {
    const obj = detail as Record<string, unknown>;
    if (typeof obj.message === "string") return obj.message;
    try {
      return JSON.stringify(detail);
    } catch {
      return "—";
    }
  }
  return String(detail);
}

const REFRESH_MS = 15000;

export default function AuditPage() {
  const [kind, setKind] = useState("");
  const [items, setItems] = useState<AuditItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const kindRef = useRef(kind);
  kindRef.current = kind;

  async function load(opts: { silent?: boolean } = {}) {
    const k = kindRef.current;
    if (opts.silent) setRefreshing(true);
    else setLoading(true);
    try {
      const qs = k ? `?kind=${encodeURIComponent(k)}` : "";
      const res = await apiGet<{ items: AuditItem[] }>(`/audit${qs}`);
      setItems(res.items || []);
      setError(null);
      setLastUpdated(new Date());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ошибка загрузки журнала");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  // Перезагрузка при смене фильтра
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind]);

  // Автообновление
  useEffect(() => {
    const id = setInterval(() => load({ silent: true }), REFRESH_MS);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div>
      <PageHeader title="Журнал аудита" subtitle="Действия аналитиков, изменения кейсов и системные события">
        <div className="flex items-center gap-2">
          {lastUpdated && (
            <span className="hidden text-[11px] text-muted sm:inline">
              Обновлено {lastUpdated.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
            </span>
          )}
          <div className="w-44">
            <Select value={kind} onChange={(e) => setKind(e.target.value)}>
              {KIND_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          </div>
          <button
            onClick={() => load({ silent: true })}
            disabled={refreshing}
            className="grid h-9 w-9 place-items-center rounded-lg border border-border bg-surface text-slate-300 transition-colors hover:text-slate-100 disabled:opacity-50"
            title="Обновить"
          >
            <RefreshCw className={cn("h-4 w-4", refreshing && "animate-spin")} />
          </button>
        </div>
      </PageHeader>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle className="flex items-center gap-2">
            <ScrollText className="h-4 w-4 text-accent" /> События
          </CardTitle>
          <div className="flex items-center gap-2">
            <span className="flex items-center gap-1.5 text-[11px] text-muted">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-success" /> В реальном времени
            </span>
            {items && <Badge variant="outline">{items.length}</Badge>}
          </div>
        </CardHeader>
        <CardContent>
          {error ? (
            <ErrorState message={error} />
          ) : loading ? (
            <div className="space-y-2">
              {Array.from({ length: 10 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : !items || items.length === 0 ? (
            <EmptyState
              icon={ScrollText}
              title="Записей нет"
              description="Журнал аудита пуст для выбранного фильтра. События появятся по мере работы аналитиков и системы."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted">
                    <th className="px-3 py-2 font-medium">Время</th>
                    <th className="px-3 py-2 font-medium">Актор</th>
                    <th className="px-3 py-2 font-medium">Действие</th>
                    <th className="px-3 py-2 font-medium">Ресурс / кейс</th>
                    <th className="px-3 py-2 font-medium">Детали</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it, i) => {
                    const meta = KIND_META[it.action || ""] || KIND_META.system;
                    const Icon = meta.icon;
                    return (
                      <motion.tr
                        key={`${it.created_at}-${i}`}
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        transition={{ delay: Math.min(i, 12) * 0.015 }}
                        className="border-b border-border/50 last:border-0 hover:bg-surface/40"
                      >
                        <td className="whitespace-nowrap px-3 py-2.5 text-xs text-muted">
                          {fmtTime(it.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-200">
                          {it.actor || "—"}
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge variant={meta.variant}>
                            <Icon className="h-3 w-3" /> {KIND_RU[it.action || ""] || it.action || "—"}
                          </Badge>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs text-slate-300">
                          {it.resource || "—"}
                        </td>
                        <td className="max-w-md px-3 py-2.5 text-xs text-muted">
                          <span className="line-clamp-2">{detailText(it.detail)}</span>
                          {it.ip && <span className="ml-1 text-slate-500">· {it.ip}</span>}
                        </td>
                      </motion.tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
