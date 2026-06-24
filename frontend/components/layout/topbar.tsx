"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Search, ShieldAlert } from "lucide-react";
import { NotificationsBell } from "@/components/notifications";
import { CommandPalette } from "@/components/command-palette";
import { AuthMenu } from "@/components/auth-menu";

const MOBILE_NAV = [
  { href: "/", label: "Центр" },
  { href: "/collection", label: "Сбор" },
  { href: "/manual", label: "Ввод" },
  { href: "/investigations", label: "Кейсы" },
  { href: "/investigations?view=queue", label: "Очередь" },
  { href: "/threats", label: "Угрозы" },
  { href: "/campaigns", label: "Сети" },
  { href: "/patterns", label: "Паттерны" },
  { href: "/entities", label: "Сущности" },
  { href: "/accounts", label: "Аккаунты" },
  { href: "/graph", label: "Граф" },
  { href: "/geo", label: "Гео" },
  { href: "/analytics", label: "Аналитика" },
  { href: "/copilot", label: "ИИ" },
];

export function Topbar() {
  const router = useRouter();
  const [q, setQ] = useState("");

  function submit(e: React.FormEvent) {
    e.preventDefault();
    router.push(`/investigations?q=${encodeURIComponent(q.trim())}`);
  }

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-bg/80 backdrop-blur-md">
      <div className="flex h-16 items-center gap-3 px-4 sm:px-6 lg:px-8">
        <div className="flex items-center gap-2 lg:hidden">
          <ShieldAlert className="h-5 w-5 text-accent" />
          <span className="text-sm font-semibold text-slate-100">AMW</span>
        </div>

        <form onSubmit={submit} className="relative ml-auto w-full max-w-md">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Поиск: ID кейса, Telegram, сайт, кошелёк, аккаунт…"
            className="h-9 w-full rounded-lg border border-border bg-surface pl-9 pr-3 text-sm text-slate-200 placeholder:text-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/20"
          />
        </form>

        <CommandPalette />
        <NotificationsBell />
        <AuthMenu />

        <div className="hidden items-center gap-2 rounded-lg border border-border bg-surface px-3 py-1.5 sm:flex">
          <div className="grid h-6 w-6 place-items-center rounded-full bg-accent/20 text-[11px] font-semibold text-accent">
            AA
          </div>
          <div className="leading-tight">
            <p className="text-xs font-medium text-slate-200">Ведущий аналитик</p>
            <p className="text-[10px] text-muted">Допуск уровня 2</p>
          </div>
        </div>
      </div>

      <nav className="flex gap-1 overflow-x-auto border-t border-border px-4 py-2 lg:hidden">
        {MOBILE_NAV.map((n) => (
          <Link
            key={n.href}
            href={n.href}
            className="whitespace-nowrap rounded-md px-3 py-1 text-xs text-slate-400 hover:bg-surface hover:text-slate-200"
          >
            {n.label}
          </Link>
        ))}
      </nav>
    </header>
  );
}
