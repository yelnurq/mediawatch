"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { Network, Crown } from "lucide-react";
import { useApi } from "@/lib/api";
import { cat } from "@/lib/i18n";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";

interface Organizer {
  account: string;
  account_id: string;
  cases: number;
  entity_reach: number;
  role: string;
}
interface Cluster {
  id: string;
  size: number;
  cases: string[];
  shared_entities: string[];
  shared_accounts: string[];
  risk_avg: number;
  organizers?: Organizer[];
  category?: string | null;
}
interface ClustersResp {
  clusters: Cluster[];
  note?: string;
}

/** Авто-связанные сети — кластеры кейсов по общим сущностям/аккаунтам (/networks/auto).
 *  Вынесено из /ops на /operators, чтобы вся атрибуция групп была в одном месте. */
export function AutoNetworksCard() {
  const { data, loading, error } = useApi<ClustersResp>("/networks/auto");

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Network className="h-4 w-4 text-accent" /> Авто-связанные сети
        </CardTitle>
        <p className="text-xs text-muted">
          Кластеры кейсов, объединённые общими сущностями или аккаунтами.
        </p>
      </CardHeader>
      <CardContent>
        {loading ? (
          <Skeleton className="h-40 w-full" />
        ) : error ? (
          <ErrorState message={error} />
        ) : !data || data.clusters.length === 0 ? (
          <EmptyState
            icon={Network}
            title="Кластеры не найдены"
            description={data?.note || "Пока нет групп кейсов с общими связями."}
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {data.clusters.map((c, i) => (
              <motion.div
                key={c.id}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.04, duration: 0.35 }}
                className="rounded-lg border border-border bg-surface/40 p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="font-mono text-xs text-accent">{c.id}</span>
                    {c.category && (
                      <Badge variant="outline" className="truncate text-[10px]">{cat(c.category)}</Badge>
                    )}
                  </div>
                  <RiskPill score={c.risk_avg} />
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-muted">
                  <span>
                    Размер: <span className="font-semibold text-slate-200">{c.size}</span> кейсов
                  </span>
                  <span>
                    Средний риск:{" "}
                    <span className="font-semibold text-slate-200">{Math.round(c.risk_avg)}</span>
                  </span>
                </div>

                {c.organizers && c.organizers.length > 0 && (
                  <div className="mt-2">
                    <p className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-warning">
                      <Crown className="h-3 w-3" /> Предполагаемые организаторы
                    </p>
                    <div className="mt-1 space-y-1">
                      {c.organizers.map((o) => (
                        <Link
                          key={o.account_id}
                          href={`/accounts/${o.account_id}`}
                          className="flex items-center gap-2 rounded-md border border-border bg-bg/60 px-2 py-1 hover:border-accent/40"
                        >
                          <span className="min-w-0 flex-1 truncate text-xs text-slate-200">@{o.account}</span>
                          <span className="rounded bg-warning/15 px-1.5 py-0.5 text-[9px] font-medium text-warning">{o.role}</span>
                          <span className="whitespace-nowrap text-[10px] text-muted">
                            {o.cases} кейс. · {o.entity_reach} рекв.
                          </span>
                        </Link>
                      ))}
                    </div>
                  </div>
                )}
                {c.shared_entities.length > 0 && (
                  <div className="mt-2">
                    <p className="text-[10px] uppercase tracking-wider text-muted">Общие сущности</p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {c.shared_entities.slice(0, 8).map((e) => (
                        <Badge key={e} variant="outline" className="text-[10px]">
                          {e}
                        </Badge>
                      ))}
                      {c.shared_entities.length > 8 && (
                        <span className="text-[10px] text-muted">+{c.shared_entities.length - 8}</span>
                      )}
                    </div>
                  </div>
                )}
                {c.shared_accounts.length > 0 && (
                  <div className="mt-2">
                    <p className="text-[10px] uppercase tracking-wider text-muted">Общие аккаунты</p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {c.shared_accounts.slice(0, 6).map((a) => (
                        <Badge key={a} variant="outline" className="text-[10px]">
                          @{a}
                        </Badge>
                      ))}
                    </div>
                  </div>
                )}
                <div className="mt-2 flex flex-wrap gap-1">
                  {c.cases.slice(0, 6).map((cid) => (
                    <Link
                      key={cid}
                      href={`/cases/${cid}`}
                      className="rounded border border-border bg-bg px-1.5 py-0.5 font-mono text-[10px] text-slate-300 hover:border-accent/40 hover:text-accent"
                    >
                      {cid}
                    </Link>
                  ))}
                  {c.cases.length > 6 && (
                    <span className="text-[10px] text-muted">+{c.cases.length - 6}</span>
                  )}
                </div>
              </motion.div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
