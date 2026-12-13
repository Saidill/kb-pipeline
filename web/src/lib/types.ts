// Response shapes of the KB Pipeline API (src/kb/api.py). The UI only displays what the
// API returns; access rules are enforced by the backend, never re-implemented here.

export type Role = "staff" | "cs" | "risk" | "hr" | "audit";

export interface RoleInfo {
  role: Role;
  access: string[];
}

export interface Scores {
  final: number;
  vector: number | null;
  keyword: number | null;
  recency: number | null;
  trust: number | null;
}

export interface SearchResult {
  rank: number;
  chunk_id: string;
  source_id: string;
  file_path: string;
  location: string;
  text: string;
  access: string;
  doc_family: string;
  version: string;
  status: string;
  effective_from: string;
  effective_to: string | null;
  owner: string;
  team: string;
  trust: number;
  last_updated: string;
  scores: Scores;
}

export interface SearchResponse {
  query: string;
  role: Role;
  as_of: string | null;
  config: string;
  count: number;
  results: SearchResult[];
  excluded: Record<string, number> | null;
}

export interface LogItem {
  action: string;
  reason: string;
  source_id: string;
  file_path?: string;
  location: string;
  detail: string;
  duplicate_of_source: string | null;
  duplicate_of_location: string | null;
}

export interface Trace {
  chunk_id: string;
  text: string;
  normalized_text: string;
  lineage: {
    chunk_id: string;
    source_id: string;
    file_path: string;
    location: string;
    source_hash: string;
    ingested_at: string;
    ingestion_run_id: string;
    pipeline_version: string;
  };
  source: {
    source_id: string;
    owner: string;
    team: string;
    access: string;
    trust: number;
    doc_family: string;
    version: string;
    status: string;
    effective_from: string;
    effective_to: string | null;
    supersedes: string | null;
    superseded_by: string | null;
    last_updated: string;
    review_by: string;
    valid_until: string | null;
  };
  actions: LogItem[];
}

export interface RunRow {
  run_id: string;
  kind: string;
  started_at: string;
  finished_at: string;
  embedding_model: string;
  dataset_hash: string;
  dropped: number;
  fixed: number;
}

export interface RunDetail extends RunRow {
  items: LogItem[];
  by_reason: Record<string, number>;
}

export interface SourceRow {
  source_id: string;
  file_path: string;
  access: string;
  owner: string;
  team: string;
  trust: number;
  status: string;
  version: string;
  last_updated: string;
  review_by: string;
  chunks: number;
  last_indexed_run: string | null;
  changed_since_index: boolean;
  dropped: { reason: string; kept: string | null } | null;
  stale: string[];
}

export interface EvalMetrics {
  hit_at_5: number | null;
  mrr: number | null;
  stale_at_1: number | null;
  leak_rate: number;
  alias_hit_at_5: number | null;
  version_accuracy: number | null;
  duplicate_recall: number | null;
  counts: Record<string, number>;
}

export interface EvalSummary {
  id: string;
  timestamp: string;
  config_name: string;
  git_commit: string;
  note: string;
  metrics: EvalMetrics;
  hit_at_5_by_tag: Record<string, number>;
}

export interface QueryOutcome {
  id: string;
  query: string;
  role: Role;
  as_of: string | null;
  tags: string[];
  expected: string[];
  retrieved: { rank: number; chunk_id: string; source_id: string; access: string }[];
  hit: boolean | null;
  reciprocal_rank: number | null;
  stale: boolean | null;
  leak: boolean;
  version_correct: boolean | null;
}

export interface EvalDetail extends Omit<EvalSummary, "hit_at_5_by_tag"> {
  queries: QueryOutcome[];
}

export type JobKind = "generate_data" | "ingest" | "refresh" | "eval" | "eval_compare";

export interface Job {
  id: string;
  kind: JobKind;
  note: string;
  status: "running" | "succeeded" | "failed";
  started_at: string;
  finished_at: string | null;
  log: string[];
  result: Record<string, unknown> | null;
  error: string | null;
}
