"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { Radio, Play, Pause, Activity, Zap, Loader2 } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { StatPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { compactNumber, relativeTime, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Source, ActivityItem } from "@/lib/types";

const PLATFORM_DOT: Record<string, string> = {
  TikTok: "#22d3ee",
  Instagram: "#ec4899",
  YouTube: "#ef4444",
  Telegram: "#38bdf8",
  Facebook: "#3b82f6",
};

export default function CollectionPage() {
  const { data, loading, error, reload } = useApi<{ items: Source[]; autocollect: any }>("/sources");
  const { data: activity, reload: reloadActivity } = useApi<{ items: ActivityItem[] }>("/activity?limit=30");
  const [running, setRunning] = useState(false);
  const [justAdded, setJustAdded] = useState<string[]>([]);

  // Live refresh — surfaces autonomous beat collection without a page reload.
  useEffect(() => {
    const t = setInterval(() => {
      reload();
      reloadActivity();
    }, 8000);
    return () => clearInterval(t);
  }, [reload, reloadActivity]);

  async function runNow() {
    setRunning(true);
    try {
      const res = await apiPost<{ created: string[] }>("/ingest/run?count=3", {});
      setJustAdded(res.created || []);
      reload();
      reloadActivity();
    } finally {
      setRunning(false);
    }
  }

  async function toggle(id: string) {
    await apiPost(`/sources/${id}/toggle`, {});
    reload();
  }

  // Только платформенные краулеры. Служебные источники ручного ввода/загрузки
  // (Manual/Upload) — не коллекторы и здесь не показываются.
  const collectors = (data?.items || []).filter(
    (s) => s.platform !== "Manual" && s.platform !== "Upload"
  );
  const totalCollected = collectors.reduce((a, s) => a + s.collected, 0);
  const totalFlagged = collectors.reduce((a, s) => a + s.flagged, 0);
  const activeCount = collectors.filter((s) => s.status === "active").length;

  return (
    <div>
      <PageHeader
        title="Непрерывный сбор данных"
        subtitle="Коллекторы в режиме 24/7 собирают видео из Instagram, TikTok, YouTube и Telegram"
      >
        <Button onClick={runNow} disabled={running}>
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}
          {running ? "Сбор данных…" : "Запустить сбор сейчас"}
        </Button>
      </PageHeader>

      {error && <ErrorState message={error} />}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatPill label="Активные коллекторы" value={`${activeCount}/${collectors.length}`} />
        <StatPill label="Собрано видео" value={compactNumber(totalCollected)} />
        <StatPill label="Помечено" value={compactNumber(totalFlagged)} />
        <StatPill
          label="Автосбор"
          value={data?.autocollect?.enabled ? `каждые ${data.autocollect.interval_seconds} с` : "выкл."}
        />
      </div>

      {justAdded.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          className="mt-4 flex flex-wrap items-center gap-2 rounded-lg border border-success/30 bg-success/5 p-3 text-xs"
        >
          <Zap className="h-4 w-4 text-success" />
          <span className="text-slate-200">Собрано новых дел: {justAdded.length}</span>
          {justAdded.map((id) => (
            <Link key={id} href={`/cases/${id}`} className="font-mono text-success hover:underline">
              {id}
            </Link>
          ))}
        </motion.div>
      )}

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Collectors */}
        <div className="space-y-3 lg:col-span-2">
          <h2 className="text-sm font-semibold text-slate-200">Коллекторы</h2>
          {loading
            ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
            : collectors.map((s, i) => (
                <motion.div
                  key={s.id}
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: i * 0.04 }}
                >
                  <Card className="p-4">
                    <div className="flex items-center gap-3">
                      <div className="relative grid h-10 w-10 place-items-center rounded-lg bg-surface ring-1 ring-border">
                        <Radio className="h-5 w-5" style={{ color: PLATFORM_DOT[s.platform] || "#38bdf8" }} />
                        {s.status === "active" && (
                          <span className="absolute -right-0.5 -top-0.5 flex h-2.5 w-2.5">
                            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-success opacity-75" />
                            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-success" />
                          </span>
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <p className="truncate text-sm font-medium text-slate-100">{s.name}</p>
                          <Badge variant="outline">{s.platform}</Badge>
                          <Badge variant={s.status === "active" ? "low" : "default"}>
                            {s.status === "active" ? "активен" : "пауза"}
                          </Badge>
                        </div>
                        <p className="mt-0.5 text-[11px] text-muted">
                          {s.handle} · собрано {compactNumber(s.collected)} · помечено {s.flagged} ·
                          последний запуск {relativeTime(s.last_run)}
                        </p>
                      </div>
                      <button
                        onClick={() => toggle(s.id)}
                        className={cn(
                          "grid h-8 w-8 place-items-center rounded-lg border border-border transition-colors",
                          s.status === "active"
                            ? "text-warning hover:bg-warning/10"
                            : "text-success hover:bg-success/10"
                        )}
                        title={s.status === "active" ? "Пауза" : "Возобновить"}
                      >
                        {s.status === "active" ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                      </button>
                    </div>
                  </Card>
                </motion.div>
              ))}
        </div>

        {/* Live activity */}
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-accent" /> Активность в реальном времени
            </CardTitle>
            <span className="flex items-center gap-1 text-[10px] uppercase tracking-widest text-success">
              <span className="h-1.5 w-1.5 rounded-full bg-success" /> онлайн
            </span>
          </CardHeader>
          <CardContent>
            <div className="relative space-y-3 border-l border-border pl-4">
              {(activity?.items || []).map((e) => (
                <div key={e.id} className="relative">
                  <span
                    className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-2 ring-bg"
                    style={{
                      background:
                        e.kind === "ingest" ? "#38bdf8" : e.kind === "review" ? "#a855f7" : "#64748b",
                    }}
                  />
                  <p className="text-[11px] leading-snug text-slate-300">{e.message}</p>
                  <p className="text-[10px] text-muted">
                    {e.actor} · {formatDateTime(e.created_at)}
                    {e.case_id && (
                      <>
                        {" · "}
                        <Link href={`/cases/${e.case_id}`} className="text-accent hover:underline">
                          {e.case_id}
                        </Link>
                      </>
                    )}
                  </p>
                </div>
              ))}
              {!activity?.items?.length && (
                <p className="py-6 text-center text-xs text-muted">Активность пока отсутствует</p>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
