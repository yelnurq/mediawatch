"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { Network, Users, Video, Send, Globe, Wallet, Radio } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { CardSkeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { compactNumber } from "@/lib/format";
import { cat, UI } from "@/lib/i18n";

interface NetworkSummary {
  id: string;
  name: string;
  category: string;
  risk: number;
  status: string;
  estimated_reach: number;
  account_count: number;
  video_count: number;
  entity_count: number;
  telegram_count?: number;
  website_count?: number;
  wallet_count?: number;
}

export default function NetworksPage() {
  const { data, loading, error } = useApi<{ items: NetworkSummary[] }>("/networks");

  return (
    <div>
      <PageHeader
        title="Мошеннические сети"
        subtitle="Координированные сети продвижения, выявленные по общим признакам и точкам сбора жертв"
      />
      {error && <ErrorState message={error} />}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {loading
          ? Array.from({ length: 6 }).map((_, i) => <CardSkeleton key={i} />)
          : data?.items.map((c, i) => (
              <motion.div
                key={c.id}
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.05 }}
              >
                <Link href={`/campaigns/${c.id}`}>
                  <Card className="h-full border-border bg-card/80 shadow-card backdrop-blur-sm transition-colors hover:border-accent/30">
                    <CardContent className="pt-5">
                      <div className="flex items-start justify-between">
                        <div className="grid h-10 w-10 place-items-center rounded-lg bg-accent/15 ring-1 ring-accent/30">
                          <Network className="h-5 w-5 text-accent" />
                        </div>
                        <RiskPill score={c.risk} />
                      </div>
                      <h3 className="mt-3 font-semibold text-slate-100">{c.name}</h3>
                      <Badge variant="outline" className="mt-1">
                        {cat(c.category)}
                      </Badge>
                      <div className="mt-4 grid grid-cols-3 gap-2 border-t border-border pt-3 text-center">
                        <Stat icon={Video} value={c.video_count} label={UI.common.videos} />
                        <Stat icon={Users} value={c.account_count} label={UI.common.accounts} />
                        <Stat icon={Network} value={c.entity_count} label={UI.common.entities} />
                      </div>
                      {(c.telegram_count || c.website_count || c.wallet_count) ? (
                        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[10px] text-muted">
                          {!!c.telegram_count && (
                            <span className="flex items-center gap-1 rounded-md border border-border bg-surface/40 px-1.5 py-0.5">
                              <Send className="h-3 w-3" /> {c.telegram_count}
                            </span>
                          )}
                          {!!c.website_count && (
                            <span className="flex items-center gap-1 rounded-md border border-border bg-surface/40 px-1.5 py-0.5">
                              <Globe className="h-3 w-3" /> {c.website_count}
                            </span>
                          )}
                          {!!c.wallet_count && (
                            <span className="flex items-center gap-1 rounded-md border border-border bg-surface/40 px-1.5 py-0.5">
                              <Wallet className="h-3 w-3" /> {c.wallet_count}
                            </span>
                          )}
                        </div>
                      ) : null}
                      <div className="mt-3 flex items-center justify-between text-xs">
                        <span className="flex items-center gap-1 text-muted">
                          <Radio className="h-3.5 w-3.5" /> Охват аудитории
                        </span>
                        <span className="font-semibold text-slate-200">
                          {compactNumber(c.estimated_reach)}
                        </span>
                      </div>
                    </CardContent>
                  </Card>
                </Link>
              </motion.div>
            ))}
      </div>
      {!loading && data && data.items.length === 0 && (
        <EmptyState title="Мошеннические сети не обнаружены" />
      )}
    </div>
  );
}

function Stat({
  icon: Icon,
  value,
  label,
}: {
  icon: React.ComponentType<{ className?: string }>;
  value: number;
  label: string;
}) {
  return (
    <div>
      <Icon className="mx-auto h-3.5 w-3.5 text-muted" />
      <p className="mt-1 text-sm font-semibold text-slate-100">{value}</p>
      <p className="text-[10px] text-muted">{label}</p>
    </div>
  );
}
