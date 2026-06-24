"use client";

import { useState } from "react";
import Link from "next/link";
import { Send, Globe, Wallet, Phone, Mail, Link2 } from "lucide-react";
import { useApi } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { TableSkeleton } from "@/components/ui/skeleton";
import { ErrorState, EmptyState } from "@/components/ui/empty";
import { RiskPill } from "@/components/widgets";
import { PageHeader } from "@/components/page-header";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { etype, UI } from "@/lib/i18n";
import type { EntityListItem } from "@/lib/types";

const TYPES = [
  { key: "", label: UI.common.all, icon: Link2 },
  { key: "telegram", label: "Telegram", icon: Send },
  { key: "website", label: "Сайт", icon: Globe },
  { key: "wallet", label: "Кошелёк", icon: Wallet },
  { key: "phone", label: "Телефон", icon: Phone },
  { key: "email", label: "Email", icon: Mail },
];

export default function EntitiesPage() {
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const path = `/entities?${new URLSearchParams({ ...(type ? { type } : {}), ...(q ? { q } : {}) }).toString()}`;
  const { data, loading, error } = useApi<{ items: EntityListItem[]; counts: Record<string, number> }>(path);

  return (
    <div>
      <PageHeader title="Разведка по сущностям" subtitle="Внеплатформенные контактные и финансовые идентификаторы" />

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex flex-wrap gap-1.5">
          {TYPES.map((t) => {
            const Icon = t.icon;
            const count = t.key ? data?.counts?.[t.key] : Object.values(data?.counts || {}).reduce((a, b) => a + b, 0);
            return (
              <button
                key={t.key}
                onClick={() => setType(t.key)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs transition-colors",
                  type === t.key
                    ? "border-accent/40 bg-accent/10 text-accent"
                    : "border-border bg-surface text-slate-400 hover:text-slate-200"
                )}
              >
                <Icon className="h-3.5 w-3.5" /> {t.label}
                {count !== undefined && <span className="text-muted">({count})</span>}
              </button>
            );
          })}
        </div>
        <div className="sm:ml-auto sm:w-64">
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск по значению…" />
        </div>
      </div>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted">
                <th className="px-4 py-3 font-medium">Тип</th>
                <th className="px-4 py-3 font-medium">Значение</th>
                <th className="px-4 py-3 font-medium">Риск</th>
                <th className="px-4 py-3 font-medium">Связанные кейсы</th>
                <th className="px-4 py-3 font-medium">Первое появление</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={5} className="p-4">
                    <TableSkeleton rows={8} />
                  </td>
                </tr>
              )}
              {!loading &&
                data?.items.map((e) => (
                  <tr key={e.id} className="border-b border-border/60 hover:bg-surface/60">
                    <td className="px-4 py-3 text-xs text-slate-300">{etype(e.type)}</td>
                    <td className="px-4 py-3">
                      <Link
                        href={`/entities/${e.id}`}
                        className="font-mono text-xs text-accent hover:underline"
                      >
                        {e.value}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <RiskPill score={e.risk} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-400">{e.linked_cases}</td>
                    <td className="px-4 py-3 text-[11px] text-muted">{formatDate(e.first_seen)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {error && <ErrorState message={error} />}
        {!loading && data && data.items.length === 0 && <EmptyState title="Сущности не найдены" />}
      </Card>
    </div>
  );
}
