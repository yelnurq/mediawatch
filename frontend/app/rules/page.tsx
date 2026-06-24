"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Plus, Trash2, ShieldAlert, Sliders, Zap } from "lucide-react";
import { useApi, apiPost, apiDelete } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Badge, SeverityBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import { cat, sev, CATEGORY_RU, SEVERITY_RU } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface Rule {
  id: number;
  name: string;
  category: string | null;
  min_risk: number;
  indicator: string | null;
  action: string;
  severity: string;
  enabled: boolean;
  hits: number;
  created_at: string | null;
}

const ACTION_RU: Record<string, string> = {
  alert: "Оповещение",
  escalate: "Эскалация",
  notify: "Уведомление",
};

const ACTION_VARIANT: Record<string, "medium" | "critical" | "high"> = {
  alert: "medium",
  escalate: "critical",
  notify: "high",
};

// Подписи каналов риск-движка (ключи совпадают с backend WEIGHTS)
const WEIGHT_LABELS: { key: string; label: string }[] = [
  { key: "speech", label: "Речь" },
  { key: "audio", label: "Аудио" },
  { key: "ocr", label: "OCR" },
  { key: "visual", label: "Видео" },
  { key: "metadata", label: "Метаданные" },
  { key: "network", label: "Сеть" },
];

