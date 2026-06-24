"use client";

import { useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { BadgeCheck, MapPin, Activity, TrendingUp, RadioTower, Loader2, Link2, Users, RefreshCw, ExternalLink, AtSign, FileText } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskPill, StatPill } from "@/components/widgets";
import { MiniLine, CategoryBarChart } from "@/components/charts";
import { compactNumber, formatDate } from "@/lib/format";
import { etype, cat, sev } from "@/lib/i18n";

export default function AccountDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error, reload } = useApi<any>(`/accounts/${id}`);
  const [collecting, setCollecting] = useState(false);
  const [collectMsg, setCollectMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function collect() {
    setCollecting(true);
    setCollectMsg(null);
    try {
      const r = await apiPost<any>(`/collectors/account/${id}/collect?max_results=10`, {});
      if (r.status === "queued") {
        setCollectMsg({ ok: true, text: "Сбор запущен в фоне — материалы появятся через ~1–2 минуты. Обновлю страницу автоматически." });
        setTimeout(() => reload(), 15000);
      } else if (r.status === "ok") {
        const n = (r.created || []).length ?? r.count ?? 0;
        setCollectMsg({ ok: true, text: `Собрано материалов: ${n}. Обновляю…` });
        reload();
      } else {
        setCollectMsg({
          ok: false,
          text: `Сбор недоступен: ${r.reason || "не настроен ключ доступа платформы"}.`,
        });
      }
    } catch (e: any) {
      setCollectMsg({ ok: false, text: e?.message || "Ошибка запроса" });
    } finally {
      setCollecting(false);
    }
  }

  // §1 — авто-сбор профиля (YouTube реально; иначе нужен ключ/куки площадки)
  const [enriching, setEnriching] = useState(false);
  async function enrich() {
    setEnriching(true);
    setCollectMsg(null);
    try {
      const r = await apiPost<any>(`/collectors/account/${id}/enrich`, {});
      if (r.status === "ok") {
        setCollectMsg({ ok: true, text: `Профиль обновлён: ${r.followers} подписчиков, ${r.media_count} публикаций.` });
        reload();
      } else {
        setCollectMsg({ ok: false, text: `Профиль недоступен: ${r.reason || "нужен ключ/куки платформы"}.` });
      }
    } catch (e: any) {
      setCollectMsg({ ok: false, text: e?.message || "Ошибка запроса" });
    } finally {
      setEnriching(false);
    }
  }

  if (loading) return <Skeleton className="h-96 w-full" />;
  if (error) return <ErrorState message={error} />;
  if (!data) return null;

  return (
    <div>
      <div className="mb-5 flex items-center gap-2 text-xs text-muted">
        <Link href="/accounts" className="hover:text-accent">
          Аккаунты
        </Link>
        <span>/</span>
        <span className="text-accent">@{data.username}</span>
      </div>

      <Card className="mb-4">
        <CardContent className="flex flex-col gap-4 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-4">
            <div className="grid h-16 w-16 place-items-center rounded-full bg-accent/15 text-xl font-bold uppercase text-accent ring-1 ring-accent/30">
              {data.username.slice(0, 2)}
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h1 className="text-xl font-semibold text-slate-50">@{data.username}</h1>
                {data.verified && <BadgeCheck className="h-4 w-4 text-accent" />}
              </div>
              <p className="text-sm text-muted">{data.display_name}</p>
              <div className="mt-1 flex items-center gap-3 text-xs text-muted">
                <span>{data.platform}</span>
                <span className="flex items-center gap-1">
                  <MapPin className="h-3 w-3" /> {data.city}, {data.country}
                </span>
              </div>
            </div>
          </div>
          <div className="flex flex-col items-end gap-2">
            <RiskPill score={data.avg_risk} />
            <div className="flex gap-2">
              <Button variant="secondary" size="sm" onClick={enrich} disabled={enriching}
                title="Авто-сбор профиля: подписчики, описание, ссылки, контакты">
                {enriching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                Обновить профиль
              </Button>
              <Button variant="secondary" size="sm" onClick={collect} disabled={collecting}>
                {collecting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RadioTower className="h-3.5 w-3.5" />}
                Спарсить аккаунт
              </Button>
            </div>
          </div>
        </CardContent>
        {collectMsg && (
          <div className={`mx-5 mb-4 rounded-lg border px-3 py-2 text-xs ${
            collectMsg.ok ? "border-success/30 bg-success/5 text-slate-200"
                          : "border-warning/30 bg-warning/5 text-slate-300"}`}>
            {collectMsg.text}
            {!collectMsg.ok && (
              <span className="text-muted"> Реальный парсинг соцсетей требует ключа API платформы
                (YouTube Data API / Meta Graph / TikTok Research) — задаётся в .env.</span>
            )}
          </div>
        )}
      </Card>

      {(data.bio || (data.external_links?.length || 0) > 0 || (data.contacts?.length || 0) > 0 || data.last_analyzed_at) && (
        <Card className="mb-4">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-accent" /> Профиль
            </CardTitle>
            {data.last_analyzed_at && (
              <p className="text-xs text-muted">
                Проанализировано: {formatDate(data.last_analyzed_at)} · публикаций: {compactNumber(data.media_count || 0)}
              </p>
            )}
          </CardHeader>
          <CardContent className="space-y-3">
            {data.bio && (
              <p className="whitespace-pre-wrap text-xs leading-relaxed text-slate-300">{data.bio.slice(0, 600)}</p>
            )}
            {(data.external_links?.length || 0) > 0 && (
              <div>
                <p className="text-[10px] uppercase tracking-wider text-muted">Внешние ссылки</p>
                <div className="mt-1 flex flex-col gap-1">
                  {data.external_links.map((u: string) => (
                    <a key={u} href={u} target="_blank" rel="noreferrer"
                       className="inline-flex items-center gap-1 break-all text-xs text-accent hover:underline">
                      <ExternalLink className="h-3 w-3 flex-shrink-0" /> {u}
                    </a>
                  ))}
                </div>
              </div>
            )}
            {(data.contacts?.length || 0) > 0 && (
              <div>
                <p className="text-[10px] uppercase tracking-wider text-muted">Контакты из профиля</p>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {data.contacts.map((c: any, i: number) => (
                    <span key={i} className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-1 text-[11px] text-slate-300 ring-1 ring-border">
                      <AtSign className="h-3 w-3 text-accent" /> {c.value}
                      <span className="text-muted">({c.type})</span>
                    </span>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatPill label="Подписчики" value={compactNumber(data.followers)} />
        <StatPill label="Средний риск" value={data.avg_risk} />
        <StatPill label="Видео" value={data.video_count} />
        <StatPill label="Кейсы" value={data.case_count} />
        <StatPill label="Сети" value={data.campaign_count} />
      </div>

      <Card className="mt-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-accent" /> Посты и кейсы аккаунта ({data.cases?.length || 0})
          </CardTitle>
          <p className="text-xs text-muted">Материалы этого аккаунта по убыванию риска — клик открывает кейс</p>
        </CardHeader>
        <CardContent className="space-y-2">
          {(data.cases || []).map((c: any) => (
            <Link
              key={c.case_id}
              href={`/cases/${c.case_id}`}
              className="flex items-center gap-3 rounded-lg border border-border bg-surface/40 p-2.5 hover:border-accent/30"
            >
              <RiskPill score={c.risk_score} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-slate-200">{c.title}</p>
                <p className="truncate text-[11px] text-muted">
                  {cat(c.category)} · {c.platform} · {compactNumber(c.views)} просмотров
                </p>
              </div>
              <Badge
                variant={(["critical", "high", "medium", "low"].includes(c.severity) ? c.severity : "default") as
                  "critical" | "high" | "medium" | "low" | "default"}
                className="hidden sm:inline-flex"
              >
                {sev(c.severity)}
              </Badge>
              <span className="font-mono text-[11px] text-accent">{c.case_id}</span>
            </Link>
          ))}
          {(!data.cases || data.cases.length === 0) && (
            <p className="py-6 text-center text-xs text-muted">
              У аккаунта пока нет кейсов. Нажмите «Спарсить аккаунт», чтобы собрать материалы.
            </p>
          )}
        </CardContent>
      </Card>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-accent" /> Риск во времени
            </CardTitle>
          </CardHeader>
          <CardContent>
            {data.risk_over_time.length ? (
              <MiniLine data={data.risk_over_time} />
            ) : (
              <p className="py-10 text-center text-xs text-muted">Нет данных</p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Топ категорий</CardTitle>
          </CardHeader>
          <CardContent>
            {data.top_categories.length ? (
              <CategoryBarChart data={data.top_categories} />
            ) : (
              <p className="py-10 text-center text-xs text-muted">Нет отмеченных категорий</p>
            )}
          </CardContent>
        </Card>
      </div>

      {((data.linked_entities?.length || 0) > 0 || (data.related_accounts?.length || 0) > 0) && (
        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
          {data.linked_entities?.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Link2 className="h-4 w-4 text-accent" /> Связанные сущности
                </CardTitle>
                <p className="text-xs text-muted">Контакты и реквизиты из кейсов аккаунта</p>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.linked_entities.map((e: any) => (
                  <Link
                    key={e.id}
                    href={`/entities/${e.id}`}
                    className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
                  >
                    <Badge variant="outline" className="text-[10px]">{etype(e.type)}</Badge>
                    <span className="min-w-0 flex-1 truncate font-mono text-xs text-slate-200">{e.value}</span>
                    <RiskPill score={e.risk} />
                  </Link>
                ))}
              </CardContent>
            </Card>
          )}

          {data.related_accounts?.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Users className="h-4 w-4 text-accent" /> Связанные аккаунты
                </CardTitle>
                <p className="text-xs text-muted">Сетевые соседи по общим сущностям</p>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.related_accounts.map((a: any) => (
                  <Link
                    key={a.id}
                    href={`/accounts/${a.id}`}
                    className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
                  >
                    <div className="grid h-7 w-7 place-items-center rounded-full bg-accent/15 text-[10px] font-semibold uppercase text-accent">
                      {a.username.slice(0, 2)}
                    </div>
                    <span className="min-w-0 flex-1 truncate text-xs text-slate-200">@{a.username}</span>
                    <span className="whitespace-nowrap text-[11px] text-muted">{a.shared} общ.</span>
                    <RiskPill score={a.avg_risk} />
                  </Link>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      )}

      <Card className="mt-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-accent" /> Хронология активности
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="relative space-y-3 border-l border-border pl-4">
            {data.activity_timeline.map((t: any, i: number) => (
              <div key={i} className="relative">
                <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-accent ring-2 ring-bg" />
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-slate-200">{t.title}</p>
                    <p className="text-[11px] text-muted">
                      {formatDate(t.date)} · {compactNumber(t.views)} просмотров
                    </p>
                  </div>
                  {t.case_id ? (
                    <Link href={`/cases/${t.case_id}`} className="flex items-center gap-2">
                      <RiskPill score={t.risk} />
                    </Link>
                  ) : (
                    <Badge variant="low">чисто</Badge>
                  )}
                </div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
