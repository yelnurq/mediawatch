"use client";

import { useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  GraduationCap,
  Gauge,
  HelpCircle,
  Play,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  ArrowRight,
} from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { cat } from "@/lib/i18n";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardSkeleton, Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { RiskPill, StatPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";

// ---------------------------------------------------------------------------
// Типы ответов бэкенда
// ---------------------------------------------------------------------------
interface QueueItem {
  case_id: string;
  title: string;
  risk_score: number;
  category: string;
  uncertainty: number;
  analyst_verdict: string;
  mode: string;
}
interface QueueResponse {
  status: string;
  mode: string;
  count: number;
  items: QueueItem[];
}

interface Calibration {
  status: string;
  precision: number;
  accuracy: number;
  reviewed: number;
  confirmed: number;
  dismissed: number;
  confirmed_high?: number;
  dismissed_high?: number;
  confirmed_low?: number;
  avg_risk_confirmed: number;
  avg_risk_dismissed: number;
  high_threshold?: number;
  note: string;
}

interface TrainResult {
  status: string;
  reason?: string;
  backend?: string;
  model_version?: string;
  samples?: number;
  positives?: number;
  features?: number;
  test_accuracy?: number;
  train_accuracy?: number;
  auc?: number | null;
  mode?: string;
}

const TRAIN_STATUS_RU: Record<string, string> = {
  trained: "Модель обучена",
  disabled: "Обучение недоступно",
  insufficient_data: "Недостаточно данных",
  single_class: "Один класс меток",
  error: "Ошибка обучения",
};

function uncertaintyColor(u: number): string {
  if (u >= 0.66) return "#ef4444";
  if (u >= 0.33) return "#f59e0b";
  return "#38bdf8";
}

// ---------------------------------------------------------------------------
// Полоса неопределённости
// ---------------------------------------------------------------------------
function UncertaintyBar({ value, index }: { value: number; index: number }) {
  const pct = Math.round(value * 100);
  const color = uncertaintyColor(value);
  return (
    <div className="w-full">
      <div className="mb-1 flex items-center justify-between text-[11px]">
        <span className="text-muted">Неопределённость модели</span>
        <span className="font-semibold tabular-nums" style={{ color }}>
          {pct}%
        </span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-surface">
        <motion.div
          className="h-full rounded-full"
          style={{ background: color }}
          initial={{ width: 0 }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.6, delay: index * 0.03 }}
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Результат обучения
// ---------------------------------------------------------------------------
function TrainResultPanel({ result }: { result: TrainResult }) {
  const ok = result.status === "trained";
  const acc = result.test_accuracy ?? result.train_accuracy;
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      className="mt-3 rounded-lg border border-border bg-surface/60 p-3"
    >
      <div className="flex items-center gap-2">
        {ok ? (
          <CheckCircle2 className="h-4 w-4 text-success" />
        ) : (
          <AlertTriangle className="h-4 w-4 text-warning" />
        )}
        <span className="text-sm font-semibold text-slate-100">
          {TRAIN_STATUS_RU[result.status] || result.status}
        </span>
      </div>
      {result.reason && (
        <p className="mt-1.5 text-xs leading-relaxed text-muted">{result.reason}</p>
      )}
      {ok && (
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
          {acc !== undefined && (
            <StatPill label="Точность" value={`${Math.round(acc * 100)}%`} />
          )}
          {result.auc !== null && result.auc !== undefined && (
            <StatPill label="AUC" value={result.auc.toFixed(3)} />
          )}
          {result.samples !== undefined && (
            <StatPill label="Образцов" value={result.samples} />
          )}
          {result.positives !== undefined && (
            <StatPill label="Положительных" value={result.positives} />
          )}
          {result.features !== undefined && (
            <StatPill label="Признаков" value={result.features} />
          )}
          {result.backend && <StatPill label="Движок" value={result.backend} />}
        </div>
      )}
    </motion.div>
  );
}

// ---------------------------------------------------------------------------
// Калибровка
// ---------------------------------------------------------------------------
function CalibrationMetric({
  label,
  value,
  pct,
}: {
  label: string;
  value: string;
  pct: number;
}) {
  const clamped = Math.max(0, Math.min(100, pct));
  const color = clamped >= 80 ? "#10b981" : clamped >= 60 ? "#38bdf8" : "#f59e0b";
  return (
    <div className="rounded-lg border border-border bg-surface/60 p-4">
      <p className="text-[11px] uppercase tracking-wider text-muted">{label}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums text-slate-50">{value}</p>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-bg/60">
        <motion.div
          className="h-full rounded-full"
          style={{ background: color }}
          initial={{ width: 0 }}
          animate={{ width: `${clamped}%` }}
          transition={{ duration: 0.7 }}
        />
      </div>
    </div>
  );
}

function CalibrationPanel() {
  const { data, loading, error, reload } = useApi<Calibration>("/risk/calibration");

  if (loading) {
    return (
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {Array.from({ length: 4 }).map((_, i) => (
          <CardSkeleton key={i} />
        ))}
      </div>
    );
  }
  if (error) return <ErrorState message={error} />;
  if (!data) return null;

  const driftWarning =
    data.high_threshold !== undefined &&
    data.avg_risk_dismissed >= data.high_threshold &&
    data.dismissed > 0;

  return (
    <div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <CalibrationMetric
          label="Точность (precision)"
          value={`${Math.round(data.precision * 100)}%`}
          pct={data.precision * 100}
        />
        <CalibrationMetric
          label="Аккуратность (accuracy)"
          value={`${Math.round(data.accuracy * 100)}%`}
          pct={data.accuracy * 100}
        />
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <p className="text-[11px] uppercase tracking-wider text-muted">Проверено кейсов</p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-slate-50">{data.reviewed}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <span className="inline-flex items-center gap-1 rounded border border-success/30 bg-success/10 px-1.5 py-0.5 text-[11px] text-success">
              <CheckCircle2 className="h-3 w-3" />
              {data.confirmed} подтв.
            </span>
            <span className="inline-flex items-center gap-1 rounded border border-danger/30 bg-danger/10 px-1.5 py-0.5 text-[11px] text-danger">
              <XCircle className="h-3 w-3" />
              {data.dismissed} откл.
            </span>
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <p className="text-[11px] uppercase tracking-wider text-muted">Средний риск</p>
          <div className="mt-2 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs text-muted">Подтверждённые</span>
              <RiskPill score={data.avg_risk_confirmed} />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-xs text-muted">Отклонённые</span>
              <RiskPill score={data.avg_risk_dismissed} />
            </div>
          </div>
        </div>
      </div>

      {driftWarning && (
        <div className="mt-4 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/10 p-3">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <p className="text-xs leading-relaxed text-amber-200">
            Предупреждение о дрейфе: средний риск отклонённых кейсов высок (
            {data.avg_risk_dismissed}) — модель завышает оценки, рекомендуется переобучение и
            проверка порога.
          </p>
        </div>
      )}

      {data.note && (
        <p className="mt-4 text-xs leading-relaxed text-muted">{data.note}</p>
      )}

      <div className="mt-3">
        <Button variant="ghost" size="sm" onClick={reload}>
          Обновить калибровку
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Очередь активного обучения
// ---------------------------------------------------------------------------
function ActiveLearningQueue() {
  const { data, loading, error } = useApi<QueueResponse>("/learning/queue?limit=20");
  const [training, setTraining] = useState(false);
  const [trainResult, setTrainResult] = useState<TrainResult | null>(null);
  const [trainError, setTrainError] = useState<string | null>(null);

  async function handleTrain() {
    setTraining(true);
    setTrainError(null);
    setTrainResult(null);
    try {
      const res = await apiPost<TrainResult>("/risk/train", {});
      setTrainResult(res);
    } catch (e) {
      setTrainError(e instanceof Error ? e.message : "Не удалось запустить обучение");
    } finally {
      setTraining(false);
    }
  }

  return (
    <Card>
      <CardContent className="pt-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Очередь активного обучения</h2>
            <p className="mt-0.5 text-xs text-muted">
              Кейсы с наибольшей неопределённостью модели — их разметка даст максимальный прирост
              качества
            </p>
          </div>
          <Button onClick={handleTrain} disabled={training} variant="default" size="sm">
            <Play className="h-3.5 w-3.5" />
            {training ? "Обучение…" : "Обучить модель"}
          </Button>
        </div>

        {trainError && (
          <div className="mt-3">
            <ErrorState message={trainError} />
          </div>
        )}
        {trainResult && <TrainResultPanel result={trainResult} />}

        <div className="mt-4">
          {loading ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full rounded-lg" />
              ))}
            </div>
          ) : error ? (
            <ErrorState message={error} />
          ) : !data || data.items.length === 0 ? (
            <EmptyState
              title="Очередь пуста"
              description="Нет непросмотренных кейсов с высокой неопределённостью. Модель уверена в текущих оценках."
            />
          ) : (
            <div className="space-y-2">
              {data.items.map((item, i) => (
                <motion.div
                  key={item.case_id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.03 }}
                >
                  <Link
                    href={`/cases/${item.case_id}`}
                    className="group flex items-center gap-3 rounded-lg border border-border bg-surface/40 px-3 py-3 transition-colors hover:border-accent/40 hover:bg-surface"
                  >
                    <RiskPill score={item.risk_score} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-200">
                        {item.title || item.case_id}
                      </p>
                      <div className="mt-1.5">
                        <UncertaintyBar value={item.uncertainty} index={i} />
                      </div>
                    </div>
                    <div className="hidden shrink-0 flex-col items-end gap-1 sm:flex">
                      {item.category && (
                        <Badge variant="outline">{cat(item.category)}</Badge>
                      )}
                      <ArrowRight className="h-4 w-4 text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
                    </div>
                  </Link>
                </motion.div>
              ))}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Страница
// ---------------------------------------------------------------------------
export default function LearningPage() {
  return (
    <div>
      <PageHeader
        title="Обучение и калибровка"
        subtitle="Активное обучение по неуверенным кейсам и контроль качества модели риска"
      >
        <span className="inline-flex items-center gap-1.5 text-xs text-muted">
          <GraduationCap className="h-4 w-4 text-accent" />
          ML-слой
        </span>
      </PageHeader>

      <div className="space-y-6">
        <ActiveLearningQueue />

        <div>
          <div className="mb-3 flex items-center gap-2">
            <Gauge className="h-4 w-4 text-accent" />
            <h2 className="text-sm font-semibold text-slate-100">Калибровка модели</h2>
            <span className="inline-flex items-center gap-1 text-[11px] text-muted">
              <HelpCircle className="h-3 w-3" />
              по проверенным вердиктам аналитиков
            </span>
          </div>
          <CalibrationPanel />
        </div>
      </div>
    </div>
  );
}
