"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import {
  Video,
  AlertTriangle,
  Flame,
  Search,
  Network,
  User,
  Link2,
  Globe,
  TrendingUp,
  TrendingDown,
} from "lucide-react";
import { compactNumber, fullNumber, riskColor, relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Kpi } from "@/lib/types";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  video: Video,
  alert: AlertTriangle,
  flame: Flame,
  search: Search,
  network: Network,
  user: User,
  link: Link2,
  globe: Globe,
};

export function KpiCard({ kpi, index }: { kpi: Kpi; index: number }) {
  const Icon = ICONS[kpi.icon] || Video;
  const up = kpi.delta >= 0;
  const value = kpi.format === "compact" ? compactNumber(kpi.value) : fullNumber(kpi.value);
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.04, duration: 0.4 }}
      className="group relative overflow-hidden rounded-xl border border-border bg-card/80 p-4 shadow-card transition-colors hover:border-accent/30"
    >
      <div className="absolute -right-6 -top-6 h-20 w-20 rounded-full bg-accent/5 blur-2xl transition-opacity group-hover:bg-accent/10" />
      <div className="flex items-start justify-between">
        <div className="grid h-9 w-9 place-items-center rounded-lg bg-surface ring-1 ring-border">
          <Icon className="h-4 w-4 text-accent" />
        </div>
        <span
          className={cn(
            "inline-flex items-center gap-0.5 text-[11px] font-medium",
            up ? "text-success" : "text-danger"
          )}
        >
          {up ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
          {Math.abs(kpi.delta)}%
        </span>
      </div>
      <p className="mt-3 text-2xl font-bold tabular-nums text-slate-50">{value}</p>
      <p className="mt-0.5 text-xs text-muted">{kpi.label}</p>
    </motion.div>
  );
}

export function RiskPill({ score }: { score: number }) {
  const color = riskColor(score);
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums"
      style={{ color, background: `${color}1a`, boxShadow: `inset 0 0 0 1px ${color}33` }}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: color }} />
      {Math.round(score)}
    </span>
  );
}

export function CaseListItem({ c }: { c: any }) {
  return (
    <Link
      href={`/cases/${c.id}`}
      className="flex items-center gap-3 rounded-lg border border-transparent px-3 py-2.5 transition-colors hover:border-border hover:bg-surface"
    >
      <RiskPill score={c.risk_score} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-slate-200">{c.title || c.id}</p>
        <p className="truncate text-xs text-muted">
          {c.category} · {c.platform} · {compactNumber(c.views)} views
        </p>
      </div>
      <span className="hidden whitespace-nowrap text-[11px] text-muted sm:block">
        {relativeTime(c.created_at)}
      </span>
    </Link>
  );
}

export function StatPill({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-lg border border-border bg-surface/60 px-3 py-2">
      <p className="text-[10px] uppercase tracking-wider text-muted">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-slate-100">{value}</p>
    </div>
  );
}
