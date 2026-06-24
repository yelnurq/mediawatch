"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  FileText,
  Sparkles,
  Play,
  ChevronDown,
  Send,
  Bell,
  Mail,
  Webhook,
  MessageCircle,
  AlertTriangle,
  CheckCircle2,
  Network,
  Activity,
  Loader2,
} from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CardDescription,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";

// ---------------------------------------------------------------------------
// Типы (по форме ответа бэкенда app/routers/digests.py)
// ---------------------------------------------------------------------------
interface DigestStats {
  new_cases?: number;
  critical_cases?: number;
  new_networks?: number;
  new_alerts?: number;
  top_categories?: { category: string; count: number }[];
  critical_titles?: string[];
  network_names?: string[];
}

interface Digest {
  id: number;
  title: string;
  body: string;
  period_start: string | null;
  period_end: string | null;
  stats: DigestStats;
  created_at: string | null;
}

interface DigestsResponse {
  ok: boolean;
  items: Digest[];
  detail?: string;
}

interface RunResponse {
  ok: boolean;
  digest?: Digest;
  detail?: string;
  error?: string;
}

interface NotifyStatusResponse {
  ok: boolean;
  channels: { telegram: boolean; email: boolean; webhook: boolean };
  detail?: string;
}

interface NotifyResult {
  channel: string;
  ok: boolean;
  detail: string;
}

interface NotifyTestResponse {
  ok: boolean;
  results: NotifyResult[];
  channels?: { telegram: boolean; email: boolean; webhook: boolean };
  detail?: string;
}

// ---------------------------------------------------------------------------
// Утилиты
// ---------------------------------------------------------------------------
function fmtDate(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

// Тело дайджеста, сформированное моделью, содержит разделитель «---»:
// сначала идёт резюме от OpenAI, затем детерминированный fallback.
function isFromModel(body: string): boolean {
  return body.includes("\n---\n");
}

const CHANNEL_META: Record<
  string,
  { label: string; icon: React.ComponentType<{ className?: string }> }
> = {
  telegram: { label: "Telegram", icon: MessageCircle },
  email: { label: "Электронная почта", icon: Mail },
  webhook: { label: "Webhook", icon: Webhook },
};

// ---------------------------------------------------------------------------
// Блок статистики дайджеста
// ---------------------------------------------------------------------------
function StatCell({
  icon: Icon,
  label,
  value,
  tone,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  tone?: "danger" | "accent";
}) {
  const color =
    tone === "danger"
      ? "text-danger"
      : tone === "accent"
        ? "text-accent"
        : "text-slate-100";
  return (
    <div className="flex items-center gap-2 rounded-lg border border-border bg-bg/50 px-3 py-2">
      <Icon className={`h-4 w-4 ${color}`} />
      <div className="leading-tight">
        <div className={`text-base font-semibold ${color}`}>{value}</div>
        <div className="text-[10px] uppercase tracking-wide text-muted">{label}</div>
      </div>
    </div>
  );
}

function DigestCard({ d, index }: { d: Digest; index: number }) {
  const [open, setOpen] = useState(index === 0);
  const fromModel = isFromModel(d.body);
  const s = d.stats || {};

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: Math.min(index * 0.04, 0.3) }}
    >
      <Card className="overflow-hidden">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="flex w-full items-start justify-between gap-4 p-5 text-left transition-colors hover:bg-surface/40"
        >
          <div className="flex items-start gap-3">
            <div className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-surface ring-1 ring-border">
              <FileText className="h-4 w-4 text-accent" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-100">{d.title}</h3>
                {fromModel && (
                  <Badge variant="medium" className="gap-1">
                    <Sparkles className="h-3 w-3" />
                    OpenAI
                  </Badge>
                )}
              </div>
              <p className="mt-0.5 text-xs text-muted">
                Сформирован {fmtDate(d.created_at)}
              </p>
            </div>
          </div>
          <motion.div animate={{ rotate: open ? 180 : 0 }} className="mt-1 shrink-0">
            <ChevronDown className="h-4 w-4 text-muted" />
          </motion.div>
        </button>

        <div className="grid grid-cols-2 gap-2 px-5 pb-1 sm:grid-cols-4">
          <StatCell icon={Activity} label="Новых дел" value={s.new_cases ?? 0} />
          <StatCell
            icon={AlertTriangle}
            label="Критических"
            value={s.critical_cases ?? 0}
            tone="danger"
          />
          <StatCell
            icon={Network}
            label="Новых сетей"
            value={s.new_networks ?? 0}
            tone="accent"
          />
          <StatCell icon={Bell} label="Алертов" value={s.new_alerts ?? 0} />
        </div>

        <AnimatePresence initial={false}>
          {open && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.25 }}
              className="overflow-hidden"
            >
              <CardContent className="pt-3">
                {(s.top_categories?.length ?? 0) > 0 && (
                  <div className="mb-3 flex flex-wrap gap-1.5">
                    {s.top_categories!.map((c) => (
                      <Badge key={c.category} variant="outline">
                        {c.category}: {c.count}
                      </Badge>
                    ))}
                  </div>
                )}
                <div className="rounded-lg border border-border bg-bg/40 p-4">
                  <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-slate-300">
                    {d.body || "Тело дайджеста пусто."}
                  </pre>
                </div>
              </CardContent>
            </motion.div>
          )}
        </AnimatePresence>
      </Card>
    </motion.div>
  );
}

