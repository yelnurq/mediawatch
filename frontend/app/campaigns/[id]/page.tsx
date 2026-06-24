"use client";

import { useParams } from "next/navigation";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Network,
  Bot,
  Users,
  Video,
  Radio,
  Send,
  Globe,
  Wallet,
  Phone,
  Mail,
  Clock,
} from "lucide-react";
import { useApi } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/empty";
import { RiskPill, StatPill } from "@/components/widgets";
import { compactNumber, formatDate } from "@/lib/format";
import { cat, stat, UI } from "@/lib/i18n";

interface GroupedEntity {
  id: string;
  value: string;
  risk: number;
  first_seen?: string | null;
  last_seen?: string | null;
  notes?: string;
}

interface NetworkAccount {
  id: string;
  username: string;
  display_name?: string;
  platform?: string;
  followers?: number;
  avg_risk: number;
}

interface NetworkVideo {
  id: string;
  title: string;
  platform: string;
  views: number;
  thumbnail_color?: string;
  case_id?: string | null;
}

interface TimelineEvent {
  date?: string | null;
  title: string;
  detail?: string;
}

interface NetworkDetail {
  id: string;
  name: string;
  category: string;
  risk: number;
  status: string;
  estimated_reach: number;
  first_seen?: string | null;
  last_seen?: string | null;
  account_count: number;
  video_count: number;
  entity_count: number;
  case_count?: number;
  explanation: string;
  accounts: NetworkAccount[];
  videos: NetworkVideo[];
  telegram: GroupedEntity[];
  websites: GroupedEntity[];
  wallets: GroupedEntity[];
  phones?: GroupedEntity[];
  emails?: GroupedEntity[];
  timeline: TimelineEvent[];
}

