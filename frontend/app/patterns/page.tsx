"use client";

import { useState } from "react";
import { motion } from "framer-motion";
import { CheckCircle2, Database, Eye, Fingerprint, Loader2, Mic, Plus, ScanText, Share2 } from "lucide-react";
import { apiPost, useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { CardSkeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import type { Pattern } from "@/lib/types";
import { cat, sev } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";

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

const CATEGORIES = ["Investment Fraud", "Pyramid Scheme", "Illegal Gambling", "Crypto Scam", "Giveaway Scam"];
const CHANNELS = ["speech", "ocr", "visual", "metadata", "network"];
const SEVERITIES = ["critical", "high", "medium", "low"];

export default function PatternsPage() {
  const { data, loading, error, reload } = useApi<{ items: Pattern[]; total_cases: number }>("/patterns");
  const [form, setForm] = useState({
    name: "",
    category: "Investment Fraud",
    channel: "speech",
    severity: "medium",
    description: "",
    phrases: "",
  });
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<string | null>(null);
  const [formErr, setFormErr] = useState<string | null>(null);

  async function submitPattern() {
    setBusy(true);
    setCreated(null);
    setFormErr(null);
    try {
      const phrases = form.phrases
        .split(/[,;\n]/)
        .map((p) => p.trim())
        .filter(Boolean);
      if (!form.name.trim() || phrases.length === 0) {
        setFormErr("Укажите название и хотя бы одну фразу.");
        return;
      }
      const r = await apiPost<Pattern>("/patterns", { ...form, phrases });
      setCreated(r.name);
      setForm({ name: "", category: "Investment Fraud", channel: "speech", severity: "medium", description: "", phrases: "" });
      reload();
    } catch (e: any) {
      setFormErr(e?.message || "Не удалось сохранить паттерн");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Паттерны обнаружения"
        subtitle="Поведенческие и лингвистические индикаторы, которые сопоставляет движок — с актуальным покрытием"
      >
        {data && <Badge variant="outline">{data.items.length} паттернов</Badge>}
      </PageHeader>

      {error && <ErrorState message={error} />}

      <Card className="mb-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Plus className="h-4 w-4 text-accent" /> Добавить паттерн вручную
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-4">
            <div className="lg:col-span-2">
              <label className="mb-1 block text-[11px] text-muted">Название *</label>
              <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Например: Фейковая лицензия" />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Категория</label>
              <Select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {CATEGORIES.map((c) => <option key={c} value={c}>{cat(c)}</option>)}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Серьезность</label>
              <Select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
                {SEVERITIES.map((s) => <option key={s} value={s}>{sev(s)}</option>)}
              </Select>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-muted">Канал</label>
              <Select value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })}>
                {CHANNELS.map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c]}</option>)}
              </Select>
            </div>
            <div className="lg:col-span-2">
              <label className="mb-1 block text-[11px] text-muted">Описание</label>
              <Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Коротко, что означает срабатывание" />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-muted">Фразы / ключевые признаки *</label>
            <textarea
              value={form.phrases}
              onChange={(e) => setForm({ ...form, phrases: e.target.value })}
              rows={3}
              placeholder="Каждая фраза с новой строки или через запятую: лицензия НБРК, гарантированная выплата, закрытый клуб"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={submitPattern} disabled={busy || !form.name.trim() || !form.phrases.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              Сохранить паттерн
            </Button>
            {created && (
              <span className="inline-flex items-center gap-1.5 text-xs text-success">
                <CheckCircle2 className="h-4 w-4" /> Добавлен: {created}
              </span>
            )}
            {formErr && <span className="text-xs text-danger">{formErr}</span>}
          </div>
        </CardContent>
      </Card>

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
                        {p.custom && <Badge variant="medium">Ручной</Badge>}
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
