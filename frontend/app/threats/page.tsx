"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import {
  Radar,
  Flame,
  Hash,
  TrendingUp,
  Sparkles,
  AlertOctagon,
  Users,
  Send,
  Network,
  ArrowRight,
} from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { compactNumber, relativeTime } from "@/lib/format";
import { cat, UI } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface EmergingScam {
  category: string;
  recent: number;
  prior: number;
  growth_pct: number;
  summary: string;
}

interface CampaignBrief {
  id: string;
  name: string;
  category: string;
  risk: number;
  reach?: number;
  first_seen?: string;
  explanation?: string;
}

interface ThreatData {
  emerging_scams: EmergingScam[];
  new_campaigns: CampaignBrief[];
  trending_keywords: { keyword: string; count: number }[];
  rapidly_growing: CampaignBrief[];
}

const DAY_MS = 24 * 60 * 60 * 1000;

function isWithin24h(iso?: string): boolean {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return false;
  return Date.now() - t <= DAY_MS;
}

export default function ThreatsPage() {
  const { data, loading, error } = useApi<ThreatData>("/threats");

  // "Новые угрозы за 24 часа" — campaigns first seen in the last day; fall back
  // to the most recently seen campaigns so the tile is never empty.
  const fresh24h = (() => {
    const all = data?.new_campaigns ?? [];
    const within = all.filter((c) => isWithin24h(c.first_seen));
    return within.length ? within : all.slice(0, 3);
  })();

  // Headline counters for the SOC alert tiles — all derived from /threats so this
  // page owns the "emerging fraud" lane; actor browsing lives on /accounts & /entities.
  const surging = (data?.emerging_scams ?? []).filter((s) => s.growth_pct > 0).length;
  const newTotal = fresh24h.length;
  const newCampaigns = (data?.new_campaigns ?? []).length;
  const growingCount = (data?.rapidly_growing ?? []).length;

  const tiles = [
    {
      label: "Растущие категории",
      value: surging,
      hint: "категорий с положительной динамикой",
      icon: TrendingUp,
      tone: "danger" as const,
    },
    {
      label: "Новые угрозы / 24 ч",
      value: newTotal,
      hint: "недавно обнаруженных схем",
      icon: AlertOctagon,
      tone: "warning" as const,
    },
    {
      label: "Новые кампании",
      value: newCampaigns,
      hint: "сетей за последний период",
      icon: Sparkles,
      tone: "accent" as const,
    },
    {
      label: "Быстрорастущие схемы",
      value: growingCount,
      hint: "под усиленным наблюдением",
      icon: Flame,
      tone: "danger" as const,
    },
  ];

  const toneStyles: Record<string, string> = {
    danger: "text-danger bg-danger/15 ring-danger/30",
    warning: "text-warning bg-warning/15 ring-warning/30",
    accent: "text-accent bg-accent/15 ring-accent/30",
  };

  return (
    <div>
      <PageHeader title={UI.nav.threats} subtitle="ИИ-сводка оперативной обстановки по ландшафту мошенничества">
        <span className="inline-flex items-center gap-2 rounded-md border border-danger/30 bg-danger/10 px-2.5 py-1 text-xs font-semibold text-danger">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-danger opacity-75" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-danger" />
          </span>
          {UI.common.live}
        </span>
      </PageHeader>

      {error && <ErrorState message={error} />}

      {/* SOC alert tiles */}
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map((t, i) => {
          const Icon = t.icon;
          return (
            <motion.div
              key={t.label}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.05, duration: 0.4 }}
              className="relative overflow-hidden rounded-xl border border-border bg-card/80 p-4 shadow-card backdrop-blur-sm"
            >
              <div className="flex items-start justify-between">
                <div className={cn("grid h-9 w-9 place-items-center rounded-lg ring-1", toneStyles[t.tone])}>
                  <Icon className="h-4 w-4" />
                </div>
              </div>
              <p className="mt-3 text-3xl font-bold tabular-nums text-slate-50">
                {loading ? "—" : t.value}
              </p>
              <p className="mt-0.5 text-xs font-medium text-slate-200">{t.label}</p>
              <p className="mt-0.5 text-[11px] text-muted">{t.hint}</p>
            </motion.div>
          );
        })}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Main column */}
        <div className="space-y-4 lg:col-span-2">
          {/* Новые угрозы за 24 часа */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <AlertOctagon className="h-4 w-4 text-warning" /> Новые угрозы за 24 часа
              </CardTitle>
              <p className="text-xs text-muted">Недавно обнаруженные и формирующиеся схемы</p>
            </CardHeader>
            <CardContent className="space-y-2">
              {loading ? (
                Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
              ) : fresh24h.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted">{UI.common.noData}</p>
              ) : (
                fresh24h.map((c, i) => (
                  <motion.div
                    key={c.id}
                    initial={{ opacity: 0, x: -10 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: i * 0.04 }}
                  >
                    <Link
                      href={`/campaigns/${c.id}`}
                      className="block rounded-lg border border-warning/20 bg-warning/5 p-3 transition-colors hover:border-warning/40"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-2 font-medium text-slate-100">
                          <span className="rounded bg-warning/15 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-warning">
                            NEW
                          </span>
                          {c.name}
                        </span>
                        <RiskPill score={c.risk} />
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-muted">{c.explanation}</p>
                      <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-muted">
                        <span>{cat(c.category)}</span>
                        {typeof c.reach === "number" && <span>{compactNumber(c.reach)} {UI.common.reach}</span>}
                        {c.first_seen && <span>{relativeTime(c.first_seen)}</span>}
                      </div>
                    </Link>
                  </motion.div>
                ))
              )}
            </CardContent>
          </Card>

          {/* Emerging scams */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Radar className="h-4 w-4 text-accent" /> Формирующиеся схемы
              </CardTitle>
              <p className="text-xs text-muted">Динамика категорий относительно прошлого периода с ИИ-сводками</p>
            </CardHeader>
            <CardContent className="space-y-3">
              {loading
                ? Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-24 w-full" />)
                : data?.emerging_scams.map((s, i) => (
                    <motion.div
                      key={s.category}
                      initial={{ opacity: 0, x: -10 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: i * 0.05 }}
                      className="rounded-lg border border-border bg-surface/40 p-4"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-slate-100">{cat(s.category)}</span>
                        <span
                          className={cn(
                            "flex items-center gap-1 text-sm font-semibold",
                            s.growth_pct >= 0 ? "text-danger" : "text-success"
                          )}
                        >
                          <TrendingUp className="h-4 w-4" />
                          {s.growth_pct >= 0 ? "+" : ""}
                          {s.growth_pct}%
                        </span>
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-slate-400">{s.summary}</p>
                      <div className="mt-2 flex gap-3 text-[11px] text-muted">
                        <span>За период: {s.recent}</span>
                        <span>Ранее: {s.prior}</span>
                      </div>
                    </motion.div>
                  ))}
            </CardContent>
          </Card>

          {/* New campaigns */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-accent" /> Новые кампании
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {loading
                ? Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
                : data?.new_campaigns.map((c) => (
                    <Link
                      key={c.id}
                      href={`/campaigns/${c.id}`}
                      className="block rounded-lg border border-border bg-surface/40 p-3 hover:border-accent/30"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-slate-100">{c.name}</span>
                        <RiskPill score={c.risk} />
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-muted">{c.explanation}</p>
                    </Link>
                  ))}
            </CardContent>
          </Card>
        </div>

        {/* Sidebar */}
        <div className="space-y-4">
          {/* Самые быстрорастущие схемы */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Flame className="h-4 w-4 text-danger" /> Самые быстрорастущие схемы
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {loading
                ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-14 w-full" />)
                : data?.rapidly_growing.map((t, i) => (
                    <Link
                      key={t.id}
                      href={`/campaigns/${t.id}`}
                      className="flex items-center gap-3 rounded-lg border border-border bg-surface/40 p-2.5 hover:border-danger/30"
                    >
                      <span className="grid h-7 w-7 place-items-center rounded-md bg-danger/15 text-xs font-bold text-danger">
                        {i + 1}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-medium text-slate-200">{t.name}</p>
                        <p className="text-[11px] text-muted">
                          {cat(t.category)} · {compactNumber(t.reach)} {UI.common.reach}
                        </p>
                      </div>
                      <RiskPill score={t.risk} />
                    </Link>
                  ))}
            </CardContent>
          </Card>

          {/* Связанная разведка — детальный разбор на профильных страницах */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Radar className="h-4 w-4 text-accent" /> Связанная разведка
              </CardTitle>
              <p className="text-xs text-muted">Детальный разбор актёров и сетей</p>
            </CardHeader>
            <CardContent className="space-y-2">
              {[
                { href: "/accounts", label: "Подозрительные аккаунты", icon: Users },
                { href: "/entities", label: "Telegram-каналы и IOC", icon: Send },
                { href: "/campaigns", label: "Все мошеннические сети", icon: Network },
              ].map((l) => {
                const Icon = l.icon;
                return (
                  <Link
                    key={l.href}
                    href={l.href}
                    className="flex items-center gap-3 rounded-lg border border-border bg-surface/40 p-2.5 text-sm text-slate-200 transition-colors hover:border-accent/30 hover:text-slate-100"
                  >
                    <Icon className="h-4 w-4 text-muted" />
                    <span className="flex-1">{l.label}</span>
                    <ArrowRight className="h-4 w-4 text-muted" />
                  </Link>
                );
              })}
            </CardContent>
          </Card>

          {/* Trending keywords */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Hash className="h-4 w-4 text-accent" /> Популярные ключевые слова
              </CardTitle>
            </CardHeader>
            <CardContent>
              {loading ? (
                <Skeleton className="h-40 w-full" />
              ) : (
                <div className="flex flex-wrap gap-2">
                  {data?.trending_keywords.map((k) => {
                    const size = Math.min(1.4, 0.8 + k.count / 18);
                    return (
                      <span
                        key={k.keyword}
                        className="rounded-md border border-border bg-surface px-2 py-1 text-slate-300"
                        style={{ fontSize: `${size}rem`, opacity: 0.6 + size / 3 }}
                      >
                        {k.keyword}
                      </span>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
