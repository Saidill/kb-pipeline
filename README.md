# KB Pipeline

**Turning messy company data into a knowledge base that AI can retrieve from safely.**

Internal AI assistants are only as good as the knowledge behind them. In most companies that knowledge is scattered across PDFs, Word files, spreadsheets, old wikis, chat threads, and database tables, full of duplicates, outdated versions, inconsistent terms, and documents that not everyone is allowed to see.

KB Pipeline ingests those sources, cleans and tags them, resolves conflicting terms, enforces access permissions at retrieval time, keeps the index fresh, and measures whether retrieval returns the **right, current, and permitted** information.

> **About the data.** All data in this repository is **synthetic**. It was generated for a fictional, unnamed consumer finance company to reproduce problems that real internal knowledge bases have. The problems are planted on purpose and documented in [`data/KNOWN_ISSUES.md`](data/KNOWN_ISSUES.md), which makes it possible to measure whether the pipeline catches them. No real company or customer data is used.

**Status:** 🚧 MVP in development

---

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
    RR --> R[Results with metadata<br/>CLI / API / MCP]
```

1. **Load.** Each source type has a loader that outputs `Document` objects with the raw text and source metadata from `data/sources.yaml` (owner, team, access level, trust tier, review date).
2. **Clean.** Fix broken whitespace and encoding, strip boilerplate, drop exact duplicates by content hash and near duplicates by similarity, and drop records whose `valid_until` has passed.
3. **Chunk.** Split along structure instead of fixed windows: headings and sections for documents, one row or row group for tables, one thread for chats.
4. **Tag and resolve.** Attach metadata to every chunk, replace known aliases with the official term from `data/glossary.yaml`, and add data dictionary entries so database columns are searchable by meaning.
5. **Index.** Store chunks with embeddings (pgvector) and a full-text index in Postgres.
6. **Search.** Filter by the user's role first, then combine vector and keyword scores, then re-rank with recency and source trust so the newest, most trusted source comes first.
7. **Refresh.** `kb refresh` compares source hashes, re-ingests what changed, and reports entries that are past their review date.

## Evaluation

The evaluation set (`evals/queries.yaml`) contains realistic questions, each with the user role asking, the documents that should be returned, and the documents that must **not** be returned (superseded versions or restricted files).

| Metric | What it measures | Target |
|---|---|---|
| **Hit@5** | A correct document is in the top 5 | Higher is better |
| **MRR** | How high the first correct document ranks | Higher is better |
| **Stale@1** | Share of queries where a superseded or expired source is ranked first | Lower is better |
| **Permission leak rate** | Share of queries where a document the role may not access appears in results | **0%** |
| **Alias Hit@5** | Hit@5 on queries that use non-standard terms | Higher is better |
| **Duplicate recall** | Share of planted duplicates detected at ingestion | Higher is better |
| **Version accuracy** | Share of `draft` and `as_of` queries that return the version in force on the relevant date | Higher is better |

Evaluation is reproducible: fixed data seed, fixed and hashed query set, pinned embedding model, and deterministic tie-breaking. Every run is saved to `evals/results/` with its commit, configuration, and hashes, and logged in `evals/EXPERIMENTS.md`.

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
| Parsing | pypdf, python-docx, openpyxl / pandas, built-in json and markdown handling |
| Storage & search | PostgreSQL 16 + pgvector, Postgres full-text search |
| Embeddings | `intfloat/multilingual-e5-small` via sentence-transformers (runs locally, no API key) |
| Interfaces | Typer CLI, FastAPI, MCP server (official Python SDK), Retrieval Explorer web UI |
| Web UI | Next.js, TypeScript, Tailwind CSS |
| Data models | Pydantic |
| Infra & quality | Docker Compose, pytest, ruff, GitHub Actions |

## Getting started

**Prerequisites:** Docker, Python 3.12+

```bash
git clone https://github.com/Saidill/kb-pipeline.git
cd kb-pipeline
cp .env.example .env

docker compose up -d db                       # Postgres + pgvector

python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

