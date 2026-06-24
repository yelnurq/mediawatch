"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { LogIn, LogOut, ShieldCheck } from "lucide-react";
import { apiGet, getToken, clearToken } from "@/lib/api";

interface MeResp {
  user: { sub?: string; email?: string; role?: string } | null;
  auth_enabled: boolean;
}

/**
 * Client component shown in the top bar.
 * - If a token exists: shows the current user (best-effort via /auth/me) and a
 *   "Выйти" button (clears the token and reloads).
 * - Otherwise: shows a "Вход" link to /login.
 */
export function AuthMenu() {
  const [hasToken, setHasToken] = useState(false);
  const [email, setEmail] = useState<string | null>(null);

  useEffect(() => {
    const token = getToken();
    setHasToken(!!token);
    if (!token) return;
    let active = true;
    apiGet<MeResp>("/auth/me")
      .then((res) => {
        if (active) setEmail(res.user?.email || res.user?.sub || null);
      })
      .catch(() => {
        /* /auth/me may be unavailable; keep showing the logout control */
      });
    return () => {
      active = false;
    };
  }, []);

  function onLogout() {
    clearToken();
    if (typeof window !== "undefined") window.location.reload();
  }

  if (!hasToken) {
    return (
      <Link
        href="/login"
        className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-slate-300 transition-colors hover:text-slate-100"
      >
        <LogIn className="h-3.5 w-3.5" />
        Вход
      </Link>
    );
  }

  return (
    <div className="flex items-center gap-2">
      {email && (
        <span className="hidden items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-300 sm:inline-flex">
          <ShieldCheck className="h-3.5 w-3.5 text-accent" />
          {email}
        </span>
      )}
      <button
        onClick={onLogout}
        className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-slate-300 transition-colors hover:text-danger"
      >
        <LogOut className="h-3.5 w-3.5" />
        Выйти
      </button>
    </div>
  );
}

export default AuthMenu;
