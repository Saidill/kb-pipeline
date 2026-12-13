"use client";

import Link from "next/link";
import { use, useState, type FormEvent } from "react";
import { browser } from "react-dom";

import { Badge, Card, Empty, ErrorBox, Loading } from "@/components/ui";
import { adminHeaders, apiUrl, fetchJson } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Job, JobKind } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const TOKEN_KEY = "kb-admin-token";

const ACTIONS: {
  kind: JobKind;
  title: string;
  cli: string;
  description: string;
  duration: string;
  confirm?: string;
  next?: { href: string; label: string };
}[] = [
  {
    kind: "generate_data",
    title: "Reset data sintetis",
    cli: "kb generate-data",
    description: "Tulis ulang semua file di data/ dari generator. Perubahan manual pada file sumber hilang.",
    duration: "beberapa detik",
    confirm: "Semua file di data/ akan ditulis ulang. Lanjutkan?",
    next: { href: "/ingestion", label: "Lihat Ingestion" },
  },
  {
    kind: "ingest",
    title: "Ingest penuh",
    cli: "kb ingest",
    description: "Load, bersihkan, dedup, chunk, tag, embed, dan simpan semua sumber. Mengganti seluruh indeks.",
    duration: "± 1 menit",
    confirm: "Seluruh indeks akan dibangun ulang. Lanjutkan?",
    next: { href: "/ingestion", label: "Lihat Ingestion" },
  },
  {
    kind: "refresh",
    title: "Refresh",
    cli: "kb refresh",
    description: "Proses ulang hanya sumber yang berubah, lalu buat laporan stale.",
    duration: "beberapa detik – 1 menit",
    next: { href: "/ingestion", label: "Lihat Ingestion" },
  },
  {
    kind: "eval",
    title: "Eval",
    cli: "kb eval",
    description: "Jalankan 65 query berlabel dengan konfigurasi default dan simpan hasilnya.",
    duration: "± 10 detik",
    next: { href: "/evals", label: "Lihat Evaluation" },
  },
  {
    kind: "eval_compare",
    title: "Eval compare",
    cli: "kb eval --compare",
    description: "Bandingkan empat konfigurasi (vector, hybrid, rerank, aliases).",
    duration: "± 30 detik",
    next: { href: "/evals", label: "Lihat Evaluation" },
  },
];

const STATUS: Record<Job["status"], { label: string; className: string }> = {
  running: { label: "● berjalan", className: "bg-blue-50 text-blue-800 ring-blue-200" },
  succeeded: { label: "✓ selesai", className: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  failed: { label: "✕ gagal", className: "bg-rose-50 text-rose-800 ring-rose-200" },
};

function duration(job: Job): string {
  const end = job.finished_at ? new Date(job.finished_at).getTime() : Date.now();
  return `${Math.max(0, Math.round((end - new Date(job.started_at).getTime()) / 1000))} dtk`;
}

function TokenForm({ onSubmit }: { onSubmit: (token: string) => void }) {
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim()) onSubmit(value.trim());
  };
  return (
    <Card title="Masuk sebagai admin">
      <form onSubmit={submit} className="flex flex-col gap-3 sm:flex-row">
        <input
          type="password"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder="KB_ADMIN_TOKEN"
          autoComplete="off"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
          aria-label="Token admin"
        />
        <button
          type="submit"
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700"
        >
          Masuk
        </button>
      </form>
      <p className="mt-2 text-xs text-slate-500">
        Token disimpan di tab ini saja (sessionStorage) dan hilang saat tab ditutup.
      </p>
    </Card>
  );
}

