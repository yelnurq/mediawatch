"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import { Radio, ChevronRight } from "lucide-react";

interface LiveEvent {
  kind?: string;
  actor?: string;
  message?: string;
  case_id?: string | number;
  created_at?: string;
  _id: number;
}

const MAX_EVENTS = 12;

function timeLabel(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

export function LiveTicker() {
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const counterRef = useRef(0);
  const esRef = useRef<EventSource | null>(null);
  const reconnectRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let closed = false;

    const connect = () => {
      if (closed) return;
      try {
        const es = new EventSource("/backend/api/stream");
        esRef.current = es;

        es.onopen = () => {
          if (!closed) setConnected(true);
        };

        es.onmessage = (e) => {
          if (closed) return;
          let payload: Omit<LiveEvent, "_id">;
          try {
            payload = JSON.parse(e.data);
          } catch {
            return;
          }
          counterRef.current += 1;
          const evt: LiveEvent = { ...payload, _id: counterRef.current };
          setEvents((prev) => [evt, ...prev].slice(0, MAX_EVENTS));
        };

        es.onerror = () => {
          setConnected(false);
          try {
            es.close();
          } catch {
            /* noop */
          }
          if (closed) return;
          // тихое переподключение
          if (reconnectRef.current) clearTimeout(reconnectRef.current);
          reconnectRef.current = setTimeout(connect, 4000);
        };
      } catch {
        if (closed) return;
        if (reconnectRef.current) clearTimeout(reconnectRef.current);
        reconnectRef.current = setTimeout(connect, 4000);
      }
    };

    connect();

    return () => {
      closed = true;
      if (reconnectRef.current) clearTimeout(reconnectRef.current);
      try {
        esRef.current?.close();
      } catch {
        /* noop */
      }
    };
  }, []);

  return (
    <div className="mb-4 overflow-hidden rounded-xl border border-border bg-card/80 shadow-card backdrop-blur-sm">
      <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
        <span className="relative flex h-2.5 w-2.5 items-center justify-center">
          <span
            className={`absolute inline-flex h-full w-full rounded-full ${
              connected ? "animate-ping bg-success/70" : "bg-muted/50"
            }`}
          />
          <span
            className={`relative inline-flex h-2 w-2 rounded-full ${
              connected ? "bg-success" : "bg-muted"
            }`}
          />
        </span>
        <Radio className="h-4 w-4 text-accent" />
        <span className="text-xs font-semibold text-slate-200">
          В реальном времени
        </span>
        <span className="text-[11px] text-muted">Живая лента угроз</span>
        <span className="ml-auto text-[11px] text-muted">
          {connected ? "Подключено" : "Переподключение…"}
        </span>
      </div>

      <div className="max-h-64 divide-y divide-border/60 overflow-y-auto">
        <AnimatePresence initial={false}>
          {events.length === 0 ? (
            <motion.div
              key="empty"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="px-4 py-5 text-center text-xs text-muted"
            >
              Ожидание событий…
            </motion.div>
          ) : (
            events.map((evt) => {
              const inner = (
                <div className="flex items-center gap-2.5 px-4 py-2.5">
                  <span className="inline-flex h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                  {evt.kind && (
                    <span className="shrink-0 rounded-md border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wide text-accent">
                      {evt.kind}
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs text-slate-200">
                      {evt.message || "Новое событие"}
                    </p>
                    <p className="truncate text-[11px] text-muted">
                      {evt.actor ? `${evt.actor} · ` : ""}
                      {timeLabel(evt.created_at)}
                      {evt.case_id ? ` · кейс ${evt.case_id}` : ""}
                    </p>
                  </div>
                  {evt.case_id ? (
                    <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted" />
                  ) : null}
                </div>
              );

              return (
                <motion.div
                  key={evt._id}
                  layout
                  initial={{ opacity: 0, y: -8, backgroundColor: "rgba(56,189,248,0.08)" }}
                  animate={{ opacity: 1, y: 0, backgroundColor: "rgba(56,189,248,0)" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.45 }}
                >
                  {evt.case_id ? (
                    <Link
                      href={`/cases/${evt.case_id}`}
                      className="block transition-colors hover:bg-surface/60"
                    >
                      {inner}
                    </Link>
                  ) : (
                    <div>{inner}</div>
                  )}
                </motion.div>
              );
            })
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

export default LiveTicker;
