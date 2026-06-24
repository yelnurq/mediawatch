"use client";

import { useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Check, Circle, Loader2, ChevronRight, ShieldCheck, ArrowUpCircle, X,
  Eye, Radar, FileDown, Megaphone, CheckCircle2, Workflow as WorkflowIcon,
} from "lucide-react";
import { useApi, apiPost, reportUrl } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

interface WF {
  stage: string;
  stages: string[];
  progress: number;
  verdict: string;
  status: string;
  checklist: { key: string; title: string; done: boolean; hint?: string; link?: string; action?: string | null; optional?: boolean }[];
  next_actions: { label: string; action: string; kind: string }[];
}

const KIND_VARIANT: Record<string, any> = {
  primary: "default", warning: "secondary", secondary: "secondary", ghost: "ghost",
};

export function InvestigationWorkflow({ caseId, onChanged }: { caseId: string; onChanged?: () => void }) {
  const { data, loading, reload } = useApi<WF>(`/cases/${caseId}/workflow`);
  const [busy, setBusy] = useState<string | null>(null);
  const [complaint, setComplaint] = useState<{ target: string; text: string } | null>(null);

  async function act(action: string) {
    setBusy(action);
    setComplaint(null);
    try {
      const r = await apiPost<any>(`/cases/${caseId}/action`, { action });
      if (action === "report" && r.url) {
        window.open(reportUrl(caseId), "_blank");
      } else if (action.startsWith("complaint_")) {
        const target = action === "complaint_platform" ? "platform" : "regulator";
        const c = await apiPost<any>(`/cases/${caseId}/complaint`, { target });
        setComplaint({ target, text: c.text || "Не удалось сформировать жалобу." });
      }
      reload();
      onChanged?.();
    } finally {
      setBusy(null);
    }
  }

  if (loading || !data) return <Skeleton className="mb-4 h-40 w-full" />;

  const stageIdx = data.stages.indexOf(data.stage);

  return (
    <Card className="mb-4 border-accent/20">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <WorkflowIcon className="h-4 w-4 text-accent" /> Рабочий процесс расследования
        </CardTitle>
        <span className="text-xs text-muted">{data.progress}% завершено</span>
      </CardHeader>
      <CardContent>
        {/* Stage stepper */}
        <div className="mb-4 flex items-center gap-1">
          {data.stages.map((s, i) => (
            <div key={s} className="flex flex-1 items-center gap-1">
              <div className={cn(
                "flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium whitespace-nowrap",
                i < stageIdx ? "bg-success/15 text-success"
                : i === stageIdx ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                : "bg-surface text-muted",
              )}>
                {i < stageIdx ? <Check className="h-3 w-3" /> : <Circle className="h-3 w-3" />}
                {s}
              </div>
              {i < data.stages.length - 1 && <div className="h-px flex-1 bg-border" />}
            </div>
          ))}
        </div>

        {/* Progress bar */}
        <div className="mb-4 h-1.5 overflow-hidden rounded-full bg-surface">
          <motion.div className="h-full rounded-full bg-accent"
            initial={{ width: 0 }} animate={{ width: `${data.progress}%` }} transition={{ duration: 0.6 }} />
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* Checklist */}
          <div className="space-y-1.5">
            {data.checklist.map((c) => (
              <div key={c.key} className="flex items-start gap-2 rounded-lg border border-border bg-surface/40 px-3 py-2">
                <div className={cn("mt-0.5 grid h-4 w-4 flex-shrink-0 place-items-center rounded-full",
                  c.done ? "bg-success text-slate-950" : "border border-muted text-transparent")}>
                  {c.done && <Check className="h-3 w-3" />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className={cn("text-xs font-medium", c.done ? "text-slate-400 line-through" : "text-slate-200")}>
                      {c.title}
                    </span>
                    {c.optional && <span className="text-[9px] text-muted">(опц.)</span>}
                  </div>
                  {c.hint && <p className="text-[11px] text-muted">{c.hint}</p>}
                </div>
                {c.link && (
                  <Link href={c.link} className="text-accent hover:text-accent-glow">
                    <ChevronRight className="h-4 w-4" />
                  </Link>
                )}
              </div>
            ))}
          </div>

          {/* Next actions */}
          <div>
            <p className="mb-2 text-[11px] uppercase tracking-wider text-muted">Рекомендуемые действия</p>
            <div className="flex flex-col gap-2">
              {data.next_actions.map((na) => (
                <Button key={na.action} variant={KIND_VARIANT[na.kind] || "secondary"} size="sm"
                  disabled={!!busy} onClick={() => act(na.action)} className="justify-start">
                  {busy === na.action ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : actionIcon(na.action)}
                  {na.label}
                </Button>
              ))}
            </div>
            {complaint && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}
                className="mt-3 rounded-lg border border-border bg-bg/60 p-3">
                <div className="mb-1 flex items-center justify-between">
                  <span className="text-[11px] font-medium text-accent">
                    Жалоба ({complaint.target === "platform" ? "площадка" : "регулятор"})
                  </span>
                  <button onClick={() => navigator.clipboard?.writeText(complaint.text)}
                    className="text-[10px] text-accent hover:underline">копировать</button>
                </div>
                <p className="max-h-48 overflow-y-auto whitespace-pre-wrap text-[11px] leading-relaxed text-slate-300">
                  {complaint.text}
                </p>
              </motion.div>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function actionIcon(a: string) {
  const cls = "h-3.5 w-3.5";
  if (a === "confirm") return <ShieldCheck className={cls} />;
  if (a === "escalate") return <ArrowUpCircle className={cls} />;
  if (a === "dismiss") return <X className={cls} />;
  if (a === "watchlist_entities") return <Eye className={cls} />;
  if (a === "monitor_entities") return <Radar className={cls} />;
  if (a === "report") return <FileDown className={cls} />;
  if (a.startsWith("complaint")) return <Megaphone className={cls} />;
  if (a === "resolve") return <CheckCircle2 className={cls} />;
  return <ChevronRight className={cls} />;
}
