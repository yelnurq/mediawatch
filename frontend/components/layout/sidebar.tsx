"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  LayoutDashboard,
  ListChecks,
  Radar,
  Network,
  Link2,
  Users,
  Share2,
  Globe2,
  Bot,
  ShieldAlert,
  Radio,
  Fingerprint,
  BarChart3,
  Eye,
  SlidersHorizontal,
  PlusCircle,
  Crosshair,
  ShieldCheck,
  Newspaper,
  Filter,
  ScrollText,
  Copy,
  GraduationCap,
} from "lucide-react";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Командный центр", icon: LayoutDashboard, group: "Обзор" },
  { href: "/collection", label: "Сбор данных", icon: Radio, group: "Обзор" },
  { href: "/manual", label: "Ручной ввод", icon: PlusCircle, group: "Обзор" },
  { href: "/investigations", label: "Расследования", icon: ListChecks, group: "Расследование" },
  { href: "/watchlists", label: "Списки наблюдения", icon: Eye, group: "Расследование" },
  { href: "/threats", label: "Оперативная обстановка", icon: Radar, group: "Расследование" },
  { href: "/digests", label: "Сводки и рассылки", icon: Newspaper, group: "Расследование" },
  { href: "/campaigns", label: "Мошеннические сети", icon: Network, group: "Расследование" },
  { href: "/patterns", label: "Паттерны", icon: Fingerprint, group: "Разведка" },
  { href: "/entities", label: "Сущности", icon: Link2, group: "Разведка" },
  { href: "/accounts", label: "Аккаунты", icon: Users, group: "Разведка" },
  { href: "/graph", label: "Граф связей", icon: Share2, group: "Разведка" },
  { href: "/operators", label: "Операторы и перезаливы", icon: Copy, group: "Разведка" },
  { href: "/geo", label: "Гео-разведка", icon: Globe2, group: "Разведка" },
  { href: "/analytics", label: "Аналитика", icon: BarChart3, group: "Разведка" },
  { href: "/copilot", label: "ИИ-следователь", icon: Bot, group: "Разведка" },
  { href: "/ops", label: "Операции / IOC", icon: Crosshair, group: "Разведка" },
  { href: "/rules", label: "Правила и веса", icon: Filter, group: "Система" },
  { href: "/learning", label: "Обучение и калибровка", icon: GraduationCap, group: "Система" },
  { href: "/audit", label: "Журнал аудита", icon: ScrollText, group: "Система" },
  { href: "/settings", label: "Система", icon: SlidersHorizontal, group: "Система" },
  { href: "/users", label: "Пользователи и роли", icon: ShieldCheck, group: "Система" },
];

export function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 flex-col border-r border-border bg-card/70 backdrop-blur-md lg:flex">
      <div className="flex h-16 items-center gap-2.5 border-b border-border px-5">
        <div className="grid h-9 w-9 place-items-center rounded-lg bg-accent/15 ring-1 ring-accent/30">
          <ShieldAlert className="h-5 w-5 text-accent" />
        </div>
        <div className="leading-tight">
          <p className="text-sm font-semibold tracking-tight text-slate-50">AI Media Watch</p>
          <p className="text-[10px] uppercase tracking-widest text-muted">Финансовая разведка</p>
        </div>
      </div>

      <nav className="flex-1 space-y-0.5 overflow-y-auto p-3">
        {NAV.map((item, idx) => {
          const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
          const Icon = item.icon;
          const showGroup = idx === 0 || NAV[idx - 1].group !== item.group;
          return (
            <div key={item.href}>
              {showGroup && (
                <p className="px-3 pb-1 pt-3 text-[10px] font-semibold uppercase tracking-widest text-muted/70">
                  {item.group}
                </p>
              )}
              <Link
                href={item.href}
                className={cn(
                  "group flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-all",
                  active
                    ? "bg-accent/10 text-accent ring-1 ring-accent/20"
                    : "text-slate-400 hover:bg-surface hover:text-slate-200"
                )}
              >
                <Icon
                  className={cn(
                    "h-4 w-4 transition-colors",
                    active ? "text-accent" : "text-muted group-hover:text-slate-300"
                  )}
                />
                {item.label}
                {active && <span className="ml-auto h-1.5 w-1.5 rounded-full bg-accent" />}
              </Link>
            </div>
          );
        })}
      </nav>

      <div className="border-t border-border p-4">
        <div className="rounded-lg border border-border bg-surface/60 p-3">
          <div className="flex items-center gap-2">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-success opacity-75" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-success" />
            </span>
            <p className="text-xs font-medium text-slate-300">Конвейер активен</p>
          </div>
          <p className="mt-1 text-[10px] text-muted">Whisper · OCR · Vision · NER · OpenAI</p>
        </div>
      </div>
    </aside>
  );
}
