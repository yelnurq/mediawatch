"use client";

import { Suspense, useCallback, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { motion } from "framer-motion";
import ReactFlow, {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  useReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
} from "reactflow";
import { useApi } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { PageHeader } from "@/components/page-header";
import { Input } from "@/components/ui/input";
import { riskColor } from "@/lib/format";
import type { GraphNode, GraphEdge } from "@/lib/types";

// Visual colour per node type.
const TYPE_COLOR: Record<string, string> = {
  influencer: "#eab308",
  account: "#a855f7",
  video: "#38bdf8",
  case: "#ef4444",
  telegram: "#22d3ee",
  website: "#34d399",
  wallet: "#f59e0b",
  phone: "#f472b6",
  email: "#818cf8",
};

// Russian display labels for the type filter / legend.
const TYPE_LABEL: Record<string, string> = {
  influencer: "Инфлюенсер",
  account: "Аккаунт",
  video: "Видео",
  case: "Кейс",
  telegram: "Telegram",
  website: "Сайт",
  wallet: "Кошелёк",
  phone: "Телефон",
  email: "Email",
};

// Fixed presentation order — keeps columns/rings deterministic.
const TYPE_ORDER = ["influencer", "account", "video", "case", "telegram", "website", "wallet", "phone", "email"];

// Off-platform entity types collapse into a single radial ring on the right.
const RING_TYPES = new Set(["telegram", "website", "wallet", "phone", "email"]);

// Core investigative spine laid out as vertical columns.
const COLUMN: Record<string, number> = { influencer: -1, account: 0, video: 1, case: 2 };

const HIGH_RISK_EDGE = new Set(["references", "linked", "operates", "controls"]);

function fmtReach(n?: number): string {
  if (!n) return "";
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1_000) return Math.round(n / 1000) + "K";
  return String(n);
}

function nodeColor(n: GraphNode): string {
  // Influencers: gold (clean) → orange (medium) → red (high-risk by avg_risk).
  if (n.type === "influencer") {
    return n.risk > 60 ? "#ef4444" : n.risk >= 40 ? "#f97316" : "#eab308";
  }
  return ["case", "video"].includes(n.type) ? riskColor(n.risk) : TYPE_COLOR[n.type] || "#64748b";
}

// Horizontal position per node type — left→right investigative flow
// (influencer → account → video/case → off-platform entities).
const TYPE_X: Record<string, number> = {
  influencer: 80,
  account: 420,
  video: 720,
  case: 980,
  telegram: 1280, website: 1340, wallet: 1400, phone: 1460, email: 1520,
  social_handle: 1300, org: 1360, person: 1420, gpe: 1480, domain: 1540,
};

/**
 * Network layout: one vertical column per node type, each normalised to a fixed
 * height so a large column (e.g. cases) reads as a band, not an 18000px line.
 * Influencers sit far left, entities far right — edges flow left→right.
 */
function layout(nodes: GraphNode[]): Node[] {
  const byType: Record<string, GraphNode[]> = {};
  nodes.forEach((n) => {
    (byType[n.type] ||= []).push(n);
  });

  const COL_HEIGHT = 1100;
  const out: Node[] = [];
  Object.entries(byType).forEach(([type, list]) => {
    const x = TYPE_X[type] ?? 1300; // unknown entity subtypes → right edge
    const count = list.length;
    list.forEach((n, i) => {
      // Deterministic jitter keeps the layout stable across re-renders.
      const jx = ((i * 53) % 64) - 32;
      const jy = ((i * 37) % 44) - 22;
      const y = count <= 1 ? COL_HEIGHT / 2 : (i / (count - 1)) * COL_HEIGHT;
      out.push(buildNode(n, { x: x + jx, y: 40 + y + jy }));
    });
  });
  return out;
}

