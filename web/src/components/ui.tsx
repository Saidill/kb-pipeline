"use client";

import type { ReactNode } from "react";

import { useApi } from "@/lib/useApi";
import { apiUrl } from "@/lib/api";
import type { Role, RoleInfo } from "@/lib/types";

const STATUS_STYLES: Record<string, string> = {
  active: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  superseded: "bg-slate-100 text-slate-700 ring-slate-300",
  archived: "bg-slate-100 text-slate-700 ring-slate-300",
  draft: "bg-amber-50 text-amber-800 ring-amber-200",
};

// Access labels are always written out; the color only helps scanning.
const ACCESS_STYLES: Record<string, string> = {
  internal: "bg-slate-50 text-slate-700 ring-slate-200",
  cs: "bg-sky-50 text-sky-800 ring-sky-200",
  risk: "bg-orange-50 text-orange-800 ring-orange-200",
  hr: "bg-violet-50 text-violet-800 ring-violet-200",
  confidential: "bg-rose-50 text-rose-800 ring-rose-200",
};

export function Badge({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset ${className}`}
    >
      {children}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge className={STATUS_STYLES[status] ?? STATUS_STYLES.archived}>{status}</Badge>;
}

export function AccessBadge({ access }: { access: string }) {
  return (
    <Badge className={ACCESS_STYLES[access] ?? ACCESS_STYLES.internal}>
      <span aria-hidden>●</span> {access}
    </Badge>
  );
}

export function Card({
  title,
  action,
  children,
  className = "",
}: {
  title?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm ${className}`}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-semibold text-slate-900">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function StatTile({
  label,
  value,
  hint,
  tone = "neutral",
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "neutral" | "good" | "warning" | "critical";
}) {
  const icon = { neutral: null, good: "✓", warning: "!", critical: "✕" }[tone];
  const toneClass = {
    neutral: "text-slate-900",
    good: "text-emerald-700",
    warning: "text-amber-700",
    critical: "text-rose-700",
  }[tone];
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className={`mt-1 flex items-baseline gap-1.5 text-2xl font-semibold ${toneClass}`}>
        {icon && (
          <span aria-hidden className="text-base">
            {icon}
          </span>
        )}
        {value}
      </div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function RoleSelect({
  value,
  onChange,
  label = "Role",
}: {
  value: Role;
  onChange: (role: Role) => void;
  label?: string;
}) {
  const roles = useApi<RoleInfo[]>(apiUrl("/roles"));
  const options = roles.data ?? [{ role: value, access: [] }];
  return (
    <label className="flex items-center gap-2 text-sm text-slate-600">
      {label}
      <select
        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm font-medium text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
        value={value}
        onChange={(event) => onChange(event.target.value as Role)}
      >
        {options.map((info) => (
          <option key={info.role} value={info.role}>
            {info.role}
            {info.access.length > 0 ? ` (${info.access.join(", ")})` : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

export function LiveToggle({
  live,
  onToggle,
  updatedAt,
}: {
  live: boolean;
  onToggle: () => void;
  updatedAt?: number;
}) {
  const time = updatedAt ? new Date(updatedAt).toLocaleTimeString("id-ID") : "–";
  return (
    <button
      type="button"
      onClick={onToggle}
      className="flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-sm hover:bg-slate-50"
      title={live ? "Klik untuk menjeda pembaruan otomatis" : "Klik untuk melanjutkan"}
    >
      <span className="relative flex h-2.5 w-2.5">
        {live && (
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
        )}
        <span
          className={`relative inline-flex h-2.5 w-2.5 rounded-full ${live ? "bg-emerald-500" : "bg-slate-400"}`}
        />
      </span>
      {live ? "Live" : "Dijeda"} · diperbarui {time}
    </button>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">
      <span aria-hidden>✕ </span>
      {message}
    </div>
  );
}

export function Loading({ label = "Memuat…" }: { label?: string }) {
  return <div className="animate-pulse py-6 text-center text-sm text-slate-500">{label}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-6 text-center text-sm text-slate-500">{children}</div>;
}
