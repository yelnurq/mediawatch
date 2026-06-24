"use client";

import { useState } from "react";
import { UserPlus, ShieldCheck, User as UserIcon, Loader2, Info } from "lucide-react";
import { useApi, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input, Select } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/page-header";

interface MeResp {
  user: { sub?: string; email?: string; role?: string } | null;
  auth_enabled: boolean;
}

interface RegisterResp {
  id?: number;
  email?: string;
  role?: string;
  is_active?: boolean;
}

const ROLE_RU: Record<string, string> = {
  viewer: "Наблюдатель",
  analyst: "Аналитик",
  admin: "Администратор",
};

const ROLE_VARIANT: Record<string, "low" | "medium" | "high"> = {
  viewer: "low",
  analyst: "medium",
  admin: "high",
};

export default function UsersPage() {
  const { data: me, loading: meLoading } = useApi<MeResp>("/auth/me");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("viewer");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<RegisterResp[]>([]);

  const meUser = me?.user || null;
  const meEmail = meUser?.email || meUser?.sub || null;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await apiPost<RegisterResp>("/auth/register", {
        email,
        password,
        role,
      });
      setCreated((prev) => [res, ...prev]);
      setEmail("");
      setPassword("");
      setRole("viewer");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "";
      if (msg.includes("409")) {
        setError("Пользователь с таким email уже существует.");
      } else if (msg.includes("400")) {
        setError("Не удалось создать пользователя. Проверьте данные.");
      } else {
        setError("Ошибка при создании пользователя.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Пользователи и роли"
        subtitle="Управление доступом аналитиков и администраторов"
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Current user */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <UserIcon className="h-4 w-4 text-accent" /> Текущий пользователь
            </CardTitle>
          </CardHeader>
          <CardContent>
            {meLoading ? (
              <Skeleton className="h-16 w-full" />
            ) : meEmail ? (
              <div className="flex items-center justify-between rounded-lg border border-border bg-surface/40 px-3 py-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-full bg-accent/10 text-accent">
                    <ShieldCheck className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="text-sm text-slate-100">{meEmail}</p>
                    <p className="text-[11px] text-muted">
                      {me?.auth_enabled
                        ? "Авторизация включена"
                        : "Авторизация отключена (AUTH_ENABLED=false)"}
                    </p>
                  </div>
                </div>
                {meUser?.role && (
                  <Badge variant={ROLE_VARIANT[meUser.role] || "low"}>
                    {ROLE_RU[meUser.role] || meUser.role}
                  </Badge>
                )}
              </div>
            ) : (
              <p className="text-sm text-muted">Не удалось определить текущего пользователя.</p>
            )}

            <div className="mt-3 flex items-start gap-2 rounded-lg border border-border bg-surface/30 px-3 py-2.5 text-[11px] text-muted">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" />
              <span>
                Авторизация и проверка ролей применяются только при включённом флаге{" "}
                <span className="text-slate-300">AUTH_ENABLED</span> на сервере. Иначе все запросы
                выполняются от имени синтетического администратора.
              </span>
            </div>
          </CardContent>
        </Card>

        {/* Create user */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <UserPlus className="h-4 w-4 text-accent" /> Создать пользователя
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={onSubmit} className="space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">Email</label>
                <Input
                  type="email"
                  placeholder="user@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Пароль <span className="text-muted">(минимум 6 символов)</span>
                </label>
                <Input
                  type="password"
                  placeholder="••••••••"
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">Роль</label>
                <Select value={role} onChange={(e) => setRole(e.target.value)}>
                  <option value="viewer">Наблюдатель</option>
                  <option value="analyst">Аналитик</option>
                  <option value="admin">Администратор</option>
                </Select>
              </div>

              {error && (
                <p className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {error}
                </p>
              )}

              <Button type="submit" disabled={busy} className="w-full">
                {busy ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <UserPlus className="h-4 w-4" />
                )}
                Создать
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {/* Created in this session */}
      {created.length > 0 && (
        <Card className="mt-4">
          <CardHeader>
            <CardTitle>Созданные пользователи (в этой сессии)</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="divide-y divide-border">
              {created.map((u, i) => (
                <div
                  key={`${u.id ?? "n"}-${i}`}
                  className="flex items-center justify-between py-2.5"
                >
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 items-center justify-center rounded-full bg-surface text-slate-300">
                      <UserIcon className="h-4 w-4" />
                    </div>
                    <span className="text-sm text-slate-200">{u.email}</span>
                  </div>
                  {u.role && (
                    <Badge variant={ROLE_VARIANT[u.role] || "low"}>
                      {ROLE_RU[u.role] || u.role}
                    </Badge>
                  )}
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