function buildNode(n: GraphNode, position: { x: number; y: number }): Node {
  const color = nodeColor(n);
  const col = COLUMN[n.type];
  const meta = (n as unknown as { meta?: Record<string, unknown> }).meta || {};
  const isInf = n.type === "influencer";
  const followers = Number(meta.followers) || 0;
  // Influencer node width scales with audience reach (size = log10(followers)*8 from API).
  const width = isInf ? Math.round(150 + (Number(meta.size) || 40) * 1.6) : 180;
  const label = isInf && followers ? `${n.label} · ${fmtReach(followers)}` : n.label;
  return {
    id: n.id,
    position,
    data: {
      label,
      type: n.type,
      risk: n.risk,
      color,
      followers,
      notes: meta.notes,
      isConnected: meta.is_connected,
    },
    style: {
      background: "#111827",
      color: "#e2e8f0",
      border: `${isInf ? 2 : 1}px solid ${color}`,
      borderRadius: isInf ? 14 : 10,
      fontSize: isInf ? 12 : 11,
      fontWeight: isInf ? 600 : 400,
      padding: isInf ? "8px 12px" : "6px 10px",
      boxShadow: `0 0 0 1px ${color}22, 0 0 14px ${color}33`,
      width,
      transition: "opacity 160ms ease, box-shadow 160ms ease",
    },
    type: col === 0 ? "input" : RING_TYPES.has(n.type) ? "output" : "default",
  };
}

