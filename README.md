# Customer Success Digital FTE

[![CI](https://github.com/Sohail-AI-Architect/hackathon-5/actions/workflows/ci.yml/badge.svg)](https://github.com/Sohail-AI-Architect/hackathon-5/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/)

An event-driven customer support assistant that receives messages from a web form,
Gmail, and WhatsApp, persists them in PostgreSQL, processes them with an
OpenAI-compatible function-calling agent through OpenRouter, and sends replies
back through the originating channel. This repository is a working reference
implementation with automated tests and a Docker Compose stack; it is not a hosted
service and it has no API authentication layer yet (see [Known limitations](#known-limitations)).

## Table of contents

- [Architecture](#architecture)
- [What is implemented](#what-is-implemented)
- [Quick start with Docker Compose](#quick-start-with-docker-compose)
- [Local development without Docker](#local-development-without-docker)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Channels](#channels)
- [AI agent and tools](#ai-agent-and-tools)
- [Testing and CI](#testing-and-ci)
- [Security notes](#security-notes)
- [Project structure](#project-structure)
- [Known limitations](#known-limitations)
- [Documentation](#documentation)
- [License](#license)

## Architecture

```mermaid
flowchart LR
    U[Customer] --> W[Web form]
    U --> G[Gmail]
    U --> T[WhatsApp / Twilio]

    W --> API[FastAPI API]
    G --> API
    T --> API

    API --> N[Normalizer]
    N --> PG[(PostgreSQL 16 + pgvector)]
    N --> K[(Kafka - KRaft)]

    K --> WK[Agent worker]
    WK --> AG[Agent + 4 tools]
    AG --> OR[OpenRouter LLM + embeddings]
    AG --> PG
    WK --> K

    K --> DP[Outbound dispatcher]
    DP --> TW[Twilio API]
    DP --> GM[Gmail API]
    DP --> WP[Web transcript polling]
```

Request flow:

1. A channel endpoint validates the inbound payload and calls the normalizer.
2. The normalizer resolves the customer by channel identifier (linking the same
   identifier type/value across channels when it already exists), reuses an open
   conversation for that customer and channel, stores the inbound message, commits,
   and then publishes `messages.inbound`.
3. The worker consumes `messages.inbound`, loads prior conversation history, and runs
   the agent loop with knowledge-base, customer-context, and ticket tools.
4. The worker stores the assistant reply in `messages`, moves an `active`
   conversation to `pending`, and publishes `messages.outbound`.
5. The dispatcher consumes `messages.outbound` and sends the reply through Twilio
   WhatsApp, Gmail, or marks it available for web polling (the reply is already
   stored in PostgreSQL).

Kafka topics are declared in `app/events/topics.py` and created automatically by the
producer: `messages.inbound`, `messages.outbound`, `tickets.events`, and
`agent.metrics`.

## What is implemented

- **API**: FastAPI application (`main.py`) with host allowlisting, CORS, sanitized
  error responses, health and readiness probes, and environment-driven settings.
- **Database**: eight SQLAlchemy 2.0 models on a shared declarative base
  (`customers`, `customer_identifiers`, `channel_configs`, `conversations`,
  `messages`, `tickets`, `knowledge_base`, `agent_metrics`) and a matching
  `schema.sql` with pgvector, triggers, indexes, an `active_conversations` view, and
  idempotent seeds for the three channel configs.
- **Channels**: web JSON support form plus a demo HTML form, Twilio WhatsApp webhook
  with HMAC-SHA1 signature verification, and Gmail OAuth2 fetching through the Gmail
  API.
- **Agent**: OpenAI-compatible function-calling loop via OpenRouter with four tools:
  `search_knowledge_base`, `get_customer_context`, `create_ticket`, and
  `update_ticket`; vector search over pgvector with a text-search fallback; metrics
  persisted to PostgreSQL and published to Kafka on a best-effort basis.
- **Workers**: `app.agent.worker` and `app.channels.dispatcher` run as independent
  processes with their own Kafka consumer groups.
- **Packaging**: Dockerfiles for the API, worker, and dispatcher; a Compose stack
  with PostgreSQL (pgvector), Kafka in KRaft mode (no ZooKeeper), and all three
  services; Kubernetes manifests under `production/k8s/`.
- **Quality gates**: pytest suite, Ruff, a repository hygiene checker, an offline
  smoke check, and GitHub Actions CI. See [Testing and CI](#testing-and-ci).

## Quick start with Docker Compose

Prerequisites: Docker Engine with Compose v2 and an OpenRouter API key. The optional
WhatsApp and Gmail channels need their own credentials.

```bash
git clone https://github.com/Sohail-AI-Architect/hackathon-5.git
cd hackathon-5
cp .env.example .env
```

Edit `.env` and set at least `OPENROUTER_API_KEY`. When using Compose, also set
`POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` if you do not want the
development defaults. Real credentials must never be committed.

```bash
# Build and start PostgreSQL, Kafka, API, worker, and dispatcher.
docker compose up --build -d

# Follow logs for the three application services.
docker compose logs -f api worker dispatcher

# Check API health.
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/ready
```

On the first start, PostgreSQL runs `schema.sql` from
`/docker-entrypoint-initdb.d/001-schema.sql`, which creates the tables, seeds the
`web`, `gmail`, and `whatsapp` channel configs, and requires the pgvector extension
provided by the `pgvector/pgvector:pg16` image. The init script only runs on an empty
data volume. To re-initialize an existing local stack, run
`docker compose down -v` first, or apply the schema manually:

```bash
docker compose exec api python scripts/apply_schema.py
```

Optionally seed the sample knowledge-base articles (this calls the embedding model
configured in `EMBEDDING_MODEL`, so it needs a working `OPENROUTER_API_KEY` and
model access on your OpenRouter account):

```bash
docker compose exec api python -m app.intelligence.kb_initializer
```

Submit a web support request and poll the transcript:

```bash
curl -X POST http://localhost:8000/api/v1/channels/support \
  -H "Content-Type: application/json" \
  -d '{
    "email": "customer@example.com",
    "name": "Jane Doe",
    "subject": "Password help",
    "message": "How do I reset my password?"
  }'
# {"success": true, "conversation_id": "<uuid>", "message": "..."}

curl "http://localhost:8000/api/v1/conversations/<uuid>/messages"
```

A minimal demo form is served at `GET /api/v1/channels/support/form`; it posts to the
same JSON endpoint. Swagger UI and ReDoc are enabled only when `DEBUG=true`
(`/docs` and `/redoc`).

Stop the stack with `docker compose down` (add `-v` to delete the PostgreSQL volume).

## Local development without Docker

Prerequisites: Python 3.11 or newer, a reachable PostgreSQL instance with the
`vector` extension (pgvector), and a reachable Kafka broker. The repository does not
bundle either service for non-Docker use.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

cp .env.example .env
# Set OPENROUTER_API_KEY, DATABASE_URL, KAFKA_BOOTSTRAP_SERVERS, and any
# channel credentials in .env. Never commit .env.

# Apply the canonical schema (retries until PostgreSQL is ready).
python scripts/apply_schema.py

# Terminal 1: API
uvicorn main:app --reload

# Terminal 2: agent worker
python -m app.agent.worker

# Terminal 3: outbound dispatcher
python -m app.channels.dispatcher
```

With `DEBUG=true`, API startup calls `init_models()` to create missing tables and
seed the three channel configs. `schema.sql` remains the canonical schema for
production and for the Compose stack. Tests and the offline smoke check load `.env`
too, so use placeholder test values where real credentials are not needed.

Optional Gmail poller helper (not started by any default process):

```bash
python -c "import asyncio; from app.channels.gmail import run_gmail_poller; asyncio.run(run_gmail_poller())"
```

The first Gmail authentication opens a local browser OAuth flow and writes a token
file to `GMAIL_TOKEN_FILE`; run it on a machine where you can complete that flow.

## Configuration

All settings are read from environment variables or a local `.env` file by
`app/core/config.py`. `DATABASE_URL` and `OPENROUTER_API_KEY` are required.
`CORS_ORIGINS` and `ALLOWED_HOSTS` accept comma-separated values (or a JSON list of
strings). `LOG_LEVEL` is normalized to uppercase.

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | none (required) | SQLAlchemy async URL, e.g. `postgresql+asyncpg://username:password@localhost:5432/customer_success_crm` |
| `OPENROUTER_API_KEY` | none (required) | Placeholder in `.env.example`: `your-openrouter-api-key` |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-compatible endpoint |
| `OPENROUTER_HTTP_REFERER` | unset | Optional OpenRouter attribution header |
| `OPENROUTER_X_TITLE` | unset | Optional OpenRouter attribution header |
| `LLM_MODEL` | `openrouter/auto` | Model identifier passed to the chat completions API |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | Embedding model identifier; must match the 1536-dimension schema |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Use `kafka:29092` inside Compose |
| `KAFKA_GROUP_ID` | `customer-success-worker` | Worker uses this value; dispatcher appends `-dispatcher` |
| `APP_ENV` | `development` | `production` enables JSON log rendering |
| `DEBUG` | `false` | Enables `/docs`, `/redoc`, and `init_models()` on startup |
| `LOG_LEVEL` | `INFO` | Standard Python log level name |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8000` | Comma-separated origin allowlist |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated `Host` allowlist; requests with other hosts get HTTP 400 |
| `TWILIO_ACCOUNT_SID` | unset | Required for outbound WhatsApp replies |
| `TWILIO_AUTH_TOKEN` | unset | Required for WhatsApp webhook signature validation and outbound WhatsApp |
| `TWILIO_WHATSAPP_NUMBER` | unset | Sender number used for outbound WhatsApp |
| `DEFAULT_SENDER_EMAIL` | unset | From address for outbound Gmail replies |
| `GMAIL_CREDENTIALS_FILE` | `gmail_credentials.json` | OAuth client secret file, gitignored |
| `GMAIL_TOKEN_FILE` | `gmail_token.json` | Cached OAuth token (JSON), gitignored |

## API reference

Routes are assembled in `app/api/v1/__init__.py` and the channel routers.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Service name, version, status, and docs link when `DEBUG=true` |
| `GET` | `/api/v1/health` | Liveness-style check: database query, memory, and CPU thresholds. Returns 200 `healthy`, or 503 `degraded`/`unhealthy` without leaking exception details |
| `GET` | `/api/v1/ready` | Readiness check: 200 `{"status": "ready"}` when the database responds, otherwise 503 `{"status": "not_ready", "reason": "database_unavailable"}` |
| `POST` | `/api/v1/channels/support` | Web support form. JSON body: `email`, `name`, `subject`, `message`, optional `priority` (default `medium`) and `category`. Returns `success`, `conversation_id`, `message` |
| `GET` | `/api/v1/channels/support/form` | Self-contained HTML demo form that posts to the JSON endpoint |
| `POST` | `/api/v1/channels/webhooks/whatsapp` | Twilio WhatsApp webhook (`application/x-www-form-urlencoded`). Requires `MessageSid`, `From`, `To`, `Body`. 200 with an empty body on success, 403 for a missing/invalid `X-Twilio-Signature`, 503 when `TWILIO_AUTH_TOKEN` is not configured, 400 for missing fields |
| `GET` | `/api/v1/channels/webhooks/whatsapp` | Echoes the `Challenge` query parameter when present, otherwise returns `OK` |
| `POST` | `/api/v1/channels/webhooks/gmail/fetch?limit=10` | Fetches unread Gmail inbox messages, stores them, marks each processed message as read, and returns `status`, `fetched`, `processed`, `errors` |
| `GET` | `/api/v1/conversations/{conversation_id}/messages?skip=0&limit=100` | Chronological transcript with `id`, `conversation_id`, `sender_type`, `sender_id`, `message_type`, `content`, `channel_message_id`, `metadata`, and `created_at`. `limit` is 1-500. Returns 404 for an unknown conversation |

All timestamps are stored in UTC. Request IDs and authentication headers are not
implemented yet; see [Known limitations](#known-limitations).

### Web intake example

```bash
curl -X POST http://localhost:8000/api/v1/channels/support \
  -H "Content-Type: application/json" \
  -d '{
    "email": "jane@example.com",
    "name": "Jane Doe",
    "subject": "Password help",
    "message": "How do I reset my password?",
    "priority": "high"
  }'
```

## Channels

### Web

`POST /api/v1/channels/support` validates the payload with Pydantic, normalizes it,
publishes the inbound event, and returns immediately. The reply is written to
PostgreSQL by the worker; clients poll
`GET /api/v1/conversations/{conversation_id}/messages`. The `WebSender` used by the
dispatcher only logs availability because no push transport exists yet.

### WhatsApp (Twilio)

Configure the Twilio sandbox or a production number to call:

```text
POST https://<your-host>/api/v1/channels/webhooks/whatsapp
```

- `TWILIO_AUTH_TOKEN` must be set on the API service or the webhook returns 503.
- The handler recomputes the Twilio HMAC-SHA1 signature from the full request URL
  and sorted form parameters, and compares it with `X-Twilio-Signature` using a
  constant-time comparison. Missing or invalid signatures return 403. When exposing
  the API behind a reverse proxy, make sure the forwarded URL and scheme match the
  URL Twilio signed.
- The sender number is stored without the `whatsapp:` prefix. Messages with
  `NumMedia != "0"` are recorded as `message_type="image"`; media URLs are kept in
  the raw payload and are not downloaded.
- Reply delivery goes through `app/channels/whatsapp_sender.py` and requires
  `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_WHATSAPP_NUMBER` on the
  dispatcher.

### Gmail

`POST /api/v1/channels/webhooks/gmail/fetch` triggers ingestion on demand (for
example from a Kubernetes CronJob or an external scheduler). It uses the Gmail API
with OAuth2 scopes `gmail.modify` and `gmail.send`, stores OAuth credentials as JSON
(never pickle), and persists processed messages through the normalizer. Gmail
outbound replies are sent by `app/channels/gmail_sender.py`.

- Token files are created by the installed-app OAuth flow and are gitignored.
- Gmail push notifications through Pub/Sub are not implemented; the fetch endpoint
  is the supported ingestion path.
- The fetch endpoint is currently unauthenticated; protect it at the network or
  gateway layer until API authentication is added.

## AI agent and tools

`app/agent/agent.py` sends the system prompt, prior conversation history, and the
inbound message to `POST {OPENROUTER_BASE_URL}/chat/completions` through the OpenAI
Python SDK. When the model returns tool calls, the agent executes them and feeds the
JSON results back into the conversation until a final answer is produced or
`max_iterations` (default 5) is reached.

| Tool | Purpose |
|---|---|
| `search_knowledge_base` | Embeds the query with `EMBEDDING_MODEL`, searches `knowledge_base.embedding` using pgvector cosine distance (`CAST(CAST(:embedding AS text) AS vector)`), and falls back to a case-insensitive text search when embeddings are unavailable |
| `get_customer_context` | Returns customer identifiers, recent conversations, and open tickets |
| `create_ticket` | Creates a ticket with priority, SLA deadline, and optional escalation, and marks the conversation `escalated` |
| `update_ticket` | Updates ticket status/assignment and sets `resolved_at` when resolved |

Each agent run records tokens (prompt/completion/total), latency, tool-call count,
error count, and a heuristic confidence score in `agent_metrics`, and publishes a
matching best-effort event to `agent.metrics` (Kafka is stopped or unreachable in
unit tests and safe failures are logged). The heuristic score is derived from token
usage and is not a calibrated model confidence.

## Testing and CI

Install development dependencies with `pip install -r requirements-dev.txt`. The
runtime dependencies are pinned as ranges in `requirements.txt`;
`production/requirements.txt` is a compatibility shim that includes the root file.

| Command | What it verifies |
|---|---|
| `python scripts/ci_hygiene.py` | Tracked and untracked text files are UTF-8 without BOM, use LF line endings, end with a newline, and contain no trailing whitespace, conflict markers, forbidden credential files, or common secret patterns |
| `python -m pytest -q` | Unit tests for config/logging, models and schema invariants, routes and health behavior, channel endpoints and security, the agent loop, worker/dispatcher handlers, Kafka wrappers, Compose/Kubernetes manifests, and the CI workflow |
| `python scripts/apply_schema.py` | Applies `schema.sql` to PostgreSQL and exits non-zero on failure |
| `TEST_DATABASE_URL=... python -m pytest -q` | Also runs the PostgreSQL/pgvector integration tests in `tests/test_integration_db.py` |
| `ruff check .` | Lint rules configured in `pyproject.toml` |
| `python -m compileall -q app main.py verify_integration.py scripts` | Python sources byte-compile |
| `python verify_integration.py` | Offline smoke check of configuration, imports, 8 ORM tables, 4 Kafka topics, 4 agent tools, channels, and FastAPI routes (requires dummy or real `DATABASE_URL` and `OPENROUTER_API_KEY`) |
| `docker compose config --quiet` | Compose file is valid |
| `docker compose build api worker dispatcher` | All three images build |

The pytest suite mocks external services (OpenRouter, Twilio, Gmail, Kafka) and skips
the PostgreSQL integration tests when `TEST_DATABASE_URL` is absent. GitHub Actions
runs three jobs on pushes and pull requests to `main`:

- **hygiene**: runs `scripts/ci_hygiene.py`.
- **tests**: starts a `pgvector/pgvector:pg16` service with a health check, applies
  `schema.sql` with `scripts/apply_schema.py`, and runs `pytest -q` with
  `TEST_DATABASE_URL` set so the integration tests run against real PostgreSQL.
- **quality**: installs dependencies, runs Ruff, byte-compiles sources, runs
  `verify_integration.py` with placeholder environment values, validates the Compose
  configuration, and builds the API, worker, and dispatcher images.

CI does not call live OpenRouter, Twilio, or Gmail APIs, does not deploy to a
Kubernetes cluster, and does not run load or 24-hour soak tests.

To run the integration tests locally with Docker available:

```bash
docker run --rm -d --name crm-pg -e POSTGRES_USER=ci -e POSTGRES_PASSWORD=ci-test-password \
  -e POSTGRES_DB=ci_test_db -p 5432:5432 pgvector/pgvector:pg16
export TEST_DATABASE_URL="postgresql+asyncpg://ci:ci-test-password@localhost:5432/ci_test_db"
export DATABASE_URL="$TEST_DATABASE_URL"
python scripts/apply_schema.py
python -m pytest -q
```

## Security notes

- **Never commit secrets.** `.env`, `*.pem`, `*.key`, `*.pickle`, Gmail credential
  and token JSON files, and `production/k8s/secrets.yaml` are ignored and rejected by
  the hygiene script. Use `production/k8s/secrets.example.yaml` only as a template.
- **Rotate any credential that has ever been committed.** After rotating, purge the
  value from git history with `git filter-repo`, force-push the rewritten branches
  and tags, and ask collaborators to re-clone. Deleting the file in a new commit is
  not sufficient while old commits remain reachable.
- **Webhook verification.** WhatsApp requests are verified against Twilio's
  signature. Gmail ingestion and all other endpoints have no authentication yet.
- **HTTP hardening.** `TrustedHostMiddleware` restricts accepted `Host` headers,
  CORS is limited to configured origins, wildcard origins are not combined with
  credentials, and unexpected errors return a generic JSON body while details are
  logged.
- **Logging.** Application logs use structlog keyword events and render JSON when
  `APP_ENV=production`. Request bodies and credentials are not logged intentionally;
  review logs before exposing them to third parties.
- **Secrets in Compose.** The Compose file falls back to development database
  credentials and a placeholder OpenRouter key. Override them through `.env` or your
  environment before exposing the stack.

## Project structure

```text
hackathon-5/
├── main.py                         # FastAPI app, middleware, lifespan
├── schema.sql                      # PostgreSQL + pgvector schema, seeds, view, triggers
├── docker-compose.yml              # postgres, kafka (KRaft), api, worker, dispatcher
├── requirements.txt                # Runtime dependency ranges
├── requirements-dev.txt            # Runtime dependencies + pytest, ruff, PyYAML
├── pyproject.toml                  # Ruff and pytest configuration
├── verify_integration.py           # Offline smoke check
├── .github/workflows/ci.yml        # hygiene, tests (pgvector), quality jobs
├── app/
│   ├── agent/                      # agent.py, tools.py, worker.py
│   ├── api/v1/endpoints/           # health.py, conversations.py, channels.py
│   ├── channels/                   # web, whatsapp, gmail, senders, dispatcher, normalizer, security
│   ├── core/                       # config.py, database.py, logging_config.py
│   ├── crud/                       # CRUD operations for all models
│   ├── events/                     # Kafka producer, consumer, topics
│   ├── intelligence/               # embeddings.py, kb_initializer.py
│   ├── models/                     # SQLAlchemy models and pgvector Vector type
│   └── utils/
├── scripts/
│   ├── apply_schema.py             # Applies schema.sql with retries
│   └── ci_hygiene.py               # Repository hygiene and secret-pattern check
├── tests/                          # Unit + gated PostgreSQL integration tests
└── production/
    ├── Dockerfile.api              # API image (uvicorn main:app)
    ├── Dockerfile.worker           # Worker image (python -m app.agent.worker)
    ├── Dockerfile.dispatcher       # Dispatcher image (python -m app.channels.dispatcher)
    ├── requirements.txt            # Includes ../requirements.txt
    ├── README.md                   # Deployment guide
    ├── HACKATHON_5_FINAL_SUBMISSION.md
    └── k8s/                        # Namespace, ConfigMap, Deployments, Service, Ingress, HPA
```

## Known limitations

- **No API authentication or rate limiting.** Any client that can reach the API can
  submit support requests, trigger Gmail fetches, and read transcripts for
  conversations whose UUID it knows. Put the API behind an authenticated gateway or
  add application auth before exposing it publicly.
- **Web replies are pull-only.** There is no WebSocket or SSE stream; clients poll
  the transcript endpoint.
- **Gmail ingestion is trigger-based.** There is no deployed background poller or
  Gmail Pub/Sub push handler; the fetch endpoint (or the optional
  `run_gmail_poller`) drives ingestion.
- **Cross-channel identity is exact-match.** Customers are linked across channels
  when the same identifier type and value (for example the same email on web and
  Gmail) is seen. There is no fuzzy matching or merging of different identifiers,
  and each channel keeps its own conversation thread.
- **At-least-once processing.** The producer uses idempotence and `acks=all`, but
  consumers commit offsets after handling and there are no idempotency keys on
  outbound sends. A crash or retry can produce a duplicate reply.
- **Kafka and PostgreSQL in Compose are single-node development services.** They use
  ephemeral defaults, a single broker with replication factor 1, and local volumes.
  Use managed or properly configured clusters for production.
- **Kubernetes manifests are reference artifacts.** They are validated by parsing
  tests, not deployed by CI. They assume external PostgreSQL and Kafka, pre-built
  images tagged `latest`, an nginx ingress controller with cert-manager, and an
  external metrics adapter for the Kafka lag HPA metric. Gmail credential files must
  be mounted separately if Gmail is used.
- **Live provider behavior is not exercised in CI.** OpenRouter model availability,
  embeddings, Twilio delivery, and Gmail API behavior depend on your accounts and are
  mocked in tests.
- **Confidence scores are heuristic.** The value stored in `agent_metrics` is derived
  from token usage, not from a calibrated evaluation.
- **WhatsApp media is not downloaded.** Media messages are tagged as images and keep
  the raw payload only.

## Documentation

- [`production/README.md`](production/README.md): deployment guide for Compose and
  Kubernetes, production checklist, and operational notes.
- [`production/HACKATHON_5_FINAL_SUBMISSION.md`](production/HACKATHON_5_FINAL_SUBMISSION.md):
  project write-up covering architecture, components, verification, and limitations.
- [`production/k8s/README.md`](production/k8s/README.md): Kubernetes manifest guide,
  image build steps, probes, scaling, and secret handling.
- [`LICENSE`](LICENSE): MIT license.

## License

MIT License. Copyright (c) 2026 Sohail Nawaz. See [`LICENSE`](LICENSE).
