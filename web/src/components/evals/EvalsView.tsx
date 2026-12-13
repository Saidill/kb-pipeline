"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { BarChart, LineChart } from "@/components/lazyCharts";
import {
  Badge,
  Card,
  Empty,
  ErrorBox,
  LiveToggle,
  Loading,
  RoleSelect,
  StatTile,
} from "@/components/ui";
import { apiUrl } from "@/lib/api";
import { CONFIG_LABELS, dateTime, metric, percent } from "@/lib/format";
import type { EvalDetail, EvalSummary, Role } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const LIVE_MS = 5000;
const ROLES: Role[] = ["staff", "cs", "risk", "hr", "audit"];
const ORDER = ["naive", "vector", "hybrid", "rerank", "aliases", "default"];

type MetricKey = "mrr" | "stale_at_1" | "hit_at_5";
const PANELS: { key: MetricKey; title: string; hint: string }[] = [
  { key: "mrr", title: "MRR", hint: "lebih tinggi lebih baik" },
  { key: "stale_at_1", title: "Stale@1", hint: "lebih rendah lebih baik" },
  { key: "hit_at_5", title: "Hit@5", hint: "lebih tinggi lebih baik" },
];

function latestPerConfig(runs: EvalSummary[]): EvalSummary[] {
  const latest = new Map<string, EvalSummary>();
  for (const run of runs) latest.set(run.config_name, run); // runs are oldest first
  return ORDER.filter((name) => latest.has(name)).map((name) => latest.get(name)!);
}

