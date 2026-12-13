"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ResultCard } from "@/components/search/ResultCard";
import { TracePanel } from "@/components/search/TracePanel";
import { Empty, ErrorBox, Loading, RoleSelect } from "@/components/ui";
import { apiUrl } from "@/lib/api";
import { CONFIG_LABELS, EXCLUDED_LABELS } from "@/lib/format";
import type { Role, SearchResponse } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const ROLES: Role[] = ["staff", "cs", "risk", "hr", "audit"];
const EXAMPLES: { q: string; role: Role; compare?: Role; asOf?: string }[] = [
  { q: "Berapa limit kartu kredit Gold sekarang?", role: "cs" },
  { q: "temuan audit kenaikan limit kartu Gold", role: "cs", compare: "audit" },
  { q: "limit KK berapa?", role: "staff" },
  { q: "Berapa limit kartu kredit Gold?", role: "staff", asOf: "2024-06-01" },
  { q: "kolom yang menyimpan plafon nasabah apa?", role: "risk" },
];

function asRole(value: string | null, fallback: Role): Role {
  return ROLES.includes(value as Role) ? (value as Role) : fallback;
}

function ResultColumn({
  response,
  loading,
  error,
  role,
  others,
  compareRole,
  onTrace,
}: {
  response?: SearchResponse;
  loading: boolean;
  error?: string;
  role: Role;
  others?: Set<string>;
  compareRole?: Role;
  onTrace: (chunkId: string, role: Role) => void;
}) {
  if (loading) return <Loading label={`Mencari sebagai ${role}…`} />;
  if (error) return <ErrorBox message={error} />;
  if (!response) return null;
  const excluded = Object.entries(response.excluded ?? {});
  return (
    <div className="space-y-3">
      <div className="text-sm text-slate-600">
        <span className="font-semibold text-slate-900">{response.count} hasil</span> sebagai{" "}
        <span className="font-semibold text-slate-900">{role}</span>
        {response.as_of && <> · versi yang berlaku pada {response.as_of}</>}
      </div>
      {excluded.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          Dikecualikan oleh filter versi:{" "}
          {excluded.map(([reason, n]) => `${n} ${EXCLUDED_LABELS[reason] ?? reason}`).join(", ")}
        </div>
      )}
      {response.results.length === 0 ? (
        <Empty>Tidak ada hasil yang boleh dilihat role ini.</Empty>
      ) : (
        response.results.map((result) => (
          <ResultCard
            key={result.chunk_id}
            result={result}
            onTrace={() => onTrace(result.chunk_id, role)}
            onlyFor={others && compareRole && !others.has(result.chunk_id) ? role : undefined}
          />
        ))
      )}
    </div>
  );
}

export function SearchView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const q = params.get("q") ?? "";
  const role = asRole(params.get("role"), "cs");
  const asOf = params.get("as_of") ?? "";
  const config = params.get("config") ?? "default";
  const compare = params.get("compare");
  const compareRole = compare ? asRole(compare, "audit") : undefined;

  const [draft, setDraft] = useState({ q, role, asOf, config, compareRole });
  const [trace, setTrace] = useState<{ chunkId: string; role: Role } | null>(null);

  const go = (next: typeof draft) => {
    const query = new URLSearchParams();
    if (next.q) query.set("q", next.q);
    query.set("role", next.role);
    if (next.asOf) query.set("as_of", next.asOf);
    if (next.config !== "default") query.set("config", next.config);
    if (next.compareRole) query.set("compare", next.compareRole);
    setDraft(next);
    router.replace(`${pathname}?${query.toString()}`);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    go(draft);
  };

  const searchUrl = (forRole: Role) =>
    q ? apiUrl("/search", { q, role: forRole, as_of: asOf, config, explain: "true" }) : null;
  const primary = useApi<SearchResponse>(searchUrl(role));
  const secondary = useApi<SearchResponse>(compareRole ? searchUrl(compareRole) : null);

  const primaryIds = new Set(primary.data?.results.map((r) => r.chunk_id));
  const secondaryIds = new Set(secondary.data?.results.map((r) => r.chunk_id));

  return (
    <div className="space-y-5">
      <form onSubmit={submit} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-col gap-3 md:flex-row">
          <input
            value={draft.q}
            onChange={(event) => setDraft({ ...draft, q: event.target.value })}
            placeholder="Tanya sesuatu, misalnya: berapa limit kartu kredit Gold sekarang?"
            className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
            aria-label="Pertanyaan"
          />
          <button
            type="submit"
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700"
          >
            Cari
          </button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
          <RoleSelect value={draft.role} onChange={(r) => go({ ...draft, role: r })} />
          <label className="flex items-center gap-2 text-sm text-slate-600">
            Berlaku pada
            <input
              type="date"
              value={draft.asOf}
              onChange={(event) => setDraft({ ...draft, asOf: event.target.value })}
              className="rounded-lg border border-slate-300 px-2 py-1.5 text-sm shadow-sm"
            />
          </label>
          <label className="flex items-center gap-2 text-sm text-slate-600">
            Konfigurasi
            <select
              value={draft.config}
              onChange={(event) => go({ ...draft, config: event.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm shadow-sm"
            >
              {["default", "aliases", "rerank", "hybrid", "vector", "naive"].map((name) => (
                <option key={name} value={name}>
                  {CONFIG_LABELS[name] ?? name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input
              type="checkbox"
              checked={Boolean(draft.compareRole)}
              onChange={(event) =>
                go({ ...draft, compareRole: event.target.checked ? (role === "audit" ? "cs" : "audit") : undefined })
              }
            />
            Compare roles
          </label>
          {draft.compareRole && (
            <RoleSelect
              label="dengan"
              value={draft.compareRole}
              onChange={(r) => go({ ...draft, compareRole: r })}
            />
          )}
        </div>
      </form>

      {!q ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6">
          <p className="text-sm text-slate-600">Coba salah satu contoh:</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {EXAMPLES.map((example) => (
              <button
                key={`${example.q}-${example.role}-${example.asOf ?? ""}`}
                type="button"
                onClick={() =>
                  go({
                    q: example.q,
                    role: example.role,
                    asOf: example.asOf ?? "",
                    config: "default",
                    compareRole: example.compare,
                  })
                }
                className="rounded-full border border-slate-300 bg-white px-3 py-1 text-xs text-slate-700 hover:border-blue-400 hover:text-blue-700"
              >
                {example.q}
                <span className="text-slate-400">
                  {" "}
                  · {example.role}
                  {example.compare && ` vs ${example.compare}`}
                  {example.asOf && ` · ${example.asOf}`}
                </span>
              </button>
            ))}
          </div>
        </div>
      ) : compareRole ? (
        <div className="grid gap-5 lg:grid-cols-2">
          <ResultColumn
            response={primary.data}
            loading={primary.loading}
            error={primary.error}
            role={role}
            others={secondaryIds}
            compareRole={compareRole}
            onTrace={(chunkId, r) => setTrace({ chunkId, role: r })}
          />
          <ResultColumn
            response={secondary.data}
            loading={secondary.loading}
            error={secondary.error}
            role={compareRole}
            others={primaryIds}
            compareRole={role}
            onTrace={(chunkId, r) => setTrace({ chunkId, role: r })}
          />
        </div>
      ) : (
        <ResultColumn
          response={primary.data}
          loading={primary.loading}
          error={primary.error}
          role={role}
          onTrace={(chunkId, r) => setTrace({ chunkId, role: r })}
        />
      )}

      {trace && <TracePanel chunkId={trace.chunkId} role={trace.role} onClose={() => setTrace(null)} />}
    </div>
  );
}
