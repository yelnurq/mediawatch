"use client";

import { useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { BadgeCheck, MapPin } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { CardSkeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { compactNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AccountBrief } from "@/lib/types";

export default function AccountsPage() {
  const [q, setQ] = useState("");
  const [platform, setPlatform] = useState("");
  const { data, loading, error } = useApi<{ items: AccountBrief[] }>(
    `/accounts${q ? `?q=${encodeURIComponent(q)}` : ""}`
  );

  // Доступные платформы — из загруженных данных; фильтрация клиентская.
  const platforms = Array.from(
    new Set((data?.items || []).map((a) => a.platform).filter(Boolean))
  ).sort();
  const items = (data?.items || []).filter((a) => !platform || a.platform === platform);

  return (
    <div>
      <PageHeader title="Аналитика аккаунтов" subtitle="Отслеживаемые акторы соцсетей, ранжированные по среднему риску">
        <div className="w-56">
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск по имени пользователя…" />
        </div>
      </PageHeader>
      {error && <ErrorState message={error} />}

      {platforms.length > 1 && (
        <div className="mb-4 flex flex-wrap gap-1.5">
          {[{ k: "", label: `Все (${data?.items.length || 0})` },
            ...platforms.map((p) => ({
              k: p, label: `${p} (${(data?.items || []).filter((a) => a.platform === p).length})`,
            }))].map((chip) => (
            <button
              key={chip.k || "all"}
              onClick={() => setPlatform(chip.k)}
              className={cn(
                "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
                platform === chip.k
                  ? "border-accent/40 bg-accent/15 text-accent"
                  : "border-border bg-surface text-slate-400 hover:text-slate-200"
              )}
            >
              {chip.label}
            </button>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {loading
          ? Array.from({ length: 8 }).map((_, i) => <CardSkeleton key={i} />)
          : items.map((a, i) => (
              <motion.div
                key={a.id}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.03 }}
              >
                <Link href={`/accounts/${a.id}`}>
                  <Card className="h-full transition-colors hover:border-accent/30">
                    <CardContent className="pt-5">
                      <div className="flex items-start justify-between">
                        <div className="grid h-11 w-11 place-items-center rounded-full bg-accent/15 text-sm font-bold uppercase text-accent ring-1 ring-accent/30">
                          {a.username.slice(0, 2)}
                        </div>
                        <RiskPill score={a.avg_risk} />
                      </div>
                      <div className="mt-3 flex items-center gap-1">
                        <p className="truncate text-sm font-semibold text-slate-100">@{a.username}</p>
                        {a.verified && <BadgeCheck className="h-3.5 w-3.5 text-accent" />}
                      </div>
                      <p className="truncate text-xs text-muted">{a.display_name}</p>
                      <div className="mt-3 flex items-center justify-between border-t border-border pt-3 text-xs">
                        <span className="text-slate-300">{a.platform}</span>
                        <span className="text-muted">{compactNumber(a.followers)} подписчиков</span>
                      </div>
                      <div className="mt-1.5 flex items-center gap-1 text-[11px] text-muted">
                        <MapPin className="h-3 w-3" /> {a.city}, {a.country}
                        <span className="ml-auto">{a.video_count} видео</span>
                      </div>
                    </CardContent>
                  </Card>
                </Link>
              </motion.div>
            ))}
      </div>
      {!loading && data && items.length === 0 && <EmptyState title="Аккаунты не найдены" />}
    </div>
  );
}
