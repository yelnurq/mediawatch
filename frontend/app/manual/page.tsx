"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { UserPlus, FilePlus2, Loader2, CheckCircle2, ArrowRight, Sparkles, ImageUp, X, Layers, Upload, Link2 } from "lucide-react";
import { useApi, apiPost, apiUpload } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge, SeverityBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { cat, sev } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { MediaResultPanel } from "@/components/MediaResultPanel";

// Staged progress while a media analysis request is in flight (15–60s).
function AnalysisProgress() {
  const steps = ["Скачиваем видео…", "Транскрибируем речь…", "Анализируем кадры…", "Оцениваем риски…"];
  const [step, setStep] = useState(0);
  useEffect(() => {
    const t = [
      setTimeout(() => setStep(1), 5000),
      setTimeout(() => setStep(2), 20000),
      setTimeout(() => setStep(3), 40000),
    ];
    return () => t.forEach(clearTimeout);
  }, []);
  return (
    <div className="space-y-2 py-6">
      {steps.map((s, i) => (
        <div key={i} className={cn("flex items-center gap-2 text-xs",
          i < step ? "text-success" : i === step ? "text-accent" : "text-muted")}>
          {i < step ? <CheckCircle2 className="h-4 w-4" />
            : i === step ? <Loader2 className="h-4 w-4 animate-spin" />
            : <span className="h-4 w-4 rounded-full border border-border" />}
          {s}
        </div>
      ))}
    </div>
  );
}

const PLATFORMS = ["TikTok", "Instagram", "YouTube", "Telegram", "Facebook", "X"];

type ParsedPostMetadata = {
  views?: number;
  likes?: number;
  shares?: number;
  country?: string;
};

const COUNT_VALUE = "([0-9][0-9\\s.,]*(?:\\s*(?:k|m|b|bn|к|тыс\\.?|тысяч[аи]?|млн\\.?|миллион(?:а|ов)?|млрд\\.?))?)";
const META_LABELS = {
  views: "(?:views?|просмотр(?:ов|а|ы)?|просм\\.?|показ(?:ов|а|ы)?)",
  likes: "(?:likes?|лайк(?:ов|а|и)?|понравилось|нравится)",
  shares: "(?:shares?|reposts?|репост(?:ов|а|ы)?|поделил(?:ись|ось)|пересылк(?:и|а|ок))",
};

const COUNTRY_ALIASES: Array<[string, string[]]> = [
  ["Kazakhstan", ["kazakhstan", "қазақстан", "казахстан", "kz"]],
  ["Russia", ["russia", "россия", "рф"]],
  ["United States", ["united states", "usa", "u.s.a", "сша"]],
  ["United Kingdom", ["united kingdom", "uk", "u.k", "британия", "великобритания"]],
  ["United Arab Emirates", ["united arab emirates", "uae", "оаэ", "дубай", "dubai"]],
  ["Turkey", ["turkey", "турция"]],
  ["Ukraine", ["ukraine", "украина"]],
  ["India", ["india", "индия"]],
  ["Nigeria", ["nigeria", "нигерия"]],
  ["Cyprus", ["cyprus", "кипр"]],
  ["Singapore", ["singapore", "сингапур"]],
  ["Hong Kong", ["hong kong", "гонконг"]],
  ["Brazil", ["brazil", "бразилия"]],
  ["Philippines", ["philippines", "филиппины"]],
  ["Indonesia", ["indonesia", "индонезия"]],
];

function parseCompactNumber(raw: string): number | undefined {
  const normalized = raw.toLowerCase().replace(/\u00a0/g, " ").trim();
  const multiplier =
    /(?:млрд|bn|\bb\b)/i.test(normalized) ? 1_000_000_000 :
      /(?:млн|миллион|million|\bm\b)/i.test(normalized) ? 1_000_000 :
        /(?:тыс|тысяч|k|к)/i.test(normalized) ? 1_000 : 1;
  const numberPart = normalized.match(/[0-9][0-9\s.,]*/)?.[0]?.replace(/\s/g, "");
  if (!numberPart) return undefined;

  const comma = numberPart.lastIndexOf(",");
  const dot = numberPart.lastIndexOf(".");
  let numeric = numberPart;
  if (comma >= 0 && dot >= 0) {
    const decimal = comma > dot ? "," : ".";
    const thousands = decimal === "," ? "." : ",";
    numeric = numberPart.replace(new RegExp(`\\${thousands}`, "g"), "").replace(decimal, ".");
  } else if (comma >= 0) {
    const decimals = numberPart.length - comma - 1;
    numeric = multiplier > 1 || decimals !== 3 ? numberPart.replace(",", ".") : numberPart.replace(/,/g, "");
  } else if (dot >= 0) {
    const decimals = numberPart.length - dot - 1;
    numeric = multiplier > 1 || decimals !== 3 ? numberPart : numberPart.replace(/\./g, "");
  }

  const parsed = Number(numeric) * multiplier;
  return Number.isFinite(parsed) ? Math.max(0, Math.round(parsed)) : undefined;
}

