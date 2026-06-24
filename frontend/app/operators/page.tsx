"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import {
  Users,
  Network,
  Repeat,
  Wallet,
  Send,
  Layers,
  Info,
  Fingerprint,
} from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { CardSkeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { AutoNetworksCard } from "@/components/auto-networks-card";

interface Operator {
  id: string;
  accounts: string[];
  networks: string[];
  shared_wallets: string[];
  shared_telegram: string[];
  reposts: number;
  cases: number;
  risk_avg: number;
}

interface OperatorsResponse {
  operators: Operator[];
  note?: string;
}

function StatChip({
  icon: Icon,
  value,
  label,
}: {
  icon: React.ComponentType<{ className?: string }>;
  value: number;
  label: string;
}) {
  return (
    <div className="flex flex-col items-center rounded-lg border border-border bg-surface/60 px-2 py-2 text-center">
      <Icon className="mb-1 h-3.5 w-3.5 text-accent" />
      <span className="text-sm font-semibold tabular-nums text-slate-100">{value}</span>
      <span className="text-[10px] uppercase tracking-wider text-muted">{label}</span>
    </div>
  );
}

export default function OperatorsPage() {
  const { data, loading, error } = useApi<OperatorsResponse>("/operators");
  const operators = data?.operators ?? [];

  return (
    <div>
      <PageHeader
        title="Операторы и перезаливы"
        subtitle="Атрибуция операторов: аккаунты, объединённые общими реквизитами и перезаливами"
      />

      <div className="mb-5 flex items-start gap-2 rounded-xl border border-border bg-card/60 p-4 text-xs leading-relaxed text-slate-400">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
        <p>
          Оператор — это кластер из нескольких аккаунтов, объединённых по общим
          реквизитам (криптокошельки, Telegram-каналы, домены) и/или по
          перезаливам одного и того же видео (совпадение перцептивных хешей).
          Такая атрибуция помогает выявлять единый источник кампаний нелегального
          гэмблинга, финансовых пирамид и мошенничества за разными «масками».
        </p>
      </div>

      {error && <ErrorState message={error} />}
      {!error && data?.note && (
        <div className="mb-4 rounded-lg border border-warning/30 bg-warning/10 px-4 py-2.5 text-xs text-warning">
          {data.note}
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      ) : operators.length === 0 ? (
        !error && (
          <EmptyState
            title="Операторы не выявлены"
            description="Нет аккаунтов, связанных общими реквизитами или перезаливами"
          />
        )
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {operators.map((op, i) => (
            <motion.div
              key={op.id}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.04, duration: 0.4 }}
            >
              <Card className="h-full transition-colors hover:border-accent/30">
                <CardContent className="pt-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <div className="grid h-11 w-11 place-items-center rounded-xl bg-accent/15 text-accent ring-1 ring-accent/30">
                        <Fingerprint className="h-5 w-5" />
                      </div>
                      <div>
                        <p className="text-sm font-semibold text-slate-100">
                          Оператор {op.id.replace("op-", "#")}
                        </p>
                        <p className="text-xs text-muted">
                          {op.accounts.length} связанных аккаунтов
                        </p>
                      </div>
                    </div>
                    <div className="flex flex-col items-end gap-1">
                      <RiskPill score={op.risk_avg} />
                      <span className="text-[10px] uppercase tracking-wider text-muted">
                        средний риск
                      </span>
                    </div>
                  </div>

                  <div className="mt-4 grid grid-cols-4 gap-2">
                    <StatChip icon={Users} value={op.accounts.length} label="аккаунтов" />
                    <StatChip icon={Network} value={op.networks.length} label="сетей" />
                    <StatChip icon={Repeat} value={op.reposts} label="перезаливов" />
                    <StatChip icon={Layers} value={op.cases} label="кейсов" />
                  </div>

                  <div className="mt-4">
                    <p className="mb-1.5 text-[11px] uppercase tracking-wider text-muted">
                      Аккаунты
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {op.accounts.map((acc) => (
                        <Link
                          key={acc}
                          href={`/accounts?q=${encodeURIComponent(acc)}`}
                          className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-1 text-xs text-accent transition-colors hover:border-accent/40 hover:bg-accent/10"
                        >
                          @{acc}
                        </Link>
                      ))}
                    </div>
                  </div>

                  {op.networks.length > 0 && (
                    <div className="mt-3">
                      <p className="mb-1.5 text-[11px] uppercase tracking-wider text-muted">
                        Сети / кампании
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {op.networks.map((n) => (
                          <span
                            key={n}
                            className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-1 text-xs text-slate-300 ring-1 ring-border"
                          >
                            <Network className="h-3 w-3 text-muted" />
                            {n}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {(op.shared_wallets.length > 0 || op.shared_telegram.length > 0) && (
                    <div className="mt-3 border-t border-border pt-3">
                      <p className="mb-1.5 text-[11px] uppercase tracking-wider text-muted">
                        Общие реквизиты
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {op.shared_wallets.map((w) => (
                          <span
                            key={`w-${w}`}
                            className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-1 font-mono text-[11px] text-slate-300 ring-1 ring-border"
                          >
                            <Wallet className="h-3 w-3 text-warning" />
                            {w}
                          </span>
                        ))}
                        {op.shared_telegram.map((t) => (
                          <span
                            key={`t-${t}`}
                            className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-1 text-[11px] text-slate-300 ring-1 ring-border"
                          >
                            <Send className="h-3 w-3 text-accent" />
                            {t}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            </motion.div>
          ))}
        </div>
      )}

      <div className="mt-6">
        <AutoNetworksCard />
      </div>
    </div>
  );
}
