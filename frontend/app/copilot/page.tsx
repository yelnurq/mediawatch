"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { motion } from "framer-motion";
import { Bot, Send, User, Sparkles, FileText, Database } from "lucide-react";
import { apiGet, apiPost } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/page-header";

interface Message {
  role: "user" | "assistant";
  content: string;
  citations?: { label: string; ref: string }[];
  ai?: boolean;
}

type Mode = "all" | "case";

// Стартовые вопросы для режима «Конкретный кейс».
const CASE_STARTERS = [
  "Почему это подозрительно?",
  "Объясни оценку риска.",
  "Покажи связанные сущности.",
  "Сделай сводку по кампании.",
  "Какие рекомендуемые действия?",
];

// Резервные стартовые вопросы для режима «Весь массив данных»,
// если эндпоинт /ai/analyst/suggestions недоступен.
const ALL_STARTERS_FALLBACK = [
  "Покажи все кейсы с этим кошельком",
  "Сводка угроз за неделю",
  "Кто оператор крупнейшей сети",
  "Какие сущности встречаются чаще всего",
  "Сделай общую сводку по платформе",
];

function CopilotInner() {
  const sp = useSearchParams();
  const caseId = sp.get("case");

  // Если кейс передан в query — стартуем в режиме кейса, иначе по всему массиву.
  const [mode, setMode] = useState<Mode>(caseId ? "case" : "all");
  const [allStarters, setAllStarters] = useState<string[]>(ALL_STARTERS_FALLBACK);
  const [input, setInput] = useState("");
  const [thinking, setThinking] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  const greetingFor = (m: Mode): Message => ({
    role: "assistant",
    content:
      m === "case" && caseId
        ? `Я работаю в контексте кейса ${caseId}. Спросите, почему он подозрителен, попросите объяснить оценку риска, перечислить связанные сущности или сделать сводку по кампании.`
        : "Я ваш ИИ-следователь и анализирую весь массив данных платформы: кейсы, сущности, сети и угрозы. Спросите про кошелёк, оператора сети, сводку угроз за период — каждый ответ опирается на доказательную базу и сопровождается ссылками на кейсы.",
  });

  const [messages, setMessages] = useState<Message[]>([greetingFor(caseId ? "case" : "all")]);

  // Подгружаем стартовые вопросы для режима «Весь массив данных».
  useEffect(() => {
    let active = true;
    apiGet<{ suggestions?: string[] }>("/ai/analyst/suggestions")
      .then((res) => {
        if (active && res?.suggestions && res.suggestions.length > 0) {
          setAllStarters(res.suggestions);
        }
      })
      .catch(() => {
        /* используем резервные русские примеры */
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, thinking]);

  function switchMode(next: Mode) {
    if (next === mode || thinking) return;
    if (next === "case" && !caseId) return;
    setMode(next);
    setMessages([greetingFor(next)]);
  }

  async function send(text: string) {
    const msg = text.trim();
    if (!msg || thinking) return;
    setMessages((m) => [...m, { role: "user", content: msg }]);
    setInput("");
    setThinking(true);
    try {
      if (mode === "all" || !caseId) {
        // Режим «Весь массив данных» — анализ по всей платформе.
        try {
          const res = await apiPost<{ reply: string; citations: any[]; mode?: string }>(
            "/ai/analyst",
            { message: msg }
          );
          setMessages((m) => [
            ...m,
            {
              role: "assistant",
              content: res.reply,
              citations: res.citations,
              ai: res.mode === "real",
            },
          ]);
        } catch {
          const res = await apiPost<{ reply: string; citations: any[] }>("/copilot", {
            message: msg,
          });
          setMessages((m) => [
            ...m,
            { role: "assistant", content: res.reply, citations: res.citations },
          ]);
        }
      } else {
        // Режим «Конкретный кейс» — контекстный следователь.
        try {
          const res = await apiPost<{ reply: string; citations: any[]; mode?: string }>(
            "/ai/investigator",
            { message: msg, case_id: caseId }
          );
          setMessages((m) => [
            ...m,
            {
              role: "assistant",
              content: res.reply,
              citations: res.citations,
              ai: res.mode === "real",
            },
          ]);
        } catch {
          const res = await apiPost<{ reply: string; citations: any[] }>("/copilot", {
            message: msg,
            case_id: caseId,
          });
          setMessages((m) => [
            ...m,
            { role: "assistant", content: res.reply, citations: res.citations },
          ]);
        }
      }
    } catch {
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          content: "Не удалось связаться с аналитическим движком. Попробуйте ещё раз.",
        },
      ]);
    } finally {
      setThinking(false);
    }
  }

  const starters = mode === "case" ? CASE_STARTERS : allStarters;

  return (
    <div>
      <PageHeader
        title="ИИ-следователь"
        subtitle="Диалоговый аналитик с опорой на доказательную базу платформы"
      >
        {caseId && (
          <Link
            href={`/cases/${caseId}`}
            className="flex items-center gap-1.5 rounded-lg border border-accent/30 bg-accent/5 px-3 py-1.5 text-xs text-accent"
          >
            <FileText className="h-3.5 w-3.5" /> {caseId}
          </Link>
        )}
      </PageHeader>

      {/* Переключатель режима анализа */}
      <div className="mb-3 inline-flex rounded-lg border border-border bg-surface p-1">
        <button
          onClick={() => switchMode("all")}
          className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
            mode === "all"
              ? "bg-accent text-slate-950"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          <Database className="h-3.5 w-3.5" /> Весь массив данных
        </button>
        <button
          onClick={() => switchMode("case")}
          disabled={!caseId}
          title={!caseId ? "Откройте кейс, чтобы анализировать его в контексте" : undefined}
          className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
            mode === "case"
              ? "bg-accent text-slate-950"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          <FileText className="h-3.5 w-3.5" /> Конкретный кейс
        </button>
      </div>

      <Card className="flex h-[calc(100vh-272px)] flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {messages.map((m, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              className={`flex gap-3 ${m.role === "user" ? "flex-row-reverse" : ""}`}
            >
              <div
                className={`grid h-8 w-8 flex-shrink-0 place-items-center rounded-lg ${
                  m.role === "user" ? "bg-surface ring-1 ring-border" : "bg-accent/15 ring-1 ring-accent/30"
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
                {m.ai && (
                  <span className="mt-2 inline-flex items-center gap-1 rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent">
                    <Sparkles className="h-2.5 w-2.5" /> ИИ
                  </span>
                )}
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
            {starters.map((s) => (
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
              placeholder={
                mode === "case"
                  ? "Спросить про этот кейс…"
                  : "Спросить ИИ-следователя по всему массиву данных…"
              }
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
      </Card>
    </div>
  );
}

export default function CopilotPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[600px] w-full" />}>
      <CopilotInner />
    </Suspense>
  );
}
