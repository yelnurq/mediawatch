"use client";

import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import {
  FileDown,
  ShieldAlert,
  Quote,
  ScanText,
  Boxes,
  Link2,
  GitCompareArrows,
  ListChecks,
  Play,
  MapPin,
  Eye,
  Heart,
  Share2,
  Network,
  Mic,
  Captions,
  Fingerprint,
  Check,
  X,
  ArrowUpCircle,
  History,
  MessageSquare,
  Gauge,
  MessagesSquare,
  AlertTriangle,
  CalendarClock,
  TrendingUp,
  Sparkles,
  Bot,
  Film,
  Loader2,
  Send,
  User,
  FileText,
  FileArchive,
  Languages,
  BarChart3,
  Files,
  Scale,
  Building2,
  Landmark,
  Copy,
  ChevronDown,
} from "lucide-react";
import { useApi, apiGet, apiPost, reportUrl } from "@/lib/api";
import { InvestigationWorkflow } from "@/components/investigation-workflow";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge, SeverityBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskGauge, RiskBar } from "@/components/ui/risk-meter";
import { RiskRadar } from "@/components/charts";
import { RiskPill, StatPill } from "@/components/widgets";
import { compactNumber, formatDate, formatDateTime, secondsToClock, riskColor } from "@/lib/format";
import { cn } from "@/lib/utils";
import { cat, sev, stat, verdict, etype, damage, engagement, UI } from "@/lib/i18n";
import type { CaseDetail } from "@/lib/types";

// Russian display labels for detection channels (VALUES stay English in data).
const CHANNEL_RU: Record<string, string> = {
  Speech: "Речь",
  Audio: "Аудио",
  OCR: "OCR / текст",
  Visual: "Визуальный ряд",
  Metadata: "Метаданные",
  Network: "Сетевые связи",
  // lowercase — для индикаторов (channel приходит с бэкенда в нижнем регистре)
  speech: "Речь", audio: "Аудио", ocr: "OCR / текст", visual: "Визуальный ряд",
  metadata: "Метаданные", network: "Сетевые связи", fusion: "Совпадение каналов",
};

// ---- new endpoint response shapes ---------------------------------------
interface Manipulation {
  index: number;
  breakdown: { factor: string; score: number }[];
  mode?: string;
}
interface CommentsAnalysis {
  engagement: "low" | "medium" | "high";
  probability: number;
  signals: { intent_to_pay: number; trust: number; deception: number; engagement: number };
  sample_comments: { text: string; label: string }[];
  mode?: string;
}
interface Damage {
  level: "low" | "medium" | "high" | "critical";
  score: number;
  factors: { label: string; value: string | number }[];
}
interface SchemeTimeline {
  events: { date: string; title: string; detail: string }[];
}
interface Forecast {
  reach_7d: number;
  reach_30d: number;
  current_views: number;
  narrative: string;
  mode?: string;
}
interface Similar {
  items: {
    case_id: string;
    title: string;
    category: string;
    risk_score: number;
    similarity: number;
    reason: string;
  }[];
  engine?: string;
}

// ---- fe-case-extras endpoint response shapes ----------------------------
interface ExplainResponse {
  status?: string;
  case_id: string;
  risk_score?: number;
  category?: string;
  channels: {
    channel: string;
    channel_key: string;
    value: number;
    weight: number;
    contribution_pct: number;
  }[];
  top_phrases: { phrase: string; weight: number }[];
  objects: { label: string; confidence?: number }[];
  summary_ru: string;
}
interface DuplicatesResponse {
  items: {
    case_id: string | null;
    video_id: string | null;
    account: string | null;
    distance: number;
    similarity_pct: number;
  }[];
  note?: string;
}
interface LicenseCheckResponse {
  case_id: string;
  category?: string;
  category_ru?: string;
  licensed: boolean | null;
  verdict: string;
  brands: string[];
  high_risk_match?: string[];
  jurisdiction: { country: string; regulator: string; url: string };
}
interface ComplaintResponse {
  case_id: string;
  target: string;
  jurisdiction: { country: string; regulator: string; url: string };
  text: string;
  mode: string;
}

// Russian factor labels for the manipulation index (graceful fallback to raw).
const MANIP_FACTOR_RU: Record<string, string> = {
  urgency: "Срочность",
  pressure: "Давление",
  income_promise: "Обещания дохода",
  income_promises: "Обещания дохода",
  fomo: "FOMO",
  emotional_triggers: "Эмоц. триггеры",
  emotion: "Эмоц. триггеры",
};
const manipFactor = (v: string) => MANIP_FACTOR_RU[v.toLowerCase().replace(/\s+/g, "_")] || v;

const SIGNAL_RU: Record<string, string> = {
  intent_to_pay: "Намерение перевести деньги",
  trust: "Доверие",
  deception: "Обман",
  engagement: "Вовлечённость",
};

const AiChip = ({ label = "ИИ" }: { label?: string }) => (
  <span className="inline-flex items-center gap-1 rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent">
    <Sparkles className="h-2.5 w-2.5" /> {label}
  </span>
);

