"use client";

import { AccessBadge, Badge, StatusBadge } from "@/components/ui";
import type { Scores, SearchResult } from "@/lib/types";

const COMPONENTS: { key: keyof Omit<Scores, "final">; label: string; hint: string }[] = [
  { key: "vector", label: "Vector", hint: "kemiripan makna (diskalakan 0–1)" },
  { key: "keyword", label: "Keyword", hint: "kecocokan kata (diskalakan 0–1)" },
  { key: "recency", label: "Recency", hint: "bonus sumber terbaru" },
  { key: "trust", label: "Trust", hint: "bonus sumber resmi" },
];

/** One small bar per score component; disabled stages are shown as "off". */
function ScoreBars({ scores }: { scores: Scores }) {
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
      {COMPONENTS.map(({ key, label, hint }) => {
        const value = scores[key];
        return (
          <div key={key} title={hint}>
            <dt className="flex justify-between text-[11px] text-slate-500">
              <span>{label}</span>
              <span className="tabular-nums">{value === null ? "off" : value.toFixed(2)}</span>
            </dt>
            <dd className="mt-0.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
              {value !== null && (
                <div
                  className="h-full rounded-full bg-[#257de0]"
                  style={{ width: `${Math.max(2, value * 100)}%` }}
                />
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

export function ResultCard({
  result,
  onTrace,
  onlyFor,
}: {
  result: SearchResult;
  onTrace: () => void;
  onlyFor?: string;
}) {
  const [title, ...rest] = result.text.split("\n");
  const body = rest.join(" ").trim();
  return (
    <article className="group rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-blue-300 hover:shadow">
      <div className="flex items-start gap-3">
        <div className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-slate-900 text-xs font-semibold text-white">
          {result.rank}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <StatusBadge status={result.status} />
            <AccessBadge access={result.access} />
            <Badge className="bg-white text-slate-700 ring-slate-200">v{result.version}</Badge>
            <Badge className="bg-white text-slate-700 ring-slate-200">
              {result.owner} · {result.team}
            </Badge>
            <Badge className="bg-white text-slate-700 ring-slate-200">trust {result.trust}</Badge>
            {onlyFor && (
              <Badge className="bg-blue-50 text-blue-800 ring-blue-200">hanya di hasil {onlyFor}</Badge>
            )}
          </div>
          <h3 className="mt-2 truncate text-sm font-semibold text-slate-900" title={title}>
            {title}
          </h3>
          {body && <p className="mt-1 line-clamp-3 text-sm text-slate-600">{body}</p>}
          <div className="mt-3">
            <ScoreBars scores={result.scores} />
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
            <span className="truncate" title={`${result.file_path} · ${result.location}`}>
              <span className="font-mono">{result.chunk_id}</span> · {result.location}
            </span>
            <div className="flex items-center gap-3">
              <span className="font-semibold tabular-nums text-slate-900">
                skor {result.scores.final.toFixed(3)}
              </span>
              <button
                type="button"
                onClick={onTrace}
                className="rounded-md border border-slate-300 px-2 py-1 font-medium text-slate-700 hover:bg-slate-50"
              >
                Lihat lineage →
              </button>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}