export function AdminView() {
  use(browser("The admin token lives in sessionStorage, which exists only in the browser."));
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const [selected, setSelected] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [startError, setStartError] = useState<string | null>(null);

  const status = useApi<{ enabled: boolean }>(apiUrl("/admin/status"));
  const enabled = status.data?.enabled === true;
  const jobs = useApi<Job[]>(enabled && token ? apiUrl("/admin/jobs") : null, 1500, token);

  const login = (value: string) => {
    sessionStorage.setItem(TOKEN_KEY, value);
    setToken(value);
  };
  const logout = () => {
    sessionStorage.removeItem(TOKEN_KEY);
    setToken("");
  };

  const start = async (kind: JobKind, confirmText?: string) => {
    if (confirmText && !window.confirm(confirmText)) return;
    setStartError(null);
    try {
      const job = await fetchJson<Job>(apiUrl("/admin/jobs"), undefined, {
        method: "POST",
        headers: adminHeaders(token),
        body: JSON.stringify({ kind, note }),
      });
      setSelected(job.id);
    } catch (error) {
      setStartError(error instanceof Error ? error.message : String(error));
    }
  };

  if (status.loading) return <Loading />;
  if (status.error) return <ErrorBox message={status.error} />;
  if (!enabled) {
    return (
      <Card title="Admin tidak aktif">
        <p className="text-sm text-slate-600">
          Fitur admin mati karena <code>KB_ADMIN_TOKEN</code> belum diset di server. Ini default
          yang aman untuk deploy publik. Untuk mengaktifkannya di lokal:
        </p>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">
          {`export KB_ADMIN_TOKEN=$(openssl rand -hex 24)\necho $KB_ADMIN_TOKEN   # salin token ini\nkb serve`}
        </pre>
      </Card>
    );
  }
  if (!token) return <TokenForm onSubmit={login} />;
  if (jobs.error === "invalid admin token") {
    return (
      <div className="space-y-3">
        <ErrorBox message="Token salah. Coba lagi." />
        <TokenForm
          onSubmit={(value) => {
            logout();
            login(value);
          }}
        />
      </div>
    );
  }

  const history = jobs.data ?? [];
  const running = history.find((job) => job.status === "running");
  const current = history.find((job) => job.id === selected) ?? history[0];
  const action = ACTIONS.find((a) => a.kind === current?.kind);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">
          Admin adalah tampilan operator: melihat semua sumber, seperti CLI. Satu pekerjaan berjalan
          dalam satu waktu.
        </p>
        <button
          type="button"
          onClick={logout}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Keluar
        </button>
      </div>
      {jobs.error && <ErrorBox message={jobs.error} />}
      {startError && <ErrorBox message={startError} />}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {ACTIONS.map((a) => (
          <div
            key={a.kind}
            className="flex flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
          >
            <div className="text-sm font-semibold">{a.title}</div>
            <code className="mt-0.5 text-[11px] text-slate-500">{a.cli}</code>
            <p className="mt-2 flex-1 text-xs text-slate-600">{a.description}</p>
            <div className="mt-2 text-[11px] text-slate-400">{a.duration}</div>
            <button
              type="button"
              disabled={Boolean(running)}
              onClick={() => start(a.kind, a.confirm)}
              className="mt-3 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {running ? "Menunggu…" : "Jalankan"}
            </button>
          </div>
        ))}
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-600">
        Catatan eval
        <input
          value={note}
          onChange={(event) => setNote(event.target.value)}
          maxLength={200}
          placeholder="apa yang berubah (masuk ke EXPERIMENTS.md)"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm shadow-sm"
        />
      </label>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card
          className="lg:col-span-2"
          title={current ? `Pekerjaan: ${action?.title ?? current.kind}` : "Pekerjaan"}
          action={
            current && (
              <div className="flex items-center gap-2">
                <Badge className={STATUS[current.status].className}>{STATUS[current.status].label}</Badge>
                <span className="text-xs tabular-nums text-slate-500">{duration(current)}</span>
              </div>
            )
          }
        >
          {!current ? (
            <Empty>Belum ada pekerjaan. Pilih salah satu aksi di atas.</Empty>
          ) : (
            <>
              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-lg bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">
                {current.log.join("\n") || "Memulai…"}
              </pre>
              {current.status === "succeeded" && action?.next && (
                <Link
                  href={`${action.next.href}?role=audit`}
                  className="mt-3 inline-block rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  {action.next.label} →
                </Link>
              )}
            </>
          )}
        </Card>
        <Card title={`Riwayat (${history.length})`}>
          {history.length === 0 ? (
            <Empty>Kosong.</Empty>
          ) : (
            <ul className="divide-y divide-slate-100">
              {history.map((job) => (
                <li key={job.id}>
                  <button
                    type="button"
                    onClick={() => setSelected(job.id)}
                    className={`flex w-full items-center justify-between gap-2 px-1 py-2 text-left text-sm hover:bg-slate-50 ${
                      job.id === current?.id ? "font-semibold" : ""
                    }`}
                  >
                    <span>
                      {ACTIONS.find((a) => a.kind === job.kind)?.title ?? job.kind}
                      <span className="block text-xs font-normal text-slate-500">
                        {dateTime(job.started_at)} · {duration(job)}
                      </span>
                    </span>
                    <Badge className={STATUS[job.status].className}>{STATUS[job.status].label}</Badge>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
