"use client";

import { useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { Link2, Users, Clock, FileSearch, Sparkles, Share2, Network, Radar, Check, Eye, GitFork } from "lucide-react";
import ReactFlow, {
  Background,
  BackgroundVariant,
  ReactFlowProvider,
  type Edge,
  type Node,
} from "reactflow";
import "reactflow/dist/style.css";
import { useApi, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskPill, StatPill } from "@/components/widgets";
import { formatDate, compactNumber, riskColor } from "@/lib/format";
import { cat, etype } from "@/lib/i18n";

// Build a compact relations graph: the entity in the center, linked cases on
// the left and linked accounts on the right — a self-contained mini view that
// mirrors the full /graph experience.
function buildGraph(data: any): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = [];
  const edges: Edge[] = [];

  const cases: any[] = data.linked_cases || [];
  const accounts: any[] = data.linked_accounts || [];

  // Center node — the entity itself.
  nodes.push({
    id: "entity",
    position: { x: 0, y: 0 },
    data: { label: data.value },
    style: {
      background: "#0b1220",
      border: "2px solid #38bdf8",
      borderRadius: 10,
      color: "#e2e8f0",
      fontSize: 11,
      fontWeight: 600,
      padding: "8px 12px",
      width: 180,
      textAlign: "center" as const,
    },
  });

  const spread = (n: number, i: number, gap = 90) => (i - (n - 1) / 2) * gap;

  cases.forEach((c, i) => {
    const nid = `case-${c.id}`;
    nodes.push({
      id: nid,
      position: { x: -320, y: spread(cases.length, i) },
      data: { label: c.title?.slice(0, 28) || c.id },
      style: {
        background: "#111827",
        border: `1px solid ${riskColor(c.risk_score)}`,
        borderRadius: 8,
        color: "#cbd5e1",
        fontSize: 10,
        padding: "6px 10px",
        width: 170,
        textAlign: "center" as const,
      },
    });
    edges.push({
      id: `e-${nid}`,
      source: nid,
      target: "entity",
      animated: true,
      style: { stroke: "#ef4444", strokeWidth: 1.2 },
    });
  });

  accounts.forEach((a, i) => {
    const nid = `acct-${a.id}`;
    nodes.push({
      id: nid,
      position: { x: 320, y: spread(accounts.length, i) },
      data: { label: `@${a.username}` },
      style: {
        background: "#111827",
        border: `1px solid ${riskColor(a.avg_risk)}`,
        borderRadius: 8,
        color: "#cbd5e1",
        fontSize: 10,
        padding: "6px 10px",
        width: 150,
        textAlign: "center" as const,
      },
    });
    edges.push({
      id: `e-${nid}`,
      source: "entity",
      target: nid,
      animated: true,
      style: { stroke: "#a855f7", strokeWidth: 1.2 },
    });
  });

  return { nodes, edges };
}

