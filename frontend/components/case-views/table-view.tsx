"use client";

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowUpDown, FileDown, Check, ArrowUpCircle, X } from "lucide-react";
import { useApi, apiPost, exportCsvUrl } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { compactNumber, relativeTime } from "@/lib/format";
import { cat, sev, stat } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface Facets {
  categories: string[];
  platforms: string[];
  statuses: string[];
  priorities: string[];
}

/** Табличный вид кейсов: фасетный поиск, сортировка, пагинация, массовые действия, CSV. */
export function CaseTableView() {
  const sp = useSearchParams();
  const [q, setQ] = useState(sp.get("q") || "");
  const [category, setCategory] = useState("");
  const [platform, setPlatform] = useState("");
  const [status, setStatus] = useState("");
  const [minRisk, setMinRisk] = useState(0);
  const [sort, setSort] = useState("risk_score");
  const [page, setPage] = useState(1);
  const [debouncedQ, setDebouncedQ] = useState(q);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => setPage(1), [debouncedQ, category, platform, status, minRisk, sort]);

  const { data: facets } = useApi<Facets>("/cases/facets");

  const query = useMemo(() => {
    const p = new URLSearchParams();
    if (debouncedQ) p.set("q", debouncedQ);
    if (category) p.set("category", category);
    if (platform) p.set("platform", platform);
    if (status) p.set("status", status);
    if (minRisk) p.set("min_risk", String(minRisk));
    p.set("sort", sort);
    p.set("page", String(page));
    p.set("page_size", "20");
    return `/cases?${p.toString()}`;
  }, [debouncedQ, category, platform, status, minRisk, sort, page]);

  const { data, loading, error, reload } = useApi<{ total: number; items: any[]; page: number; page_size: number }>(query);
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  const [selected, setSelected] = useState<Set<string>>(new Set());
  function toggleSel(id: string) {
    setSelected((s) => {
      const n = new Set(s);
      n.has(id) ? n.delete(id) : n.add(id);
      return n;
    });
  }
  async function bulk(verdict: string) {
    await apiPost("/cases/bulk-review", { case_ids: Array.from(selected), verdict });
    setSelected(new Set());
    reload();
  }

  return (
    <div>
      <div className="mb-3 flex items-center justify-end gap-2">
        <Badge variant="outline">{data ? `${data.total} кейсов` : "—"}</Badge>
        <a
          href={exportCsvUrl()}
          className="inline-flex h-9 items-center gap-2 rounded-lg border border-border bg-surface px-3 text-sm text-slate-300 transition-colors hover:text-slate-100"
        >
          <FileDown className="h-4 w-4" /> Экспорт CSV
        </a>
      </div>

      {selected.size > 0 && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-accent/30 bg-accent/5 px-3 py-2"
        >
          <span className="text-xs font-medium text-slate-200">Выбрано: {selected.size}</span>
          <div className="ml-auto flex gap-1.5">
            <button onClick={() => bulk("confirmed")} className="inline-flex items-center gap-1 rounded-lg border border-success/30 px-2.5 py-1 text-xs text-success hover:bg-success/10">
              <Check className="h-3.5 w-3.5" /> Подтвердить
            </button>
            <button onClick={() => bulk("escalated")} className="inline-flex items-center gap-1 rounded-lg border border-warning/30 px-2.5 py-1 text-xs text-warning hover:bg-warning/10">
              <ArrowUpCircle className="h-3.5 w-3.5" /> Эскалировать
            </button>
            <button onClick={() => bulk("dismissed")} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs text-muted hover:bg-surface hover:text-slate-300">
              <X className="h-3.5 w-3.5" /> Отклонить
            </button>
            <button onClick={() => setSelected(new Set())} className="rounded-lg border border-border px-2.5 py-1 text-xs text-muted hover:text-slate-300">
              Очистить
            </button>
          </div>
        </motion.div>
      )}

      <Card className="mb-4 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="lg:col-span-2">
            <label className="mb-1 block text-[11px] text-muted">Поиск</label>
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="ID кейса, Telegram, сайт, кошелёк, имя пользователя"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-muted">Категория</label>
            <Select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Все</option>
              {facets?.categories.map((c) => (
                <option key={c} value={c}>
                  {cat(c)}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-muted">Платформа</label>
            <Select value={platform} onChange={(e) => setPlatform(e.target.value)}>
              <option value="">Все</option>
              {facets?.platforms.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-muted">Статус</label>
            <Select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Все</option>
              {facets?.statuses.map((s) => (
                <option key={s} value={s}>
                  {stat(s)}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-muted">Мин. риск: {minRisk}</label>
            <input
              type="range"
              min={0}
              max={100}
              value={minRisk}
              onChange={(e) => setMinRisk(Number(e.target.value))}
              className="mt-2.5 w-full accent-accent"
            />
          </div>
        </div>
      </Card>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted">
                <th className="w-8 px-3 py-3"></th>
                <Th label="ID кейса" />
                <Th label="Риск" sortKey="risk_score" sort={sort} setSort={setSort} />
                <Th label="Категория" />
                <Th label="Платформа" />
                <Th label="Просмотры" sortKey="views" sort={sort} setSort={setSort} />
                <Th label="Статус" />
                <Th label="Приоритет" />
                <Th label="Давность" />
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={9} className="p-4">
                    <TableSkeleton rows={8} />
                  </td>
                </tr>
              )}
              {!loading &&
                data?.items.map((c, i) => (
                  <motion.tr
                    key={c.id}
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ delay: i * 0.02 }}
                    className="border-b border-border/60 transition-colors hover:bg-surface/60"
                  >
                    <td className="px-3 py-3">
                      <input
                        type="checkbox"
                        checked={selected.has(c.id)}
                        onChange={() => toggleSel(c.id)}
                        className="h-3.5 w-3.5 accent-accent"
                      />
                    </td>
                    <td className="px-4 py-3">
                      <Link href={`/cases/${c.id}`} className="font-mono text-xs text-accent hover:underline">
                        {c.id}
                      </Link>
                      <p className="mt-0.5 max-w-[220px] truncate text-[11px] text-muted">{c.title}</p>
                    </td>
                    <td className="px-4 py-3">
                      <RiskPill score={c.risk_score} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-300">{cat(c.category)}</td>
                    <td className="px-4 py-3 text-xs text-slate-400">{c.platform}</td>
                    <td className="px-4 py-3 text-xs tabular-nums text-slate-400">
                      {compactNumber(c.views)}
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant="outline">{stat(c.status)}</Badge>
                    </td>
                    <td className="px-4 py-3">
                      <Badge
                        variant={
                          (["critical", "high", "medium", "low"].includes(c.severity)
                            ? c.severity
                            : "default") as
                            | "critical"
                            | "high"
                            | "medium"
                            | "low"
                            | "default"
                        }
                      >
                        {sev(c.severity)}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-[11px] text-muted">{relativeTime(c.created_at)}</td>
                  </motion.tr>
                ))}
            </tbody>
          </table>
        </div>
        {error && <ErrorState message={error} />}
        {!loading && data && data.items.length === 0 && (
          <EmptyState title="Кейсы не найдены" description="Измените фильтры или поисковый запрос." />
        )}
      </Card>

      {data && data.total > 0 && (
        <div className="mt-4 flex items-center justify-between text-xs text-muted">
          <span>
            Страница {data.page} из {totalPages} · {data.total} кейсов
          </span>
          <div className="flex gap-2">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              className="rounded-lg border border-border bg-surface px-3 py-1.5 disabled:opacity-40"
            >
              Назад
            </button>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
              className="rounded-lg border border-border bg-surface px-3 py-1.5 disabled:opacity-40"
            >
              Вперёд
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function Th({
  label,
  sortKey,
  sort,
  setSort,
}: {
  label: string;
  sortKey?: string;
  sort?: string;
  setSort?: (s: string) => void;
}) {
  const active = sortKey && sort === sortKey;
  return (
    <th
      className={cn("px-4 py-3 font-medium", sortKey && "cursor-pointer select-none hover:text-slate-300")}
      onClick={() => sortKey && setSort?.(sortKey)}
    >
      <span className={cn("inline-flex items-center gap-1", active && "text-accent")}>
        {label}
        {sortKey && <ArrowUpDown className="h-3 w-3" />}
      </span>
    </th>
  );
}