function GraphCanvas({
  data,
}: {
  data: { nodes: GraphNode[]; edges: GraphEdge[]; neo4j_synced: boolean };
}) {
  const rf = useReactFlow();

  // Active node-type filters (all enabled by default).
  const [active, setActive] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(TYPE_ORDER.map((t) => [t, true]))
  );
  const [query, setQuery] = useState("");
  const [focusId, setFocusId] = useState<string | null>(null);

  // Adjacency for focus / neighbour highlighting.
  const adjacency = useMemo(() => {
    const map: Record<string, Set<string>> = {};
    data.edges.forEach((e) => {
      (map[e.source] ||= new Set()).add(e.target);
      (map[e.target] ||= new Set()).add(e.source);
    });
    return map;
  }, [data.edges]);

  // Nodes surviving the type filter.
  const visibleNodeIds = useMemo(() => {
    const ids = new Set<string>();
    data.nodes.forEach((n) => {
      if (active[n.type] ?? true) ids.add(n.id);
    });
    return ids;
  }, [data.nodes, active]);

  const baseLayout = useMemo(() => layout(data.nodes), [data.nodes]);

  const searchMatch = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return new Set<string>();
    const m = new Set<string>();
    data.nodes.forEach((n) => {
      if (n.label.toLowerCase().includes(q)) m.add(n.id);
    });
    return m;
  }, [data.nodes, query]);

  // The focus set = focused node + its direct neighbours.
  const focusSet = useMemo(() => {
    if (!focusId) return null;
    const s = new Set<string>([focusId]);
    adjacency[focusId]?.forEach((id) => s.add(id));
    return s;
  }, [focusId, adjacency]);

  const nodes = useMemo<Node[]>(() => {
    return baseLayout
      .filter((n) => visibleNodeIds.has(n.id))
      .map((n) => {
        const isMatch = searchMatch.has(n.id);
        const inFocus = !focusSet || focusSet.has(n.id);
        const isFocusCenter = focusId === n.id;
        const color = (n.data as { color?: string }).color || "#64748b";
        const dimmed = !inFocus;
        return {
          ...n,
          selected: isFocusCenter,
          style: {
            ...n.style,
            opacity: dimmed ? 0.18 : 1,
            border: `${isFocusCenter || isMatch ? 2 : 1}px solid ${
              isMatch ? "#facc15" : color
            }`,
            boxShadow: isFocusCenter
              ? `0 0 0 2px ${color}, 0 0 26px ${color}aa`
              : isMatch
                ? "0 0 0 2px #facc15, 0 0 22px #facc1577"
                : `0 0 0 1px ${color}22, 0 0 14px ${color}33`,
          },
        };
      });
  }, [baseLayout, visibleNodeIds, searchMatch, focusSet, focusId]);

  const edges = useMemo<Edge[]>(() => {
    return data.edges
      .filter((e) => visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target))
      .map((e) => {
        const highRisk = HIGH_RISK_EDGE.has(e.label);
        const inFocus =
          !focusSet || (focusSet.has(e.source) && focusSet.has(e.target));
        const dimmed = !inFocus;
        const stroke = dimmed ? "#1e293b" : highRisk ? "#f87171" : "#475569";
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          label: e.label,
          type: "smoothstep",
          animated: highRisk && !dimmed,
          style: {
            stroke,
            strokeWidth: dimmed ? 1 : highRisk ? 1.8 : 1.2,
            opacity: dimmed ? 0.25 : 1,
            transition: "opacity 160ms ease",
          },
          labelStyle: { fill: dimmed ? "#334155" : "#94a3b8", fontSize: 9 },
          labelBgStyle: { fill: "#0b1220" },
        };
      });
  }, [data.edges, visibleNodeIds, focusSet]);

  const onNodeClick = useCallback(
    (_: unknown, node: Node) => {
      setFocusId((prev) => (prev === node.id ? null : node.id));
    },
    []
  );

  const onPaneClick = useCallback(() => setFocusId(null), []);

  // Zoom to search matches as the user types.
  const runSearch = useCallback(
    (value: string) => {
      setQuery(value);
      const q = value.trim().toLowerCase();
      if (!q) return;
      const matched = baseLayout.filter(
        (n) =>
          visibleNodeIds.has(n.id) &&
          ((n.data as { label?: string }).label || "").toLowerCase().includes(q)
      );
      if (matched.length) {
        rf.fitView({ nodes: matched.map((n) => ({ id: n.id })), duration: 500, padding: 0.4 });
      }
    },
    [baseLayout, visibleNodeIds, rf]
  );

  const toggleType = (t: string) =>
    setActive((p) => ({ ...p, [t]: !(p[t] ?? true) }));

  const typeCounts = useMemo(() => {
    const c: Record<string, number> = {};
    data.nodes.forEach((n) => {
      c[n.type] = (c[n.type] || 0) + 1;
    });
    return c;
  }, [data.nodes]);

  const visibleEdgeCount = edges.length;

  return (
    <div className="space-y-3">
      {/* Controls bar */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          {TYPE_ORDER.map((t) => {
            const on = active[t] ?? true;
            const color = TYPE_COLOR[t];
            const count = typeCounts[t] || 0;
            return (
              <button
                key={t}
                onClick={() => toggleType(t)}
                disabled={count === 0}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
                  on
                    ? "border-border bg-surface text-foreground"
                    : "border-border/60 bg-transparent text-muted line-through"
                }`}
                title={`${TYPE_LABEL[t]}: ${count}`}
              >
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ background: on ? color : "transparent", border: `1px solid ${color}` }}
                />
                {TYPE_LABEL[t]}
                <span className="text-muted">{count}</span>
              </button>
            );
          })}
        </div>

        <div className="w-full lg:w-72">
          <Input
            value={query}
            onChange={(e) => runSearch(e.target.value)}
            placeholder="Поиск узла по названию…"
          />
        </div>
      </div>

      {/* Stats bar */}
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
        <span className="rounded-lg border border-border bg-surface px-2.5 py-1.5">
          Узлов: <span className="font-semibold text-foreground">{visibleNodeIds.size}</span>
          <span className="text-muted/70"> / {data.nodes.length}</span>
        </span>
        <span className="rounded-lg border border-border bg-surface px-2.5 py-1.5">
          Связей: <span className="font-semibold text-foreground">{visibleEdgeCount}</span>
          <span className="text-muted/70"> / {data.edges.length}</span>
        </span>
        {(data as unknown as { influencer_stats?: { total_watchlist: number; connected_to_fraud: number; total_reach: number } }).influencer_stats && (() => {
          const s = (data as unknown as { influencer_stats: { total_watchlist: number; connected_to_fraud: number; total_reach: number } }).influencer_stats;
          return (
            <span className="rounded-lg border border-yellow-500/40 bg-yellow-500/10 px-2.5 py-1.5 text-yellow-300">
              Инфлюенсеры: <span className="font-semibold">{s.total_watchlist}</span>
              {" · "}связаны с мошенничеством: <span className="font-semibold">{s.connected_to_fraud}</span>
              {" · "}охват: <span className="font-semibold">{fmtReach(s.total_reach)}</span>
            </span>
          );
        })()}
        {searchMatch.size > 0 && (
          <span className="rounded-lg border border-yellow-500/40 bg-yellow-500/10 px-2.5 py-1.5 text-yellow-300">
            Найдено совпадений: {searchMatch.size}
          </span>
        )}
        {focusId && (
          <button
            onClick={() => setFocusId(null)}
            className="rounded-lg border border-accent/40 bg-accent/10 px-2.5 py-1.5 text-accent transition hover:bg-accent/20"
          >
            Сбросить фокус ✕
          </button>
        )}
      </div>

      <Card className="overflow-hidden p-0">
        <div className="h-[660px] w-full">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodeClick={onNodeClick}
            onPaneClick={onPaneClick}
            fitView
            fitViewOptions={{ padding: 0.2, maxZoom: 1.5 }}
            defaultViewport={{ x: 0, y: 0, zoom: 0.6 }}
            minZoom={0.15}
            maxZoom={2.2}
            nodesDraggable={false}
            proOptions={{ hideAttribution: true }}
          >
            <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#1f2937" />
            <Controls className="!border-border" />
            <MiniMap
              pannable
              zoomable
              nodeColor={(n) => ((n.data as { color?: string })?.color as string) || "#38bdf8"}
              maskColor="rgba(11,18,32,0.7)"
              style={{ background: "#0f172a", border: "1px solid #1f2937" }}
            />

            {/* Legend overlay */}
            <div className="pointer-events-none absolute bottom-3 left-3 z-10 rounded-xl border border-border bg-card/80 px-3 py-2.5 text-[11px] shadow-card backdrop-blur-sm">
              <div className="mb-1.5 font-semibold text-foreground">Легенда</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1">
                {TYPE_ORDER.map((t) => (
                  <span key={t} className="inline-flex items-center gap-1.5 text-muted">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: TYPE_COLOR[t] }} />
                    {TYPE_LABEL[t]}
                  </span>
                ))}
              </div>
              <div className="mt-2 border-t border-border pt-1.5 text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-0.5 w-5 rounded" style={{ background: "#f87171" }} />
                  Связь высокого риска
                </span>
              </div>
            </div>
          </ReactFlow>
        </div>
      </Card>
    </div>
  );
}

function GraphInner() {
  const sp = useSearchParams();
  const caseId = sp.get("case");
  const path = `/graph?limit=${caseId ? 1 : 60}${caseId ? `&case_id=${caseId}` : ""}`;
  const { data, loading, error } = useApi<{
    nodes: GraphNode[];
    edges: GraphEdge[];
    neo4j_synced: boolean;
  }>(path);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <PageHeader
        title="Граф связей"
        subtitle={
          caseId
            ? `Сеть связей по кейсу ${caseId}`
            : "Связанные аккаунты, видео, кейсы и сущности вне платформы"
        }
      >
        <div className="flex items-center gap-2 text-xs">
          <span className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-muted">
            Neo4j:{" "}
            <span className={data?.neo4j_synced ? "text-success" : "text-warning"}>
              {data?.neo4j_synced ? "синхронизирован" : "резервный режим"}
            </span>
          </span>
        </div>
      </PageHeader>

      {error && <ErrorState message={error} />}

      {loading ? (
        <Card className="overflow-hidden p-0">
          <Skeleton className="h-[660px] w-full" />
        </Card>
      ) : !data || data.nodes.length === 0 ? (
        <EmptyState
          title="Нет данных для графа"
          description="Связи между сущностями ещё не построены. Запустите сбор данных или выберите кейс."
        />
      ) : (
        <ReactFlowProvider>
          <GraphCanvas data={data} />
        </ReactFlowProvider>
      )}
    </motion.div>
  );
}

export default function GraphPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[660px] w-full" />}>
      <GraphInner />
    </Suspense>
  );
}
