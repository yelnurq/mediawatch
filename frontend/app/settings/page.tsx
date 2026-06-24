"use client";

import { useState } from "react";
import Link from "next/link";
import { Database, Server, Share2, Cpu, CheckCircle2, XCircle, SlidersHorizontal, Filter, ArrowRight } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import { cn } from "@/lib/utils";

const OVERALL_RU: Record<string, string> = {
  operational: "В работе",
  degraded: "Снижена производительность",
  down: "Недоступно",
};

const SERVICE_META: Record<string, { label: string; icon: React.ComponentType<{ className?: string }> }> = {
  postgres: { label: "PostgreSQL", icon: Database },
  redis: { label: "Redis", icon: Server },
  neo4j: { label: "Neo4j", icon: Share2 },
  celery_broker: { label: "Celery Broker", icon: Cpu },
};

export default function SettingsPage() {
  const { data: health, loading: hl, error: he, reload: reloadHealth } = useApi<any>("/system/health");
  const { data: config, loading: cl, reload: reloadConfig } = useApi<any>("/system/config");
  const [busy, setBusy] = useState(false);

  async function toggleAuto() {
    setBusy(true);
    try {
      await apiPost("/system/config", { autocollect_enabled: !config.autocollect_enabled });
      reloadConfig();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader title="Система и настройки" subtitle="Состояние инфраструктуры и конфигурация платформы">
        <button
          onClick={() => {
            reloadHealth();
            reloadConfig();
          }}
          className="rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-slate-300 hover:text-slate-100"
        >
          Обновить
        </button>
      </PageHeader>

      {he && <ErrorState message={he} />}

      {/* Service health */}
      <Card className="mb-4">
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Состояние сервисов</CardTitle>
          {health && (
            <Badge variant={health.overall === "operational" ? "low" : "high"}>
              {OVERALL_RU[health.overall] || health.overall}
            </Badge>
          )}
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {hl || !health
              ? Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
              : Object.entries(health.services).map(([key, s]: [string, any]) => {
                  const meta = SERVICE_META[key] || { label: key, icon: Server };
                  const Icon = meta.icon;
                  const up = s.status === "up";
                  return (
                    <div key={key} className="rounded-lg border border-border bg-surface/40 p-3">
                      <div className="flex items-center justify-between">
                        <Icon className="h-4 w-4 text-muted" />
                        {up ? (
                          <CheckCircle2 className="h-4 w-4 text-success" />
                        ) : (
                          <XCircle className="h-4 w-4 text-danger" />
                        )}
                      </div>
                      <p className="mt-2 text-sm font-medium text-slate-100">{meta.label}</p>
                      <p className={cn("text-[11px]", up ? "text-success" : "text-danger")}>
                        {up ? `В работе · ${s.latency_ms} мс` : "Недоступен"}
                      </p>
                    </div>
                  );
                })}
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Collection config */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <SlidersHorizontal className="h-4 w-4 text-accent" /> Сбор данных
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {cl || !config ? (
              <Skeleton className="h-24 w-full" />
            ) : (
              <>
                <div className="flex items-center justify-between rounded-lg border border-border bg-surface/40 px-3 py-2.5">
                  <div>
                    <p className="text-sm text-slate-200">Автономный сбор</p>
                    <p className="text-[11px] text-muted">
                      Celery beat каждые {config.autocollect_interval_seconds} с · лимит{" "}
                      {config.autocollect_video_cap} видео
                    </p>
                  </div>
                  <button
                    onClick={toggleAuto}
                    disabled={busy}
                    className={cn(
                      "relative h-6 w-11 rounded-full transition-colors",
                      config.autocollect_enabled ? "bg-success" : "bg-border"
                    )}
                  >
                    <span
                      className={cn(
                        "absolute top-0.5 h-5 w-5 rounded-full bg-white transition-transform",
                        config.autocollect_enabled ? "translate-x-5" : "translate-x-0.5"
                      )}
                    />
                  </button>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        {/* Risk engine — configured on the Rules page */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Filter className="h-4 w-4 text-accent" /> Риск-движок
            </CardTitle>
            <p className="text-xs text-muted">Веса каналов и пороги серьёзности</p>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm leading-relaxed text-slate-400">
              Веса каждого канала и пороги уровней риска настраиваются на странице
              «Правила и веса», где их можно редактировать и сохранять.
            </p>
            <Link
              href="/rules"
              className="inline-flex items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-sm font-medium text-accent transition-colors hover:bg-accent/15"
            >
              Перейти к настройке весов
              <ArrowRight className="h-4 w-4" />
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
