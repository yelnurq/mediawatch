"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { ShieldCheck, LogIn, UserPlus, Loader2 } from "lucide-react";
import { apiPost, setToken } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

interface LoginResp {
  access_token?: string;
  token_type?: string;
  role?: string;
  email?: string;
  status?: string;
  reason?: string;
}

interface SeedResp {
  status?: string;
  reason?: string;
  email?: string;
  created?: boolean;
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setBusy(true);
    try {
      const res = await apiPost<LoginResp>("/auth/login", { email, password });
      if (res.access_token) {
        setToken(res.access_token);
        router.push("/");
        return;
      }
      // JWT/auth disabled on backend
      setError(
        res.reason ||
          "Авторизация недоступна на сервере. Возможно, она отключена (AUTH_ENABLED)."
      );
    } catch {
      setError("Неверный email или пароль.");
    } finally {
      setBusy(false);
    }
  }

  async function onSeed() {
    setError(null);
    setInfo(null);
    setSeeding(true);
    try {
      const res = await apiPost<SeedResp>("/auth/seed-admin", {});
      if (res.status === "disabled") {
        setError(
          res.reason ||
            "Создание администратора недоступно: не заданы ADMIN_EMAIL / ADMIN_PASSWORD."
        );
      } else {
        setInfo(
          res.email
            ? `Администратор готов: ${res.email}. Войдите с учётными данными из ADMIN_EMAIL / ADMIN_PASSWORD.`
            : "Администратор создан. Войдите с учётными данными из переменных окружения."
        );
        if (res.email) setEmail(res.email);
      }
    } catch {
      setError("Не удалось создать администратора.");
    } finally {
      setSeeding(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#0b1220] px-4">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="w-full max-w-sm"
      >
        <div className="mb-6 flex flex-col items-center text-center">
          <div className="mb-3 flex h-14 w-14 items-center justify-center rounded-2xl border border-accent/30 bg-accent/10 shadow-[0_8px_32px_-8px_rgba(56,189,248,0.5)]">
            <ShieldCheck className="h-7 w-7 text-accent" />
          </div>
          <h1 className="text-lg font-semibold tracking-tight text-slate-50">
            AI Media Watch
          </h1>
          <p className="mt-1 text-sm text-muted">Вход в платформу мониторинга</p>
        </div>

        <form
          onSubmit={onSubmit}
          className="rounded-2xl border border-border bg-card/80 p-6 shadow-card backdrop-blur-sm"
        >
          <label className="mb-1 block text-xs font-medium text-slate-300">Email</label>
          <Input
            type="email"
            autoComplete="username"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />

          <label className="mb-1 mt-4 block text-xs font-medium text-slate-300">Пароль</label>
          <Input
            type="password"
            autoComplete="current-password"
            placeholder="••••••••"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />

          {error && (
            <p className="mt-4 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
              {error}
            </p>
          )}
          {info && (
            <p className="mt-4 rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
              {info}
            </p>
          )}

          <Button type="submit" disabled={busy} className="mt-5 w-full">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <LogIn className="h-4 w-4" />}
            Войти
          </Button>

          <div className="mt-4 border-t border-border pt-4 text-center">
            <button
              type="button"
              onClick={onSeed}
              disabled={seeding}
              className="inline-flex items-center gap-1.5 text-xs text-slate-400 transition-colors hover:text-accent disabled:opacity-50"
            >
              {seeding ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UserPlus className="h-3.5 w-3.5" />
              )}
              Создать первого администратора
            </button>
          </div>
        </form>

        <p className="mt-4 text-center text-[11px] text-muted">
          Авторизация активна только при включённом флаге AUTH_ENABLED на сервере.
        </p>
      </motion.div>
    </div>
  );
}