function extractMetric(text: string, label: string): number | undefined {
  const afterValue = new RegExp(`${COUNT_VALUE}\\s*(?:${label})`, "i");
  const beforeValue = new RegExp(`${label}\\s*[:=\\-–—]?\\s*${COUNT_VALUE}`, "i");
  const match = text.match(afterValue) || text.match(beforeValue);
  return match ? parseCompactNumber(match[1]) : undefined;
}

function titleCaseCountry(value: string): string {
  return value
    .replace(/^#/, "")
    .trim()
    .replace(/\s+/g, " ")
    .replace(/\b\p{L}/gu, (m) => m.toUpperCase());
}

function extractCountry(text: string): string | undefined {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  for (const line of lines) {
    const match = line.match(/^(?:страна|country|location|локация|гео|geo|region|регион)\s*[:=|\-–—]\s*(.+)$/i);
    if (match?.[1]) {
      const value = match[1].split(/[;,|•]/)[0]?.trim();
      if (value) return titleCaseCountry(value);
    }
  }

  const haystack = text.toLowerCase();
  for (const [country, aliases] of COUNTRY_ALIASES) {
    if (aliases.some((alias) => new RegExp(`(^|[^\\p{L}\\p{N}])${alias.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}([^\\p{L}\\p{N}]|$)`, "iu").test(haystack))) {
      return country;
    }
  }
  return undefined;
}

function parsePostMetadata(fields: { title: string; url: string; transcript: string }): ParsedPostMetadata {
  const text = [fields.title, fields.url, fields.transcript].filter(Boolean).join("\n");
  if (!text.trim()) return {};
  return {
    views: extractMetric(text, META_LABELS.views),
    likes: extractMetric(text, META_LABELS.likes),
    shares: extractMetric(text, META_LABELS.shares),
    country: extractCountry(text),
  };
}

export default function ManualPage() {
  const [tab, setTab] = useState<"post" | "account" | "media" | "url" | "batch">("post");
  return (
    <div>
      <PageHeader
        title="Ручной ввод"
        subtitle="Добавляйте аккаунты и посты вручную — пост проходит тот же конвейер анализа и автоматически создаёт кейс"
      />
      <div className="mb-4 inline-flex gap-1 rounded-lg border border-border bg-surface p-1">
        <button
          onClick={() => setTab("post")}
          className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            tab === "post" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
        >
          <FilePlus2 className="h-3.5 w-3.5" /> Добавить пост / видео
        </button>
        <button
          onClick={() => setTab("account")}
          className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            tab === "account" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
        >
          <UserPlus className="h-3.5 w-3.5" /> Добавить аккаунт
        </button>
        <button
          onClick={() => setTab("media")}
          className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            tab === "media" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
        >
          <ImageUp className="h-3.5 w-3.5" /> Загрузить медиа
        </button>
        <button
          onClick={() => setTab("url")}
          className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            tab === "url" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
        >
          <Link2 className="h-3.5 w-3.5" /> Видео по ссылке
        </button>
        <button
          onClick={() => setTab("batch")}
          className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            tab === "batch" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
        >
          <Layers className="h-3.5 w-3.5" /> Массовый импорт
        </button>
      </div>

      {tab === "post" ? <PostForm /> : tab === "account" ? <AccountForm /> : tab === "media" ? <MediaForm /> : tab === "url" ? <UrlIngestForm /> : <BatchForm />}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="mb-1 block text-[11px] text-muted">{label}</label>
      {children}
    </div>
  );
}

function AccountForm() {
  const [f, setF] = useState({
    username: "", display_name: "", platform: "TikTok", followers: 0,
    country: "", city: "", verified: false, bio: "",
  });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setBusy(true); setErr(null); setDone(null);
    try {
      const r = await apiPost<any>("/manual/account", { ...f, followers: Number(f.followers) });
      setDone(r);
    } catch (e: any) {
      setErr(e?.message || "Ошибка");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="max-w-2xl">
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><UserPlus className="h-4 w-4 text-accent" /> Новый аккаунт</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Имя пользователя *"><Input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} placeholder="@username" /></Field>
          <Field label="Отображаемое имя"><Input value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
          <Field label="Платформа">
            <Select value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}>
              {PLATFORMS.map((p) => <option key={p} value={p}>{p}</option>)}
            </Select>
          </Field>
          <Field label="Подписчики"><Input type="number" value={f.followers} onChange={(e) => setF({ ...f, followers: Number(e.target.value) })} /></Field>
          <Field label="Страна"><Input value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} /></Field>
          <Field label="Город"><Input value={f.city} onChange={(e) => setF({ ...f, city: e.target.value })} /></Field>
        </div>
        <Field label="Описание профиля"><Input value={f.bio} onChange={(e) => setF({ ...f, bio: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input type="checkbox" checked={f.verified} onChange={(e) => setF({ ...f, verified: e.target.checked })} className="accent-accent" />
          Верифицированный аккаунт
        </label>
        <div className="flex items-center gap-3">
          <Button onClick={submit} disabled={busy || !f.username.trim()}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />} Создать аккаунт
          </Button>
          {err && <span className="text-xs text-danger">{err}</span>}
        </div>
        {done && (
          <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}
            className="flex items-center gap-2 rounded-lg border border-success/30 bg-success/5 p-3 text-xs">
            <CheckCircle2 className="h-4 w-4 text-success" />
            <span className="text-slate-200">
              {done.status === "exists" ? "Аккаунт уже существует" : "Аккаунт создан"}: </span>
            <Link href={`/accounts/${done.id}`} className="font-mono text-accent hover:underline">@{done.username}</Link>
          </motion.div>
        )}
      </CardContent>
    </Card>
  );
}

