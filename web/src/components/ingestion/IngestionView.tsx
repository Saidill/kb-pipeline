"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { BarChart, RankedBars } from "@/components/lazyCharts";
import {
  AccessBadge,
  Badge,
  Card,
  Empty,
  ErrorBox,
  LiveToggle,
  Loading,
  RoleSelect,
  StatTile,
  StatusBadge,
} from "@/components/ui";
import { apiUrl } from "@/lib/api";
import { dateTime, REASON_LABELS } from "@/lib/format";
import type { Role, RunDetail, RunRow, SourceRow } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const LIVE_MS = 5000;
const ROLES: Role[] = ["staff", "cs", "risk", "hr", "audit"];

function SourceState({ source }: { source: SourceRow }) {
  return (
    <div className="flex flex-wrap gap-1">
      {source.dropped ? (
        <Badge className="bg-slate-100 text-slate-700 ring-slate-300">
          dibuang: {REASON_LABELS[source.dropped.reason] ?? source.dropped.reason}
          {source.dropped.kept && ` dari ${source.dropped.kept}`}
        </Badge>
      ) : (
        <Badge className="bg-emerald-50 text-emerald-800 ring-emerald-200">✓ terindeks</Badge>
      )}
      {source.changed_since_index && (
        <Badge className="bg-amber-50 text-amber-800 ring-amber-200">! berubah, perlu refresh</Badge>
      )}
      {source.stale.map((problem) => (
        <Badge key={problem} className="bg-amber-50 text-amber-800 ring-amber-200">
          ! {problem}
        </Badge>
      ))}
    </div>
  );
}

