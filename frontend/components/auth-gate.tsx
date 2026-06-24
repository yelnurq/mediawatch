"use client";

import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { getToken } from "@/lib/api";
import { Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";

/**
 * Client-side authorization gate.
 *
 * The access token lives in localStorage (set by the login page), so the guard
 * has to run in the browser — Next middleware can't see it. Behaviour:
 *  - /login            -> rendered bare (no app shell), regardless of token.
 *  - any other route   -> if no token, redirect to /login; otherwise render the
 *                          full Sidebar/Topbar shell around the page.
 *
 * Protected pages are never rendered before the token check, so unauthenticated
 * content never flashes on screen.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const isLogin = pathname === "/login";
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const token = getToken();
    if (isLogin) {
      // Already authenticated visitors shouldn't sit on the login screen.
      if (token) router.replace("/");
      return;
    }
    if (!token) {
      router.replace("/login");
      return;
    }
    setReady(true);
  }, [pathname, isLogin, router]);

  // Login route renders standalone (its own full-screen layout).
  if (isLogin) return <>{children}</>;

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-bg text-muted">
        <ShieldCheck className="mr-2 h-5 w-5 animate-pulse text-accent" />
        <span className="text-sm">Проверка авторизации…</span>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-h-screen flex-1 flex-col lg:pl-64">
        <Topbar />
        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}

export default AuthGate;