kb generate-data                              # create the synthetic sources in data/raw/
kb ingest                                     # load, clean, tag, embed, index
kb search "berapa limit kartu kredit gold?" --role cs --explain
kb eval --compare
```

`--explain` prints every retrieved chunk with its score breakdown (vector, keyword, recency, trust) and metadata, which is the main tool for debugging retrieval.

The first `kb ingest` downloads the embedding model (about 470 MB) into the Hugging Face cache; later runs work offline.

### Search API

```bash
kb serve                     # http://127.0.0.1:8000 (binds to localhost: there is no authentication)
curl "http://127.0.0.1:8000/search?q=limit%20kartu%20gold&role=cs"
curl "http://127.0.0.1:8000/health"
```

`GET /search` takes `q`, `role` (required), and optionally `as_of` (YYYY-MM-DD). `kb search --json` prints the same fields.

### Retrieval Explorer (web UI)

```bash
kb serve                    # backend on http://localhost:8000
cd web && npm install && npm run dev   # UI on http://localhost:3000
```

If the API runs elsewhere (for example `kb serve --port 8010`), start the UI with `NEXT_PUBLIC_KB_API_URL=http://127.0.0.1:8010 npm run dev`. The Ingestion and Evaluation pages refresh every 5 seconds, so `kb ingest`, `kb refresh`, and `kb eval` show up while they run; a source file edited after the last ingest is flagged as "changed" right away.

| Page | What you can do |
|---|---|
| **Search** | Search as any role, optionally as of a past date; see metadata badges and score breakdowns; open the lineage panel for any result; compare two roles side by side |
| **Ingestion** | See every source's status and every dropped or fixed item with its reason |
| **Evaluation** | Compare configurations, track metrics across experiments, and open failed queries directly in Search |

**Search**, comparing `cs` and `audit` on an audit question: only `audit` sees the confidential findings, and the version filter notes what it excluded.

![Search page comparing the cs and audit roles](assets/screenshots/search.png)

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
| `kb search "<query>" --role <role> [--explain] [--as-of YYYY-MM-DD]` | Search as a given role, optionally as of a past date |
| `kb trace <chunk_id> --role <role>` | Show the full lineage of a chunk the role may see |
| `kb eval [--compare]` | Run the evaluation set |
| `kb serve` | Start the API (search, explorer views, and the admin API when `KB_ADMIN_TOKEN` is set) |
| `kb mcp` | Start the MCP server |

## Project structure

```
kb-pipeline/
├── src/kb/
│   ├── cli.py              # Typer commands
│   ├── config.py
│   ├── models.py           # Document, Chunk, SearchResult (Pydantic)
│   ├── loaders/            # pdf, docx, excel_csv, markdown, chat_json, sql
│   ├── clean.py            # normalization, dedup, expiry
│   ├── chunk.py            # structure-aware chunking
│   ├── tagging.py          # metadata, glossary, data dictionary
│   ├── embed.py            # embedder interface + local model + fake for tests
│   ├── store.py            # Postgres / pgvector access
│   ├── search.py           # access filter, hybrid search, re-ranking
│   ├── refresh.py          # hashes, change detection, stale report
│   ├── api.py              # FastAPI
│   └── mcp_server.py       # MCP tools
├── web/                    # Next.js Retrieval Explorer (talks only to the API)
├── synthetic/              # generator for data/raw/
├── data/
│   ├── raw/                # generated sources (PDF, DOCX, XLSX, CSV, MD, JSON, SQL)
│   ├── sources.yaml        # owner, team, access, trust, review date per source
│   ├── glossary.yaml       # official terms and aliases
│   ├── data_dictionary.yaml
│   └── KNOWN_ISSUES.md     # every planted problem, used as ground truth
├── evals/
│   ├── queries.yaml
│   ├── EXPERIMENTS.md      # one line per experiment run
│   └── results/
├── tests/
│   └── security/           # role × access matrix, adversarial, interface parity
├── docs/
│   ├── MVP_PLAN.md         # build spec and milestones
│   ├── DECISIONS.md        # decision log (ADR)
│   └── learning/           # learning journal per milestone + glossary
├── docker-compose.yml
├── pyproject.toml
├── CLAUDE.md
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

## Learning journal

This project doubles as a learning log. Each milestone has an entry in [`docs/learning/`](docs/learning/) (in Bahasa Indonesia) explaining what was built, the decisions made and the alternatives considered, the concepts behind them, and how they were tested. Significant decisions are recorded in [`docs/DECISIONS.md`](docs/DECISIONS.md).

## Roadmap

- [ ] MVP: loaders, cleaning, tagging, access-filtered hybrid search, refresh, eval, CLI, MCP
- [ ] Retrieval Explorer web UI (search, ingestion report, evaluation)
- [ ] Answer generation with citations (LLM) on top of the retrieval layer
- [ ] Conflict detection report: same fact with different values across sources
- [ ] Graph view of glossary terms, columns, and policies

## License

MIT