function PostForm() {
  const { data: accountsData } = useApi<{ items: any[] }>("/accounts");
  const [f, setF] = useState({
    platform: "TikTok", account_id: "", username: "", title: "", url: "",
    transcript: "", views: 0, likes: 0, shares: 0, city: "", country: "",
  });
  const [autoMeta, setAutoMeta] = useState<ParsedPostMetadata>({});
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  function updateWithParsedMetadata(patch: Partial<typeof f>) {
    const next = { ...f, ...patch };
    const parsed = parsePostMetadata(next);
    const merged = { ...next };
    if (parsed.views !== undefined && (next.views === 0 || next.views === autoMeta.views)) {
      merged.views = parsed.views;
    }
    if (parsed.likes !== undefined && (next.likes === 0 || next.likes === autoMeta.likes)) {
      merged.likes = parsed.likes;
    }
    if (parsed.shares !== undefined && (next.shares === 0 || next.shares === autoMeta.shares)) {
      merged.shares = parsed.shares;
    }
    if (parsed.country && (!next.country.trim() || next.country === autoMeta.country)) {
      merged.country = parsed.country;
    }
    setAutoMeta(parsed);
    setF(merged);
  }

  async function submit() {
    setBusy(true); setErr(null); setRes(null);
    try {
      const r = await apiPost<any>("/manual/post", {
        ...f,
        views: Number(f.views), likes: Number(f.likes), shares: Number(f.shares),
        account_id: f.account_id || undefined,
        username: f.account_id ? undefined : (f.username || undefined),
      });
      setRes(r);
    } catch (e: any) {
      setErr(e?.message || "Ошибка");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><FilePlus2 className="h-4 w-4 text-accent" /> Новый пост / видео</CardTitle>
          <p className="text-xs text-muted">Вставьте текст, субтитры или расшифровку речи — конвейер извлечёт сущности и оценит риск.</p>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Платформа">
              <Select value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}>
                {PLATFORMS.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </Field>
            <Field label="Аккаунт (из базы)">
              <Select value={f.account_id} onChange={(e) => setF({ ...f, account_id: e.target.value })}>
                <option value="">— новый / по нику —</option>
                {accountsData?.items.slice(0, 200).map((a) => (
                  <option key={a.id} value={a.id}>@{a.username} ({a.platform})</option>
                ))}
              </Select>
            </Field>
          </div>
          {!f.account_id && (
            <Field label="Ник автора (если нового аккаунта нет в базе)">
              <Input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} placeholder="@author" />
            </Field>
          )}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Заголовок (необязательно)"><Input value={f.title} onChange={(e) => updateWithParsedMetadata({ title: e.target.value })} /></Field>
            <Field label="Ссылка на пост/видео">
              <Input value={f.url} onChange={(e) => updateWithParsedMetadata({ url: e.target.value })} placeholder="https://..." />
            </Field>
          </div>
          <Field label="Текст / субтитры / расшифровка *">
            <textarea
              value={f.transcript}
              onChange={(e) => updateWithParsedMetadata({ transcript: e.target.value })}
              rows={6}
              placeholder="Пример: Гарантированный доход 20% в день! Пиши в Telegram @profit_vip, переводи на кошелёк 0x... Первым 100 участникам бонус!"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </Field>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Field label="Просмотры"><Input type="number" value={f.views} onChange={(e) => setF({ ...f, views: Number(e.target.value) })} /></Field>
            <Field label="Лайки"><Input type="number" value={f.likes} onChange={(e) => setF({ ...f, likes: Number(e.target.value) })} /></Field>
            <Field label="Репосты"><Input type="number" value={f.shares} onChange={(e) => setF({ ...f, shares: Number(e.target.value) })} /></Field>
            <Field label="Страна"><Input value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} /></Field>
          </div>
          <div className="flex items-center gap-3">
            <Button onClick={submit} disabled={busy || !f.transcript.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
              {busy ? "Анализ…" : "Проанализировать и создать кейс"}
            </Button>
            {err && <span className="text-xs text-danger">{err}</span>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Результат анализа</CardTitle>
        </CardHeader>
        <CardContent>
          {!res ? (
            <p className="py-10 text-center text-xs text-muted">
              Отправьте пост — здесь появятся риск, категория и связанные сущности.
            </p>
          ) : (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs text-accent">{res.case_id}</span>
                <SeverityBadge severity={res.severity} />
              </div>
              <div className="flex items-center gap-3">
                <RiskPill score={res.risk_score} />
                {res.manipulation_index != null && (
                  <span className="text-xs text-slate-300">Манипуляция: <b>{Math.round(res.manipulation_index)}</b></span>
                )}
              </div>
              <div className="text-xs">
                <span className="text-muted">Категория: </span>
                <Badge variant="outline">{cat(res.category)}</Badge>
              </div>
              <p className="rounded-lg border border-border bg-surface/40 p-2.5 text-[11px] leading-relaxed text-slate-300">
                {res.summary}
              </p>
              {res.entities?.length > 0 && (
                <div>
                  <p className="mb-1 text-[11px] text-muted">Извлечённые сущности ({res.entities.length}):</p>
                  <div className="flex flex-wrap gap-1">
                    {res.entities.slice(0, 8).map((v: string, i: number) => (
                      <span key={i} className="rounded border border-border bg-bg/60 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">{v}</span>
                    ))}
                  </div>
                </div>
              )}
              <Link href={`/cases/${res.case_id}`}>
                <Button variant="secondary" className="w-full">
                  Открыть кейс <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
            </motion.div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function MediaForm() {
  const { data: accountsData } = useApi<{ items: any[] }>("/accounts");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [f, setF] = useState({
    platform: "TikTok", account_id: "", username: "", caption: "",
  });
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  function pickFile(file: File | null) {
    if (preview) URL.revokeObjectURL(preview);
    setRes(null); setErr(null);
    setFile(file);
    if (file && file.type.startsWith("image/")) {
      setPreview(URL.createObjectURL(file));
    } else {
      setPreview(null);
    }
  }

  function onInput(e: React.ChangeEvent<HTMLInputElement>) {
    pickFile(e.target.files?.[0] ?? null);
  }

  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    pickFile(e.dataTransfer.files?.[0] ?? null);
  }

  const isImage = !!file && file.type.startsWith("image/");
  const isAudio = !!file && file.type.startsWith("audio/");

  async function submit() {
    if (!file) return;
    setBusy(true); setErr(null); setRes(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("platform", f.platform);
      fd.append("caption", f.caption);
      if (f.account_id) fd.append("account_id", f.account_id);
      else if (f.username.trim()) fd.append("username", f.username.trim());
      const r = await apiUpload<any>("/media/upload", fd);
      if (r?.status === "error") {
        setErr(r.error || "Не удалось обработать файл");
      } else {
        setRes(r);
      }
    } catch (e: any) {
      setErr(e?.message || "Ошибка");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><ImageUp className="h-4 w-4 text-accent" /> Загрузка медиафайла</CardTitle>
          <p className="text-xs text-muted">Видео / изображение / аудио прогоняется через мультимодальный анализ (Whisper API + GPT-4o Vision + OCR), затем тот же конвейер создаёт кейс. Сам файл не сохраняется.</p>
        </CardHeader>
        <CardContent className="space-y-3">
          <label
            onDragOver={(e) => e.preventDefault()}
            onDrop={onDrop}
            className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-surface/40 p-6 text-center transition-colors hover:border-accent/50 hover:bg-surface/70"
          >
            <input type="file" accept="video/*,image/*,audio/*,.mp4,.mov,.webm,.jpg,.png,.mp3,.m4a" onChange={onInput} className="hidden" />
            {file ? (
              <>
                {isImage && preview ? (
                  <img src={preview} alt="preview" className="max-h-48 rounded-lg border border-border object-contain" />
                ) : (
                  <div className="flex h-16 w-16 items-center justify-center rounded-lg border border-border bg-bg/60">
                    <ImageUp className="h-7 w-7 text-accent" />
                  </div>
                )}
                <span className="flex items-center gap-2 font-mono text-xs text-slate-200">
                  {file.name}
                  <button
                    type="button"
                    onClick={(e) => { e.preventDefault(); e.stopPropagation(); pickFile(null); }}
                    className="rounded p-0.5 text-muted hover:text-danger"
                    aria-label="Убрать файл"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </span>
                <span className="text-[11px] text-muted">{isAudio ? "Аудиофайл" : isImage ? "Изображение" : "Файл"} · {(file.size / 1024).toFixed(0)} КБ</span>
              </>
            ) : (
              <>
                <ImageUp className="h-8 w-8 text-muted" />
                <span className="text-xs text-slate-300">Перетащите файл сюда или нажмите для выбора</span>
                <span className="text-[11px] text-muted">Видео, изображения и аудио · видео разбирается как речь + кадры + OCR (≤50MB)</span>
              </>
            )}
          </label>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Платформа">
              <Select value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}>
                {PLATFORMS.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </Field>
            <Field label="Аккаунт (из базы)">
              <Select value={f.account_id} onChange={(e) => setF({ ...f, account_id: e.target.value })}>
                <option value="">— новый / по нику —</option>
                {accountsData?.items.slice(0, 200).map((a) => (
                  <option key={a.id} value={a.id}>@{a.username} ({a.platform})</option>
                ))}
              </Select>
            </Field>
          </div>
          {!f.account_id && (
            <Field label="Ник автора (необязательно)">
              <Input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} placeholder="@author" />
            </Field>
          )}
          <Field label="Подпись (необязательно)">
            <textarea
              value={f.caption}
              onChange={(e) => setF({ ...f, caption: e.target.value })}
              rows={3}
              placeholder="Текст, сопровождающий файл — будет добавлен к распознанному содержимому."
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </Field>
          <div className="flex items-center gap-3">
            <Button onClick={submit} disabled={busy || !file}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
              {busy ? "Анализ…" : "Проанализировать файл"}
            </Button>
            {err && <span className="text-xs text-danger">{err}</span>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Результат анализа</CardTitle>
        </CardHeader>
        <CardContent>
          {busy ? (
            <AnalysisProgress />
          ) : err ? (
            <div className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-xs text-danger">{err}</div>
          ) : res ? (
            <MediaResultPanel res={res} />
          ) : (
            <p className="py-10 text-center text-xs text-muted">
              Загрузите файл — здесь появятся риск, мультимодальный разбор и кейс.
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function UrlIngestForm() {
  const { data: accountsData } = useApi<{ items: any[] }>("/accounts");
  const [f, setF] = useState({ url: "", platform: "TikTok", account_id: "", username: "", caption: "" });
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const URL_PLATFORMS = ["TikTok", "YouTube", "Instagram"];

  async function submit() {
    setBusy(true); setErr(null); setRes(null);
    try {
      const r = await apiPost<any>("/media/ingest-url", {
        url: f.url.trim(),
        platform: f.platform,
        caption: f.caption || undefined,
        account_id: f.account_id || undefined,
        username: f.account_id ? undefined : (f.username.trim() || undefined),
      });
      if (r?.status === "error") setErr(r.error || "Не удалось обработать видео");
      else setRes(r);
    } catch (e: any) {
      setErr(e?.message || "Ошибка");
    } finally { setBusy(false); }
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Link2 className="h-4 w-4 text-accent" /> Видео по ссылке</CardTitle>
          <p className="text-xs text-muted">Вставьте ссылку на публичное видео TikTok/YouTube/Instagram — система скачает его, распознает речь (Whisper API), проанализирует кадры (GPT-4o Vision) и текст на экране (OCR), затем создаст кейс. Файл не сохраняется.</p>
        </CardHeader>
        <CardContent className="space-y-3">
          <Field label="Ссылка на видео *">
            <Input value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://www.tiktok.com/@.../video/..." />
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Платформа">
              <Select value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}>
                {URL_PLATFORMS.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </Field>
            <Field label="Аккаунт (из базы)">
              <Select value={f.account_id} onChange={(e) => setF({ ...f, account_id: e.target.value })}>
                <option value="">— новый / по нику —</option>
                {accountsData?.items.slice(0, 200).map((a) => <option key={a.id} value={a.id}>@{a.username} ({a.platform})</option>)}
              </Select>
            </Field>
          </div>
          {!f.account_id && (
            <Field label="Ник автора (необязательно)">
              <Input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} placeholder="@author" />
            </Field>
          )}
          <Field label="Подпись (необязательно)">
            <Input value={f.caption} onChange={(e) => setF({ ...f, caption: e.target.value })} placeholder="Контекст к видео" />
          </Field>
          <div className="flex items-center gap-3">
            <Button onClick={submit} disabled={busy || !f.url.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
              {busy ? "Скачивание и анализ…" : "Скачать и проанализировать"}
            </Button>
            {err && <span className="text-xs text-danger">{err}</span>}
          </div>
          <p className="text-[11px] text-muted">⚠️ Площадки могут блокировать сбор с дата-центровых IP (приватные/гео-видео). Лимит: ≤50MB на ролик + дневной лимит обработки.</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Мультимодальный разбор</CardTitle></CardHeader>
        <CardContent>
          {busy ? (
            <AnalysisProgress />
          ) : err ? (
            <div className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-xs text-danger">{err}</div>
          ) : res ? (
            <MediaResultPanel res={res} />
          ) : (
            <p className="py-10 text-center text-xs text-muted">Вставьте ссылку — здесь появятся риск, вклад каналов (речь/OCR/визуал) и кейс.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

const JSON_EXAMPLE = `{
  "items": [
    {
      "platform": "TikTok",
      "username": "@profit_vip",
      "title": "Лёгкий заработок",
      "transcript": "Гарантированный доход 20% в день! Пиши в Telegram @profit_vip.",
      "views": 12000,
      "likes": 800,
      "shares": 50
    },
    {
      "platform": "Telegram",
      "transcript": "Срочно переводи деньги на кошелёк, первым 100 участникам бонус!"
    }
  ]
}`;

function BatchForm() {
  const [mode, setMode] = useState<"json" | "csv">("json");
  const [json, setJson] = useState(JSON_EXAMPLE);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setBusy(true); setErr(null); setRes(null);
    try {
      let r: any;
      if (mode === "csv") {
        if (!file) { setErr("Выберите CSV-файл"); setBusy(false); return; }
        const fd = new FormData();
        fd.append("file", file);
        r = await apiUpload<any>("/manual/batch", fd);
      } else {
        let body: any;
        try {
          body = JSON.parse(json);
        } catch {
          setErr("Некорректный JSON. Ожидается объект вида {\"items\": [...]}.");
          setBusy(false);
          return;
        }
        r = await apiPost<any>("/manual/batch", body);
      }
      if (r?.status === "error") {
        setErr(r.message || "Не удалось выполнить импорт");
      } else {
        setRes(r);
      }
    } catch (e: any) {
      setErr(e?.message || "Ошибка");
    } finally {
      setBusy(false);
    }
  }

  const created: string[] = Array.isArray(res?.created) ? res.created : [];

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Layers className="h-4 w-4 text-accent" /> Массовый импорт постов</CardTitle>
          <p className="text-xs text-muted">
            Загрузите сразу несколько постов через JSON или CSV. Каждый элемент проходит тот же конвейер анализа и создаёт отдельный кейс. Лимит — 200 элементов за один вызов.
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="inline-flex gap-1 rounded-lg border border-border bg-surface p-1">
            <button
              onClick={() => { setMode("json"); setErr(null); }}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                mode === "json" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
            >
              <FilePlus2 className="h-3.5 w-3.5" /> JSON
            </button>
            <button
              onClick={() => { setMode("csv"); setErr(null); }}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                mode === "csv" ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200")}
            >
              <Upload className="h-3.5 w-3.5" /> CSV
            </button>
          </div>

          {mode === "json" ? (
            <Field label="JSON {items: [...]}">
              <textarea
                value={json}
                onChange={(e) => setJson(e.target.value)}
                rows={14}
                spellCheck={false}
                placeholder='{"items": [{"platform": "TikTok", "transcript": "..."}]}'
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 font-mono text-[11px] leading-relaxed text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
            </Field>
          ) : (
            <div className="space-y-2">
              <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-surface/40 p-6 text-center transition-colors hover:border-accent/50 hover:bg-surface/70">
                <input
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => { setFile(e.target.files?.[0] ?? null); setErr(null); }}
                  className="hidden"
                />
                {file ? (
                  <span className="flex items-center gap-2 font-mono text-xs text-slate-200">
                    {file.name}
                    <button
                      type="button"
                      onClick={(e) => { e.preventDefault(); e.stopPropagation(); setFile(null); }}
                      className="rounded p-0.5 text-muted hover:text-danger"
                      aria-label="Убрать файл"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </span>
                ) : (
                  <>
                    <Upload className="h-8 w-8 text-muted" />
                    <span className="text-xs text-slate-300">Перетащите CSV-файл сюда или нажмите для выбора</span>
                  </>
                )}
              </label>
              <p className="text-[11px] text-muted">
                Колонки: <span className="font-mono text-slate-400">platform, username, title, transcript, views, likes, shares</span>. Разделитель — запятая или точка с запятой. Обязательна колонка <span className="font-mono text-slate-400">transcript</span>.
              </p>
            </div>
          )}

          <div className="flex items-center gap-3">
            <Button onClick={submit} disabled={busy || (mode === "csv" && !file)}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Layers className="h-4 w-4" />}
              {busy ? "Импорт…" : "Импортировать"}
            </Button>
            {err && <span className="text-xs text-danger">{err}</span>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Результат импорта</CardTitle>
        </CardHeader>
        <CardContent>
          {!res ? (
            <p className="py-10 text-center text-xs text-muted">
              Отправьте данные — здесь появится список созданных кейсов и количество ошибок.
            </p>
          ) : (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-3">
              <div className="flex items-center gap-2 rounded-lg border border-success/30 bg-success/5 p-3 text-xs">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
                <span className="text-slate-200">Создано кейсов: <b>{created.length}</b></span>
              </div>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg border border-border bg-surface/40 p-2">
                  <div className="text-base font-semibold text-slate-100">{res.total ?? created.length}</div>
                  <div className="text-[10px] text-muted">Получено</div>
                </div>
                <div className="rounded-lg border border-border bg-surface/40 p-2">
                  <div className="text-base font-semibold text-success">{created.length}</div>
                  <div className="text-[10px] text-muted">Создано</div>
                </div>
                <div className="rounded-lg border border-border bg-surface/40 p-2">
                  <div className={cn("text-base font-semibold", res.failed ? "text-danger" : "text-slate-100")}>{res.failed ?? 0}</div>
                  <div className="text-[10px] text-muted">Ошибок</div>
                </div>
              </div>
              {res.message && (
                <p className="rounded-lg border border-border bg-surface/40 p-2.5 text-[11px] leading-relaxed text-slate-300">
                  {res.message}
                </p>
              )}
              {created.length > 0 && (
                <div>
                  <p className="mb-1 text-[11px] text-muted">
                    Созданные кейсы{created.length > 20 ? ` (первые 20 из ${created.length})` : ""}:
                  </p>
                  <div className="flex flex-col gap-1">
                    {created.slice(0, 20).map((id) => (
                      <Link
                        key={id}
                        href={`/cases/${id}`}
                        className="flex items-center justify-between rounded-md border border-border bg-bg/60 px-2 py-1.5 font-mono text-[11px] text-accent transition-colors hover:border-accent/50 hover:bg-surface/60"
                      >
                        {id}
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    ))}
                  </div>
                </div>
              )}
            </motion.div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
