"use client";

import { useState } from "react";
import { motion } from "framer-motion";
import { Crosshair, Globe2, MapPin } from "lucide-react";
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

type LonLat = [number, number];
type LandShape = { name: string; label: [number, number]; points: LonLat[] };

const LAND: LandShape[] = [
  {
    name: "North America",
    label: [-104, 47],
    points: [
      [-168, 72], [-142, 70], [-125, 58], [-118, 49], [-106, 48], [-97, 31],
      [-83, 25], [-79, 9], [-91, 15], [-105, 19], [-118, 28], [-130, 40],
      [-150, 58],
    ],
  },
  {
    name: "South America",
    label: [-61, -19],
    points: [
      [-82, 12], [-66, 10], [-50, -2], [-35, -12], [-43, -28], [-54, -40],
      [-66, -55], [-74, -42], [-79, -20],
    ],
  },
  {
    name: "Europe",
    label: [13, 51],
    points: [
      [-11, 36], [-7, 55], [8, 70], [31, 67], [45, 56], [36, 43],
      [20, 36], [3, 36],
    ],
  },
  {
    name: "Africa",
    label: [18, 5],
    points: [
      [-17, 35], [9, 37], [33, 31], [51, 11], [43, -13], [31, -34],
      [16, -35], [3, -25], [-12, -5], [-17, 12],
    ],
  },
  {
    name: "Asia",
    label: [86, 43],
    points: [
      [32, 38], [45, 56], [70, 70], [107, 74], [146, 62], [164, 50],
      [156, 33], [122, 18], [103, 2], [78, 8], [63, 25], [43, 28],
    ],
  },
  {
    name: "Australia",
    label: [134, -25],
    points: [
      [112, -10], [130, -12], [154, -25], [148, -40], [127, -43],
      [113, -33],
    ],
  },
  {
    name: "Greenland",
    label: [-42, 72],
    points: [
      [-58, 82], [-22, 78], [-18, 66], [-40, 60], [-58, 69],
    ],
  },
];

