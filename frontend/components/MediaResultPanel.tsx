"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, ChevronDown, ChevronRight } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { cat } from "@/lib/i18n";

// Platform badge colours.
const PLATFORM_COLOR: Record<string, string> = {
  Telegram: "#ef4444", telegram: "#ef4444",
  TikTok: "#a855f7", tiktok: "#a855f7",
  Instagram: "#ec4899", instagram: "#ec4899",
  YouTube: "#ef4444", youtube: "#ef4444",
};

// Speech-keyword highlighting in the transcript.
const RISK_KEYWORDS = [
  "казино", "бонус", "промокод", "ставк", "депозит", "выигрыш", "пирамид",
  "инвестиц", "реферал", "гарантированн", "букмекер", "1xbet", "mostbet",
  "pin-up", "pinco", "slotica", "melbet", "1win",
];

const CHANNELS: [string, string, string][] = [
  ["🎤", "Речь", "speech"],
  ["🔊", "Аудио", "audio"],
  ["👁", "Визуал", "visual"],
  ["📝", "OCR", "ocr"],
  ["📊", "Метаданные", "metadata"],
  ["🌐", "Сеть", "network"],
];

function barColor(v: number): string {
  if (v >= 85) return "#ef4444";
  if (v >= 70) return "#f97316";
  if (v >= 50) return "#eab308";
  return "#22c55e";
}

function riskTier(score: number): { label: string; color: string } {
  if (score >= 85) return { label: "КРИТИЧЕСКИЙ", color: "#ef4444" };
  if (score >= 70) return { label: "ВЫСОКИЙ", color: "#f97316" };
  if (score >= 50) return { label: "СРЕДНИЙ", color: "#eab308" };
  return { label: "НИЗКИЙ", color: "#22c55e" };
}

function highlight(text: string) {
  if (!text) return null;
  const re = new RegExp(`(${RISK_KEYWORDS.join("|")})`, "gi");
  return text.split(re).map((p, i) =>
    RISK_KEYWORDS.some((k) => p.toLowerCase().startsWith(k)) ? (
      <mark key={i} className="rounded bg-yellow-400/30 px-0.5 text-yellow-200">{p}</mark>
    ) : (
      <span key={i}>{p}</span>
    ),
  );
}

