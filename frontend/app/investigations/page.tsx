"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Table2, Columns3, ListChecks } from "lucide-react";
import { TableSkeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/page-header";
import { cn } from "@/lib/utils";
import { CaseTableView } from "@/components/case-views/table-view";
import { CaseBoardView } from "@/components/case-views/board-view";
import { CaseQueueView } from "@/components/case-views/queue-view";

const VIEWS = [
  { key: "table", label: "Таблица", icon: Table2 },
  { key: "board", label: "Канбан", icon: Columns3 },
  { key: "queue", label: "Очередь", icon: ListChecks },
] as const;

type ViewKey = (typeof VIEWS)[number]["key"];

function InvestigationsInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const initial = (sp.get("view") as ViewKey) || "table";
  const [view, setView] = useState<ViewKey>(
    VIEWS.some((v) => v.key === initial) ? initial : "table"
  );

  function pick(v: ViewKey) {
    setView(v);
    // Сохраняем выбранный вид в URL (без скролла), чтобы прямые ссылки
    // открывали нужное представление.
    const params = new URLSearchParams(Array.from(sp.entries()));
    params.set("view", v);
    router.replace(`/investigations?${params.toString()}`, { scroll: false });
  }

  return (
    <div>
      <PageHeader
        title="Расследования"
        subtitle="Кейсы, выявленные ИИ — единое рабочее пространство: таблица, канбан и очередь проверки"
      >
        <div className="inline-flex gap-1 rounded-lg border border-border bg-surface p-1">
          {VIEWS.map((v) => {
            const Icon = v.icon;
            return (
              <button
                key={v.key}
                onClick={() => pick(v.key)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                  view === v.key ? "bg-accent text-slate-950" : "text-slate-400 hover:text-slate-200"
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {v.label}
              </button>
            );
          })}
        </div>
      </PageHeader>

      {view === "table" && <CaseTableView />}
      {view === "board" && <CaseBoardView />}
      {view === "queue" && <CaseQueueView />}
    </div>
  );
}

export default function InvestigationsPage() {
  return (
    <Suspense fallback={<TableSkeleton rows={10} />}>
      <InvestigationsInner />
    </Suspense>
  );
}
