"use client";

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const AXIS = { stroke: "#475569", fontSize: 11 };
const GRID = "#1f2937";
const CATEGORY_COLORS = ["#ef4444", "#f59e0b", "#38bdf8", "#a855f7", "#10b981"];

function TooltipBox({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-card">
      {label !== undefined && <p className="mb-1 font-medium text-slate-200">{label}</p>}
      {payload.map((p: any, i: number) => (
        <p key={i} className="flex items-center gap-2 text-slate-400">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color || p.fill }} />
          {p.name}: <span className="font-semibold text-slate-200">{p.value}</span>
        </p>
      ))}
    </div>
  );
}

export function ThreatTrendChart({ data }: { data: { date: string; cases: number; high_risk: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="gCases" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#38bdf8" stopOpacity={0.5} />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity={0} />
          </linearGradient>
          <linearGradient id="gHigh" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#ef4444" stopOpacity={0.5} />
            <stop offset="100%" stopColor="#ef4444" stopOpacity={0} />
          </linearGradient>
        </defs>
        <XAxis dataKey="date" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(d) => d?.slice(5)} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={32} />
        <Tooltip content={<TooltipBox />} />
        <Area type="monotone" dataKey="cases" name="Cases" stroke="#38bdf8" fill="url(#gCases)" strokeWidth={2} />
        <Area type="monotone" dataKey="high_risk" name="High risk" stroke="#ef4444" fill="url(#gHigh)" strokeWidth={2} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function CategoryBarChart({ data }: { data: { category: string; count: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, left: 10, bottom: 4 }}>
        <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey="category" tick={{ ...AXIS, fontSize: 10 }} tickLine={false} axisLine={false} width={104} />
        <Tooltip content={<TooltipBox />} cursor={{ fill: "rgba(148,163,184,0.06)" }} />
        <Bar dataKey="count" name="Cases" radius={[0, 6, 6, 0]}>
          {data.map((_, i) => (
            <Cell key={i} fill={CATEGORY_COLORS[i % CATEGORY_COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function RiskDonut({ data }: { data: { band: string; count: number }[] }) {
  const colors = ["#ef4444", "#f59e0b", "#38bdf8", "#10b981"];
  return (
    <ResponsiveContainer width="100%" height={240}>
      <PieChart>
        <Tooltip content={<TooltipBox />} />
        <Pie data={data} dataKey="count" nameKey="band" innerRadius={56} outerRadius={92} paddingAngle={3} stroke="none">
          {data.map((_, i) => (
            <Cell key={i} fill={colors[i % colors.length]} />
          ))}
        </Pie>
      </PieChart>
    </ResponsiveContainer>
  );
}

export function ActivityBars({ data }: { data: { date: string; videos: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <XAxis dataKey="date" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(d) => d?.slice(5)} minTickGap={16} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={32} />
        <Tooltip content={<TooltipBox />} cursor={{ fill: "rgba(148,163,184,0.06)" }} />
        <Bar dataKey="videos" name="Videos" fill="#38bdf8" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function MiniLine({ data, color = "#38bdf8" }: { data: { date: string; risk: number }[]; color?: string }) {
  return (
    <ResponsiveContainer width="100%" height={200}>
      <LineChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <XAxis dataKey="date" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(d) => d?.slice(5)} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={32} domain={[0, 100]} />
        <Tooltip content={<TooltipBox />} />
        <Line type="monotone" dataKey="risk" name="Risk" stroke={color} strokeWidth={2} dot={{ r: 2 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function RiskRadar({ data }: { data: { channel: string; value: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <RadarChart data={data} cx="50%" cy="50%" outerRadius="72%">
        <PolarGrid stroke={GRID} />
        <PolarAngleAxis dataKey="channel" tick={{ fill: "#94a3b8", fontSize: 11 }} />
        <Radar dataKey="value" stroke="#38bdf8" fill="#38bdf8" fillOpacity={0.35} />
        <Tooltip content={<TooltipBox />} />
      </RadarChart>
    </ResponsiveContainer>
  );
}