function mostRuns(runs: EvalSummary[]): string | undefined {
  const counts = new Map<string, number>();
  for (const run of runs) counts.set(run.config_name, (counts.get(run.config_name) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
}

function failureReasons(q: EvalDetail["queries"][number]): string[] {
  const reasons: string[] = [];
  if (q.hit === false) reasons.push("miss");
  if (q.stale) reasons.push("stale");
  if (q.version_correct === false) reasons.push("versi");
  if (q.leak) reasons.push("LEAK");
  return reasons;
}

export function EvalsView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const role = ROLES.includes(params.get("role") as Role) ? (params.get("role") as Role) : "audit";
  const [live, setLive] = useState(true);
  const [chosenConfig, setChosenConfig] = useState<string | null>(null);

  const runs = useApi<EvalSummary[]>(apiUrl("/evals"), live ? LIVE_MS : undefined);
  const all = runs.data ?? [];
  const latest = latestPerConfig(all);
  const configs = latest.map((r) => r.config_name);
  // Until the user picks one, follow the configuration with the most runs: a trend needs 2+.
  const trendConfig = chosenConfig ?? mostRuns(all) ?? "default";
  const trend = all.filter((r) => r.config_name === trendConfig);
  const focus = latest.find((r) => r.config_name === trendConfig) ?? latest.at(-1);
  const detail = useApi<EvalDetail>(
    focus ? apiUrl(`/evals/${focus.id}`, { role }) : null,
    live ? LIVE_MS : undefined,
  );
  const failed = (detail.data?.queries ?? [])
    .map((q) => ({ q, reasons: failureReasons(q) }))
    .filter(({ reasons }) => reasons.length > 0);
  const maxLeak = Math.max(0, ...latest.map((r) => r.metrics.leak_rate));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <RoleSelect
          value={role}
          onChange={(next) => router.replace(`${pathname}?role=${next}`)}
          label="Lihat detail sebagai"
        />
        <LiveToggle live={live} onToggle={() => setLive(!live)} updatedAt={runs.updatedAt} />
      </div>
      {runs.error && <ErrorBox message={runs.error} />}
      {runs.loading ? (
        <Loading />
      ) : all.length === 0 ? (
        <Empty>
          Belum ada hasil eval. Jalankan <code>kb eval --compare</code>.
        </Empty>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatTile
              label="Permission leak rate"
              value={percent(maxLeak)}
              tone={maxLeak === 0 ? "good" : "critical"}
              hint={maxLeak === 0 ? "0% di semua konfigurasi terbaru" : "kebocoran! hentikan pekerjaan lain"}
            />
            <StatTile
              label={`MRR · ${CONFIG_LABELS[focus?.config_name ?? ""] ?? focus?.config_name}`}
              value={metric(focus?.metrics.mrr)}
            />
            <StatTile
              label={`Stale@1 · ${CONFIG_LABELS[focus?.config_name ?? ""] ?? focus?.config_name}`}
              value={metric(focus?.metrics.stale_at_1)}
              hint="sumber basi di peringkat 1"
            />
            <StatTile
              label="Run eval tersimpan"
              value={all.length}
              hint={`terakhir ${dateTime(all[all.length - 1].timestamp)}`}
            />
          </div>

          <Card title="Perbandingan konfigurasi (run terbaru per konfigurasi)">
            <div className="grid gap-4 md:grid-cols-3">
              {PANELS.map((panel) => (
                <div key={panel.key}>
                  <div className="mb-1 text-xs font-semibold text-slate-700">
                    {panel.title} <span className="font-normal text-slate-500">· {panel.hint}</span>
                  </div>
                  <BarChart
                    labels={configs}
                    series={[{ label: panel.title, values: latest.map((r) => r.metrics[panel.key]) }]}
                    max={1}
                    height={180}
                  />
                </div>
              ))}
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">Konfigurasi</th>
                    <th className="pr-3 text-right">Hit@5</th>
                    <th className="pr-3 text-right">MRR</th>
                    <th className="pr-3 text-right">Stale@1</th>
                    <th className="pr-3 text-right">Leak</th>
                    <th className="pr-3 text-right">Alias Hit@5</th>
                    <th className="pr-3 text-right">Versi</th>
                    <th className="text-right">Dup. recall</th>
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {latest.map((r) => (
                    <tr key={r.id} className="border-t border-slate-100">
                      <td className="py-2 pr-3">
                        <div className="font-medium">{CONFIG_LABELS[r.config_name] ?? r.config_name}</div>
                        <div className="font-mono text-xs text-slate-400">{r.id}</div>
                      </td>
                      <td className="pr-3 text-right">{metric(r.metrics.hit_at_5)}</td>
                      <td className="pr-3 text-right">{metric(r.metrics.mrr)}</td>
                      <td className="pr-3 text-right">{metric(r.metrics.stale_at_1)}</td>
                      <td className="pr-3 text-right">{metric(r.metrics.leak_rate)}</td>
                      <td className="pr-3 text-right">{metric(r.metrics.alias_hit_at_5)}</td>
                      <td className="pr-3 text-right">{metric(r.metrics.version_accuracy)}</td>
                      <td className="text-right">{metric(r.metrics.duplicate_recall)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-5">
            <Card
              className="lg:col-span-3"
              title="Tren antar eksperimen"
              action={
                <select
                  value={trendConfig}
                  onChange={(event) => setChosenConfig(event.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  aria-label="Konfigurasi"
                >
                  {configs.map((name) => (
                    <option key={name} value={name}>
                      {CONFIG_LABELS[name] ?? name}
                    </option>
                  ))}
                </select>
              }
            >
              {trend.length < 2 ? (
                <Empty>
                  Tren butuh minimal 2 run untuk konfigurasi ini (sekarang {trend.length}). Jalankan{" "}
                  <code>kb eval --config {trendConfig}</code> lagi setelah ada perubahan.
                </Empty>
              ) : (
                <LineChart
                  labels={trend.map((r) => dateTime(r.timestamp))}
                  series={[
                    { label: "MRR", values: trend.map((r) => r.metrics.mrr) },
                    { label: "Stale@1", values: trend.map((r) => r.metrics.stale_at_1) },
                    { label: "Hit@5", values: trend.map((r) => r.metrics.hit_at_5) },
                  ]}
                />
              )}
            </Card>
            <Card className="lg:col-span-2" title={`Eksperimen (${all.length})`}>
              <div className="max-h-[260px] overflow-y-auto">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-white text-left text-slate-500">
                    <tr>
                      <th className="py-1 pr-2">Waktu</th>
                      <th className="pr-2">Config</th>
                      <th className="pr-2 text-right">MRR</th>
                      <th className="pr-2 text-right">Stale@1</th>
                      <th>Catatan</th>
                    </tr>
                  </thead>
                  <tbody className="tabular-nums">
                    {[...all].reverse().map((r) => (
                      <tr key={r.id} className="border-t border-slate-100 align-top">
                        <td className="whitespace-nowrap py-1 pr-2">{dateTime(r.timestamp)}</td>
                        <td className="pr-2">{r.config_name}</td>
                        <td className="pr-2 text-right">{metric(r.metrics.mrr)}</td>
                        <td className="pr-2 text-right">{metric(r.metrics.stale_at_1)}</td>
                        <td className="text-slate-500">{r.note || "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          <Card
            title={`Query yang gagal · ${CONFIG_LABELS[focus?.config_name ?? ""] ?? ""} (${failed.length})`}
          >
            {detail.loading ? (
              <Loading />
            ) : detail.error ? (
              <ErrorBox message={detail.error} />
            ) : failed.length === 0 ? (
              <Empty>Tidak ada query yang gagal.</Empty>
            ) : (
              <ul className="divide-y divide-slate-100">
                {failed.map(({ q, reasons }) => {
                  const search = new URLSearchParams({ q: q.query, role: q.role });
                  if (q.as_of) search.set("as_of", q.as_of);
                  if (focus && focus.config_name !== "default" && focus.config_name !== "aliases") {
                    search.set("config", focus.config_name);
                  }
                  return (
                    <li key={q.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-xs text-slate-500">{q.id}</span>
                          {reasons.map((reason) => (
                            <Badge
                              key={reason}
                              className={
                                reason === "LEAK"
                                  ? "bg-rose-50 text-rose-800 ring-rose-200"
                                  : "bg-amber-50 text-amber-800 ring-amber-200"
                              }
                            >
                              ! {reason}
                            </Badge>
                          ))}
                          <span className="text-xs text-slate-500">
                            role {q.role}
                            {q.as_of && ` · as of ${q.as_of}`}
                          </span>
                        </div>
                        <div className="mt-0.5 text-sm">{q.query}</div>
                        <div className="text-xs text-slate-500">
                          diharapkan: {q.expected.join(", ") || "–"} · peringkat 1:{" "}
                          {q.retrieved[0]?.source_id ?? "–"}
                        </div>
                      </div>
                      <Link
                        href={`/?${search.toString()}`}
                        className="shrink-0 rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Buka di Search →
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
