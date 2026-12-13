"use client";

import { AccessBadge, ErrorBox, Loading, StatusBadge } from "@/components/ui";
import { apiUrl } from "@/lib/api";
import { REASON_LABELS } from "@/lib/format";
import type { Role, Trace } from "@/lib/types";
import { useApi } from "@/lib/useApi";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-2 py-1 text-sm">
      <dt className="text-slate-500">{label}</dt>
      <dd className="min-w-0 break-words text-slate-900">{children}</dd>
    </div>
  );
}

/** Side panel with the full lineage of a chunk, fetched with the same role as the search. */
export function TracePanel({
  chunkId,
  role,
  onClose,
}: {
  chunkId: string;
  role: Role;
  onClose: () => void;
}) {
  const trace = useApi<Trace>(apiUrl(`/chunks/${encodeURIComponent(chunkId)}/trace`, { role }));
  const t = trace.data;
  return (
    <div className="fixed inset-0 z-30 flex justify-end bg-slate-900/30" onClick={onClose}>
      <aside
        className="h-full w-full max-w-xl overflow-y-auto bg-white p-5 shadow-xl"
        onClick={(event) => event.stopPropagation()}
        aria-label="Lineage"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Lineage</div>
            <h2 className="font-mono text-base font-semibold">{chunkId}</h2>
            <div className="text-xs text-slate-500">dilihat sebagai role {role}</div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-300 px-2 py-1 text-sm hover:bg-slate-50"
          >
            Tutup
          </button>
        </div>

        {trace.loading && <Loading />}
        {trace.error && (
          <div className="mt-4">
            <ErrorBox message={trace.error} />
          </div>
        )}
        {t && (
          <div className="mt-4 space-y-5">
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Asal</h3>
              <dl className="divide-y divide-slate-100">
                <Row label="Sumber">{t.lineage.source_id}</Row>
                <Row label="File">
                  <span className="font-mono text-xs">{t.lineage.file_path}</span>
                </Row>
                <Row label="Lokasi">{t.lineage.location}</Row>
                <Row label="Hash sumber">
                  <span className="font-mono text-xs">{t.lineage.source_hash.slice(0, 16)}…</span>
                </Row>
                <Row label="Diindeks">{new Date(t.lineage.ingested_at).toLocaleString("id-ID")}</Row>
                <Row label="Run">
                  <span className="font-mono text-xs">{t.lineage.ingestion_run_id}</span>
                </Row>
                <Row label="Pipeline">v{t.lineage.pipeline_version}</Row>
              </dl>
            </section>
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Kepemilikan & versi
              </h3>
              <dl className="divide-y divide-slate-100">
                <Row label="Pemilik">
                  {t.source.owner} · tim {t.source.team}
                </Row>
                <Row label="Akses">
                  <AccessBadge access={t.source.access} /> · trust {t.source.trust}
                </Row>
                <Row label="Versi">
                  {t.source.doc_family} v{t.source.version} <StatusBadge status={t.source.status} />
                </Row>
                <Row label="Berlaku">
                  {t.source.effective_from} s.d. {t.source.effective_to ?? "sekarang"}
                </Row>
                <Row label="Menggantikan">{t.source.supersedes ?? "–"}</Row>
                <Row label="Digantikan oleh">{t.source.superseded_by ?? "–"}</Row>
                <Row label="Review">
                  terakhir {t.source.last_updated}, berikutnya {t.source.review_by}
                </Row>
              </dl>
            </section>
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Tindakan pipeline pada sumber ini ({t.actions.length})
              </h3>
              {t.actions.length === 0 ? (
                <p className="text-sm text-slate-500">Tidak ada.</p>
              ) : (
                <ul className="space-y-1.5">
                  {t.actions.map((action, i) => (
                    <li key={i} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
                      <span className="font-medium">
                        {action.action === "dropped" ? "Dibuang" : "Diperbaiki"} ·{" "}
                        {REASON_LABELS[action.reason] ?? action.reason}
                      </span>
                      <div className="text-xs text-slate-600">
                        {action.source_id} [{action.location}] {action.detail}
                        {action.duplicate_of_source &&
                          ` → dipertahankan: ${action.duplicate_of_source} [${action.duplicate_of_location}]`}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Teks</h3>
              <pre className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-xs text-slate-800">
                {t.normalized_text}
              </pre>
            </section>
          </div>
        )}
      </aside>
    </div>
  );
}
