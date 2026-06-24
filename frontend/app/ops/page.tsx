"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Download,
  Upload,
  Radar,
  Network,
  FileJson,
  FileSpreadsheet,
  Shield,
  Trash2,
  TrendingUp,
  Minus,
  CheckCircle2,
  AlertCircle,
  Search,
  LogIn,
  Loader2,
} from "lucide-react";
import { API_BASE, useApi, apiUpload, apiDelete, apiPost } from "@/lib/api";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { etype } from "@/lib/i18n";

// ---------------------------------------------------------------------------
// Типы ответов бэкенда
// ---------------------------------------------------------------------------
interface Monitor {
  id: number;
  entity_id: string;
  entity_type: string;
  entity_value: string;
  baseline_cases: number;
  baseline_risk: number;
  current_cases: number;
  current_risk: number;
  delta_cases: number;
  changed: boolean;
  created_at: string;
  last_checked: string;
}
interface MonitorsResp {
  items: Monitor[];
  count: number;
  error?: string;
}

interface Cluster {
  id: string;
  size: number;
  cases: string[];
  shared_entities: string[];
  shared_accounts: string[];
  risk_avg: number;
}
interface ClustersResp {
  clusters: Cluster[];
  count: number;
  note?: string;
  error?: string;
}

interface ImportResp {
  created: number;
  skipped?: number;
  error?: string;
}

// ---------------------------------------------------------------------------
// (1) Экспорт IOC
// ---------------------------------------------------------------------------
const IOC_FORMATS: { label: string; href: string; icon: React.ComponentType<{ className?: string }>; hint: string }[] = [
  { label: "CSV", href: `${API_BASE}/export/iocs.csv`, icon: FileSpreadsheet, hint: "Таблица для Excel" },
  { label: "JSON", href: `${API_BASE}/export/iocs.json`, icon: FileJson, hint: "Машиночитаемый" },
  { label: "STIX", href: `${API_BASE}/export/iocs.stix`, icon: Shield, hint: "Threat Intelligence" },
];

function IocExportCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Download className="h-4 w-4 text-accent" /> Экспорт IOC
        </CardTitle>
        <p className="text-xs text-muted">
          Выгрузка индикаторов компрометации (сущностей) во внешние системы.
        </p>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {IOC_FORMATS.map((f) => (
            <a
              key={f.label}
              href={f.href}
              download
              className="group flex flex-col gap-1.5 rounded-lg border border-border bg-surface/40 p-3 transition-colors hover:border-accent/40 hover:bg-surface"
            >
              <div className="flex items-center gap-2">
                <f.icon className="h-4 w-4 text-accent" />
                <span className="text-sm font-semibold text-slate-100">{f.label}</span>
                <Download className="ml-auto h-3.5 w-3.5 text-muted transition-colors group-hover:text-accent" />
              </div>
              <span className="text-[11px] text-muted">{f.hint}</span>
            </a>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// (2) Импорт списка наблюдения
// ---------------------------------------------------------------------------
function WatchlistImportCard() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResp | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function onUpload(file: File) {
    setBusy(true);
    setResult(null);
    setErr(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiUpload<ImportResp>("/watchlists/import", form);
      setResult(res);
    } catch (e: any) {
      setErr(e?.message || "Не удалось импортировать файл");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Upload className="h-4 w-4 text-accent" /> Импорт списка наблюдения
        </CardTitle>
        <p className="text-xs text-muted">
          CSV-файл со столбцами: термин, тип (keyword/handle/url), уровень (low/medium/high/critical).
          Достаточно одного столбца с терминами.
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        <input
          ref={inputRef}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) {
              setFileName(f.name);
              void onUpload(f);
            }
            e.target.value = "";
          }}
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
            className="gap-1.5"
          >
            <Upload className="h-4 w-4" />
            {busy ? "Загрузка..." : "Выбрать CSV-файл"}
          </Button>
          {fileName && <span className="truncate text-xs text-muted">{fileName}</span>}
        </div>

        {result && !result.error && (
          <div className="flex items-start gap-2 rounded-lg border border-success/30 bg-success/5 p-3 text-xs">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" />
            <div>
              <p className="font-medium text-slate-100">Импорт завершён</p>
              <p className="mt-0.5 text-muted">
                Добавлено терминов: <span className="font-semibold text-slate-200">{result.created}</span>
                {typeof result.skipped === "number" && (
                  <> · пропущено дубликатов: <span className="font-semibold text-slate-200">{result.skipped}</span></>
                )}
              </p>
            </div>
          </div>
        )}
        {(err || result?.error) && (
          <div className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/5 p-3 text-xs">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
            <p className="text-danger">{err || result?.error}</p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// (3) Мониторинг сущностей
// ---------------------------------------------------------------------------
function MonitorsCard() {
  const { data, loading, error, reload } = useApi<MonitorsResp>("/monitors");
  const [removing, setRemoving] = useState<number | null>(null);

  async function remove(id: number) {
    setRemoving(id);
    try {
      await apiDelete(`/monitors/${id}`);
      reload();
    } finally {
      setRemoving(null);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Radar className="h-4 w-4 text-accent" /> Мониторинг сущностей
        </CardTitle>
        <p className="text-xs text-muted">
          Отслеживаемые объекты и динамика числа кейсов относительно базовой линии.
        </p>
      </CardHeader>
      <CardContent>
        {loading ? (
          <Skeleton className="h-40 w-full" />
        ) : error ? (
          <ErrorState message={error} />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            icon={Radar}
            title="Нет отслеживаемых сущностей"
            description="Добавьте мониторинг со страницы сущности кнопкой «Следить за сущностью»."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-[10px] uppercase tracking-wider text-muted">
                  <th className="px-2 py-2 font-medium">Значение</th>
                  <th className="px-2 py-2 font-medium">Тип</th>
                  <th className="px-2 py-2 text-right font-medium">Базовые кейсы</th>
                  <th className="px-2 py-2 text-right font-medium">Дельта</th>
                  <th className="px-2 py-2 text-center font-medium">Риск</th>
                  <th className="px-2 py-2 text-center font-medium">Изменения</th>
                  <th className="px-2 py-2" />
                </tr>
              </thead>
              <tbody>
                {data.items.map((m) => (
                  <tr key={m.id} className="border-b border-border/50 hover:bg-surface/40">
                    <td className="px-2 py-2">
                      <Link
                        href={`/entities/${m.entity_id}`}
                        className="font-mono text-slate-200 hover:text-accent"
                      >
                        {m.entity_value}
                      </Link>
                    </td>
                    <td className="px-2 py-2 text-muted">{etype(m.entity_type)}</td>
                    <td className="px-2 py-2 text-right tabular-nums text-slate-300">
                      {m.baseline_cases}
                    </td>
                    <td className="px-2 py-2 text-right">
                      <span
                        className={
                          "tabular-nums font-semibold " +
                          (m.delta_cases > 0 ? "text-danger" : "text-muted")
                        }
                      >
                        {m.delta_cases > 0 ? `+${m.delta_cases}` : m.delta_cases}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-center">
                      <RiskPill score={m.current_risk} />
                    </td>
                    <td className="px-2 py-2 text-center">
                      {m.changed ? (
                        <Badge variant="outline" className="gap-1 border-danger/40 text-danger">
                          <TrendingUp className="h-3 w-3" /> Есть новые
                        </Badge>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-[11px] text-muted">
                          <Minus className="h-3 w-3" /> Без изменений
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-2 text-right">
                      <Button
                        variant="ghost"
                        size="icon"
                        disabled={removing === m.id}
                        onClick={() => remove(m.id)}
                        className="text-muted hover:text-danger"
                        title="Прекратить мониторинг"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// (4) Фронтир обнаружения — триаж кандидатов (снежный ком)
// ---------------------------------------------------------------------------
interface Candidate {
  id: number;
  entity_type: string;
  entity_value: string;
  source_channel: string;
  status: string;
  mention_count: number;
  first_seen: string;
}
interface CandidatesResp {
  items: Candidate[];
  count: number;
  counts?: Record<string, number>;
  error?: string;
}

function CandidatesCard() {
  const { data, loading, error, reload } = useApi<CandidatesResp>("/candidates?status=pending");
  const [busy, setBusy] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function act(id: number, kind: "collect" | "join" | "reject") {
    setBusy(id);
    setMsg(null);
    try {
      if (kind === "reject") {
        await apiPost(`/candidates/${id}/reject`, {});
        setMsg("Кандидат отклонён.");
      } else {
        const r: any = await apiPost(`/candidates/${id}/accept`, { limit: 30, join: kind === "join" });
        if (r?.status === "flood_wait") {
          setMsg(`Telegram просит подождать ${r.seconds}s (анти-бан). Повторите позже.`);
        } else if (r?.status === "ok") {
          setMsg(`Собрано: ${r.collect?.cases_created ?? 0} кейсов · новых каналов в очереди: ${r.collect?.candidates_queued ?? 0}.`);
        } else {
          setMsg(`Результат: ${r?.collect?.status || r?.error || r?.status}`);
        }
      }
      reload();
    } catch (e: any) {
      setMsg(e?.message || "Ошибка");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Search className="h-4 w-4 text-accent" /> Фронтир обнаружения
        </CardTitle>
        <p className="text-xs text-muted">
          Каналы/пользователи, обнаруженные по упоминаниям в собранных постах. «Собрать»
          раскручивает сеть (снежный ком). Вступление — только вручную (анти-бан).
        </p>
      </CardHeader>
      <CardContent>
        {msg && (
          <div className="mb-2 rounded-lg border border-accent/30 bg-accent/5 p-2 text-[11px] text-slate-200">{msg}</div>
        )}
        {loading ? (
          <Skeleton className="h-40 w-full" />
        ) : error ? (
          <ErrorState message={error} />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            icon={Search}
            title="Очередь обнаружения пуста"
            description="Кандидаты появятся автоматически, когда собранные посты упомянут новые каналы."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-[10px] uppercase tracking-wider text-muted">
                  <th className="px-2 py-2 font-medium">Канал / пользователь</th>
                  <th className="px-2 py-2 font-medium">Тип</th>
                  <th className="px-2 py-2 font-medium">Откуда</th>
                  <th className="px-2 py-2 text-right font-medium">Упоминаний</th>
                  <th className="px-2 py-2 text-right" />
                </tr>
              </thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id} className="border-b border-border/50 hover:bg-surface/40">
                    <td className="px-2 py-2 font-mono text-slate-200">@{c.entity_value.replace(/^@/, "")}</td>
                    <td className="px-2 py-2 text-muted">{c.entity_type === "telegram_channel" ? "канал" : "пользователь"}</td>
                    <td className="px-2 py-2 font-mono text-[11px] text-muted">{c.source_channel}</td>
                    <td className="px-2 py-2 text-right tabular-nums font-semibold text-slate-200">{c.mention_count}</td>
                    <td className="px-2 py-2">
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="secondary"
                          disabled={busy === c.id}
                          onClick={() => act(c.id, "collect")}
                          className="h-7 gap-1 px-2 text-[11px]"
                          title="Собрать (публичный канал)"
                        >
                          {busy === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Network className="h-3.5 w-3.5" />} Собрать
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          disabled={busy === c.id}
                          onClick={() => act(c.id, "join")}
                          title="Вступить и собрать (закрытый / по инвайту)"
                        >
                          <LogIn className="h-4 w-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          disabled={busy === c.id}
                          onClick={() => act(c.id, "reject")}
                          className="text-muted hover:text-danger"
                          title="Игнорировать"
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function OpsPage() {
  return (
    <div>
      <PageHeader
        title="Операции и обмен данными"
        subtitle="Экспорт индикаторов, импорт списков наблюдения, фронтир обнаружения и мониторинг сущностей."
      />
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <IocExportCard />
          <WatchlistImportCard />
        </div>
        <CandidatesCard />
        <MonitorsCard />
      </div>
    </div>
  );
}
