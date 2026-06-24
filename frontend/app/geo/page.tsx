"use client";

import { useState } from "react";
import { motion } from "framer-motion";
import { Globe2, MapPin } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { riskColor } from "@/lib/format";

interface GeoData {
  cities: { city: string; country: string; lat: number; lng: number; count: number; avg_risk: number; critical: number }[];
  countries: { country: string; count: number; avg_risk: number }[];
  heatmap: { lat: number; lng: number; weight: number }[];
}

// Equirectangular projection into the SVG viewBox (1000 x 500).
const W = 1000;
const H = 500;
function project(lat: number, lng: number) {
  const x = ((lng + 180) / 360) * W;
  const y = ((90 - lat) / 180) * H;
  return { x, y };
}

export default function GeoPage() {
  const { data, loading, error } = useApi<GeoData>("/geo");
  const [hover, setHover] = useState<GeoData["cities"][0] | null>(null);

  const maxCount = data ? Math.max(...data.cities.map((c) => c.count), 1) : 1;
  const maxCountry = data ? Math.max(...data.countries.map((c) => c.count), 1) : 1;

  return (
    <div>
      <PageHeader
        title="Гео-разведка"
        subtitle="Распределение источников кейсов и тепловая карта риска по городам и странам"
      >
        <span className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-muted">
          <Globe2 className="h-3.5 w-3.5 text-accent" /> очагов: {data?.cities.length || 0}
        </span>
      </PageHeader>

      {error && <ErrorState message={error} />}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="overflow-hidden lg:col-span-2">
          <CardHeader>
            <CardTitle>Карта угроз</CardTitle>
            <p className="text-xs text-muted">Размер маркера — число кейсов · цвет — средний риск</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="aspect-[2/1] w-full" />
            ) : (
              <div className="relative">
                <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded-lg border border-border bg-[#0a1020]">
                  {/* graticule */}
                  {Array.from({ length: 13 }).map((_, i) => (
                    <line key={`v${i}`} x1={(i * W) / 12} y1={0} x2={(i * W) / 12} y2={H} stroke="#13203a" strokeWidth={1} />
                  ))}
                  {Array.from({ length: 7 }).map((_, i) => (
                    <line key={`h${i}`} x1={0} y1={(i * H) / 6} x2={W} y2={(i * H) / 6} stroke="#13203a" strokeWidth={1} />
                  ))}

                  {/* heatmap glows */}
                  <defs>
                    <radialGradient id="heat" cx="50%" cy="50%" r="50%">
                      <stop offset="0%" stopColor="#ef4444" stopOpacity={0.55} />
                      <stop offset="100%" stopColor="#ef4444" stopOpacity={0} />
                    </radialGradient>
                  </defs>
                  {data.heatmap.map((h, i) => {
                    const { x, y } = project(h.lat, h.lng);
                    return <circle key={i} cx={x} cy={y} r={24 + h.weight * 30} fill="url(#heat)" />;
                  })}

                  {/* city markers */}
                  {data.cities.map((c, i) => {
                    const { x, y } = project(c.lat, c.lng);
                    const r = 5 + (c.count / maxCount) * 16;
                    const color = riskColor(c.avg_risk);
                    return (
                      <g
                        key={i}
                        onMouseEnter={() => setHover(c)}
                        onMouseLeave={() => setHover(null)}
                        className="cursor-pointer"
                      >
                        <circle cx={x} cy={y} r={r} fill={color} fillOpacity={0.25} />
                        <circle cx={x} cy={y} r={4} fill={color}>
                          {c.critical > 0 && (
                            <animate attributeName="r" values="4;7;4" dur="2s" repeatCount="indefinite" />
                          )}
                        </circle>
                        <text x={x + r + 3} y={y + 3} fontSize={10} fill="#94a3b8">
                          {c.city}
                        </text>
                      </g>
                    );
                  })}
                </svg>
                {hover && (
                  <div className="pointer-events-none absolute left-3 top-3 rounded-lg border border-border bg-card/95 px-3 py-2 text-xs shadow-card">
                    <p className="font-semibold text-slate-100">
                      {hover.city}, {hover.country}
                    </p>
                    <p className="text-muted">
                      кейсов: {hover.count} · средний риск {hover.avg_risk} · критических: {hover.critical}
                    </p>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Кейсы по странам</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {loading || !data
                ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-6 w-full" />)
                : data.countries.slice(0, 8).map((c) => (
                    <div key={c.country}>
                      <div className="mb-1 flex items-center justify-between text-xs">
                        <span className="text-slate-300">{c.country}</span>
                        <span className="text-muted">{c.count}</span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-surface">
                        <motion.div
                          className="h-full rounded-full"
                          style={{ background: riskColor(c.avg_risk) }}
                          initial={{ width: 0 }}
                          animate={{ width: `${(c.count / maxCountry) * 100}%` }}
                          transition={{ duration: 0.7 }}
                        />
                      </div>
                    </div>
                  ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <MapPin className="h-4 w-4 text-accent" /> Топ городов
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {loading || !data
                ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)
                : data.cities.slice(0, 6).map((c) => (
                    <div
                      key={c.city}
                      className="flex items-center justify-between rounded-lg border border-border bg-surface/40 px-3 py-2"
                    >
                      <div>
                        <p className="text-xs font-medium text-slate-200">{c.city}</p>
                        <p className="text-[11px] text-muted">{c.country}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-muted">{c.count}</span>
                        <RiskPill score={c.avg_risk} />
                      </div>
                    </div>
                  ))}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
