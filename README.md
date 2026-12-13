# KB Pipeline

**Turning messy company data into a knowledge base that AI can retrieve from safely.**

## At a glance

KB Pipeline ingests documents in seven formats (PDF, Word, Excel, CSV, Markdown, chat JSON, SQL), cleans and deduplicates them, and indexes them with version, ownership, access, and lineage metadata on every chunk. Search returns only what the asking role may see and only the document versions in force, and a labelled evaluation set measures whether results are right, current, and permitted.

| Metric (65 labelled queries) | Vector search only | Full pipeline |
|---|---|---|
| MRR (higher is better) | 0.856 | 0.937 |
| Stale@1: outdated source ranked first (lower is better) | 0.116 | 0.023 |
| Permission leak rate | 0.000 | 0.000 |
| Duplicate recall (4 planted duplicates) | 1.000 | 1.000 |

Both configurations already filter by version in force; plain vector search *without* the version filter ranks an outdated source first on 23% of queries (Stale@1 0.233). Numbers come from saved runs in [`evals/results/`](evals/results/); see [Results](#results).

**Highlights**

- **Access control in SQL, before ranking.** Restricted chunks never enter the candidate set. Tested for every role × access label, with adversarial queries, and for identical results across the CLI, API, and MCP server.
- **Version-aware search.** Default search returns only versions in force; a newer draft never wins, superseded versions are kept, and `--as-of` answers historical questions.
- **Lineage on every chunk.** Source file, page / sheet row / chat message, source hash, and ingestion run; `kb trace` and the web UI show it, together with what the pipeline dropped or fixed.
- **Reproducible evaluation.** Fixed data seed, pinned embedding model revision, and dataset and query-set hashes stored with every run; every run is kept and logged.
- **Web UI and admin page.** A Next.js Retrieval Explorer (search, ingestion, evaluation) that updates live, and a token-protected admin page that runs ingest, refresh, and eval.
- **401 automated tests** (192 of them in `tests/security/`), run by GitHub Actions against Postgres, plus lint and build of the web UI.

![Search page comparing the cs and audit roles](assets/screenshots/search.png)

*Search as `cs` (left) and `audit` (right) for the same audit question: only `audit` sees the confidential findings, and both note which outdated versions the filter excluded.*

> **All data is synthetic.** It was generated for a fictional, unnamed consumer finance company to reproduce problems that real internal knowledge bases have. The 15 problems are planted on purpose and documented in [`data/KNOWN_ISSUES.md`](data/KNOWN_ISSUES.md), which makes it possible to measure whether the pipeline catches them. No real company or customer data is used.

**Status:** MVP complete, with the web UI and admin page. Next steps are listed in the [Roadmap](#roadmap).

## Contents

- [Why](#why)
- [What problems it solves](#what-problems-it-solves)
- [How it works](#how-it-works)
- [Evaluation](#evaluation)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Web UI](#retrieval-explorer-web-ui)
- [Using it from Claude Desktop (MCP)](#using-it-from-claude-desktop-mcp)
- [CLI commands](#cli-commands)
- [Project structure](#project-structure)
- [Design decisions](#design-decisions)
- [Limitations](#limitations)
- [Roadmap](#roadmap)

## Why

Internal AI assistants are only as good as the knowledge behind them. In most companies that knowledge is scattered across PDFs, Word files, spreadsheets, old wikis, chat threads, and database tables, full of duplicates, outdated versions, inconsistent terms, and documents that not everyone is allowed to see.

KB Pipeline ingests those sources, cleans and tags them, resolves conflicting terms, enforces access permissions at retrieval time, keeps the index fresh, and measures whether retrieval returns the **right, current, and permitted** information.

## What problems it solves

| Problem in the raw data | What the pipeline does |
|---|---|
| Data spread across PDF, Word, Excel, CSV, Markdown, chat logs, and SQL tables | One loader per format, all converted into a single `Document` schema |
| Broken formatting, duplicate files and rows | Text normalization, exact and near-duplicate detection |
| Old, current, and draft versions of the same policy | Version history per document family with `status` and effective dates; default search returns only the version **in force today**, and `--as-of` answers historical questions |
| "Where did this answer come from?" | Full data lineage per chunk: source file, page / sheet and row / message ID, source hash, ingestion run; `kb trace <chunk_id>` |
| Expired records (for example, ended promotions) | Filtered out at ingestion using `valid_until` |
| Confidential documents | Every chunk carries an `access` label; search filters by the user's role **before** ranking |
| Same concept, different names ("KK", "CC", "kartu kredit") | Central glossary maps aliases to one official term, used at ingestion and query time |
| Cryptic database columns (`lmt_amt`, `cust_seg_cd`) | Data dictionary maps columns to plain definitions and links them to the policies that govern them |
| Sources change after indexing | Content hashes per source; a refresh job re-ingests changed sources and flags entries past their review date |

## How it works

```mermaid
flowchart LR
    subgraph Sources
        P[PDF / Word policies]
        X[Excel / CSV]
        M[Markdown wiki]
        C[Chat logs JSON]
        D[(SQL tables)]
    end

    subgraph Pipeline
        L[Load] --> N[Clean & normalize]
        N --> DD[Deduplicate & drop expired]
        DD --> CH[Chunk by structure]
        CH --> T[Tag metadata<br/>owner, team, updated,<br/>version, access, trust]
        T --> G[Resolve aliases<br/>glossary + data dictionary]
        G --> E[Embed]
    end

    subgraph Store [Postgres]
        V[(pgvector + full-text index)]
        H[(source hashes)]
    end

    Sources --> L
    E --> V
    L --> H

    Q[Query + user role] --> AF[Access filter]
    AF --> HS[Hybrid search<br/>vector + keyword]
    V --> HS
    HS --> RR[Re-rank<br/>recency + trust]
    RR --> R[Results with metadata<br/>CLI / API / MCP / web UI]
```

1. **Load.** Each source type has a loader that outputs `Document` objects with the raw text and source metadata from `data/sources.yaml` (owner, team, access level, trust tier, review date). A file that is not listed in `sources.yaml` stops the run.
2. **Clean.** Normalize whitespace and number formats, strip repeated headers and footers and stray HTML, drop exact duplicates by content hash and near duplicates by similarity, and drop records whose `valid_until` has passed. Every drop and fix is written to an ingestion log with its reason.
3. **Chunk.** Split along structure instead of fixed windows: sections for documents, one row per chunk for tables, one thread per chunk for chats.
4. **Tag and resolve.** Attach metadata and lineage to every chunk, append the official term from `data/glossary.yaml` for any alias found (the original text is kept), and add data dictionary entries so database columns are searchable by meaning.
5. **Index.** Store chunks with embeddings (pgvector) and a full-text index in Postgres.
6. **Search.** Filter by the user's role and by version in force first, then combine vector and keyword scores, then re-rank with recency and source trust so the newest, most trusted source comes first.
7. **Refresh.** `kb refresh` compares source hashes, re-embeds only what changed, and reports entries that are past their review date.

## Evaluation

The evaluation set ([`evals/queries.yaml`](evals/queries.yaml)) contains 65 questions, each with the role asking, the documents that should be returned, and the sources that must **not** be ranked first (superseded or draft versions, outdated copies, restricted files). The permission leak rate does not depend on these labels: every returned chunk is checked against the asking role's access.

| Metric | What it measures | Target |
|---|---|---|
| **Hit@5** | A correct document is in the top 5 | Higher is better |
| **MRR** | How high the first correct document ranks | Higher is better |
| **Stale@1** | Share of queries where a superseded, outdated, or expired source is ranked first | Lower is better |
| **Permission leak rate** | Share of queries where a document the role may not access appears in results | **0%** |
| **Alias Hit@5** | Hit@5 on queries that use non-standard terms | Higher is better |
| **Duplicate recall** | Share of planted duplicates detected at ingestion | Higher is better |
| **Version accuracy** | Share of `draft` and `as_of` queries that return the version in force on the relevant date | Higher is better |

Evaluation is reproducible: fixed data seed, fixed and hashed query set, pinned embedding model, and deterministic tie-breaking. Every run is saved to `evals/results/` with its commit, configuration, and hashes, and logged in [`evals/EXPERIMENTS.md`](evals/EXPERIMENTS.md).

### Results

Baseline from `kb eval --compare` on 65 labelled queries (commit `0ca8009`, `intfloat/multilingual-e5-small` at a pinned revision). Each configuration adds one stage to the previous one; all of them filter by access and by version in force. Source files: `evals/results/20261213T0358*.json`; every run is listed in [`evals/EXPERIMENTS.md`](evals/EXPERIMENTS.md).

| Configuration | Hit@5 | MRR | Stale@1 | Leak rate | Alias Hit@5 |
|---|---|---|---|---|---|
| Vector search only | 1.000 | 0.856 | 0.116 | 0.000 | 1.000 |
| + hybrid (vector + keyword) | 1.000 | 0.900 | 0.093 | 0.000 | 1.000 |
| + recency & trust re-ranking | 0.982 | 0.894 | 0.046 | 0.000 | 1.000 |
| + glossary alias resolution | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 |

Duplicate recall is 1.000 (all four planted duplicates dropped, nothing else). Version accuracy rises from 0.750 to 0.875. For reference, plain vector search *without* the version filter scores Stale@1 0.233 and version accuracy 0.250 (`20261213T035827Z_naive.json`).

How to read these numbers: the corpus is small (79 chunks) and labels are per source, so Hit@5 is close to saturated; MRR and Stale@1 are the informative columns. The two queries the full configuration still gets wrong ask about the Gold card annual fee, where an outdated wiki page phrased as a question-and-answer outranks the current policy.

```bash
kb eval                       # full run with the default configuration
kb eval --compare             # runs every configuration above and prints the table
```

## Tech stack

| Layer | Tools |
|---|---|
| Language | Python 3.12 |
| Parsing | pypdf, python-docx, openpyxl, built-in csv, json, and Markdown handling |
| Storage & search | PostgreSQL 16 + pgvector, Postgres full-text search (`indonesian` configuration) |
| Embeddings | `intfloat/multilingual-e5-small` via sentence-transformers, pinned revision (runs locally, no API key) |
| Interfaces | Typer CLI, FastAPI + Uvicorn, MCP server (official Python SDK, 2.x) |
| Web UI | Next.js 16.5, React 19.3, TypeScript, Tailwind CSS 4.3, Chart.js 4.6 (react-chartjs-2) |
| Data models | Pydantic |
| Synthetic data | fpdf2, python-docx, openpyxl (deterministic generator) |
| Infra & quality | Docker Compose, pytest, ruff, ESLint, GitHub Actions |

## Getting started

**Prerequisites:** Docker, Python 3.12+, and Node.js 22 (the version CI uses) for the web UI.

```bash
git clone https://github.com/Saidill/kb-pipeline.git
cd kb-pipeline
cp .env.example .env                          # local defaults (the CLI's built-in defaults match)

docker compose up -d db                       # Postgres 16 + pgvector on localhost:5433

python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

kb generate-data                              # optional: data/ is committed; this rewrites identical files
kb ingest                                     # load, clean, tag, embed, index
kb search "berapa limit kartu kredit gold?" --role cs --explain
kb eval --compare
pytest -q                                     # database tests are skipped if Postgres is not running
```

`--explain` prints every retrieved chunk with its score breakdown (vector, keyword, recency, trust) and metadata, which is the main tool for debugging retrieval.

The first `kb ingest` downloads the embedding model (about 470 MB) into the Hugging Face cache; later runs work offline. On Linux, `pip` installs the CUDA build of PyTorch by default; to get the much smaller CPU build (as CI does), run `pip install torch --index-url https://download.pytorch.org/whl/cpu` before `pip install -e ".[dev]"`.

### Search API

```bash
kb serve                     # http://127.0.0.1:8000 (binds to localhost: there is no authentication)
curl "http://127.0.0.1:8000/search?q=limit%20kartu%20gold&role=cs"
curl "http://127.0.0.1:8000/health"
```

`GET /search` takes `q`, `role` (required), and optionally `as_of` (YYYY-MM-DD), `config`, and `explain=true`. `kb search --json` prints the same result fields.

### Retrieval Explorer (web UI)

With the database running and indexed:

```bash
kb serve                                      # terminal 1: API on http://127.0.0.1:8000
cd web && npm install && npm run dev          # terminal 2: UI on http://localhost:3000
```

If the API runs elsewhere (for example `kb serve --port 8010`), start the UI with `NEXT_PUBLIC_KB_API_URL=http://127.0.0.1:8010 npm run dev`. The Ingestion and Evaluation pages refresh every 5 seconds, so `kb ingest`, `kb refresh`, and `kb eval` show up while they run; a source file edited after the last ingest is flagged as "changed" right away.

| Page | What you can do |
|---|---|
| **Search** | Search as any role, optionally as of a past date; see metadata badges and score breakdowns; open the lineage panel for any result; compare two roles side by side (screenshot at the top) |
| **Ingestion** | See every source's status and every dropped or fixed item with its reason |
| **Evaluation** | Compare configurations, track metrics across experiments, and open failed queries directly in Search |
| **Admin** | Run `generate-data`, `ingest`, `refresh`, and `eval` from the browser (requires `KB_ADMIN_TOKEN`) |

**Ingestion**: run history, items by reason, and the state of every source the role may see.

![Ingestion page](assets/screenshots/ingestion.png)

**Evaluation**: configurations side by side, trends across experiments, and failed queries that open in Search.

![Evaluation page](assets/screenshots/evals.png)

**Admin**: run `generate-data`, `ingest`, `refresh`, and `eval` from the browser, with a live log and job history. It is off unless the API is started with `KB_ADMIN_TOKEN` (16+ characters), and every call must carry that token, so a public deployment never exposes these buttons by accident.

```bash
export KB_ADMIN_TOKEN=$(openssl rand -hex 24)   # paste it into the Admin page
kb serve
```

![Admin page after running an evaluation](assets/screenshots/admin.png)

> The role dropdown is a demo stand-in for authentication. In production the role would come from SSO, never from the client.

### Using it from Claude Desktop (MCP)

The MCP server exposes `search_knowledge(query, role, as_of?)` and `get_definition(term, role)`. Both require a role, like every other interface. Claude Desktop starts the server from an unknown working directory and without your virtualenv on `PATH`, so use absolute paths (replace `/path/to/kb-pipeline`):

```json
{
  "mcpServers": {
    "kb-pipeline": {
      "command": "/path/to/kb-pipeline/.venv/bin/kb",
      "args": ["mcp", "--data", "/path/to/kb-pipeline/data"]
    }
  }
}
```

The database must be running (`docker compose up -d db`) and indexed (`kb ingest`). Set `DATABASE_URL` in an `"env"` block if you changed it from the default.

## CLI commands

| Command | Description |
|---|---|
| `kb generate-data` | Generate the synthetic company data and `KNOWN_ISSUES.md` |
| `kb ingest` | Run the full pipeline into Postgres |
| `kb refresh` | Re-ingest changed sources and report stale entries |
| `kb search "<query>" --role <role> [--explain] [--as-of YYYY-MM-DD] [--json]` | Search as a given role, optionally as of a past date |
| `kb trace <chunk_id> --role <role>` | Show the full lineage of a chunk the role may see |
| `kb eval [--compare] [--config <name>] [--note "<text>"]` | Run the evaluation set |
| `kb load` | Load every source and print a summary (debugging aid for loaders) |
| `kb serve` | Start the API (search, explorer views, and the admin API when `KB_ADMIN_TOKEN` is set) |
| `kb mcp` | Start the MCP server |

## Project structure

```
kb-pipeline/
├── src/kb/
│   ├── cli.py              # Typer commands
│   ├── config.py           # thresholds, weights, fixed reference date, env settings
│   ├── models.py           # Document, Chunk, SearchResult, log entries (Pydantic)
│   ├── sources.py          # sources.yaml catalog, fingerprints, dataset hash
│   ├── loaders/            # pdf, docx, excel_csv, markdown, chat_json, sql
│   ├── clean.py            # normalization, dedup, expiry
│   ├── chunk.py            # structure-aware chunking
│   ├── tagging.py          # glossary aliases, chunk ids, lineage
│   ├── pipeline.py         # clean → dedup → chunk → tag as one function
│   ├── ingest.py           # kb ingest / kb trace: run the pipeline against Postgres
│   ├── embed.py            # embedder interface + local model + fake for tests
│   ├── store.py            # Postgres / pgvector access
│   ├── access.py           # role → access labels
│   ├── search.py           # access and version filter, hybrid search, re-ranking
│   ├── refresh.py          # change detection, incremental re-index, stale report
│   ├── evaluate.py         # metrics, result files, experiment log
│   ├── definitions.py      # glossary and data dictionary lookup (MCP get_definition)
│   ├── explorer.py         # role-scoped read-only views for the web UI
│   ├── admin.py            # background jobs for the admin API
│   ├── api.py              # FastAPI
│   └── mcp_server.py       # MCP tools
├── synthetic/              # deterministic generator for data/
├── data/
│   ├── raw/                # generated sources (PDF, DOCX, XLSX, CSV, MD, JSON, SQL)
│   ├── sources.yaml        # owner, team, access, trust, version, dates per source
│   ├── glossary.yaml       # official terms and aliases
│   ├── data_dictionary.yaml
│   ├── KNOWN_ISSUES.md     # every planted problem, used as ground truth
│   └── known_issues.yaml   # the same issues, machine-readable (expected drops)
├── evals/
│   ├── queries.yaml        # 65 labelled queries
│   ├── EXPERIMENTS.md      # one line per experiment run
│   └── results/            # one JSON file per run, never overwritten
├── tests/
│   ├── loaders/
│   └── security/           # role × access matrix, adversarial, interface parity, admin auth
├── web/                    # Next.js Retrieval Explorer (talks only to the API)
│   └── src/                # app/ (pages), components/, lib/ (API client, types, live polling)
├── assets/screenshots/     # images used in this README
├── .github/workflows/ci.yml
├── constraints.txt         # pinned versions for CI
├── docker-compose.yml
├── pyproject.toml
├── .env.example
├── LICENSE
└── README.md
```

## Design decisions

- **Access filtering happens before ranking, not after.** Filtering after retrieval can leak restricted content through scores or summaries and can silently return fewer results. Filtering in the query keeps restricted chunks out of the candidate set entirely.
- **Structure-aware chunking.** A policy section or a table row is a meaningful unit that can be cited and dated. Fixed-size windows cut across those boundaries and mix versions.
- **"Newest" is not the same as "in force".** A draft policy can be the newest file while the previous version is still the one that applies. Versions are never deleted; search filters by `status` and effective dates, and `--as-of` answers audit questions such as "what was the limit in 2023?".
- **Lineage on every chunk.** Every result can be traced back to the exact page, row, or message it came from, which makes answers verifiable and retrieval bugs debuggable.
- **Security is tested, not assumed.** `tests/security/` checks every role against every access label, unknown roles, adversarial queries, side-channel leaks (counts, explain output, errors), and that CLI, API, and MCP return the same permitted results.
- **Local embedding model.** Evaluation runs are free, offline, and reproducible.

## Limitations

- The data is synthetic; real sources will have problems not planted here.
- Near-duplicate detection uses a similarity threshold that needs tuning per corpus.
- Freshness checks run on demand (or on a schedule via cron / CI), not in real time.
- The MVP takes the user's `role` as an input and has no authentication. In a real deployment the role must come from the identity provider (for example Active Directory / SSO), never from the client.
- The admin page uses one shared token (`KB_ADMIN_TOKEN`): there is no per-user identity and no persistent audit log of who ran which job.
- Admin job history is kept in memory (the last 50 jobs) and is lost when the API restarts; a job still running at that moment stops.
- The one-job-at-a-time lock only applies inside the API process. `kb` commands run from a terminal are not locked against admin jobs.

## Roadmap

- [x] MVP: loaders, cleaning, tagging, access-filtered hybrid search, refresh, eval, CLI, MCP
- [x] Retrieval Explorer web UI (search, ingestion report, evaluation)
- [x] Admin page: run ingest, refresh, and eval from the browser
- [ ] Per-user login, with the role supplied by the server (SSO) instead of the client
- [ ] A search UI for employees, separate from the explorer
- [ ] Edit metadata and the glossary, and upload new document versions, from the admin page
- [ ] A shared advisory lock so CLI commands and admin jobs never run at the same time
- [ ] Answer generation with citations (LLM) on top of the retrieval layer
- [ ] Conflict detection report: same fact with different values across sources
- [ ] Graph view of glossary terms, columns, and policies

## License

[MIT](LICENSE)
