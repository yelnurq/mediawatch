"use client";

import { useState } from "react";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import { Eye, Plus, Trash2, Power, BellRing, CheckCheck } from "lucide-react";
import { useApi, apiPost, apiDelete } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge, SeverityBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import { relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { WatchlistItem, AlertItem } from "@/lib/types";

const TYPE_RU: Record<string, string> = {
  keyword: "Ключевое слово",
  wallet: "Кошелёк",
  telegram: "Telegram",
  domain: "Домен",
  category: "Категория",
};
const wlType = (v: string) => TYPE_RU[v] || v;

export default function WatchlistsPage() {
  const { data, loading, error, reload } = useApi<{ items: WatchlistItem[] }>("/watchlists");
  const { data: alerts, reload: reloadAlerts } = useApi<{ items: AlertItem[]; unread: number; total: number }>(
    "/alerts?limit=40"
  );
  const [term, setTerm] = useState("");
  const [type, setType] = useState("keyword");
  const [severity, setSeverity] = useState("high");

  async function add() {
    if (!term.trim()) return;
    await apiPost("/watchlists", { term, type, severity });
    setTerm("");
    reload();
  }
  async function toggle(id: string) {
    await apiPost(`/watchlists/${id}/toggle`, {});
    reload();
  }
  async function remove(id: string) {
    await apiDelete(`/watchlists/${id}`);
    reload();
  }
  async function readAll() {
    await apiPost("/alerts/read-all", {});
    reloadAlerts();
  }

  return (
    <div>
      <PageHeader
        title="Списки наблюдения и оповещения"
        subtitle="Задайте приоритетные термины — совпадения формируют оповещения по мере сбора видео"
      >
        {alerts && alerts.unread > 0 && (
          <Badge variant="critical" className="animate-pulse-ring">
            {alerts.unread} непрочитанных
          </Badge>
        )}
      </PageHeader>

      {error && <ErrorState message={error} />}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Watchlist management */}
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Plus className="h-4 w-4 text-accent" /> Добавить термин
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  value={term}
                  onChange={(e) => setTerm(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && add()}
                  placeholder="например: гарантия, aviator, адрес кошелька…"
                />
                <Select value={type} onChange={(e) => setType(e.target.value)} className="sm:w-40">
                  <option value="keyword">Ключевое слово</option>
                  <option value="wallet">Кошелёк</option>
                  <option value="telegram">Telegram</option>
                  <option value="domain">Домен</option>
                  <option value="category">Категория</option>
                </Select>
                <Select value={severity} onChange={(e) => setSeverity(e.target.value)} className="sm:w-32">
                  <option value="critical">Критический</option>
                  <option value="high">Высокий</option>
                  <option value="medium">Средний</option>
                </Select>
                <Button onClick={add}>Добавить</Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Eye className="h-4 w-4 text-accent" /> Активные списки наблюдения
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {loading
                ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)
                : data?.items.map((w) => (
                    <div
                      key={w.id}
                      className={cn(
                        "flex items-center gap-3 rounded-lg border border-border bg-surface/40 px-3 py-2",
                        !w.enabled && "opacity-50"
                      )}
                    >
                      <SeverityBadge severity={w.severity} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-mono text-xs text-slate-200">{w.term}</p>
                        <p className="text-[11px] text-muted">
                          {wlType(w.type)} · {w.hits} совпадений
                        </p>
                      </div>
                      <button onClick={() => toggle(w.id)} className="text-muted hover:text-accent" title="Включить/выключить">
                        <Power className="h-4 w-4" />
                      </button>
                      <button onClick={() => remove(w.id)} className="text-muted hover:text-danger" title="Удалить">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  ))}
            </CardContent>
          </Card>
        </div>

        {/* Alerts feed */}
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <BellRing className="h-4 w-4 text-danger" /> Лента оповещений
            </CardTitle>
            <button onClick={readAll} className="flex items-center gap-1 text-[11px] text-accent hover:underline">
              <CheckCheck className="h-3.5 w-3.5" /> Отметить все прочитанными
            </button>
          </CardHeader>
          <CardContent className="space-y-2">
            <AnimatePresence>
              {(alerts?.items || []).map((a) => (
                <motion.div
                  key={a.id}
                  layout
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  className={cn(
                    "rounded-lg border p-2.5",
                    a.is_read ? "border-border bg-surface/30" : "border-danger/30 bg-danger/5"
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-2 text-xs font-medium text-slate-200">
                      {!a.is_read && <span className="h-1.5 w-1.5 rounded-full bg-danger" />}
                      {a.title}
                    </span>
                    <SeverityBadge severity={a.severity} />
                  </div>
                  <p className="mt-1 text-[11px] text-muted">{a.detail}</p>
                  <div className="mt-1 flex items-center gap-2 text-[10px] text-muted">
                    {a.case_id && (
                      <Link href={`/cases/${a.case_id}`} className="font-mono text-accent hover:underline">
                        {a.case_id}
                      </Link>
                    )}
                    <span>{relativeTime(a.created_at)}</span>
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>
            {alerts && alerts.items.length === 0 && (
              <p className="py-8 text-center text-xs text-muted">Оповещений нет</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