function Collapsible({
  title, children, defaultOpen = false,
}: { title: string; children: React.ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-lg border border-border bg-surface/40">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-slate-200"
      >
        <span>{title}</span>
        {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
      </button>
      {open && <div className="border-t border-border px-3 py-2">{children}</div>}
    </div>
  );
}

function buildReport(res: any): string {
  const lines = [
    `AI Media Watch — отчёт`,
    `Дело: ${res.case_id || "—"}`,
    `Платформа: ${res.platform || res.media_kind || "—"}`,
    `Риск: ${Math.round(res.risk_score || 0)}% (${riskTier(res.risk_score || 0).label})`,
    `Категория: ${res.category || "—"}`,
    res.brands?.length ? `Бренды: ${res.brands.join(", ")}` : "",
    res.transcript ? `Речь: ${(res.transcript || "").slice(0, 400)}` : "",
    res.ocr_text ? `Экран (OCR): ${(res.ocr_text || "").slice(0, 300)}` : "",
    `Вердикт: ${res.verdict || res.summary || "—"}`,
  ];
  return lines.filter(Boolean).join("\n");
}

export function MediaResultPanel({ res }: { res: any }) {
  const [copied, setCopied] = useState(false);
  if (!res) return null;
  const tier = riskTier(res.risk_score || 0);
  const platform = res.platform || (res.media_kind === "video" ? "Video" : res.media_kind) || "media";
  const pColor = PLATFORM_COLOR[platform] || "#64748b";
  const bd = res.risk_breakdown || {};
  const verdict = res.verdict || res.summary || "";

  return (
    <div className="space-y-3">
      {/* A — header */}
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface/40 p-3">
        <span className="rounded px-2 py-0.5 text-[11px] font-semibold text-white" style={{ background: pColor }}>
          {platform}
        </span>
        {res.case_id && (
          <Link href={`/cases/${res.case_id}`} className="font-mono text-xs text-accent hover:underline">
            {res.case_id}
          </Link>
        )}
        <span className="text-[11px] text-muted">{cat(res.category)}</span>
        <div className="ml-auto flex items-center gap-2">
          <div
            className="grid h-14 w-14 place-items-center rounded-full text-base font-bold text-white"
            style={{ background: tier.color }}
            title={`Риск ${Math.round(res.risk_score || 0)}%`}
          >
            {Math.round(res.risk_score || 0)}
          </div>
          <span className="text-xs font-semibold" style={{ color: tier.color }}>{tier.label}</span>
        </div>
      </div>

      {/* B — multimodal breakdown (the WOW block, first thing analyst sees) */}
      <Card className="p-3">
        <p className="mb-2 text-xs font-semibold text-slate-200">
          Мультимодальный разбор — какой канал поймал мошенничество
        </p>
        <div className="space-y-1.5">
          {CHANNELS.map(([emoji, label, key]) => {
            const v = Math.round(Number(bd[key]) || 0);
            return (
              <div key={key} className="flex items-center gap-2" title={`Обнаружено по «${label}»: ${v}%`}>
                <span className="w-28 shrink-0 text-[11px] text-slate-300">{emoji} {label}</span>
                <div className="h-2.5 flex-1 overflow-hidden rounded bg-bg/60">
                  <div className="h-2.5 rounded transition-all" style={{ width: `${Math.min(100, v)}%`, background: barColor(v) }} />
                </div>
                <span className="w-8 text-right text-[11px] tabular-nums text-slate-400">{v}</span>
              </div>
            );
          })}
        </div>
        {res.video && (
          <p className="mt-2 text-[10px] text-muted">
            Проанализировано {res.video.frames_analyzed ?? 0} кадров · длительность{" "}
            {Math.round(res.video.duration ?? 0)}с
            {res.video.has_transcript ? " · речь распознана" : ""}
          </p>
        )}
      </Card>

      {/* C — transcript (highlighted) */}
      {res.transcript && (
        <Collapsible title="🎤 Расшифровка речи" defaultOpen>
          <p className="text-[11px] leading-relaxed text-slate-300">
            {highlight((res.transcript || "").slice(0, 2000))}
          </p>
        </Collapsible>
      )}

      {/* D — vision */}
      <Collapsible
        title={`👁 Визуальный анализ${res.vision_mode === "ollama" ? " (Ollama llava)" : res.vision_mode === "real" ? " (GPT-4o Vision)" : ""}`}
        defaultOpen={(res.brands?.length || 0) > 0}
      >
        {(res.brands?.length || 0) > 0 || (res.objects?.length || 0) > 0 ? (
          <>
            {res.brands?.length > 0 && (
              <div className="mb-2">
                <p className="mb-1 text-[10px] text-muted">Бренды казино / букмекеров:</p>
                <div className="flex flex-wrap gap-1">
                  {res.brands.map((b: string, i: number) => (
                    <span key={i} className="rounded-full border border-danger/50 bg-danger/10 px-2 py-0.5 text-[10px] font-medium text-danger">
                      {b} ⚠️
                    </span>
                  ))}
                </div>
              </div>
            )}
            {res.objects?.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {res.objects.slice(0, 16).map((o: string, i: number) => (
                  <span key={i} className="rounded border border-border bg-bg/60 px-1.5 py-0.5 text-[10px] text-slate-300">{o} 🎯</span>
                ))}
              </div>
            )}
          </>
        ) : (
          <p className="text-[11px] text-muted">Визуальных маркеров мошенничества не обнаружено</p>
        )}
      </Collapsible>

      {/* E — OCR */}
      <Collapsible title="📝 Текст на экране (OCR)">
        {res.ocr_text ? (
          <pre className="whitespace-pre-wrap break-words rounded bg-bg/60 p-2 font-mono text-[10px] text-slate-300">
            {(res.ocr_text || "").slice(0, 700)}
          </pre>
        ) : (
          <p className="text-[11px] text-muted">Текст на экране не обнаружен</p>
        )}
      </Collapsible>

      {/* F — verdict box */}
      {verdict && (
        <div className="rounded-lg border p-3 text-[11px] leading-relaxed text-slate-200"
             style={{ borderColor: tier.color + "66", background: tier.color + "14" }}>
          <span className="mr-1 font-semibold" style={{ color: tier.color }}>Вердикт:</span>
          {verdict}
        </div>
      )}

      {/* G — actions */}
      <div className="flex flex-col gap-2 sm:flex-row">
        {res.case_id && (
          <Link href={`/cases/${res.case_id}`} className="flex-1">
            <Button className="w-full">→ Открыть расследование <ArrowRight className="h-4 w-4" /></Button>
          </Link>
        )}
        <Button
          variant="ghost"
          className="flex-1 border border-border"
          onClick={() => {
            navigator.clipboard?.writeText(buildReport(res)).then(
              () => { setCopied(true); setTimeout(() => setCopied(false), 2000); },
              () => {},
            );
          }}
        >
          {copied ? "✓ Скопировано" : "📋 Копировать отчёт"}
        </Button>
      </div>
    </div>
  );
}
