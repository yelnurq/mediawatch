"use client";

import { motion } from "framer-motion";
import { Fingerprint, Mic, ScanText, Eye, Database, Share2 } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { CardSkeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import type { Pattern } from "@/lib/types";
import { cat, sev } from "@/lib/i18n";

const CHANNEL_LABEL: Record<string, string> = {
  speech: "Речь",
  ocr: "Распознавание текста",
  visual: "Видеоряд",
  metadata: "Метаданные",
  network: "Сеть",
};

const CHANNEL_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  speech: Mic,
  ocr: ScanText,
  visual: Eye,
  metadata: Database,
  network: Share2,
};

export default function PatternsPage() {
  const { data, loading, error } = useApi<{ items: Pattern[]; total_cases: number }>("/patterns");

  return (
    <div>
      <PageHeader
        title="Паттерны обнаружения"
        subtitle="Поведенческие и лингвистические индикаторы, которые сопоставляет движок — с актуальным покрытием"
      >
        {data && <Badge variant="outline">{data.items.length} паттернов</Badge>}
      </PageHeader>

      {error && <ErrorState message={error} />}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {loading
          ? Array.from({ length: 6 }).map((_, i) => <CardSkeleton key={i} />)
          : data?.items.map((p, i) => {
              const Icon = CHANNEL_ICON[p.channel] || Fingerprint;
              return (
                <motion.div
                  key={p.id}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.04 }}
                >
                  <Card className="h-full">
                    <CardContent className="pt-5">
                      <div className="flex items-start justify-between">
                        <div className="grid h-9 w-9 place-items-center rounded-lg bg-surface ring-1 ring-border">
                          <Icon className="h-4 w-4 text-accent" />
                        </div>
                        <Badge
                          variant={
                            (["critical", "high", "medium", "low"].includes(p.severity)
                              ? p.severity
                              : "default") as "critical" | "high" | "medium" | "low" | "default"
                          }
                        >
                          {sev(p.severity)}
                        </Badge>
                      </div>
                      <h3 className="mt-3 text-sm font-semibold text-slate-100">{p.name}</h3>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <Badge variant="outline">{cat(p.category)}</Badge>
                        <Badge variant="default">
                          {CHANNEL_LABEL[p.channel] || p.channel}
                        </Badge>
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-muted">{p.description}</p>

                      <div className="mt-3 flex flex-wrap gap-1">
                        {p.phrases.slice(0, 5).map((ph) => (
                          <span
                            key={ph}
                            className="rounded border border-border bg-bg/60 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                          >
                            {ph}
                          </span>
                        ))}
                      </div>

                      <div className="mt-4 border-t border-border pt-3">
                        <div className="mb-1 flex items-center justify-between text-[11px]">
                          <span className="text-muted">Покрытие кейсов</span>
                          <span className="font-semibold text-slate-200">
                            {p.matches} кейсов · {p.coverage_pct}%
                          </span>
                        </div>
                        <div className="h-1.5 overflow-hidden rounded-full bg-surface">
                          <motion.div
                            className="h-full rounded-full bg-accent"
                            initial={{ width: 0 }}
                            animate={{ width: `${Math.min(100, p.coverage_pct)}%` }}
                            transition={{ duration: 0.7 }}
                          />
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                </motion.div>
              );
            })}
      </div>
    </div>
  );
}