export default function RulesPage() {
  return (
    <div>
      <PageHeader
        title="Правила и риск-движок"
        subtitle="Управление правилами оповещений и весами каналов оценки риска"
      />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <RulesSection />
        </div>
        <div>
          <RiskWeightsSection />
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Правила
// ---------------------------------------------------------------------------
function RulesSection() {
  const { data, loading, error, reload } = useApi<{ items: Rule[] }>("/rules");
  const [busyId, setBusyId] = useState<number | null>(null);

  // Форма создания
  const [name, setName] = useState("");
  const [category, setCategory] = useState("");
  const [minRisk, setMinRisk] = useState(50);
  const [indicator, setIndicator] = useState("");
  const [action, setAction] = useState("alert");
  const [severity, setSeverity] = useState("high");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  async function createRule(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!name.trim()) {
      setFormError("Укажите название правила");
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiPost<{ ok: boolean; detail?: string }>("/rules", {
        name: name.trim(),
        category: category || null,
        min_risk: minRisk,
        indicator: indicator.trim() || null,
        action,
        severity,
      });
      if (!res.ok) {
        setFormError(res.detail || "Не удалось создать правило");
      } else {
        setName("");
        setCategory("");
        setMinRisk(50);
        setIndicator("");
        setAction("alert");
        setSeverity("high");
        reload();
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Ошибка создания правила");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggle(id: number) {
    setBusyId(id);
    try {
      await apiPost(`/rules/${id}/toggle`, {});
      reload();
    } finally {
      setBusyId(null);
    }
  }

  async function remove(id: number) {
    setBusyId(id);
    try {
      await apiDelete(`/rules/${id}`);
      reload();
    } finally {
      setBusyId(null);
    }
  }

  const rules = data?.items ?? [];

  return (
    <div className="space-y-4">
      {/* Форма создания */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Plus className="h-4 w-4 text-accent" /> Новое правило
          </CardTitle>
          <CardDescription>
            Правило срабатывает при совпадении категории, превышении порога риска и наличии индикатора
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={createRule} className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs text-muted">Название</label>
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Например: Критический риск по криптомошенничеству"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-muted">Категория</label>
                <Select value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option value="">Любая категория</option>
                  {Object.keys(CATEGORY_RU).map((c) => (
                    <option key={c} value={c}>
                      {cat(c)}
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-muted">Индикатор (опционально)</label>
                <Input
                  value={indicator}
                  onChange={(e) => setIndicator(e.target.value)}
                  placeholder="напр. usdt, telegram, gambling"
                />
              </div>
              <div>
                <label className="mb-1 flex items-center justify-between text-xs text-muted">
                  <span>Минимальный риск</span>
                  <span className="font-medium text-slate-200">{minRisk}</span>
                </label>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={minRisk}
                  onChange={(e) => setMinRisk(Number(e.target.value))}
                  className="h-9 w-full cursor-pointer accent-accent"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-muted">Действие</label>
                <Select value={action} onChange={(e) => setAction(e.target.value)}>
                  <option value="alert">Оповещение</option>
                  <option value="escalate">Эскалация</option>
                  <option value="notify">Уведомление</option>
                </Select>
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs text-muted">Серьёзность</label>
                <Select value={severity} onChange={(e) => setSeverity(e.target.value)}>
                  {Object.keys(SEVERITY_RU).map((s) => (
                    <option key={s} value={s}>
                      {sev(s)}
                    </option>
                  ))}
                </Select>
              </div>
            </div>
            {formError && <p className="text-xs text-danger">{formError}</p>}
            <div className="flex justify-end">
              <Button type="submit" disabled={submitting}>
                <Plus className="h-4 w-4" /> {submitting ? "Создание…" : "Создать правило"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Список правил */}
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-accent" /> Активные правила
          </CardTitle>
          {!loading && <Badge variant="outline">{rules.length}</Badge>}
        </CardHeader>
        <CardContent>
          {error ? (
            <ErrorState message={error} />
          ) : loading ? (
            <div className="space-y-2">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : rules.length === 0 ? (
            <EmptyState
              icon={ShieldAlert}
              title="Правил пока нет"
              description="Создайте первое правило, чтобы автоматически реагировать на кейсы по категории и уровню риска."
            />
          ) : (
            <div className="space-y-2">
              {rules.map((r, i) => (
                <motion.div
                  key={r.id}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.03 }}
                  className={cn(
                    "rounded-lg border border-border bg-surface/40 p-3",
                    !r.enabled && "opacity-60"
                  )}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-slate-100">{r.name}</p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        <Badge variant="medium">{r.category ? cat(r.category) : "Любая категория"}</Badge>
                        <Badge variant="outline">риск ≥ {r.min_risk}</Badge>
                        {r.indicator && <Badge variant="outline">индикатор: {r.indicator}</Badge>}
                        <Badge variant={ACTION_VARIANT[r.action] || "default"}>
                          <Zap className="h-3 w-3" /> {ACTION_RU[r.action] || r.action}
                        </Badge>
                        <SeverityBadge severity={r.severity} />
                        {r.hits > 0 && <Badge variant="outline">срабатываний: {r.hits}</Badge>}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        onClick={() => toggle(r.id)}
                        disabled={busyId === r.id}
                        title={r.enabled ? "Выключить" : "Включить"}
                        className={cn(
                          "relative h-6 w-11 rounded-full transition-colors disabled:opacity-50",
                          r.enabled ? "bg-success" : "bg-border"
                        )}
                      >
                        <span
                          className={cn(
                            "absolute top-0.5 h-5 w-5 rounded-full bg-white transition-transform",
                            r.enabled ? "translate-x-5" : "translate-x-0.5"
                          )}
                        />
                      </button>
                      <button
                        onClick={() => remove(r.id)}
                        disabled={busyId === r.id}
                        title="Удалить"
                        className="grid h-8 w-8 place-items-center rounded-lg border border-border text-muted transition-colors hover:border-danger/40 hover:text-danger disabled:opacity-50"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </motion.div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Веса риск-движка
// ---------------------------------------------------------------------------
function RiskWeightsSection() {
  const { data, loading, error, reload } = useApi<{ weights: Record<string, number>; defaults: Record<string, number> }>(
    "/system/risk-weights"
  );
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (data?.weights) setWeights({ ...data.weights });
  }, [data]);

  const total = WEIGHT_LABELS.reduce((acc, w) => acc + (weights[w.key] ?? 0), 0);

  function pct(v: number): number {
    if (total <= 0) return 0;
    return Math.round((v / total) * 100);
  }

  async function save() {
    setSaving(true);
    setSaved(false);
    try {
      await apiPost("/system/risk-weights", { weights });
      setSaved(true);
      reload();
      setTimeout(() => setSaved(false), 2500);
    } finally {
      setSaving(false);
    }
  }

  function resetDefaults() {
    if (data?.defaults) setWeights({ ...data.defaults });
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sliders className="h-4 w-4 text-accent" /> Веса риск-движка
        </CardTitle>
        <CardDescription>Вклад каждого канала в итоговую оценку риска</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {error ? (
          <ErrorState message={error} />
        ) : loading || !data ? (
          <div className="space-y-4">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : (
          <>
            <div className="space-y-4">
              {WEIGHT_LABELS.map(({ key, label }) => {
                const v = weights[key] ?? 0;
                return (
                  <div key={key}>
                    <div className="mb-1 flex items-center justify-between text-xs">
                      <span className="text-slate-300">{label}</span>
                      <span className="font-medium text-slate-200">{pct(v)}%</span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.01}
                      value={v}
                      onChange={(e) =>
                        setWeights((prev) => ({ ...prev, [key]: Number(e.target.value) }))
                      }
                      className="h-6 w-full cursor-pointer accent-accent"
                    />
                  </div>
                );
              })}
            </div>
            <div className="flex items-center justify-between gap-2 border-t border-border pt-3">
              <Button variant="ghost" size="sm" onClick={resetDefaults}>
                Сбросить
              </Button>
              <div className="flex items-center gap-2">
                {saved && <span className="text-xs text-success">Сохранено</span>}
                <Button size="sm" onClick={save} disabled={saving}>
                  {saving ? "Сохранение…" : "Сохранить"}
                </Button>
              </div>
            </div>
            <p className="text-[11px] text-muted">
              Проценты нормализованы относительно суммы весов. Значения применяются к новым оценкам риска.
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
