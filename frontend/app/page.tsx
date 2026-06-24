"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowUpRight, AlertOctagon } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CardSkeleton, Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { KpiCard, CaseListItem, RiskPill } from "@/components/widgets";
import {
  ThreatTrendChart,
  CategoryBarChart,
  RiskDonut,
  ActivityBars,
} from "@/components/charts";
import { compactNumber } from "@/lib/format";
import { PageHeader } from "@/components/page-header";
import { LiveTicker } from "@/components/live-ticker";
import { cat, sev } from "@/lib/i18n";

const KPI_LABELS_RU: Record<string, string> = {
  videos: "Проанализировано видео",
  high_risk: "Кейсы высокого риска",
  critical: "Критические кейсы",
  active: "Активные расследования",
  networks: "Мошеннические сети",
  accounts: "Подозрительные аккаунты",
  entities: "Извлечённые сущности",
  reach: "Охват аудитории",
};

interface DashboardData {
  kpis: any[];
  charts: {
    threat_trend: any[];
    fraud_categories: any[];
    risk_distribution: any[];
    daily_activity: any[];
  };
  widgets: {
    critical_alerts: any[];
    recent_cases: any[];
    emerging_threats: any[];
    top_risk_accounts: any[];
  };
}

export default function DashboardPage() {
  const { data, loading, error } = useApi<DashboardData>("/dashboard");

  return (
    <div>
      <PageHeader
        title="Командный центр"
        subtitle="Оперативная разведка финансовых преступлений по всем отслеживаемым платформам"
      >
        <span className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-muted">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-success" />
          Синхронизация: в реальном времени
        </span>
      </PageHeader>

      {/* Живая лента угроз (SSE) */}
      <LiveTicker />

      {/* Глобальная сводка угроз */}
      {!loading && data && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-danger/25 bg-gradient-to-r from-danger/10 via-card/80 to-card/80 px-4 py-2.5 text-xs shadow-card backdrop-blur-sm"
        >
          <span className="inline-flex items-center gap-2 font-semibold text-danger">
            <AlertOctagon className="h-4 w-4" />
            Уровень угрозы: ПОВЫШЕННЫЙ
          </span>
          <span className="text-muted">
            Критических оповещений:{" "}
            <span className="font-semibold text-slate-200">
              {data.widgets.critical_alerts.length}
            </span>
          </span>
          <span className="text-muted">
            Активных сетей:{" "}
            <span className="font-semibold text-slate-200">
              {data.widgets.emerging_threats.length}
            </span>
          </span>
          <span className="ml-auto text-[11px] text-muted">
            Обновлено в реальном времени
          </span>
        </motion.div>
      )}

      {error && <ErrorState message={error} />}

      {/* KPIs */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        {loading || !data
          ? Array.from({ length: 8 }).map((_, i) => <CardSkeleton key={i} />)
          : data.kpis.map((k, i) => (
              <KpiCard
                key={k.key}
                kpi={{ ...k, label: KPI_LABELS_RU[k.key] || k.label }}
                index={i}
              />
            ))}
      </div>

      {/* Charts */}
      <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Динамика угроз</CardTitle>
            <p className="text-xs text-muted">
              Дневной объём кейсов в сравнении с классификацией высокого риска
            </p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <ThreatTrendChart data={data.charts.threat_trend} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Распределение риска</CardTitle>
            <p className="text-xs text-muted">Кейсы по уровням серьёзности</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <>
                <RiskDonut data={data.charts.risk_distribution} />
                <div className="mt-2 grid grid-cols-2 gap-1.5">
                  {data.charts.risk_distribution.map((b: any, i: number) => (
                    <div key={i} className="flex items-center gap-1.5 text-[11px] text-muted">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ background: ["#ef4444", "#f59e0b", "#38bdf8", "#10b981"][i] }}
                      />
                      {sev(String(b.band).split(" ")[0].toLowerCase())} · {b.count}
                    </div>
                  ))}
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Категории мошенничества</CardTitle>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <CategoryBarChart data={data.charts.fraud_categories} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Дневная активность</CardTitle>
            <p className="text-xs text-muted">Загруженные и проанализированные видео</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <ActivityBars data={data.charts.daily_activity} />
            )}
          </CardContent>
        </Card>
      </div>

      {/* Widgets */}
      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-4">
        <Card className="xl:col-span-1">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-1.5">
              <AlertOctagon className="h-4 w-4 text-danger" /> Критические оповещения
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading || !data ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)
            ) : data.widgets.critical_alerts.length ? (
              data.widgets.critical_alerts.map((c: any) => (
                <Link
                  key={c.id}
                  href={`/cases/${c.id}`}
                  className="block rounded-lg border border-danger/20 bg-danger/5 p-2.5 transition-colors hover:border-danger/40"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-danger">{c.id}</span>
                    <RiskPill score={c.risk_score} />
                  </div>
                  <p className="mt-1 truncate text-xs text-slate-300">{c.title}</p>
                </Link>
              ))
            ) : (
              <p className="py-6 text-center text-xs text-muted">Критических оповещений нет</p>
            )}
          </CardContent>
        </Card>

        <Card className="xl:col-span-1">
          <CardHeader>
            <CardTitle>Недавние кейсы</CardTitle>
          </CardHeader>
          <CardContent className="space-y-0.5">
            {loading || !data
              ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)
              : data.widgets.recent_cases.map((c: any) => <CaseListItem key={c.id} c={c} />)}
          </CardContent>
        </Card>

        <Card className="xl:col-span-1">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Растущие угрозы</CardTitle>
            <Link href="/threats" className="text-[11px] text-accent hover:underline">
              Смотреть
            </Link>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading || !data
              ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)
              : data.widgets.emerging_threats.map((t: any) => (
                  <Link
                    key={t.id}
                    href={`/campaigns/${t.id}`}
                    className="block rounded-lg border border-border bg-surface/50 p-2.5 hover:border-accent/30"
                  >
                    <div className="flex items-center justify-between">
                      <span className="truncate text-xs font-medium text-slate-200">{t.name}</span>
                      <RiskPill score={t.risk} />
                    </div>
                    <p className="mt-0.5 text-[11px] text-muted">
                      {cat(t.category)} · охват {compactNumber(t.reach)}
                    </p>
                  </Link>
                ))}
          </CardContent>
        </Card>

        <Card className="xl:col-span-1">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Топ аккаунтов по риску</CardTitle>
            <Link href="/accounts" className="text-[11px] text-accent hover:underline">
              Смотреть
            </Link>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading || !data
              ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)
              : data.widgets.top_risk_accounts.map((a: any) => (
                  <Link
                    key={a.id}
                    href={`/accounts/${a.id}`}
                    className="flex items-center gap-2.5 rounded-lg border border-transparent px-2 py-2 hover:border-border hover:bg-surface"
                  >
                    <div className="grid h-7 w-7 place-items-center rounded-full bg-accent/15 text-[10px] font-semibold uppercase text-accent">
                      {a.username.slice(0, 2)}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium text-slate-200">@{a.username}</p>
                      <p className="text-[11px] text-muted">
                        {a.platform} · {compactNumber(a.followers)} подписчиков
                      </p>
                    </div>
                    <RiskPill score={a.avg_risk} />
                  </Link>
                ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