export default function EntityDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error } = useApi<any>(`/entities/${id}`);

  // Постановка сущности на мониторинг (additive — не влияет на граф/карточки).
  const [following, setFollowing] = useState(false);
  const [followBusy, setFollowBusy] = useState(false);
  async function follow() {
    if (followBusy) return;
    setFollowBusy(true);
    try {
      const res = await apiPost<{ status?: string }>("/monitors", { entity_id: id });
      if (res?.status === "created" || res?.status === "exists") setFollowing(true);
    } catch {
      // тихо игнорируем — кнопка остаётся доступной для повтора
    } finally {
      setFollowBusy(false);
    }
  }

  // Внесение сущности в список наблюдения (watchlist) — ключевое реагирование.
  const WL_TYPE: Record<string, string> = {
    telegram: "telegram", wallet: "wallet", website: "domain", email: "email",
  };
  const [listed, setListed] = useState(false);
  const [listBusy, setListBusy] = useState(false);
  async function addToWatchlist(value: string, type: string) {
    if (listBusy) return;
    setListBusy(true);
    try {
      await apiPost("/watchlists", {
        term: value, type: WL_TYPE[type] || "keyword", severity: "high", note: "Из досье сущности",
      });
      setListed(true);
    } catch {
      // тихо игнорируем
    } finally {
      setListBusy(false);
    }
  }

  const graph = useMemo(() => (data ? buildGraph(data) : { nodes: [], edges: [] }), [data]);

  if (loading) return <Skeleton className="h-96 w-full" />;
  if (error) return <ErrorState message={error} />;
  if (!data) return null;

  const linkedCount = (data.linked_cases?.length || 0) + (data.linked_accounts?.length || 0);

  return (
    <div>
      <div className="mb-5">
        <div className="flex items-center gap-2 text-xs text-muted">
          <Link href="/entities" className="hover:text-accent">
            Сущности
          </Link>
          <span>/</span>
          <span className="text-accent">{etype(data.type)}</span>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="flex items-center gap-2 font-mono text-xl font-semibold text-slate-50">
            <Link2 className="h-5 w-5 text-accent" /> {data.value}
          </h1>
          <Badge variant="outline">{etype(data.type)}</Badge>
          <RiskPill score={data.risk} />
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {listed || data.watchlisted ? (
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-success/40 bg-success/10 px-3 py-2 text-xs font-medium text-success">
                <Check className="h-3.5 w-3.5" /> В списке наблюдения
              </span>
            ) : (
              <Button
                variant="secondary"
                disabled={listBusy}
                onClick={() => addToWatchlist(data.value, data.type)}
                className="gap-1.5 text-xs"
              >
                <Eye className="h-3.5 w-3.5" />
                {listBusy ? "Добавление..." : "В список наблюдения"}
              </Button>
            )}
            {following || data.monitored ? (
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-success/40 bg-success/10 px-3 py-2 text-xs font-medium text-success">
                <Check className="h-3.5 w-3.5" /> Отслеживается
              </span>
            ) : (
              <Button
                variant="secondary"
                disabled={followBusy}
                onClick={follow}
                className="gap-1.5 text-xs"
              >
                <Radar className="h-3.5 w-3.5" />
                {followBusy ? "Добавление..." : "Следить за сущностью"}
              </Button>
            )}
            <Link href={`/graph?type=${data.type}`}>
              <Button variant="outline" className="gap-1.5 text-xs">
                <Share2 className="h-3.5 w-3.5" /> Открыть в графе связей
              </Button>
            </Link>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatPill label="Уровень риска" value={data.risk} />
        <StatPill label="Количество кейсов" value={data.linked_cases.length} />
        <StatPill label="Количество связей" value={linkedCount} />
        <StatPill label="Количество аккаунтов" value={data.linked_accounts.length} />
      </div>

      <Card className="mt-4 overflow-hidden">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Network className="h-4 w-4 text-accent" /> Граф связей
          </CardTitle>
          <p className="text-xs text-muted">
            Связи сущности с расследованиями и аккаунтами. Первое появление: {formatDate(data.first_seen)}
          </p>
        </CardHeader>
        <CardContent>
          <div className="h-[340px] w-full overflow-hidden rounded-lg border border-border bg-bg">
            {linkedCount > 0 ? (
              <ReactFlowProvider>
                <ReactFlow
                  nodes={graph.nodes}
                  edges={graph.edges}
                  fitView
                  fitViewOptions={{ padding: 0.2 }}
                  proOptions={{ hideAttribution: true }}
                  nodesDraggable={false}
                  nodesConnectable={false}
                  elementsSelectable={false}
                  panOnDrag
                  zoomOnScroll={false}
                >
                  <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#1f2937" />
                </ReactFlow>
              </ReactFlowProvider>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-muted">
                Нет связанных объектов для построения графа
              </div>
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-4 text-[11px] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm border-2 border-accent" /> Сущность
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-4 rounded-full bg-[#ef4444]" /> Кейсы
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-4 rounded-full bg-[#a855f7]" /> Аккаунты
            </span>
          </div>
        </CardContent>
      </Card>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileSearch className="h-4 w-4 text-accent" /> Связанные кейсы
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {data.linked_cases.map((c: any) => (
              <Link
                key={c.id}
                href={`/cases/${c.id}`}
                className="flex items-center gap-3 rounded-lg border border-border bg-surface/40 p-2.5 hover:border-accent/30"
              >
                <RiskPill score={c.risk_score} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium text-slate-200">{c.title}</p>
                  <p className="text-[11px] text-muted">
                    {cat(c.category)} · {c.platform} · {compactNumber(c.views)} просмотров
                  </p>
                </div>
                <span className="font-mono text-[11px] text-accent">{c.id}</span>
              </Link>
            ))}
            {data.linked_cases.length === 0 && (
              <p className="py-6 text-center text-xs text-muted">Нет связанных кейсов</p>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          {data.enrichment && data.enrichment.fields && Object.keys(data.enrichment.fields).length > 0 && (
            <Card className="border-accent/20 bg-accent/5">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-accent" /> Внешнее обогащение
                </CardTitle>
                <p className="text-xs text-muted">{data.enrichment.kind}</p>
              </CardHeader>
              <CardContent className="space-y-1.5">
                {Object.entries(data.enrichment.fields).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between text-xs">
                    <span className="text-muted">{k}</span>
                    <span className="font-medium text-slate-200">{String(v)}</span>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {data.co_occurring && data.co_occurring.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <GitFork className="h-4 w-4 text-accent" /> Часто встречается вместе
                </CardTitle>
                <p className="text-xs text-muted">Сущности из тех же кейсов — сетевые соседи</p>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.co_occurring.map((e: any) => (
                  <Link
                    key={e.id}
                    href={`/entities/${e.id}`}
                    className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
                  >
                    <Badge variant="outline" className="text-[10px]">{etype(e.type)}</Badge>
                    <span className="min-w-0 flex-1 truncate font-mono text-xs text-slate-200">{e.value}</span>
                    <span className="whitespace-nowrap text-[11px] text-muted">{e.shared_cases} общ.</span>
                    <RiskPill score={e.risk} />
                  </Link>
                ))}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Users className="h-4 w-4 text-accent" /> Связанные аккаунты
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {data.linked_accounts.map((a: any) => (
                <Link
                  key={a.id}
                  href={`/accounts/${a.id}`}
                  className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
                >
                  <div className="grid h-7 w-7 place-items-center rounded-full bg-accent/15 text-[10px] font-semibold uppercase text-accent">
                    {a.username.slice(0, 2)}
                  </div>
                  <span className="flex-1 truncate text-xs text-slate-200">@{a.username}</span>
                  <RiskPill score={a.avg_risk} />
                </Link>
              ))}
              {data.linked_accounts.length === 0 && (
                <p className="py-6 text-center text-xs text-muted">Нет связанных аккаунтов</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Clock className="h-4 w-4 text-accent" /> Хронология
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="relative space-y-3 border-l border-border pl-4">
                {data.timeline.map((t: any, i: number) => (
                  <div key={i} className="relative">
                    <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full bg-accent ring-2 ring-bg" />
                    <p className="text-[11px] text-muted">{formatDate(t.date)}</p>
                    <Link href={`/cases/${t.case_id}`} className="text-xs text-accent hover:underline">
                      {t.case_id}
                    </Link>
                    <span className="ml-2 text-[11px] text-slate-400">риск {Math.round(t.risk)}</span>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
