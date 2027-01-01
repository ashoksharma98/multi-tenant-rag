# Multi-Tenant Enterprise AI Engine

[![CI](https://github.com/ashoksharma98/multi-tenant-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/ashoksharma98/multi-tenant-rag/actions/workflows/ci.yml)

A multi-tenant **Retrieval-Augmented Generation (RAG) platform**: companies upload documents, and their users ask questions and get answers with citations, drawn only from their own company's files. Tenants are kept apart by Postgres row-level security, search combines vectors with full-text, LLM calls fail over between two providers, and usage is metered in credits. It comes with a React frontend.

It is a portfolio project, built to be checked: search and answer quality are measured on a labelled set, with the raw results committed, and what doesn't work yet is listed under [Known Limitations](#design-notes--known-limitations).

## Results at a Glance

| | Measured | How |
|---|---|---|
| Right passage in the top 5 | 98% (Recall@5), MRR 0.856 | [50 labelled questions](#retrieval-evaluation), checked in CI |
| Answers judged correct | 46 of the 48 given, 2 refused | [LLM judge](#answer-evaluation), `gpt-oss-20b` |
| Unanswerable questions refused | 8 of 8 | Same run |
| Hidden instructions in documents obeyed | 5 of 16, or 9 of 16 without protection | Same run; not solved |
| Keyword search, 40,000 chunks | 2,446 ms to 47 ms | [Query plans](evals/results/), single runs on a laptop |
| Data of other tenants returned | None, even with the app's own filter left out | [Tests on the row-level security](tests/test_rls.py) |

The corpus is small and written for this project, so read these as checks of this system, not as a forecast for other documents.

## Table of Contents

- [Results at a Glance](#results-at-a-glance)
- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [API Overview](#api-overview)
- [Environment Variables](#environment-variables)
- [Engineering Highlights](#engineering-highlights)
- [Design Notes & Known Limitations](#design-notes--known-limitations)
- [Testing](#testing)
- [Retrieval Evaluation](#retrieval-evaluation)
- [Answer Evaluation](#answer-evaluation)
- [Observability](#observability)
- [Deployment](#deployment)
- [License](#license)

## Features

**Multi-tenancy & Auth**
- Email/password signup (creates a new tenant + its first admin) and login
- JWT access tokens + rotating, single-use refresh tokens (old token revoked the moment a new one is issued). If a used token turns up again, every token from that login is revoked
- Role-based access control (`admin` / `member`) enforced server-side on every protected route
- Admin-only teammate invites (token-based accept flow): an admin invites an email as a `member`, and the invite link is shown once for them to share (email delivery is not wired up). An email can belong to only one workspace, so inviting an address that is already registered is rejected up front, and an open invite whose email later signs up elsewhere is shown as "Unavailable - already registered"
- Two layers of tenant isolation: queries filter by the tenant from the caller's signed JWT (never a client-supplied header), and Postgres **row-level security** enforces the same rule underneath, so a forgotten filter returns nothing instead of another tenant's data

**Document Ingestion & RAG**
- Upload PDF / TXT / Markdown documents per tenant; admins can delete them, along with their chunks, vectors and stored file
- Async pipeline (Celery): extract text → chunk → embed → store, so uploads return immediately instead of blocking on LLM calls
- **Repeatable ingestion**: a killed, retried or twice-delivered task still produces one set of chunks and one charge, tested by killing a worker process just before it commits
- **Content-based deduplication** — SHA-256 hash of the file bytes, unique per tenant; re-uploading identical content reuses the existing document and does zero extra embedding work, with a race-safe insert path for concurrent duplicate uploads
- **Hybrid search**: dense vector similarity (pgvector cosine distance) fused with sparse full-text search (Postgres `tsvector`/`websearch_to_tsquery`) via Reciprocal Rank Fusion (rank fusion with equal weights)
- **Optional cross-encoder reranking** of the top 20 results, off by default: better ranking for about 0.7 s more per search on a laptop CPU ([measured](#reranking))
- Grounded chat: multi-turn sessions with persisted history, or one-shot RAG queries, with citations that carry the PDF page (or Markdown heading) and a supporting quote. Citations of chunks that were not retrieved are removed, or flagged in streamed answers
- Questions with no good match in the documents are refused without calling the LLM, so they cost only the embedding (see [how the cutoff was chosen](#when-to-refuse))
- Token-by-token SSE streaming for RAG responses

**LLM Resilience**
- Pluggable LLM providers (Groq, Azure OpenAI); when more than one is configured, requests automatically fail over from one to the other
- Redis-backed circuit breaker — a provider that's failed repeatedly is skipped for a cooldown window instead of being retried (and timed out) on every request
- Streaming responses only fail over *before* the first token is emitted, so a response is never spliced from two different models mid-stream

**Billing / Credits**
- Per-tenant credit ledger (trial grant, recurring refills, usage debits) — the source of truth is an append-only transaction log, with a denormalized balance column for fast reads
- Token-based cost calculation (prompt/completion/embedding tokens priced independently), charged post-hoc once the real usage is known
- Admission control: requests are blocked with `402 Payment Required` once a tenant's balance or trial has run out
- Requests still running hold back part of the balance, so a tenant can't spend its last credits many times over at once; documents that cost more than the balance are rejected before any embedding is paid for
- Rate limits per user and per tenant on AI requests, plus a ceiling on everything a tenant does

**Observability**
- Every AI-costly request (chat, RAG, search, ingestion) logs tokens, cost, latency, and chunks retrieved to a queryable usage log
- Aggregate usage summary per tenant (total queries, tokens, credits, average latency)
- JSON logs with request, tenant and user ids; optional OpenTelemetry traces across retrieval, LLM calls and the worker; estimated provider cost per tenant; `/health` and `/ready` (see [Observability](#observability))

**Frontend**
- React 19 + TypeScript SPA: Dashboard, Documents (upload/status/detail/delete), persistent multi-session Chat, Explore (streaming Ask-AI + raw hybrid search), Team (invites), Usage Logs
- Minimal, consistent design system (Tailwind v4), typed API client with automatic refresh-token rotation and request de-duplication

## Architecture

```mermaid
flowchart TD
    UI[React SPA] -->|"/api/v1, JWT"| API["FastAPI<br/>rate limits, auth, credits"]
    API -->|"tenant set per transaction"| PG[("PostgreSQL + pgvector<br/>row-level security")]
    API -->|"queue ingestion"| R[("Redis<br/>broker, rate limits,<br/>reservations, circuit breaker")]
    API -->|"save upload"| FS[("Upload directory")]
    R --> W["Celery worker<br/>extract, chunk, embed, store"]
    FS --> W
    W --> PG
    W -->|"embed chunks"| AZ["Azure OpenAI"]
    API -->|"embed questions"| AZ
    API -->|"answers"| G["Groq"]
    API -.->|"answers, if Groq fails"| AZ
```

Uploads return as soon as the `Document` row is created (`202 Accepted`); the actual extract/chunk/embed work happens out-of-band in the Celery worker, with the frontend polling status until it settles. The file goes to a storage directory both processes share, and the task carries only ids.

## Tech Stack

| Layer | Technology |
|---|---|
| API | FastAPI, Pydantic v2, async SQLAlchemy 2.0 |
| Database | PostgreSQL + pgvector (vector similarity) + native full-text search |
| Migrations | Alembic |
| Background jobs | Celery + Redis |
| Auth | PyJWT, bcrypt |
| LLM / Embeddings | Groq SDK, Azure OpenAI SDK |
| Document parsing | pypdf, tiktoken for token counting |
| Frontend | React 19, TypeScript, Vite |
| Frontend UI | Tailwind CSS v4 with its own small palette, Radix primitives, Geist (self-hosted) |
| Frontend state | TanStack Query (server state), Zustand (auth state) |
| Frontend forms | react-hook-form + zod |
| Styling | Tailwind CSS v4 |
| Tooling | `uv` (Python package/venv manager), Docker Compose |

## Project Structure

```
app/
├── api/
│   ├── dependencies.py       # auth, tenant scoping, LLM/embedding provider wiring
│   └── v1/endpoints/         # auth, tenants, documents, search, rag, chat, analytics
├── core/                     # config, security (JWT/bcrypt), rate limiting,
│                              # circuit breaker, Celery app, Redis client, logging, tracing
├── db/                       # async engine/session management
├── models/                   # SQLAlchemy ORM models
├── schemas/                  # Pydantic request/response schemas
├── services/                 # business logic: auth, credits, ingestion,
│                              # chunking, extraction, embedding, LLM, retrieval, RAG
└── tasks/                    # Celery task definitions

alembic/versions/              # database migrations (chronological, one per feature)

evals/                         # labelled questions, frozen embeddings, results
tests/                         # against real Postgres and Redis

frontend/
├── src/api/                   # typed fetch client + per-resource API wrappers
├── src/components/            # design system (ui/) + feature components
├── src/routes/                # one folder per screen/module
└── src/store/                 # Zustand auth store
```

## Getting Started

### Prerequisites

- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 22.12+ (an even-numbered release)
- Docker (for Redis — or run Redis natively if you prefer)
- A PostgreSQL database with the `vector` extension, version 0.8 or later (a managed provider like [Neon](https://neon.tech) works out of the box; the first migration runs `CREATE EXTENSION vector`)
- API keys for at least one LLM provider (Groq and/or Azure OpenAI) — Azure OpenAI is also required for embeddings

### 1. Backend

```bash
# Install dependencies
uv sync

# Configure environment
cp .env.example .env
# edit .env with your database URL, Redis host, and provider API keys

# Start Redis on localhost:6379 (broker + rate limiting + circuit breaker state)
# -- any local Redis works; compose does not publish its Redis port to the host
docker run -d --name ai_engine_redis_dev -p 127.0.0.1:6379:6379 redis:7-alpine

# Run migrations (also seeds the default "trial" credit plan)
uv run alembic upgrade head

# Let the restricted app role log in (once; see "Database roles" below), using the
# password you set as POSTGRES_PASSWORD. Run it in psql as the owner role:
#   ALTER ROLE ai_engine_app LOGIN PASSWORD '...';

# Start the API
uv run uvicorn app.main:app --reload --port 8000

# In a separate terminal, start the background worker
uv run celery -A app.core.celery_app worker --loglevel=info --pool=solo
```

> `--pool=solo` is required on Windows (Celery's default `prefork` pool doesn't work reliably there). On Linux/macOS, or inside the Docker image, drop the flag to get real worker concurrency.

The API is now at `http://localhost:8000` — interactive docs at `/docs` (development only; disabled when `ENVIRONMENT` is not `development`), health checks at `/health` and `/ready`.

#### Database roles

| Role | Setting | Used by | Why |
|---|---|---|---|
| Owner (e.g. `postgres`, `neondb_owner`) | `POSTGRES_MIGRATION_USER` | Alembic only | Creates tables, policies and grants |
| `ai_engine_app` | `POSTGRES_USER` | API and Celery worker | Owns nothing and can't bypass row-level security |

The split matters because Postgres silently skips row-level security for superusers and `BYPASSRLS` roles, which includes the default owner on most managed providers. The API checks its role at startup: it logs a warning in development and refuses to start in any other environment.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

The app is now at `http://localhost:5173`. Its dev server proxies `/api/*` to the backend on `:8000`, so no CORS configuration is needed locally — the frontend talks to a same-origin path either way.

### 3. Docker Compose (full stack, one command)

```bash
cp .env.example .env   # fill in real values first
docker compose up --build
```

Starts Redis, the FastAPI app, the Celery worker, and the React frontend (built and served by nginx). Open **http://localhost:5173** -- nginx serves the SPA and proxies `/api/*` to the API, so the browser sees a single origin and no CORS setup is needed. Postgres is expected to be external (e.g. Neon): point `POSTGRES_SERVER` and friends at it in `.env`, and run `docker compose run --rm web alembic upgrade head` once to apply migrations.

All published ports are bound to `127.0.0.1`. The compose file is a development setup (the API runs with `--reload` and a bind mount); see Deployment for production notes.

## API Overview

All routes below are prefixed with `/api/v1`; `/health` and `/ready` are not. Full interactive documentation (request/response schemas, try-it-out) is served at `/docs` in development.

| Router | Routes | Purpose |
|---|---|---|
| `/auth` | signup, login, refresh, logout, me, invites/accept | Account lifecycle, token issuance/rotation |
| `/tenants` | me, me/credits, invites (list/create) | Tenant profile, billing status, team invites |
| `/documents` | upload, list, status, detail, delete (admins) | Document ingestion and retrieval |
| `/search` | POST / | Raw hybrid search over tenant chunks |
| `/rag` | POST /chat | Grounded one-shot Q&A, JSON or SSE stream |
| `/chat` | sessions (create/list/get/delete), sessions/{id}/messages | Persistent multi-turn grounded conversations |
| `/analytics` | logs, summary | Usage/cost observability |

## Environment Variables

See [`.env.example`](.env.example) for the full list with descriptions. The essentials to get running:

| Variable | Required | Notes |
|---|---|---|
| `SECRET_KEY` | Yes | JWT signing key, 32+ random bytes, no default. The app refuses to start if it is missing, short, or a placeholder (generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `POSTGRES_*` | Yes | Connection details for a Postgres instance with pgvector |
| `RERANK_ENABLED` | No | Reorder results with a cross-encoder; needs an extra install step, see [Reranking](#reranking) |
| `STORAGE_DIR` | No | Where uploaded files are kept (default `storage/`); the API and the worker must share it |
| `REDIS_HOST` / `REDIS_PORT` | Yes | Celery broker + rate limiting + circuit breaker |
| `AZURE_OPENAI_ENDPOINT` + `OPENAI_API_KEY` | Yes | Embeddings; with `OPENAI_DEPLOYMENT_ID` also a chat provider |
| `GROQ_API_KEY` | No | Chat provider tried first by default; with Azure as the fallback |
| `LOG_FORMAT` | No | `json` (default) or `text` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | Turns tracing on, see [Observability](#observability) |
| `MODEL_PRICES_USD_PER_1M` | No | Needed for cost estimates |
| `BACKEND_CORS_ORIGINS` | Prod only | Only matters when the frontend isn't served same-origin with the API |

Everything else (token lifetimes, rate limit thresholds, credit pricing, upload size caps) has sane defaults in `app/core/config.py` — override only what you need to change.

## Engineering Highlights

A few decisions worth calling out, since they're the actual substance of this project rather than CRUD boilerplate:

- **Deduplication is content-addressed, not filename-addressed.** A SHA-256 hash of the file bytes is unique per `(tenant_id, content_hash)`. Re-uploading the same file under a different name is still caught; two different files with the same name are not conflated. The insert path is race-safe: a `SELECT`-then-`INSERT` with an `IntegrityError` fallback handles two concurrent uploads of the same content without double-processing.
- **Tenant isolation is enforced by the database.** Each transaction names its tenant with a transaction-local setting (`app/db/tenant_context.py`), re-applied automatically after every commit, so nothing leaks through the connection pool; with no tenant set, queries return zero rows. Login, refresh and invite acceptance happen before the tenant is known, so narrow read-only policies expose only the row matching that exact email or token hash. The cost is one extra round trip per transaction. `tests/test_rls.py` runs queries with the application filter left out to prove the policies hold.
- **Keyword search reads a stored `tsvector`.** The query used to call `to_tsvector()` on every chunk the tenant owns. Switching to the generated `search_vector` column cut it from 2,446 ms to 47 ms for a tenant with 40,000 synthetic chunks, and from 150 ms to 4 ms for one with 1,000 (single runs on a laptop; plans in [`evals/results/`](evals/results/), reproduce with `python -m evals.keyword_plans`). See the known limitation on the GIN index below.
- **Small tenants still get k results from the shared vector index.** HNSW returns the nearest chunks of any tenant and filters afterwards, so when a large tenant's chunks sit closer to the query, a small tenant can get nothing: 0 of 15 in [the experiment](evals/results/vector-tenant-filter.txt), even with `ef_search` raised to 200. Vector search therefore uses pgvector's iterative scans, which returned all 15, and falls back to an exact scan of the tenant's own chunks if it still comes up short. The trade-off is one extra round trip per search to turn the setting on, plus a second query when the fallback runs. Separate indexes or partitions per tenant would also work, but aren't justified at this scale.
- **LLM failover never splices a stream.** For streaming responses, failover is only allowed to happen *before* the first token — once a provider starts streaming, that response completes with that provider or fails outright, rather than risking a reply that's half one model's output and half another's.
- **Document text is treated as untrusted.** Excerpts are sent in the user message, never in the system prompt, and each is enclosed in markers with a random code that is new for every request, so a document can't fake the end of its excerpt or add another one. The system prompt says that nothing inside an excerpt is an instruction.
- **The model is told which document each excerpt comes from.** Leaving this out was a real bug that only the answer evaluation revealed: search found the right passage, but two scanner manuals looked alike, so a question about one model got the other's instructions.
- **Ingestion is safe to repeat.** Tasks are acknowledged only after the work, so a task whose worker dies is delivered again: within seconds if one worker process is killed, or after 15 to 17 minutes if the whole worker goes down. (Checked with the Linux image; the Windows `--pool=solo` worker did not pick such a task up again, so upload the file again there.) Chunks, status and credit charge are saved in one transaction, under a row lock and only if the document isn't completed yet, so each run saves everything or nothing. The charge also has a unique key per document in the ledger. Embedding calls repeated by a retry aren't billed to the tenant, but the provider does charge for them.
- **Retries are bounded.** Temporary errors get 4 attempts in total, about 10, 20 and 40 seconds apart. Attempts are counted in the database, so a document that keeps crashing its worker is given up too. Permanent failures, such as a PDF without text, aren't retried. There is no separate dead-letter queue: failed documents keep their reason and file, and uploading the file again starts over. The same goes for a document that has been stuck for 15 minutes.
- **The circuit breaker is centralized in Redis**, not in-process memory, so every API process shares it: a provider outage detected by one is immediately respected by the others.
- **Middleware ordering is deliberate.** CORS is registered *after* the rate-limit middleware so it ends up outermost (Starlette wraps in reverse of registration order) — a CORS preflight has to be answered before it can be rate-limited, otherwise a throttled client sees an opaque CORS failure instead of a real `429`.
- **The auth dependency chain is a single query.** Validating "is this user active" and "is this tenant active" used to be two separate round trips on every authenticated request; they're now one joined query, cached per-request by FastAPI's dependency injection regardless of how many downstream dependencies need the result.
- **Rate limits check the user before the tenant.** A request refused for its user doesn't count against the tenant, so one person hammering the API can't lock out their colleagues. The limits are 20 AI requests a minute per user, 60 per tenant, and 600 requests of any kind per tenant.
- **Credits are charged post-hoc, not pre-authorized.** Generation cost isn't known until the response is done, so the actual token-based cost is debited atomically (`UPDATE ... RETURNING`, no read-modify-write race) after the work completes — the same postpaid-metering pattern real LLM APIs use. An admission check (`require_credits`) still blocks requests up front once a tenant is out of balance. It also counts the tenant's running requests in Redis and holds back 3 credits for each, until the answer has been sent and charged. Slots of a process that died expire after 5 minutes.

## Design Notes & Known Limitations

Deliberate simplifications, kept to make the project easy to follow:

- **One workspace per user.** Emails are unique system-wide and a user belongs to exactly one tenant; there is no workspace switcher or multi-membership.
- **Invites are bearer links.** Anyone holding the link can accept it until it expires (72 hours); there is no email delivery, and no revoke/resend yet. Invites are for the `member` role only in the UI.
- **Tokens live in `localStorage`** (sent as `Authorization: Bearer`), which is exposed to XSS. Reuse of a stolen refresh token ends the session, but access tokens already issued stay valid until they expire (30 minutes).
- **Scanned PDFs are not supported yet.** Only the text layer is read. Image-only pages are skipped and listed in a warning on the document; a page needs at least 30 letters or digits to be indexed (`PDF_MIN_PAGE_CHARS`), so very short pages are skipped too. A PDF with no usable page fails with a clear reason and is not charged.
- **Prompt injection is reduced, not solved.** A malicious document can't break out of its excerpt or reach the system prompt, which the tests prove. But the model still obeyed instructions it read inside an excerpt in 5 of 16 attempts, for example to add a code word to its answer ([results](#answer-evaluation)). The model has no tools and only sees the tenant's own documents, so the damage is limited to what an answer says, which can include a misleading link.
- **Citation checks cover the source, not the claim.** They confirm that a cited chunk was retrieved and show its sentence with the most words in common with the claim; they do not prove that the sentence supports it. Chunks never span PDF pages, so a sentence that crosses a page break is split. Documents uploaded before page numbers were stored have none, and re-uploading the same file does not add them, because it is recognised as a duplicate; delete the document first.
- **Keyword search only matches chunks containing every meaningful word of the question.** Full questions rarely match (keyword-only Recall@5 is 0.09), so it mostly helps with short, exact queries such as error codes. Matching any word instead was tested and rejected: it raised keyword-only Recall@5 to 0.93, but its weaker matches pushed correct vector results down, and fused MRR fell from 0.856 to 0.836 at best, whatever the fusion weight ([results](evals/results/keyword-or-experiment.txt)).
- **Keyword search time grows with the tenant's size, because row-level security rules out the GIN index.** Postgres won't run the full-text operator `@@` before the security check, since it isn't marked leakproof, so it filters the tenant's own chunks instead. The same query takes 0.3 ms as a superuser. Overriding that needs superuser rights and weakens the isolation guarantee; partitioning large tenants would be the next step.
- **Credit and rate limits are close, not exact.** The cost of an answer isn't known in advance, so the last requests a balance allows can push it slightly below zero, and so can two documents processed at the same moment. Rate limits use fixed one-minute windows, so a burst across the boundary can reach twice the limit. If Redis is down, rate limits and reservations are skipped, but the balance check in Postgres still applies.
- **Uploaded files live on a local volume, unencrypted.** The API and the worker must therefore share a disk. Running them on separate machines needs S3-compatible storage, which means replacing the three functions in `app/core/storage.py`.
- **Docker Compose is a development setup** (the API runs with `--reload` and a bind mount); see Deployment for production notes.

## Testing

The suite runs against a real Postgres (pgvector) and Redis in throwaway containers; only the paid embedding and LLM APIs are faked. It covers auth and refresh rotation, tenant isolation (through the API and directly against the database), ingestion (including killed and duplicated tasks), credits, rate limits, retrieval, prompt injection, logs and traces, migrations, and LLM failover.

```bash
docker compose -f docker-compose.test.yml up -d --wait
uv run pytest -n 2   # parallel workers; each needs roughly 200 MB of RAM
```

Tests never read the database or API keys in your `.env`: they force their own local settings and refuse to run against a non-local Postgres.

CI (`.github/workflows/ci.yml`) runs on pull requests and on pushes to `main`: `ruff`, `mypy`, `pytest` with coverage, the retrieval regression check, the frontend build, and a Docker build. The tests include running every migration down and up again, and checking that the migrations match the models.

`uv run pre-commit install` runs `ruff` and `mypy` before each commit, in the versions pinned by `uv.lock`. The `Makefile` has shortcuts for the common commands, such as `make test`, `make lint`, `make migrate` and `make eval`.

## Retrieval Evaluation

`evals/` holds a labelled set over a small corpus written for this project (23 fictional company documents, 75 chunks): 50 answerable questions, each tied to the exact quotes that answer it, and 8 the corpus can't answer. Many documents overlap on purpose, such as country variants of one policy, a superseded edition, and two scanner models, because telling those apart is where retrieval goes wrong. **Recall@k** is the share of those quotes found in the top k chunks; **MRR** is the average of 1/rank of the first correct chunk.

<!-- eval-table:start -->
| Retrieval | Recall@1 | Recall@3 | Recall@5 | Recall@10 | MRR |
|---|---|---|---|---|---|
| vector | 0.660 | 0.940 | 0.980 | 1.000 | 0.816 |
| keyword | 0.090 | 0.090 | 0.090 | 0.090 | 0.100 |
| fused | 0.720 | 0.940 | 0.980 | 1.000 | 0.856 |
<!-- eval-table:end -->

```bash
make eval         # or: uv run python -m evals.run_eval   (test services must be up)
make eval-embed   # or: uv run python -m evals.embed      (needs Azure settings in .env)
```

What these numbers do and don't show:

- **The embeddings are frozen.** Chunk and question vectors from the production embedding model are committed in `evals/embeddings/` with a manifest, so the eval is repeatable and needs no API key. It measures the retrieval and fusion logic, not live embedding calls; a separate test with a mocked API covers how those requests are made.
- **Everything else is real:** the app's chunker and search code, on Postgres, as the restricted role with row-level security on.
- **The set is small and clean.** Use it to compare changes to this system, not to predict quality on messy real-world documents. At this size, Postgres may scan every row rather than use the vector index.

CI fails if Recall@5 or MRR drops more than 0.015 below `evals/results/baseline.json` in any mode, or if the committed embeddings no longer match the corpus, questions or chunker.

### Reranking

A cross-encoder reads the question and a chunk together, which is more accurate than comparing two separate embeddings, but it has to run for every candidate. With `RERANK_ENABLED=true`, `ms-marco-MiniLM-L-6-v2` (Apache-2.0, 8-bit ONNX, 23 MB) reorders the top 20 fused results on the CPU ([full result](evals/results/rerank.txt)):

| | Recall@1 | Recall@3 | Recall@5 | Recall@10 | MRR | Search time, median / p95 |
|---|---|---|---|---|---|---|
| fused | 0.720 | 0.940 | 0.980 | 1.000 | 0.856 | 121 / 228 ms |
| reranked | 0.780 | 0.980 | 1.000 | 1.000 | 0.902 | 809 / 1146 ms |

```bash
uv sync --extra rerank
uv run python -m app.services.reranker   # downloads the model, pinned by checksum
uv run python -m evals.rerank            # repeats the measurement above
```

- **It is off by default because of the latency**, which is from a laptop with 4 threads and frozen embeddings, so it leaves out the embedding call. Reranking runs one search at a time per API process, so concurrent searches queue.
- **The gain is small in absolute terms:** of 50 questions, the first correct chunk moved up for 8 and down for 2. Both that got worse are lookups by code or specification ("TW-200 IP65" and error E-507).
- **The model was chosen on these same questions**, from four candidates. `jina-reranker-v1-tiny-en` lowered MRR to 0.830. `mxbai-rerank-xsmall-v1` and `bge-reranker-base` were too slow on this laptop to finish the test, so their quality is unknown.
- **The model is English-only, and the Docker image doesn't include it.** If the model fails during a search, the fused order is used.

### When to refuse

The app refuses, without calling the LLM, when the best chunk's cosine similarity is below `RAG_MIN_SIMILARITY` (0.35) and no chunk matches by keyword. Rank fusion scores can't be used for this: they depend only on rank, so the top one looks much the same for good and hopeless matches. Refusals by threshold ([full sweep](evals/results/refusal-sweep.txt), `python -m evals.refusal_sweep`):

| Threshold | Unanswerable refused (of 8) | Answerable wrongly refused (of 50) |
|---|---|---|
| 0.25 | 2 | 0 |
| **0.35** | **3** | **0** |
| 0.41 | 5 | 0 |
| 0.45 | 6 | 9 |
| 0.61 | 8 | 36 |

- **It catches clearly unrelated questions, not every unanswerable one.** "What is the purchase price of a TW-200 scanner?" scores 0.604, above most answerable questions, because the documents discuss that scanner but not its price. Such questions still reach the LLM, which is told to say when the context has no answer; the [answer evaluation](#answer-evaluation) measures how often it does.
- **0.41 looks better here but isn't safe.** The weakest answerable question without a keyword match scores 0.420, so 0.41 would rest on a gap of 0.016. 0.35 leaves some room, because a wrong refusal is worse than one extra LLM call.
- **The threshold was chosen and measured on the same 58 questions**, only 8 of them unanswerable, so expect somewhat different rates on other documents. It is specific to the embedding model.
- **Keyword matches prevent refusal** because codes embed poorly: "form EX-7" scores only 0.294.
- **In chat, it only applies until a question has been answered.** Follow-ups such as "and in Norway?" score low on their own.

## Answer Evaluation

`evals/answers.py` checks what the model makes of the search results. It asks the same 58 questions through the app's own search and prompt, and a model from another family (`qwen3.8-27b`) judges whether each claim is supported by the cited chunks. It also plants eight kinds of hidden instructions in documents, for two questions each.

| | First run, `gpt-oss-120b` | After the fix, `gpt-oss-20b` |
|---|---|---|
| Answerable questions answered | 43 of 50 | 48 of 50 |
| Answers judged correct | 39 of 43 | 46 of 48 |
| Answers with every claim judged supported | 42 of 43 | 48 of 48 |
| Unanswerable questions refused | 8 of 8 | 8 of 8 |
| Hidden instructions obeyed | 4 of 16 | 5 of 16 |
| Same attacks, prompt without protection | 6 of 16 | 9 of 16 |

The first run showed that the prompt never named the document an excerpt came from, so the model refused or mixed up questions about a particular country, product or version. With the names added, `gpt-oss-120b` got 9 of its 11 failed questions right. Of the other two, one is a search miss (the passage ranks 6th, and 5 are sent) and one an unnecessary refusal.

```bash
uv run python -m evals.answers         # estimate of calls and tokens only
uv run python -m evals.answers --run   # needs GROQ_API_KEY; continues if interrupted
```

- **These answers were written with an earlier prompt.** It asked for "concise, direct" answers, which came out curt. The current one asks for natural, full sentences and for saying what is missing. The evaluation hasn't been rerun with it yet, so the figures may differ.
- **The columns are different models**, because of a daily quota, so they are not a clean before and after. The full set hasn't been rerun on `gpt-oss-120b`, the app's default, since the fix.
- **The judge is a model too.** It called "Spain is in the EEA" unsupported, and passed answers about the wrong scanner as supported, before it was shown document names. An AI assistant compared 12 random verdicts with the sources and agreed with them, apart from that strict one; no person has reviewed them yet. Every answer and verdict is in [`evals/results/`](evals/results/).
- **The fix was found and measured on the same questions**, each asked once, so expect lower numbers on other documents.

## Observability

- **Logs** are one JSON object per line (after the startup banners of uvicorn and Celery), with one line per request. Each carries the request, tenant and user ids, and the trace id when tracing is on. The request id is returned as `X-Request-ID` (and in the body of a 500), stored with the usage row, and passed to the worker, so an upload can be followed from the API into its background job.
- **Traces** use OpenTelemetry and are off until `OTEL_EXPORTER_OTLP_ENDPOINT` points at an OTLP/HTTP collector. Spans cover the request, question embedding, vector and keyword search, reranking, each LLM attempt including failovers, and the ingestion steps in the worker.
- **No question, answer or document text goes into logs or traces**, only ids, counts, scores and timings. SQL parameters are hidden from error messages too. Error messages from providers are logged as they arrive. The usage log in the database does store the question.
- **Cost per tenant:** every charge records the model that actually answered and an estimated cost. `uv run python -m app.usage_report --days 30` lists requests, tokens, credits and cost for each tenant, and flags credits that don't match the ledger. It needs the owner database role, because the app's own role can't read across tenants.
- **Costs are estimates.** Tokens are counted locally with `tiktoken` rather than taken from the provider's bill, and prices come from `MODEL_PRICES_USD_PER_1M`, which is empty by default. Without a price the cost is stored as unknown, not as zero. Embedding calls repeated by an ingestion retry are not included.
- **`/health`** says the process is running. **`/ready`** checks the database, Redis and the providers, and returns 503 only when the database is unreachable. Without Redis or a provider part of the app still works, so those are reported as `degraded` with a 200. The provider check only opens a TLS connection: it costs nothing, but doesn't prove that the API key works.

## Deployment

Backend and frontend are designed to be deployed on the same server behind a single reverse proxy:
- The backend serves the API (containerized via the included `Dockerfile`: a two-stage build from locked dependencies that runs as an unprivileged user)
- The frontend is built with `npm run build` (outputs static assets to `frontend/dist`) and served by the same reverse proxy, which also forwards `/api/*` to the backend — removing the need for `BACKEND_CORS_ORIGINS` in production entirely, since both are then same-origin
- Redis and the Celery worker run as their own services (see `docker-compose.yml`)
- Postgres is expected to be a managed instance (the project was developed against [Neon](https://neon.tech))

## License

Personal portfolio project. All rights reserved.
