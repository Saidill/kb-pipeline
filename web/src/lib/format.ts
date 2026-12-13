export function metric(value: number | null | undefined, digits = 3): string {
  return value === null || value === undefined ? "–" : value.toFixed(digits);
}

export function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${(value * 100).toFixed(1)}%`;
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const REASON_LABELS: Record<string, string> = {
  exact_duplicate: "Duplikat persis",
  near_duplicate: "Duplikat mirip",
  duplicate_row: "Baris duplikat",
  expired: "Kedaluwarsa",
  boilerplate_removed: "Header/footer dibuang",
  html_removed: "HTML dibersihkan",
  markdown_fixed: "Markdown diperbaiki",
  number_format_fixed: "Format angka diperbaiki",
};

export const EXCLUDED_LABELS: Record<string, string> = {
  superseded: "versi lama (superseded)",
  draft: "draft belum berlaku",
  not_in_force: "di luar masa berlaku",
};

export const CONFIG_LABELS: Record<string, string> = {
  naive: "Naive (tanpa filter versi)",
  vector: "Vector saja",
  hybrid: "+ Hybrid",
  rerank: "+ Re-rank",
  aliases: "+ Alias glosarium",
  default: "Default",
};