export default function CaseDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error, reload } = useApi<CaseDetail>(`/cases/${id}`);
  const { data: activity, reload: reloadActivity } = useApi<{ items: any[] }>(`/cases/${id}/activity`);
  const { data: comments, reload: reloadComments } = useApi<{ items: any[] }>(`/cases/${id}/comments`);

  // new intelligence sections
  const { data: manip } = useApi<Manipulation>(`/cases/${id}/manipulation`);
  const { data: commentsAnalysis } = useApi<CommentsAnalysis>(`/cases/${id}/comments-analysis`);
  const { data: dmg } = useApi<Damage>(`/cases/${id}/damage`);
  const { data: schemeTimeline } = useApi<SchemeTimeline>(`/cases/${id}/scheme-timeline`);
  const { data: forecast } = useApi<Forecast>(`/ai/forecast/${id}`);
  const { data: similar } = useApi<Similar>(`/cases/${id}/similar`);

  // fe-case-extras: объяснимость, дубликаты, лицензия/юрисдикция
  const { data: explain } = useApi<ExplainResponse>(`/cases/${id}/explain`);
  const { data: duplicates } = useApi<DuplicatesResponse>(`/cases/${id}/duplicates`);
  const { data: licenseCheck } = useApi<LicenseCheckResponse>(`/cases/${id}/license-check`);

  // Complaint generation state (per target)
  const [complaint, setComplaint] = useState<ComplaintResponse | null>(null);
  const [complaintLoading, setComplaintLoading] = useState<string | null>(null);
  const [complaintOpen, setComplaintOpen] = useState(false);
  const [complaintCopied, setComplaintCopied] = useState(false);

  async function generateComplaint(target: "platform" | "regulator") {
    setComplaintLoading(target);
    setComplaintCopied(false);
    try {
      const res = await apiPost<ComplaintResponse>(`/cases/${id}/complaint`, { target });
      setComplaint(res);
      setComplaintOpen(true);
    } catch {
      setComplaint({
        case_id: String(id),
        target,
        jurisdiction: { country: "—", regulator: "—", url: "" },
        text: "Не удалось сформировать текст обращения. Повторите попытку.",
        mode: "fallback",
      });
      setComplaintOpen(true);
    } finally {
      setComplaintLoading(null);
    }
  }

  async function copyComplaint() {
    if (!complaint?.text) return;
    try {
      await navigator.clipboard.writeText(complaint.text);
      setComplaintCopied(true);
      setTimeout(() => setComplaintCopied(false), 2000);
    } catch {
      /* clipboard недоступен — игнорируем */
    }
  }

  const [activeFrame, setActiveFrame] = useState(0);
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");

  // AI executive summary
  const [summary, setSummary] = useState<string | null>(null);
  const [summaryMode, setSummaryMode] = useState<string | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  // AI investigator panel
  const [investigatorOpen, setInvestigatorOpen] = useState(false);

  // Покадровый разбор собранного видео (скачивание медиа + видео-конвейер)
  const [mediaBusy, setMediaBusy] = useState(false);
  const [mediaMsg, setMediaMsg] = useState<string | null>(null);
  async function analyzeMedia(videoId: string) {
    if (mediaBusy) return;
    setMediaBusy(true);
    setMediaMsg(null);
    try {
      const r = await apiPost<any>(`/videos/${videoId}/analyze-media`, {});
      if (r?.status === "ok") {
        setMediaMsg(`Готово: ${r.scenes} сцен, объектов ${r.objects}, риск ${r.risk_score}`);
        reload();
        reloadActivity();
      } else {
        setMediaMsg(r?.reason || "Не удалось разобрать видео");
      }
    } catch (e: any) {
      setMediaMsg(e?.message || "Ошибка");
    } finally {
      setMediaBusy(false);
    }
  }

  // §2/§8 — сбор комментариев YouTube + комментаторы/сущности из комментов
  const [commentsBusy, setCommentsBusy] = useState(false);
  async function collectComments(videoId: string) {
    if (commentsBusy) return;
    setCommentsBusy(true);
    setMediaMsg(null);
    try {
      const r = await apiPost<any>(`/videos/${videoId}/collect-comments`, {});
      if (r?.status === "ok") {
        setMediaMsg(`Комментарии: собрано ${r.stored}, участников ${r.unique_commenters}, сущностей из комментариев ${r.entities_from_comments}`);
        reload();
        reloadActivity();
      } else {
        setMediaMsg(r?.reason || "Комментарии недоступны");
      }
    } catch (e: any) {
      setMediaMsg(e?.message || "Ошибка");
    } finally {
      setCommentsBusy(false);
    }
  }

  // Transcript translation (RU)
  const [translation, setTranslation] = useState<string | null>(null);
  const [translationMode, setTranslationMode] = useState<string | null>(null);
  const [translationLoading, setTranslationLoading] = useState(false);

  async function translateTranscript() {
    setTranslationLoading(true);
    try {
      const res = await apiPost<{ text: string; mode: string }>(`/cases/${id}/translate`, {});
      setTranslation(res.text || "Перевод недоступен.");
      setTranslationMode(res.mode);
    } catch {
      setTranslation("Не удалось выполнить перевод. Повторите попытку.");
      setTranslationMode(null);
    } finally {
      setTranslationLoading(false);
    }
  }

  async function generateSummary() {
    setSummaryLoading(true);
    try {
      const res = await apiGet<{ summary: string; mode: string }>(`/ai/executive-summary/${id}`);
      setSummary(res.summary);
      setSummaryMode(res.mode);
    } catch {
      setSummary("Не удалось сформировать сводку. Повторите попытку.");
      setSummaryMode(null);
    } finally {
      setSummaryLoading(false);
    }
  }

  async function postComment() {
    if (!comment.trim()) return;
    await apiPost(`/cases/${id}/comments`, { body: comment, author: "Lead Analyst" });
    setComment("");
    reloadComments();
    reloadActivity();
  }

  async function review(v: string) {
    setBusy(true);
    try {
      await apiPost(`/cases/${id}/review`, { verdict: v, assignee: "Lead Analyst" });
      reload();
      reloadActivity();
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <CaseSkeleton />;
  if (error) return <ErrorState message={error} />;
  if (!data) return null;

  const breakdown = [
    { channel: "Speech", value: data.risk_speech },
    { channel: "Audio", value: data.risk_audio },
    { channel: "OCR", value: data.risk_ocr },
    { channel: "Visual", value: data.risk_visual },
    { channel: "Metadata", value: data.risk_metadata },
    { channel: "Network", value: data.risk_network },
  ];
  const selected = data.timeline[activeFrame] || data.timeline[0];

  return (
    <div>
      {/* Header */}
      <div className="mb-5 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/investigations" className="text-xs text-muted hover:text-accent">
              {UI.nav.investigations}
            </Link>
            <span className="text-muted">/</span>
            <span className="font-mono text-sm text-accent">{data.id}</span>
            <SeverityBadge severity={data.severity} />
            <Badge variant="outline">{stat(data.status)}</Badge>
            <Badge variant="medium">{data.priority}</Badge>
            {data.analyst_verdict !== "unreviewed" && (
              <Badge
                variant={
                  data.analyst_verdict === "confirmed"
                    ? "low"
                    : data.analyst_verdict === "escalated"
                    ? "high"
                    : "default"
                }
              >
                {verdict(data.analyst_verdict)}
              </Badge>
            )}
          </div>
          <h1 className="mt-2 max-w-3xl text-xl font-semibold text-slate-50">
            {data.video?.title}
          </h1>
          {/* Источник материала — обязательная ссылка на видео/пост */}
          {data.video && (() => {
            const v = data.video;
            const acc = data.account;
            const u: string = v.url || "";
            const isUpload = u.startsWith("https://upload/");
            const isManual = u.startsWith("https://manual/");
            return (
              <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <span className="text-muted">Источник:</span>
                <span className="font-medium text-slate-300">{v.platform || "—"}</span>
                {acc && (
                  <Link href={`/accounts/${acc.id}`} className="text-slate-400 hover:text-accent">
                    · @{acc.username}
                  </Link>
                )}
                {isUpload || isManual || !u ? (
                  <span className="rounded bg-surface px-2 py-0.5 text-xs text-muted">
                    {isUpload ? "Загруженный файл" : "Ручной ввод (ссылка не указана)"}
                  </span>
                ) : (
                  <a
                    href={u}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex max-w-md items-center gap-1 truncate text-accent hover:text-accent-glow"
                    title={u}
                  >
                    <Link2 className="h-3.5 w-3.5 flex-shrink-0" />
                    <span className="truncate">{u.replace(/^https?:\/\//, "")}</span>
                  </a>
                )}
              </div>
            );
          })()}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {data.video && data.video.url &&
            !data.video.url.startsWith("https://manual/") &&
            !data.video.url.startsWith("https://upload/") && (
              <Button
                variant="secondary"
                disabled={mediaBusy}
                onClick={() => data.video && analyzeMedia(data.video.id)}
                title="Скачать медиа и разобрать видео покадрово (кадры + речь)"
              >
                {mediaBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Film className="h-4 w-4" />}
                {mediaBusy ? "Разбор…" : "Покадровый разбор"}
              </Button>
            )}
          {data.video && data.video.url &&
            !data.video.url.startsWith("https://manual/") &&
            !data.video.url.startsWith("https://upload/") && (
              <Button
                variant="secondary"
                disabled={commentsBusy}
                onClick={() => data.video && collectComments(data.video.id)}
                title="Собрать комментарии и извлечь из них участников/контакты"
              >
                {commentsBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <MessageSquare className="h-4 w-4" />}
                {commentsBusy ? "Сбор…" : "Комментарии"}
              </Button>
            )}
          <Button
            variant="secondary"
            onClick={() => setInvestigatorOpen(true)}
            className="!border-accent/30 !text-accent"
          >
            <Bot className="h-4 w-4" /> {UI.nav.copilot}
          </Button>
          <Link href={`/graph?case=${data.id}`}>
            <Button variant="secondary">
              <Network className="h-4 w-4" /> {UI.nav.graph}
            </Button>
          </Link>
          <a href={reportUrl(data.id)} target="_blank" rel="noreferrer">
            <Button>
              <FileDown className="h-4 w-4" /> {UI.common.exportReport}
            </Button>
          </a>
          <a href={`/backend/api/cases/${data.id}/bundle.zip`} target="_blank" rel="noreferrer">
            <Button variant="secondary">
              <FileArchive className="h-4 w-4" /> Экспорт ZIP
            </Button>
          </a>
        </div>
      </div>

      {mediaMsg && (
        <div className="mb-4 rounded-lg border border-border bg-surface/60 px-3 py-2 text-xs text-slate-300">
          <Film className="mr-1 inline h-3.5 w-3.5 text-accent" /> {mediaMsg}
        </div>
      )}

      <InvestigationWorkflow caseId={id} onChanged={() => { reload(); reloadActivity(); }} />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        {/* Left column */}
        <div className="space-y-4 xl:col-span-2">
          {/* AI Verdict */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-accent" /> Вердикт ИИ
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-sm font-medium leading-relaxed text-slate-200">{data.verdict}</p>
              <p className="mt-3 text-sm leading-relaxed text-slate-400">{data.summary}</p>
              {data.indicators?.length > 0 && (
                <div className="mt-4 border-t border-border pt-3">
                  <p className="mb-2 flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-muted">
                    <Fingerprint className="h-3.5 w-3.5" /> Сработавшие индикаторы
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {data.indicators.map((ind) => (
                      <span
                        key={ind.id}
                        className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface/60 px-2 py-1 text-[11px]"
                        title={ind.matched_phrases.join(", ")}
                      >
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ background: riskColor(ind.severity === "critical" ? 90 : ind.severity === "high" ? 75 : 55) }}
                        />
                        <span className="text-slate-200">{ind.name}</span>
                        <span className="text-muted">· {CHANNEL_RU[ind.channel] || ind.channel}</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* AI Executive Summary */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-accent" /> ИИ-сводка для руководства
              </CardTitle>
              <p className="text-xs text-muted">
                Краткое резюме расследования, сформированное языковой моделью
              </p>
            </CardHeader>
            <CardContent>
              {!summary && !summaryLoading && (
                <Button size="sm" onClick={generateSummary}>
                  <Sparkles className="h-3.5 w-3.5" /> {UI.common.generate}
                </Button>
              )}
              {summaryLoading && (
                <div className="space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-5/6" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              )}
              {summary && !summaryLoading && (
                <motion.div
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="rounded-lg border border-accent/20 bg-accent/5 p-4 backdrop-blur-sm"
                >
                  <div className="mb-2 flex items-center justify-between">
                    <AiChip label={summaryMode === "real" ? "OpenAI" : "ИИ"} />
                    <button
                      onClick={generateSummary}
                      className="text-[11px] text-muted hover:text-accent"
                    >
                      {UI.common.refresh}
                    </button>
                  </div>
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-200">{summary}</p>
                </motion.div>
              )}
            </CardContent>
          </Card>

          {/* Risk breakdown */}
          <Card>
            <CardHeader>
              <CardTitle>Структура риска</CardTitle>
              <p className="text-xs text-muted">Взвешенный вклад каждого канала детекции</p>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                <div className="space-y-3">
                  {breakdown.map((b) => (
                    <RiskBar key={b.channel} label={CHANNEL_RU[b.channel] || b.channel} value={b.value} />
                  ))}
                </div>
                <RiskRadar data={breakdown.map((b) => ({ channel: CHANNEL_RU[b.channel] || b.channel, value: b.value }))} />
              </div>
              {data.risk_factors.length > 0 && (
                <div className="mt-4 space-y-2 border-t border-border pt-4">
                  {data.risk_factors.map((f, i) => (
                    <div key={i} className="flex items-start gap-2 text-xs">
                      <span
                        className="mt-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium"
                        style={{
                          color: riskColor(f.weight === "high" ? 90 : f.weight === "medium" ? 60 : 30),
                          background: "rgba(148,163,184,0.08)",
                        }}
                      >
                        {CHANNEL_RU[f.channel] || f.channel}
                      </span>
                      <span className="text-slate-400">{f.detail}</span>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Timeline evidence + frame viewer */}
          {data.timeline.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Play className="h-4 w-4 text-accent" /> Хронология доказательств
              </CardTitle>
              <p className="text-xs text-muted">
                {data.timeline.some((t) => t.image)
                  ? "Реальные кадры из видео — нажмите на маркер, чтобы изучить"
                  : "Маркеры сцен по тексту. Реальные кадры появятся после «Покадрового разбора» скачанного видео."}
              </p>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {/* Frame viewer */}
                <div>
                  <div
                    className="relative grid aspect-video place-items-center overflow-hidden rounded-lg border border-border"
                    style={{
                      background: `linear-gradient(135deg, ${data.video?.thumbnail_color || "#1f2937"}, #0b1220)`,
                    }}
                  >
                    {selected?.image ? (
                      // Реальный кадр (видео скачано/загружено и разобрано покадрово).
                      <img
                        src={selected.image}
                        alt={selected.label}
                        className="absolute inset-0 z-0 h-full w-full object-cover"
                      />
                    ) : (
                      <div className="absolute inset-0 grid-bg opacity-40" />
                    )}
                    <motion.div
                      key={activeFrame}
                      initial={{ scale: 0.96, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      className="z-10 max-w-[80%] rounded-md border border-white/10 bg-black/40 px-3 py-2 text-center backdrop-blur-sm"
                    >
                      <p className="text-[10px] uppercase tracking-widest text-accent">
                        Кадр @ {selected?.label}
                      </p>
                      <p className="mt-1 text-sm font-semibold text-white">{selected?.text}</p>
                    </motion.div>
                    <span className="absolute bottom-2 left-2 z-10 rounded bg-black/50 px-1.5 py-0.5 font-mono text-[10px] text-white">
                      {secondsToClock(selected?.timestamp || 0)} /{" "}
                      {secondsToClock(data.video?.duration_seconds || 0)}
                    </span>
                    {selected?.flagged && (
                      <span className="absolute right-2 top-2 z-10 rounded bg-danger/80 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                        ОТМЕЧЕНО
                      </span>
                    )}
                  </div>
                  {/* scrubber */}
                  <div className="relative mt-2 h-2 rounded-full bg-surface">
                    {data.timeline.map((t, i) => (
                      <button
                        key={i}
                        onClick={() => setActiveFrame(i)}
                        className={cn(
                          "absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border transition-transform hover:scale-125",
                          t.flagged ? "bg-danger" : "bg-accent",
                          i === activeFrame ? "border-white" : "border-transparent"
                        )}
                        style={{
                          left: `${((t.timestamp || 0) / (data.video?.duration_seconds || 1)) * 100}%`,
                        }}
                        title={t.text}
                      />
                    ))}
                  </div>
                </div>

                {/* Timeline list */}
                <div className="space-y-1.5">
                  {data.timeline.map((t, i) => (
                    <button
                      key={i}
                      onClick={() => setActiveFrame(i)}
                      className={cn(
                        "flex w-full items-center gap-2.5 rounded-lg border px-3 py-2 text-left transition-colors",
                        i === activeFrame
                          ? "border-accent/40 bg-accent/5"
                          : "border-transparent hover:bg-surface"
                      )}
                    >
                      <span className="font-mono text-[11px] text-accent">{t.label}</span>
                      <span className="flex-1 truncate text-xs text-slate-300">{t.text}</span>
                      {t.flagged && <span className="h-1.5 w-1.5 rounded-full bg-danger" />}
                    </button>
                  ))}
                </div>
              </div>
            </CardContent>
          </Card>
          )}

          {/* Scheme timeline */}
          {schemeTimeline && schemeTimeline.events.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <CalendarClock className="h-4 w-4 text-accent" /> Хронология схемы
                </CardTitle>
                <p className="text-xs text-muted">Реконструкция этапов мошеннической операции</p>
              </CardHeader>
              <CardContent>
                <div className="relative space-y-4 border-l border-border pl-5">
                  {schemeTimeline.events.map((ev, i) => (
                    <motion.div
                      key={i}
                      initial={{ opacity: 0, x: -6 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: i * 0.04 }}
                      className="relative"
                    >
                      <span className="absolute -left-[23px] top-1 h-2.5 w-2.5 rounded-full bg-accent ring-4 ring-card" />
                      <p className="text-[11px] font-mono text-muted">{formatDate(ev.date)}</p>
                      <p className="text-sm font-medium text-slate-100">{ev.title}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-slate-400">{ev.detail}</p>
                    </motion.div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {/* OCR + objects + audio + subtitles — показываем только реальные данные */}
          {(data.ocr_evidence.length > 0 || data.detected_objects.length > 0) && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {data.ocr_evidence.length > 0 && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <ScanText className="h-4 w-4 text-accent" /> Распознанный текст (OCR)
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2">
                    {data.ocr_evidence.map((o, i) => (
                      <div
                        key={i}
                        className="flex items-center justify-between rounded-lg border border-border bg-surface/50 px-3 py-2"
                      >
                        <span className="font-mono text-xs text-slate-200">{o.text}</span>
                        <span className="text-[11px] text-muted">{Math.round(o.confidence * 100)}%</span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}

              {data.detected_objects.length > 0 && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <Boxes className="h-4 w-4 text-accent" /> {UI.common.objects}
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    <div className="flex flex-wrap gap-2">
                      {data.detected_objects.map((o, i) => (
                        <span
                          key={i}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface/60 px-2.5 py-1.5 text-xs text-slate-200"
                        >
                          {o.label}
                          <span className="text-[10px] text-muted">{Math.round(o.confidence * 100)}%</span>
                        </span>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              )}
            </div>
          )}

          {(data.audio_markers.length > 0 || data.subtitles.length > 0) && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {data.audio_markers.length > 0 && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <Mic className="h-4 w-4 text-accent" /> {UI.common.audio}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2">
                    {data.audio_markers.map((a, i) => (
                      <div key={i} className="rounded-lg border border-border bg-surface/50 px-3 py-2">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium text-slate-200">{a.label}</span>
                          <span className="text-[11px] text-muted">{Math.round(a.confidence * 100)}%</span>
                        </div>
                        <p className="mt-0.5 text-[11px] text-muted">{a.detail}</p>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}

              {data.subtitles.length > 0 && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <Captions className="h-4 w-4 text-accent" /> {UI.common.subtitles}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-1.5">
                    {data.subtitles.map((s, i) => (
                      <div key={i} className="flex gap-2.5 text-xs">
                        <span className="font-mono text-[11px] text-accent">{s.label}</span>
                        <span className="flex-1 text-slate-300">{s.text}</span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}
            </div>
          )}

          <Card>
            <CardHeader>
              <div className="flex items-start justify-between gap-3">
                <CardTitle className="flex items-center gap-2">
                  <Quote className="h-4 w-4 text-accent" /> {UI.common.transcript}
                </CardTitle>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={translationLoading}
                  onClick={translateTranscript}
                >
                  <Languages className="h-3.5 w-3.5" /> Перевести на русский
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              <p className="rounded-lg border border-border bg-surface/40 p-3 text-sm leading-relaxed text-slate-300">
                {data.transcript}
              </p>

              {translationLoading && (
                <div className="mt-3 space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-5/6" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              )}

              {translation && !translationLoading && (
                <motion.div
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="mt-3 rounded-lg border border-accent/20 bg-accent/5 p-3 backdrop-blur-sm"
                >
                  <div className="mb-2 flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-muted">
                      <Languages className="h-3.5 w-3.5" /> Перевод на русский
                    </span>
                    <AiChip label={translationMode === "real" ? "OpenAI" : "ИИ"} />
                  </div>
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
                    {translation}
                  </p>
                </motion.div>
              )}
            </CardContent>
          </Card>

          {/* Comments analysis */}
          {commentsAnalysis && commentsAnalysis.mode === "none" && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <MessagesSquare className="h-4 w-4 text-accent" /> Анализ комментариев
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="py-2 text-sm text-muted">
                  {(commentsAnalysis as any).note ||
                    "Комментарии для этого кейса не собирались (контент добавлен вручную или загружен файлом)."}
                </p>
              </CardContent>
            </Card>
          )}
          {commentsAnalysis && commentsAnalysis.mode !== "none" && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <MessagesSquare className="h-4 w-4 text-accent" /> Анализ комментариев
                  <AiChip label={commentsAnalysis.mode === "real" ? "OpenAI" : "ИИ"} />
                </CardTitle>
                <p className="text-xs text-muted">
                  Оценка реакции аудитории и готовности вовлечься в схему
                </p>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                  <div>
                    <p className="text-[11px] uppercase tracking-wider text-muted">
                      Вероятность вовлечения аудитории
                    </p>
                    <p
                      className="mt-1 text-2xl font-semibold"
                      style={{ color: riskColor(commentsAnalysis.probability) }}
                    >
                      {engagement(commentsAnalysis.engagement)}
                    </p>
                    <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-surface">
                      <motion.div
                        initial={{ width: 0 }}
                        animate={{ width: `${commentsAnalysis.probability}%` }}
                        transition={{ duration: 0.6 }}
                        className="h-full rounded-full"
                        style={{ background: riskColor(commentsAnalysis.probability) }}
                      />
                    </div>
                    <p className="mt-1 text-[11px] text-muted">{commentsAnalysis.probability}% вероятность</p>

                    <div className="mt-4 space-y-2.5">
                      {(Object.keys(commentsAnalysis.signals) as (keyof CommentsAnalysis["signals"])[]).map(
                        (k) => (
                          <div key={k}>
                            <div className="mb-0.5 flex items-center justify-between text-[11px]">
                              <span className="text-slate-300">{SIGNAL_RU[k] || k}</span>
                              <span className="text-muted">{commentsAnalysis.signals[k]}%</span>
                            </div>
                            <div className="h-1.5 overflow-hidden rounded-full bg-surface">
                              <div
                                className="h-full rounded-full"
                                style={{
                                  width: `${commentsAnalysis.signals[k]}%`,
                                  background: riskColor(commentsAnalysis.signals[k]),
                                }}
                              />
                            </div>
                          </div>
                        )
                      )}
                    </div>
                  </div>

                  <div>
                    <p className="mb-2 text-[11px] uppercase tracking-wider text-muted">
                      Примеры комментариев
                    </p>
                    <div className="space-y-2">
                      {commentsAnalysis.sample_comments.map((c, i) => (
                        <div
                          key={i}
                          className="rounded-lg border border-border bg-surface/50 px-3 py-2"
                        >
                          <p className="text-xs text-slate-300">{c.text}</p>
                          <span className="mt-1 inline-block rounded bg-bg/60 px-1.5 py-0.5 text-[10px] text-accent">
                            {c.label}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Объяснение риска (объяснимость) */}
          {explain &&
            explain.status !== "not_found" &&
            (explain.channels.length > 0 ||
              explain.top_phrases.length > 0 ||
              explain.summary_ru) && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-accent" /> Объяснение риска
                    <span className="inline-flex items-center gap-1 rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent">
                      объяснимость
                    </span>
                  </CardTitle>
                  <p className="text-xs text-muted">
                    Из чего сложилась итоговая оценка: вклад каналов и ключевые сигналы
                  </p>
                </CardHeader>
                <CardContent>
                  {explain.summary_ru && (
                    <p className="mb-4 rounded-lg border border-accent/20 bg-accent/5 p-3 text-sm leading-relaxed text-slate-200">
                      {explain.summary_ru}
                    </p>
                  )}

                  {explain.channels.length > 0 && (
                    <div className="space-y-2.5">
                      <p className="text-[11px] uppercase tracking-wider text-muted">
                        Вклад каналов
                      </p>
                      {explain.channels.map((c) => (
                        <div key={c.channel_key}>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">{c.channel}</span>
                            <span className="text-muted">{c.contribution_pct}%</span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-surface">
                            <motion.div
                              initial={{ width: 0 }}
                              animate={{ width: `${c.contribution_pct}%` }}
                              transition={{ duration: 0.5 }}
                              className="h-full rounded-full"
                              style={{ background: riskColor(c.value) }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {explain.top_phrases.length > 0 && (
                    <div className="mt-4 border-t border-border pt-3">
                      <p className="mb-2 text-[11px] uppercase tracking-wider text-muted">
                        Топ-фразы и индикаторы
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {explain.top_phrases.map((p, i) => (
                          <span
                            key={i}
                            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface/60 px-2 py-1 text-[11px] text-slate-200"
                          >
                            {p.phrase}
                            <span className="text-[10px] text-accent">×{p.weight}</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}
        </div>

        {/* Right column */}
        <div className="space-y-4">
          {/* Analyst review */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-accent" /> Проверка аналитиком
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="mb-3 flex items-center justify-between text-xs">
                <span className="text-muted">{UI.common.verdict}</span>
                <Badge
                  variant={
                    data.analyst_verdict === "confirmed"
                      ? "low"
                      : data.analyst_verdict === "escalated"
                      ? "high"
                      : data.analyst_verdict === "dismissed"
                      ? "default"
                      : "outline"
                  }
                >
                  {verdict(data.analyst_verdict)}
                </Badge>
              </div>
              {data.assignee && (
                <p className="mb-3 text-[11px] text-muted">
                  Назначен на <span className="text-slate-300">{data.assignee}</span>
                </p>
              )}
              <div className="grid grid-cols-3 gap-2">
                <Button variant="secondary" size="sm" disabled={busy} onClick={() => review("confirmed")} className="!border-success/30 !text-success">
                  <Check className="h-3.5 w-3.5" /> {UI.common.confirm}
                </Button>
                <Button variant="secondary" size="sm" disabled={busy} onClick={() => review("escalated")} className="!border-warning/30 !text-warning">
                  <ArrowUpCircle className="h-3.5 w-3.5" /> {UI.common.escalate}
                </Button>
                <Button variant="secondary" size="sm" disabled={busy} onClick={() => review("dismissed")}>
                  <X className="h-3.5 w-3.5" /> {UI.common.dismiss}
                </Button>
              </div>
              {data.review_notes && (
                <p className="mt-3 rounded-lg border border-border bg-surface/50 p-2.5 text-[11px] text-slate-400">
                  {data.review_notes}
                </p>
              )}

              {activity && activity.items.length > 0 && (
                <div className="mt-4 border-t border-border pt-3">
                  <p className="mb-2 flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-muted">
                    <History className="h-3.5 w-3.5" /> Активность
                  </p>
                  <div className="relative space-y-2.5 border-l border-border pl-3">
                    {activity.items.slice(0, 6).map((e: any) => (
                      <div key={e.id} className="relative">
                        <span
                          className="absolute -left-[15px] top-1 h-2 w-2 rounded-full ring-2 ring-card"
                          style={{ background: e.kind === "review" ? "#a855f7" : e.kind === "ingest" ? "#38bdf8" : "#64748b" }}
                        />
                        <p className="text-[11px] leading-snug text-slate-300">{e.message}</p>
                        <p className="text-[10px] text-muted">
                          {e.actor} · {formatDateTime(e.created_at)}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Overview + Risk / Manipulation index */}
          <Card>
            <CardContent className="pt-5">
              <div className="flex items-center gap-4">
                <RiskGauge score={data.risk_score} />
                <div className="space-y-2">
                  <div>
                    <p className="text-[10px] uppercase tracking-wider text-muted">{UI.common.confidence}</p>
                    <p className="text-lg font-semibold text-slate-100">{data.confidence}%</p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wider text-muted">{UI.common.category}</p>
                    <p className="text-sm font-medium text-slate-200">{cat(data.category)}</p>
                  </div>
                </div>
              </div>

              {/* Risk + Manipulation index headline */}
              {manip && (
                <div className="mt-4 rounded-lg border border-border bg-surface/50 p-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5 text-[11px] text-muted">
                      <Gauge className="h-3.5 w-3.5" /> {UI.common.risk} / {UI.common.manipulation}
                    </div>
                    <AiChip label={manip.mode === "real" ? "OpenAI" : "ИИ"} />
                  </div>
                  <p className="mt-1 text-lg font-semibold">
                    <span style={{ color: riskColor(data.risk_score) }}>{data.risk_score}</span>
                    <span className="text-muted"> / </span>
                    <span style={{ color: riskColor(manip.index) }}>{manip.index}</span>
                  </p>
                  <div className="mt-3 space-y-2">
                    {manip.breakdown.map((b, i) => (
                      <div key={i}>
                        <div className="mb-0.5 flex items-center justify-between text-[11px]">
                          <span className="text-slate-300">{manipFactor(b.factor)}</span>
                          <span className="text-muted">{b.score}</span>
                        </div>
                        <div className="h-1.5 overflow-hidden rounded-full bg-bg">
                          <div
                            className="h-full rounded-full"
                            style={{ width: `${b.score}%`, background: riskColor(b.score) }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="mt-4 grid grid-cols-2 gap-2">
                <StatPill label={UI.common.platform} value={data.video?.platform || "—"} />
                <StatPill label={UI.common.author} value={data.account ? `@${data.account.username}` : "—"} />
                <StatPill label={UI.common.views} value={compactNumber(data.video?.views || 0)} />
                <StatPill label={UI.common.published} value={formatDate(data.video?.publish_date)} />
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 text-center">
                <Metric icon={Eye} value={compactNumber(data.video?.views || 0)} label={UI.common.views} />
                <Metric icon={Heart} value={compactNumber(data.video?.likes || 0)} label="Лайки" />
                <Metric icon={Share2} value={compactNumber(data.video?.shares || 0)} label="Репосты" />
              </div>
              {data.city && (
                <div className="mt-3 flex items-center gap-1.5 text-xs text-muted">
                  <MapPin className="h-3.5 w-3.5" /> {data.city}, {data.country}
                </div>
              )}
              {data.campaign_id && (
                <Link
                  href={`/campaigns/${data.campaign_id}`}
                  className="mt-3 flex items-center justify-between rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-xs text-accent hover:bg-accent/10"
                >
                  <span className="flex items-center gap-1.5">
                    <Network className="h-3.5 w-3.5" /> {data.campaign_name}
                  </span>
                  <span>К кампании →</span>
                </Link>
              )}
            </CardContent>
          </Card>

          {/* Damage assessment */}
          {dmg && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-accent" /> Оценка потенциального ущерба
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center justify-between">
                  <Badge
                    variant={
                      dmg.level === "critical" || dmg.level === "high"
                        ? "high"
                        : dmg.level === "medium"
                        ? "medium"
                        : "low"
                    }
                  >
                    {damage(dmg.level)}
                  </Badge>
                  <span className="text-lg font-semibold" style={{ color: riskColor(dmg.score) }}>
                    {dmg.score}
                  </span>
                </div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface">
                  <motion.div
                    initial={{ width: 0 }}
                    animate={{ width: `${dmg.score}%` }}
                    transition={{ duration: 0.6 }}
                    className="h-full rounded-full"
                    style={{ background: riskColor(dmg.score) }}
                  />
                </div>
                <div className="mt-3 space-y-2">
                  {dmg.factors.map((f, i) => (
                    <div
                      key={i}
                      className="flex items-center justify-between rounded-lg border border-border bg-surface/50 px-3 py-2 text-xs"
                    >
                      <span className="text-slate-400">{f.label}</span>
                      <span className="font-medium text-slate-200">{f.value}</span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {/* Threat growth forecast */}
          {forecast && forecast.current_views > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <TrendingUp className="h-4 w-4 text-accent" /> Прогноз роста угрозы
                  <AiChip label={forecast.mode === "real" ? "OpenAI" : "ИИ"} />
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-lg border border-border bg-surface/50 py-2">
                    <p className="text-[10px] text-muted">Сейчас</p>
                    <p className="mt-0.5 text-sm font-semibold text-slate-100">
                      {compactNumber(forecast.current_views)}
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-surface/50 py-2">
                    <p className="text-[10px] text-muted">Через 7 дней</p>
                    <p className="mt-0.5 text-sm font-semibold text-warning">
                      {compactNumber(forecast.reach_7d)}
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-surface/50 py-2">
                    <p className="text-[10px] text-muted">Через 30 дней</p>
                    <p className="mt-0.5 text-sm font-semibold text-danger">
                      {compactNumber(forecast.reach_30d)}
                    </p>
                  </div>
                </div>
                {forecast.narrative && (
                  <p className="mt-3 text-xs leading-relaxed text-slate-400">{forecast.narrative}</p>
                )}
              </CardContent>
            </Card>
          )}

          {/* Entities */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Link2 className="h-4 w-4 text-accent" /> {UI.common.entities} ({data.entities.length})
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {data.entities.length === 0 && (
                <p className="py-3 text-center text-xs text-muted">Сущности не извлечены</p>
              )}
              {data.entities.map((e) => (
                <Link
                  key={e.id}
                  href={`/entities/${e.id}`}
                  className="flex items-center gap-2 rounded-lg border border-border bg-surface/50 px-3 py-2 hover:border-accent/30"
                >
                  <Badge variant="outline">{etype(e.type)}</Badge>
                  <span className="flex-1 truncate font-mono text-xs text-slate-200">{e.value}</span>
                  <RiskPill score={e.risk} />
                </Link>
              ))}
            </CardContent>
          </Card>

          {/* Similar investigations (from /similar) */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <GitCompareArrows className="h-4 w-4 text-accent" /> {UI.common.relatedCases}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {(similar?.items || []).map((r) => (
                <Link
                  key={r.case_id}
                  href={`/cases/${r.case_id}`}
                  className="block rounded-lg border border-border bg-surface/50 p-2.5 hover:border-accent/30"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-accent">{r.case_id}</span>
                    <span className="text-[11px] font-semibold text-slate-200">
                      {Math.round(r.similarity * 100)}% {UI.common.similarity.toLowerCase()}
                    </span>
                  </div>
                  <p className="mt-1 truncate text-xs text-slate-300">{r.title}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <Badge variant="outline">{cat(r.category)}</Badge>
                    <RiskPill score={r.risk_score} />
                  </div>
                  <p className="mt-1 text-[11px] text-muted">{r.reason}</p>
                </Link>
              ))}
              {similar && similar.items.length === 0 && (
                <p className="py-3 text-center text-xs text-muted">{UI.common.noResults}</p>
              )}
              {!similar && <Skeleton className="h-20 w-full" />}
            </CardContent>
          </Card>

          {/* Перезаливы / дубликаты — скрыто, если пусто и нет note */}
          {duplicates &&
            (duplicates.items.length > 0 || duplicates.note) && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Files className="h-4 w-4 text-accent" /> Перезаливы / дубликаты
                  </CardTitle>
                  <p className="text-xs text-muted">
                    Похожие ролики по перцептивному хешу изображения
                  </p>
                </CardHeader>
                <CardContent className="space-y-2">
                  {duplicates.items.map((d, i) => {
                    const inner = (
                      <>
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-[11px] text-accent">
                            {d.case_id || `видео ${d.video_id}`}
                          </span>
                          <span className="text-[11px] font-semibold text-slate-200">
                            {d.similarity_pct}% совпадение
                          </span>
                        </div>
                        {d.account && (
                          <p className="mt-1 truncate text-xs text-slate-300">@{d.account}</p>
                        )}
                      </>
                    );
                    return d.case_id ? (
                      <Link
                        key={i}
                        href={`/cases/${d.case_id}`}
                        className="block rounded-lg border border-border bg-surface/50 p-2.5 hover:border-accent/30"
                      >
                        {inner}
                      </Link>
                    ) : (
                      <div
                        key={i}
                        className="rounded-lg border border-border bg-surface/50 p-2.5"
                      >
                        {inner}
                      </div>
                    );
                  })}
                  {duplicates.items.length === 0 && duplicates.note && (
                    <p className="py-2 text-center text-xs text-muted">{duplicates.note}</p>
                  )}
                </CardContent>
              </Card>
            )}

          {/* Лицензия и юрисдикция */}
          {licenseCheck && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Scale className="h-4 w-4 text-accent" /> Лицензия и юрисдикция
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center justify-between">
                  <Badge
                    variant={
                      licenseCheck.licensed === true
                        ? "low"
                        : licenseCheck.licensed === false
                        ? "high"
                        : "outline"
                    }
                  >
                    {licenseCheck.licensed === true
                      ? "Лицензирован"
                      : licenseCheck.licensed === false
                      ? "Нелицензионный"
                      : "Не применимо"}
                  </Badge>
                  {licenseCheck.category_ru && (
                    <span className="text-[11px] text-muted">{licenseCheck.category_ru}</span>
                  )}
                </div>

                <p className="mt-3 text-xs leading-relaxed text-slate-300">
                  {licenseCheck.verdict}
                </p>

                <div className="mt-3 space-y-2 border-t border-border pt-3 text-xs">
                  <div className="flex items-center justify-between rounded-lg border border-border bg-surface/50 px-3 py-2">
                    <span className="flex items-center gap-1.5 text-slate-400">
                      <MapPin className="h-3.5 w-3.5" /> Юрисдикция
                    </span>
                    <span className="font-medium text-slate-200">
                      {licenseCheck.jurisdiction.country}
                    </span>
                  </div>
                  <div className="flex items-center justify-between rounded-lg border border-border bg-surface/50 px-3 py-2">
                    <span className="flex items-center gap-1.5 text-slate-400">
                      <Landmark className="h-3.5 w-3.5" /> Регулятор
                    </span>
                    {licenseCheck.jurisdiction.url ? (
                      <a
                        href={licenseCheck.jurisdiction.url}
                        target="_blank"
                        rel="noreferrer"
                        className="font-medium text-accent hover:underline"
                      >
                        {licenseCheck.jurisdiction.regulator}
                      </a>
                    ) : (
                      <span className="font-medium text-slate-200">
                        {licenseCheck.jurisdiction.regulator}
                      </span>
                    )}
                  </div>
                </div>

                {licenseCheck.brands && licenseCheck.brands.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {licenseCheck.brands.map((b, i) => {
                      const high = (licenseCheck.high_risk_match || [])
                        .map((x) => x.toLowerCase())
                        .includes(b.toLowerCase());
                      return (
                        <span
                          key={i}
                          className={cn(
                            "inline-flex items-center rounded-md border px-2 py-1 text-[11px]",
                            high
                              ? "border-danger/30 bg-danger/10 text-danger"
                              : "border-border bg-surface/60 text-slate-200"
                          )}
                        >
                          {b}
                        </span>
                      );
                    })}
                  </div>
                )}

                <div className="mt-4 grid grid-cols-2 gap-2 border-t border-border pt-3">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={complaintLoading !== null}
                    onClick={() => generateComplaint("platform")}
                  >
                    <Building2 className="h-3.5 w-3.5" />
                    {complaintLoading === "platform" ? "Готовим…" : "Жалоба площадке"}
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={complaintLoading !== null}
                    onClick={() => generateComplaint("regulator")}
                    className="!border-warning/30 !text-warning"
                  >
                    <Landmark className="h-3.5 w-3.5" />
                    {complaintLoading === "regulator" ? "Готовим…" : "Жалоба регулятору"}
                  </Button>
                </div>

                {/* Сгенерированный текст обращения — раскрывающаяся панель */}
                {complaint && (
                  <div className="mt-3 overflow-hidden rounded-lg border border-accent/20 bg-accent/5">
                    <button
                      onClick={() => setComplaintOpen((v) => !v)}
                      className="flex w-full items-center justify-between px-3 py-2 text-left text-xs"
                    >
                      <span className="flex items-center gap-1.5 text-slate-200">
                        <FileText className="h-3.5 w-3.5 text-accent" />
                        {complaint.target === "regulator"
                          ? "Обращение в регулятор"
                          : "Запрос на блокировку (площадка)"}
                        {complaint.mode === "real" && <AiChip label="OpenAI" />}
                      </span>
                      <ChevronDown
                        className={cn(
                          "h-4 w-4 text-muted transition-transform",
                          complaintOpen && "rotate-180"
                        )}
                      />
                    </button>
                    <AnimatePresence initial={false}>
                      {complaintOpen && (
                        <motion.div
                          initial={{ height: 0, opacity: 0 }}
                          animate={{ height: "auto", opacity: 1 }}
                          exit={{ height: 0, opacity: 0 }}
                          className="overflow-hidden"
                        >
                          <div className="border-t border-accent/20 px-3 py-3">
                            <div className="mb-2 flex justify-end">
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={copyComplaint}
                              >
                                {complaintCopied ? (
                                  <>
                                    <Check className="h-3.5 w-3.5 text-success" /> Скопировано
                                  </>
                                ) : (
                                  <>
                                    <Copy className="h-3.5 w-3.5" /> Копировать
                                  </>
                                )}
                              </Button>
                            </div>
                            <pre className="max-h-80 overflow-y-auto whitespace-pre-wrap rounded-lg border border-border bg-bg/50 p-3 font-sans text-xs leading-relaxed text-slate-200">
                              {complaint.text}
                            </pre>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {/* Recommendations */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ListChecks className="h-4 w-4 text-accent" /> {UI.common.recommendations}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="space-y-2">
                {data.recommendations.map((r, i) => (
                  <li key={i} className="flex items-start gap-2 text-xs text-slate-300">
                    <span className="mt-1.5 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-accent" />
                    {r}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          {/* Comments / collaboration */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-accent" /> Заметки по кейсу
                {comments && comments.items.length > 0 && (
                  <span className="text-xs text-muted">({comments.items.length})</span>
                )}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-3">
                {(comments?.items || []).map((c) => (
                  <div key={c.id} className="flex gap-2.5">
                    <div className="grid h-7 w-7 flex-shrink-0 place-items-center rounded-full bg-accent/15 text-[10px] font-semibold uppercase text-accent">
                      {c.author.slice(0, 2)}
                    </div>
                    <div className="min-w-0 flex-1 rounded-lg border border-border bg-surface/50 px-3 py-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium text-slate-200">{c.author}</span>
                        <span className="text-[10px] text-muted">{formatDateTime(c.created_at)}</span>
                      </div>
                      <p className="mt-0.5 text-xs text-slate-300">{c.body}</p>
                    </div>
                  </div>
                ))}
                {comments && comments.items.length === 0 && (
                  <p className="py-2 text-center text-xs text-muted">Заметок пока нет</p>
                )}
              </div>
              <div className="mt-3 flex gap-2">
                <input
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && postComment()}
                  placeholder="Добавить заметку по расследованию…"
                  className="h-9 flex-1 rounded-lg border border-border bg-surface px-3 text-xs text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
                />
                <Button size="sm" onClick={postComment}>
                  Отправить
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      {/* AI Investigator slide-in panel */}
      <InvestigatorPanel
        caseId={id}
        open={investigatorOpen}
        onClose={() => setInvestigatorOpen(false)}
      />
    </div>
  );
}

// --- AI Investigator docked right panel -----------------------------------
interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  citations?: { label: string; ref: string }[];
}

const INVESTIGATOR_STARTERS = [
  "Почему кейс подозрительный?",
  "Какие доказательства самые важные?",
  "Какие сущности связаны?",
  "Какие действия рекомендуются?",
  "Почему риск высокий?",
];

function InvestigatorPanel({
  caseId,
  open,
  onClose,
}: {
  caseId: string;
  open: boolean;
  onClose: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      content: `Я ИИ-следователь по кейсу ${caseId}. Спросите, почему он подозрительный, какие доказательства ключевые, какие сущности связаны и какие действия рекомендуются. Каждый ответ основан на доказательствах платформы.`,
    },
  ]);
  const [input, setInput] = useState("");
  const [thinking, setThinking] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, thinking, open]);

  async function send(text: string) {
    const msg = text.trim();
    if (!msg || thinking) return;
    setMessages((m) => [...m, { role: "user", content: msg }]);
    setInput("");
    setThinking(true);
    try {
      const res = await apiPost<{ reply: string; citations: { label: string; ref: string }[] }>(
        "/ai/investigator",
        { case_id: caseId, message: msg }
      );
      setMessages((m) => [
        ...m,
        { role: "assistant", content: res.reply, citations: res.citations },
      ]);
    } catch {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: "Не удалось связаться с аналитическим движком. Повторите попытку." },
      ]);
    } finally {
      setThinking(false);
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 z-40 bg-black/50 backdrop-blur-sm"
          />
          <motion.div
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ type: "spring", damping: 28, stiffness: 280 }}
            className="fixed right-0 top-0 z-50 flex h-full w-full max-w-md flex-col border-l border-border bg-card/95 shadow-card backdrop-blur-sm"
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="flex items-center gap-2">
                <div className="grid h-8 w-8 place-items-center rounded-lg bg-accent/15 ring-1 ring-accent/30">
                  <Bot className="h-4 w-4 text-accent" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-slate-100">{UI.nav.copilot}</p>
                  <p className="flex items-center gap-1 text-[11px] text-muted">
                    <FileText className="h-3 w-3" /> {caseId}
                  </p>
                </div>
              </div>
              <button
                onClick={onClose}
                className="grid h-8 w-8 place-items-center rounded-lg border border-border text-muted hover:text-accent"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-4">
              {messages.map((m, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={`flex gap-3 ${m.role === "user" ? "flex-row-reverse" : ""}`}
                >
                  <div
                    className={`grid h-8 w-8 flex-shrink-0 place-items-center rounded-lg ${
                      m.role === "user"
                        ? "bg-surface ring-1 ring-border"
                        : "bg-accent/15 ring-1 ring-accent/30"
                    }`}
                  >
                    {m.role === "user" ? (
                      <User className="h-4 w-4 text-slate-300" />
                    ) : (
                      <Bot className="h-4 w-4 text-accent" />
                    )}
                  </div>
                  <div
                    className={`max-w-[80%] rounded-xl px-4 py-2.5 text-sm leading-relaxed ${
                      m.role === "user"
                        ? "bg-accent text-slate-950"
                        : "border border-border bg-surface/60 text-slate-200"
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{m.content}</p>
                    {m.citations && m.citations.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5 border-t border-border/60 pt-2">
                        {m.citations.map((c, j) => (
                          <Link
                            key={j}
                            href={c.ref}
                            className="rounded-md bg-bg/60 px-2 py-0.5 font-mono text-[10px] text-accent hover:underline"
                          >
                            {c.label}
                          </Link>
                        ))}
                      </div>
                    )}
                  </div>
                </motion.div>
              ))}
              {thinking && (
                <div className="flex gap-3">
                  <div className="grid h-8 w-8 place-items-center rounded-lg bg-accent/15 ring-1 ring-accent/30">
                    <Bot className="h-4 w-4 text-accent" />
                  </div>
                  <div className="flex items-center gap-1 rounded-xl border border-border bg-surface/60 px-4 py-3">
                    {[0, 1, 2].map((i) => (
                      <span
                        key={i}
                        className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent"
                        style={{ animationDelay: `${i * 0.15}s` }}
                      />
                    ))}
                  </div>
                </div>
              )}
              <div ref={endRef} />
            </div>

            <div className="border-t border-border p-4">
              <div className="mb-2 flex flex-wrap gap-1.5">
                {INVESTIGATOR_STARTERS.map((s) => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-3 py-1 text-[11px] text-slate-400 transition-colors hover:border-accent/30 hover:text-accent"
                  >
                    <Sparkles className="h-3 w-3" /> {s}
                  </button>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  send(input);
                }}
                className="flex gap-2"
              >
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder={UI.common.ask}
                  className="h-10 flex-1 rounded-lg border border-border bg-surface px-3 text-sm text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
                />
                <button
                  type="submit"
                  disabled={thinking}
                  className="grid h-10 w-10 place-items-center rounded-lg bg-accent text-slate-950 transition-colors hover:bg-accent-glow disabled:opacity-50"
                >
                  <Send className="h-4 w-4" />
                </button>
              </form>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}

function Metric({
  icon: Icon,
  value,
  label,
}: {
  icon: React.ComponentType<{ className?: string }>;
  value: string;
  label: string;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface/40 py-2">
      <Icon className="mx-auto h-3.5 w-3.5 text-muted" />
      <p className="mt-1 text-sm font-semibold text-slate-100">{value}</p>
      <p className="text-[10px] text-muted">{label}</p>
    </div>
  );
}

function CaseSkeleton() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-10 w-1/2" />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-72 w-full" />
        </div>
        <div className="space-y-4">
          <Skeleton className="h-56 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      </div>
    </div>
  );
}