function polygonPath(points: LonLat[]) {
  return points
    .map(([lng, lat], i) => {
      const { x, y } = project(lat, lng);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ") + " Z";
}

function bubbleRadius(count: number, maxCount: number) {
  return 9 + Math.sqrt(count / Math.max(maxCount, 1)) * 24;
}

const LABEL_OFFSETS: Record<string, [number, number]> = {
  "Almaty|Kazakhstan": [4, -24],
  "Hong Kong|Hong Kong": [-26, 18],
  "Singapore|Singapore": [4, 30],
  "Mumbai|India": [-34, -20],
  "Moscow|Russia": [10, -28],
  "Istanbul|Turkey": [8, -20],
  "Dubai|United Arab Emirates": [10, 18],
  "Manila|Philippines": [8, -22],
  "Limassol|Cyprus": [8, 18],
};

function labelOffset(city: string, country: string): [number, number] {
  return LABEL_OFFSETS[`${city}|${country}`] || [0, 0];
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

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-3">
        <Card className="overflow-hidden lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Crosshair className="h-4 w-4 text-accent" /> Карта угроз
            </CardTitle>
            <p className="text-xs text-muted">Размер маркера — число кейсов · цвет — средний риск</p>
          </CardHeader>
          <CardContent>
            {loading || !data ? (
              <Skeleton className="aspect-[2/1] w-full" />
            ) : (
              <div className="relative">
                <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded-lg border border-border bg-[#07111f]">
                  <defs>
                    <linearGradient id="ocean" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#081527" />
                      <stop offset="100%" stopColor="#0b1726" />
                    </linearGradient>
                    <linearGradient id="land" x1="0" y1="0" x2="1" y2="1">
                      <stop offset="0%" stopColor="#1e2f41" />
                      <stop offset="100%" stopColor="#142234" />
                    </linearGradient>
                    <pattern id="seaGrid" width="28" height="28" patternUnits="userSpaceOnUse">
                      <path d="M 28 0 L 0 0 0 28" fill="none" stroke="#15263a" strokeWidth="0.7" opacity="0.35" />
                    </pattern>
                  </defs>

                  <rect width={W} height={H} fill="url(#ocean)" />
                  <rect width={W} height={H} fill="url(#seaGrid)" />

                  {/* latitude / longitude reference grid */}
                  {[-120, -60, 0, 60, 120].map((lng) => {
                    const { x } = project(0, lng);
                    return (
                      <g key={`lng-${lng}`}>
                        <line x1={x} y1={24} x2={x} y2={H - 24} stroke="#20344d" strokeWidth={1} strokeDasharray="4 7" />
                        <text x={x + 5} y={28} fontSize={10} fill="#64748b">{lng > 0 ? `${lng}E` : lng < 0 ? `${Math.abs(lng)}W` : "0"}</text>
                      </g>
                    );
                  })}
                  {[-60, -30, 0, 30, 60].map((lat) => {
                    const { y } = project(lat, 0);
                    return (
                      <g key={`lat-${lat}`}>
                        <line x1={20} y1={y} x2={W - 20} y2={y} stroke="#20344d" strokeWidth={1} strokeDasharray="4 7" />
                        <text x={24} y={y - 5} fontSize={10} fill="#64748b">{lat > 0 ? `${lat}N` : lat < 0 ? `${Math.abs(lat)}S` : "EQ"}</text>
                      </g>
                    );
                  })}

                  {/* land base map */}
                  {LAND.map((shape) => {
                    const label = project(shape.label[1], shape.label[0]);
                    return (
                      <g key={shape.name}>
                        <path d={polygonPath(shape.points)} fill="url(#land)" stroke="#37506a" strokeWidth={1.2} />
                        <path d={polygonPath(shape.points)} fill="none" stroke="#6b879f" strokeOpacity={0.18} strokeWidth={4} />
                        <text x={label.x} y={label.y} textAnchor="middle" fontSize={11} fill="#70859c" letterSpacing={0}>
                          {shape.name}
                        </text>
                      </g>
                    );
                  })}

                  {/* operational route band */}
                  <path
                    d="M 80 255 C 215 206, 340 210, 455 250 S 720 304, 905 230"
                    fill="none"
                    stroke="#38bdf8"
                    strokeWidth={1.4}
                    strokeOpacity={0.18}
                    strokeDasharray="9 10"
                  />

                  {/* city risk bubbles and pins */}
                  {data.cities.map((c, i) => {
                    const { x, y } = project(c.lat, c.lng);
                    const r = bubbleRadius(c.count, maxCount);
                    const color = riskColor(c.avg_risk);
                    const labelLeft = x > W - 210;
                    const [labelDx, labelDy] = labelOffset(c.city, c.country);
                    const labelX = (labelLeft ? x - r - 116 : x + r + 10) + labelDx;
                    const labelY = Math.max(24, Math.min(H - 24, y + labelDy));
                    const labelW = Math.min(142, 54 + c.city.length * 6);
                    const isHovered = hover?.city === c.city && hover?.country === c.country;
                    const showLabel = i < 8 || isHovered;
                    return (
                      <g
                        key={i}
                        onMouseEnter={() => setHover(c)}
                        onMouseLeave={() => setHover(null)}
                        className="cursor-pointer"
                      >
                        <circle cx={x} cy={y} r={r} fill={color} fillOpacity={0.16} stroke={color} strokeOpacity={0.7} strokeWidth={1.5} />
                        <circle cx={x} cy={y} r={5.5} fill="#07111f" stroke={color} strokeWidth={2.5} />
                        <path d={`M ${x} ${y + 6} L ${x - 5} ${y + 18} L ${x + 5} ${y + 18} Z`} fill={color} opacity={0.95} />
                        {c.critical > 0 && (
                          <circle cx={x} cy={y} r={r + 4} fill="none" stroke={color} strokeOpacity={0.75} strokeWidth={1.2} strokeDasharray="3 5" />
                        )}
                        {showLabel && (
                          <>
                            <line x1={x + (labelLeft ? -r : r)} y1={y} x2={labelLeft ? labelX + labelW : labelX} y2={labelY} stroke="#6b879f" strokeOpacity={0.45} />
                            <rect x={labelX} y={labelY - 13} width={labelW} height={25} rx={3} fill="#0b1627" stroke="#253b55" />
                            <text x={labelX + 8} y={labelY + 4} fontSize={11} fill="#cbd5e1" letterSpacing={0}>
                              {c.city}
                            </text>
                            <text x={labelX + labelW - 10} y={labelY + 4} textAnchor="end" fontSize={10} fill={color} fontWeight={700}>
                              {c.count}
                            </text>
                          </>
                        )}
                      </g>
                    );
                  })}

                  <g transform="translate(28 402)">
                    <rect width="250" height="72" rx="6" fill="#0b1627" stroke="#263a52" />
                    <text x="14" y="22" fontSize="11" fill="#cbd5e1" fontWeight={700}>Risk legend</text>
                    <circle cx="20" cy="43" r="7" fill={riskColor(25)} />
                    <text x="34" y="47" fontSize="10" fill="#94a3b8">low</text>
                    <circle cx="82" cy="43" r="7" fill={riskColor(55)} />
                    <text x="96" y="47" fontSize="10" fill="#94a3b8">medium</text>
                    <circle cx="165" cy="43" r="7" fill={riskColor(85)} />
                    <text x="179" y="47" fontSize="10" fill="#94a3b8">critical</text>
                    <text x="14" y="63" fontSize="10" fill="#64748b">Bubble size = cases · pin color = average risk</text>
                  </g>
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