// ---------------------------------------------------------------------------
// Блок каналов уведомлений
// ---------------------------------------------------------------------------
function NotificationChannels() {
  const { data, loading, error, reload } =
    useApi<NotifyStatusResponse>("/notify/status");
  const [testing, setTesting] = useState(false);
  const [results, setResults] = useState<NotifyResult[] | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const channels = data?.channels ?? {
    telegram: false,
    email: false,
    webhook: false,
  };

  async function runTest() {
    setTesting(true);
    setTestError(null);
    setResults(null);
    try {
      const r = await apiPost<NotifyTestResponse>("/notify/test", {});
      setResults(r.results || []);
      reload();
    } catch (e) {
      setTestError(e instanceof Error ? e.message : "Ошибка отправки теста");
    } finally {
      setTesting(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Bell className="h-4 w-4 text-accent" />
              Каналы уведомлений
            </CardTitle>
            <CardDescription>
              Статус интеграций оповещения о критических угрозах
            </CardDescription>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={runTest}
            disabled={testing}
          >
            {testing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
            Отправить тест
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {error && (
          <p className="mb-3 text-xs text-danger">
            Не удалось получить статус каналов: {error}
          </p>
        )}
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {(["telegram", "email", "webhook"] as const).map((key) => {
            const meta = CHANNEL_META[key];
            const Icon = meta.icon;
            const on = channels[key];
            return (
              <div
                key={key}
                className="flex items-center justify-between rounded-lg border border-border bg-bg/50 px-3 py-2.5"
              >
                <div className="flex items-center gap-2">
                  <Icon className="h-4 w-4 text-slate-300" />
                  <span className="text-xs font-medium text-slate-200">
                    {meta.label}
                  </span>
                </div>
                {loading ? (
                  <span className="text-[10px] text-muted">…</span>
                ) : (
                  <Badge variant={on ? "low" : "outline"}>
                    {on ? "Включён" : "Выключен"}
                  </Badge>
                )}
              </div>
            );
          })}
        </div>

        <AnimatePresence>
          {testError && (
            <motion.p
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="mt-3 text-xs text-danger"
            >
              {testError}
            </motion.p>
          )}
          {results && (
            <motion.div
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="mt-3 space-y-1.5"
            >
              <p className="text-[11px] uppercase tracking-wide text-muted">
                Результат теста
              </p>
              {results.map((r, i) => (
                <div
                  key={`${r.channel}-${i}`}
                  className="flex items-start gap-2 rounded-md border border-border bg-bg/40 px-3 py-2 text-xs"
                >
                  {r.ok ? (
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />
                  ) : (
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
                  )}
                  <div>
                    <span className="font-medium text-slate-200">
                      {CHANNEL_META[r.channel]?.label || r.channel}
                    </span>
                    <span className="ml-1.5 text-muted">{r.detail}</span>
                  </div>
                </div>
              ))}
            </motion.div>
          )}
        </AnimatePresence>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Страница
// ---------------------------------------------------------------------------
export default function DigestsPage() {
  const { data, loading, error, reload } =
    useApi<DigestsResponse>("/digests");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  async function runNow() {
    setRunning(true);
    setRunError(null);
    try {
      const r = await apiPost<RunResponse>("/digests/run", {});
      if (!r.ok) {
        setRunError(r.detail || r.error || "Не удалось сформировать дайджест");
      }
      reload();
    } catch (e) {
      setRunError(e instanceof Error ? e.message : "Ошибка формирования");
    } finally {
      setRunning(false);
    }
  }

  const items = data?.items ?? [];

  return (
    <div>
      <PageHeader
        title="Дайджесты угроз"
        subtitle="Периодические аналитические сводки активности и ключевых угроз за период"
      >
        {!loading && <Badge variant="outline">{items.length} сводок</Badge>}
        <Button onClick={runNow} disabled={running}>
          {running ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          Сформировать сейчас
        </Button>
      </PageHeader>

      <div className="mb-6">
        <NotificationChannels />
      </div>

      {runError && (
        <div className="mb-4 rounded-lg border border-danger/30 bg-danger/5 px-4 py-2.5 text-xs text-danger">
          {runError}
        </div>
      )}

      {error && <ErrorState message={error} />}

      {!error && (
        <div className="space-y-3">
          {loading ? (
            <TableSkeleton rows={4} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="Дайджестов пока нет"
              description="Нажмите «Сформировать сейчас», чтобы создать первую аналитическую сводку за последние 24 часа."
            />
          ) : (
            items.map((d, i) => <DigestCard key={d.id} d={d} index={i} />)
          )}
        </div>
      )}
    </div>
  );
}