export default function NetworkDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error } = useApi<NetworkDetail>(`/networks/${id}`);

  if (loading) return <Skeleton className="h-96 w-full" />;
  if (error) return <ErrorState message={error} />;
  if (!data) return null;

  return (
    <div>
      <div className="mb-5 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs text-muted">
            <Link href="/campaigns" className="hover:text-accent">
              {UI.nav.networks}
            </Link>
            <span>/</span>
            <span className="font-mono text-accent">{data.id}</span>
          </div>
          <h1 className="mt-2 flex items-center gap-2 text-xl font-semibold text-slate-50">
            <Network className="h-5 w-5 text-accent" /> {data.name}
          </h1>
          <p className="mt-1 text-xs text-muted">Профиль мошеннической сети</p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="outline">{cat(data.category)}</Badge>
          <Badge variant="critical">{stat(data.status)}</Badge>
          <RiskPill score={data.risk} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatPill label={UI.common.videos} value={data.video_count} />
        <StatPill label={UI.common.accounts} value={data.account_count} />
        <StatPill label={UI.common.entities} value={data.entity_count} />
        <StatPill label="Охват аудитории" value={compactNumber(data.estimated_reach)} />
        <StatPill label="Первое появление" value={formatDate(data.first_seen)} />
      </div>

      <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
        <Card className="mt-4 border-accent/20 bg-accent/5 shadow-card backdrop-blur-sm">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Bot className="h-4 w-4 text-accent" /> Аналитическое заключение
              <span className="ml-1 rounded-md bg-accent/20 px-1.5 py-0.5 text-[10px] font-semibold text-accent">
                ИИ
              </span>
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm leading-relaxed text-slate-200">{data.explanation}</p>
          </CardContent>
        </Card>
      </motion.div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="border-border bg-card/80 shadow-card backdrop-blur-sm lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Video className="h-4 w-4 text-accent" /> Видео сети
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {data.videos.length === 0 && (
              <p className="text-xs text-muted">{UI.common.noData}</p>
            )}
            {data.videos.map((v) => (
              <div
                key={v.id}
                className="flex items-center gap-3 rounded-lg border border-border bg-surface/40 p-2.5"
              >
                <div
                  className="h-9 w-14 flex-shrink-0 rounded"
                  style={{
                    background: `linear-gradient(135deg, ${v.thumbnail_color || "#1f2937"}, #0b1220)`,
                  }}
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium text-slate-200">{v.title}</p>
                  <p className="text-[11px] text-muted">
                    {v.platform} · {compactNumber(v.views)} просм.
                  </p>
                </div>
                {v.case_id ? (
                  <Link
                    href={`/cases/${v.case_id}`}
                    className="text-[11px] text-accent hover:underline"
                  >
                    {v.case_id}
                  </Link>
                ) : (
                  <span className="text-[11px] text-muted">нет кейса</span>
                )}
              </div>
            ))}
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card className="border-border bg-card/80 shadow-card backdrop-blur-sm">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Users className="h-4 w-4 text-accent" /> Аккаунты сети
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {data.accounts.length === 0 && (
                <p className="text-xs text-muted">{UI.common.noData}</p>
              )}
              {data.accounts.map((a) => (
                <Link
                  key={a.id}
                  href={`/accounts/${a.id}`}
                  className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
                >
                  <div className="grid h-7 w-7 place-items-center rounded-full bg-accent/15 text-[10px] font-semibold uppercase text-accent">
                    {a.username.slice(0, 2)}
                  </div>
                  <span className="flex-1 truncate text-xs text-slate-200">@{a.username}</span>
                  <RiskPill score={a.avg_risk} />
                </Link>
              ))}
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
        <EntityList
          icon={Send}
          title="Telegram-каналы"
          items={data.telegram}
          empty="Каналы не обнаружены"
        />
        <EntityList
          icon={Globe}
          title="Сайты"
          items={data.websites}
          empty="Сайты не обнаружены"
        />
        <EntityList
          icon={Wallet}
          title="Криптокошельки"
          items={data.wallets}
          empty="Кошельки не обнаружены"
          mono
        />
      </div>

      {((data.phones && data.phones.length > 0) ||
        (data.emails && data.emails.length > 0)) && (
        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          {data.phones && data.phones.length > 0 && (
            <EntityList icon={Phone} title="Телефоны" items={data.phones} empty="" />
          )}
          {data.emails && data.emails.length > 0 && (
            <EntityList icon={Mail} title="Email-адреса" items={data.emails} empty="" />
          )}
        </div>
      )}

      <Card className="mt-4 border-border bg-card/80 shadow-card backdrop-blur-sm">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-accent" /> {UI.common.timeline} сети
          </CardTitle>
        </CardHeader>
        <CardContent>
          {data.timeline.length === 0 ? (
            <p className="text-xs text-muted">{UI.common.noData}</p>
          ) : (
            <ol className="relative space-y-4 border-l border-border pl-5">
              {data.timeline.map((ev, i) => (
                <motion.li
                  key={i}
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: i * 0.05 }}
                  className="relative"
                >
                  <span className="absolute -left-[23px] top-1 h-2.5 w-2.5 rounded-full bg-accent ring-4 ring-accent/15" />
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-sm font-medium text-slate-100">{ev.title}</p>
                    {ev.date && (
                      <span className="text-[11px] text-muted">{formatDate(ev.date)}</span>
                    )}
                  </div>
                  {ev.detail && (
                    <p className="mt-0.5 text-xs leading-relaxed text-muted">{ev.detail}</p>
                  )}
                </motion.li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function EntityList({
  icon: Icon,
  title,
  items,
  empty,
  mono,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  items: GroupedEntity[];
  empty: string;
  mono?: boolean;
}) {
  return (
    <Card className="border-border bg-card/80 shadow-card backdrop-blur-sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Icon className="h-4 w-4 text-accent" /> {title}
          <span className="ml-auto text-xs font-normal text-muted">{items.length}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {items.length === 0 ? (
          <p className="text-xs text-muted">{empty || UI.common.noData}</p>
        ) : (
          items.map((e) => (
            <Link
              key={e.id}
              href={`/entities/${e.id}`}
              className="flex items-center gap-2 rounded-lg border border-border bg-surface/40 px-2.5 py-2 hover:border-accent/30"
            >
              <span
                className={`flex-1 truncate text-[11px] text-slate-200 ${mono ? "font-mono" : ""}`}
              >
                {e.value}
              </span>
              <RiskPill score={e.risk} />
            </Link>
          ))
        )}
      </CardContent>
    </Card>
  );
}
