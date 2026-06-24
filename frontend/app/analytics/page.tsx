"use client";

import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskRadar } from "@/components/charts";
import { StatPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { cat, sev, verdict } from "@/lib/i18n";

const AXIS = { stroke: "#475569", fontSize: 11 };
const VERDICT_COLORS: Record<string, string> = {
  unreviewed: "#64748b",
  confirmed: "#10b981",
  escalated: "#f59e0b",
  dismissed: "#475569",
};
const SEV_COLORS: Record<string, string> = {
  critical: "#ef4444",
  high: "#f59e0b",
  medium: "#38bdf8",
  low: "#10b981",
};
const CAT_COLORS = ["#ef4444", "#f59e0b", "#38bdf8", "#a855f7", "#10b981"];

function TipBox({ active, payload, label, labelFormatter }: any) {
  if (!active || !payload?.length) return null;
  const shown = labelFormatter && label !== undefined ? labelFormatter(label) : label;
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-card">
      {shown !== undefined && <p className="mb-1 font-medium text-slate-200">{shown}</p>}
      {payload.map((p: any, i: number) => (
        <p key={i} className="text-slate-400">
          {p.name}: <span className="font-semibold text-slate-200">{p.value}</span>
        </p>
      ))}
    </div>
  );
}

export default function AnalyticsPage() {
  const { data, loading, error } = useApi<any>("/analytics");

  if (error) return <ErrorState message={error} />;

  return (
    <div>
      <PageHeader
        title="Аналитика обнаружения"
        subtitle="Вклад сигналов модели, воронка триажа и пропускная способность сбора"
      />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {loading || !data ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-16 w-full" />)
        ) : (
          <>
            <StatPill label="Средний риск" value={data.kpis.avg_risk} />
            <StatPill label="Средняя уверенность" value={`${data.kpis.avg_confidence}%`} />
            <StatPill label="Доля проверенных" value={`${data.kpis.review_rate}%`} />
            <StatPill label="События сбора" value={data.kpis.ingest_events} />
          </>
        )}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Средний вклад каналов</CardTitle>
            <p className="text-xs text-muted">Средний сигнал риска по каждому каналу обнаружения</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? <Skeleton className="h-[240px] w-full" /> : <RiskRadar data={data.channel_avg} />}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Воронка триажа</CardTitle>
            <p className="text-xs text-muted">От сбора до эскалации</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={data.verdict_funnel} layout="vertical" margin={{ left: 16, right: 16 }}>
                  <XAxis type="number" tick={AXIS} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="stage" tick={{ ...AXIS, fontSize: 10 }} width={70} axisLine={false} tickLine={false} />
                  <Tooltip content={<TipBox />} cursor={{ fill: "rgba(148,163,184,0.06)" }} />
                  <Bar dataKey="count" name="Дела" radius={[0, 6, 6, 0]} fill="#38bdf8" />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Вердикты аналитика</CardTitle>
            <p className="text-xs text-muted">Итоги проверки</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[240px] w-full" />
            ) : (
              <>
                <ResponsiveContainer width="100%" height={200}>
                  <PieChart>
                    <Tooltip content={<TipBox />} />
                    <Pie data={data.verdict_breakdown} dataKey="count" nameKey="verdict" innerRadius={50} outerRadius={84} paddingAngle={3} stroke="none">
                      {data.verdict_breakdown.map((v: any, i: number) => (
                        <Cell key={i} fill={VERDICT_COLORS[v.verdict] || "#64748b"} />
                      ))}
                    </Pie>
                  </PieChart>
                </ResponsiveContainer>
                <div className="flex flex-wrap justify-center gap-2">
                  {data.verdict_breakdown.map((v: any) => (
                    <span key={v.verdict} className="flex items-center gap-1 text-[11px] text-muted">
                      <span className="h-2 w-2 rounded-full" style={{ background: VERDICT_COLORS[v.verdict] }} />
                      {verdict(v.verdict)} · {v.count}
                    </span>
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
            <CardTitle>Категория × Серьёзность</CardTitle>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[260px] w-full" />
            ) : (
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={data.category_severity} margin={{ top: 8, left: -18, bottom: 0 }}>
                  <XAxis dataKey="category" tickFormatter={(v) => cat(v)} tick={{ ...AXIS, fontSize: 9 }} axisLine={false} tickLine={false} interval={0} angle={-12} textAnchor="end" height={50} />
                  <YAxis tick={AXIS} axisLine={false} tickLine={false} width={32} />
                  <Tooltip content={<TipBox />} labelFormatter={(v) => cat(v)} cursor={{ fill: "rgba(148,163,184,0.06)" }} />
                  {["critical", "high", "medium", "low"].map((s) => (
                    <Bar key={s} dataKey={s} stackId="a" fill={SEV_COLORS[s]} name={sev(s)} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Риск vs Уверенность</CardTitle>
            <p className="text-xs text-muted">Каждая точка — отдельное дело</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="h-[260px] w-full" />
            ) : (
              <ResponsiveContainer width="100%" height={260}>
                <ScatterChart margin={{ top: 8, left: -18, bottom: 0 }}>
                  <XAxis type="number" dataKey="risk" name="Риск" domain={[0, 100]} tick={AXIS} axisLine={false} tickLine={false} />
                  <YAxis type="number" dataKey="confidence" name="Уверенность" domain={[0, 100]} tick={AXIS} axisLine={false} tickLine={false} width={32} />
                  <ZAxis range={[40, 40]} />
                  <Tooltip content={<TipBox />} cursor={{ strokeDasharray: "3 3" }} />
                  <Scatter data={data.scatter} fill="#38bdf8" fillOpacity={0.6} />
                </ScatterChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="mt-4">
        <CardHeader>
          <CardTitle>Пропускная способность источников</CardTitle>
        </CardHeader>
        <CardContent>
          {loading || !data ? (
            <Skeleton className="h-[240px] w-full" />
          ) : (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={data.source_throughput} margin={{ top: 8, left: -18, bottom: 0 }}>
                <XAxis dataKey="platform" tick={AXIS} axisLine={false} tickLine={false} />
                <YAxis tick={AXIS} axisLine={false} tickLine={false} width={32} />
                <Tooltip content={<TipBox />} cursor={{ fill: "rgba(148,163,184,0.06)" }} />
                <Bar dataKey="collected" name="Собрано" radius={[4, 4, 0, 0]}>
                  {data.source_throughput.map((_: any, i: number) => (
                    <Cell key={i} fill={CAT_COLORS[i % CAT_COLORS.length]} />
                  ))}
                </Bar>
                <Bar dataKey="flagged" name="Отмечено" radius={[4, 4, 0, 0]} fill="#ef4444" />
              </BarChart>
            </ResponsiveContainer>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