export function IngestionView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const role = ROLES.includes(params.get("role") as Role) ? (params.get("role") as Role) : "audit";
  const [live, setLive] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);

  const liveMs = live ? LIVE_MS : undefined;
  const runs = useApi<RunRow[]>(apiUrl("/ingestion/runs", { role }), liveMs);
  const sources = useApi<SourceRow[]>(apiUrl("/ingestion/sources", { role }), liveMs);
  const runId = selected ?? runs.data?.[0]?.run_id ?? null;
  const detail = useApi<RunDetail>(
    runId ? apiUrl(`/ingestion/runs/${encodeURIComponent(runId)}`, { role }) : null,
    liveMs,
  );

  const setRole = (next: Role) => {
    setSelected(null);
    router.replace(`${pathname}?role=${next}`);
  };

  const sourceRows = sources.data ?? [];
  const chunks = sourceRows.reduce((sum, s) => sum + s.chunks, 0);
  const pending = sourceRows.filter((s) => s.changed_since_index).length;
  const stale = sourceRows.filter((s) => s.stale.length > 0).length;
  const history = [...(runs.data ?? [])].slice(0, 12).reverse();
  const reasons = Object.entries(detail.data?.by_reason ?? {}).sort((a, b) => b[1] - a[1]);
  const error = runs.error ?? sources.error ?? detail.error;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <RoleSelect value={role} onChange={setRole} />
        <LiveToggle live={live} onToggle={() => setLive(!live)} updatedAt={runs.updatedAt} />
      </div>
      {error && <ErrorBox message={error} />}
      {runs.loading || sources.loading ? (
        <Loading />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <StatTile
              label="Run terbaru"
              value={runs.data?.[0]?.kind ?? "–"}
              hint={runs.data?.[0] ? dateTime(runs.data[0].started_at) : "belum ada"}
            />
            <StatTile label="Sumber terlihat" value={sourceRows.length} hint={`role ${role}`} />
            <StatTile label="Chunk terindeks" value={chunks} />
            <StatTile
              label="Dibuang / diperbaiki"
              value={`${runs.data?.[0]?.dropped ?? 0} / ${runs.data?.[0]?.fixed ?? 0}`}
              hint="run terbaru"
            />
            <StatTile
              label="Berubah, perlu refresh"
              value={pending}
              tone={pending > 0 ? "warning" : "good"}
              hint={pending > 0 ? "jalankan kb refresh" : "indeks sinkron"}
            />
            <StatTile
              label="Perlu review"
              value={stale}
              tone={stale > 0 ? "warning" : "good"}
              hint="laporan stale"
            />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Dibuang vs diperbaiki per run">
              {history.length === 0 ? (
                <Empty>Belum ada run.</Empty>
              ) : (
                <>
                  <BarChart
                    labels={history.map((r) => [dateTime(r.started_at), r.kind])}
                    series={[
                      { label: "Dibuang", values: history.map((r) => r.dropped) },
                      { label: "Diperbaiki", values: history.map((r) => r.fixed) },
                    ]}
                    integer
                  />
                  <details className="mt-2 text-xs text-slate-600">
                    <summary className="cursor-pointer select-none">Tabel</summary>
                    <table className="mt-2 w-full">
                      <thead className="text-left text-slate-500">
                        <tr>
                          <th className="py-1">Run</th>
                          <th>Jenis</th>
                          <th className="text-right">Dibuang</th>
                          <th className="text-right">Diperbaiki</th>
                        </tr>
                      </thead>
                      <tbody className="tabular-nums">
                        {history.map((r) => (
                          <tr key={r.run_id} className="border-t border-slate-100">
                            <td className="py-1 font-mono">{r.run_id}</td>
                            <td>{r.kind}</td>
                            <td className="text-right">{r.dropped}</td>
                            <td className="text-right">{r.fixed}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </details>
                </>
              )}
            </Card>
            <Card
              title="Item per alasan"
              action={
                <select
                  value={runId ?? ""}
                  onChange={(event) => setSelected(event.target.value)}
                  className="max-w-[16rem] rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  aria-label="Pilih run"
                >
                  {(runs.data ?? []).map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {dateTime(r.started_at)} · {r.kind}
                    </option>
                  ))}
                </select>
              }
            >
              {reasons.length === 0 ? (
                <Empty>Tidak ada item yang terlihat untuk role ini.</Empty>
              ) : (
                <RankedBars
                  label="Item"
                  labels={reasons.map(([key]) => {
                    const [action, reason] = key.split(":");
                    return `${action === "dropped" ? "Dibuang" : "Diperbaiki"}: ${REASON_LABELS[reason] ?? reason}`;
                  })}
                  values={reasons.map(([, count]) => count)}
                />
              )}
            </Card>
          </div>

          <Card title={`Sumber (${sourceRows.length})`}>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">Sumber</th>
                    <th className="pr-3">Akses</th>
                    <th className="pr-3">Versi</th>
                    <th className="pr-3 text-right">Chunk</th>
                    <th className="pr-3">Diperbarui</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {sourceRows.map((s) => (
                    <tr key={s.source_id} className="border-t border-slate-100 align-top">
                      <td className="py-2 pr-3">
                        <div className="font-medium">{s.source_id}</div>
                        <div className="font-mono text-xs text-slate-500">{s.file_path}</div>
                      </td>
                      <td className="pr-3">
                        <AccessBadge access={s.access} />
                      </td>
                      <td className="whitespace-nowrap pr-3">
                        v{s.version} <StatusBadge status={s.status} />
                      </td>
                      <td className="pr-3 text-right tabular-nums">{s.chunks}</td>
                      <td className="whitespace-nowrap pr-3 text-xs text-slate-600">
                        {s.last_updated}
                        <div className="text-slate-400">review {s.review_by}</div>
                      </td>
                      <td>
                        <SourceState source={s} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title={`Item dibuang & diperbaiki (${detail.data?.items.length ?? 0})`}>
            {detail.loading ? (
              <Loading />
            ) : (detail.data?.items.length ?? 0) === 0 ? (
              <Empty>Tidak ada item yang terlihat untuk role ini.</Empty>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">Tindakan</th>
                      <th className="pr-3">Sumber & lokasi</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.data?.items.map((item, i) => (
                      <tr key={i} className="border-t border-slate-100 align-top">
                        <td className="whitespace-nowrap py-2 pr-3">
                          <Badge
                            className={
                              item.action === "dropped"
                                ? "bg-slate-100 text-slate-700 ring-slate-300"
                                : "bg-sky-50 text-sky-800 ring-sky-200"
                            }
                          >
                            {item.action === "dropped" ? "Dibuang" : "Diperbaiki"}
                          </Badge>
                          <div className="mt-1 text-xs text-slate-600">
                            {REASON_LABELS[item.reason] ?? item.reason}
                          </div>
                        </td>
                        <td className="pr-3">
                          <div className="font-medium">{item.source_id}</div>
                          <div className="text-xs text-slate-500">{item.location}</div>
                        </td>
                        <td className="text-xs text-slate-700">
                          {item.detail}
                          {item.duplicate_of_source && (
                            <div className="text-slate-500">
                              dipertahankan: {item.duplicate_of_source} [{item.duplicate_of_location}]
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
