# Customer Success Digital FTE - Hackathon 5 Submission

## Project information

| Field | Value |
|---|---|
| Project | Customer Success Digital FTE (Full-Time Employee) |
| Author | Sohail Nawaz |
| Repository | [Sohail-AI-Architect/hackathon-5](https://github.com/Sohail-AI-Architect/hackathon-5) |
| Last updated | December 2026 |
| License | MIT, Copyright (c) 2026 Sohail Nawaz |

## Overview

Customer Success Digital FTE is an event-driven customer support assistant. It
accepts inbound messages from a web form, Gmail, and WhatsApp; stores customers,
conversations, messages, tickets, and metrics in PostgreSQL with pgvector; processes
messages through an OpenAI-compatible function-calling agent via OpenRouter; and
delivers replies through the originating channel.

The repository is a working reference implementation with automated unit tests, a
PostgreSQL/pgvector integration suite, a CI workflow, and deployment assets for
Docker Compose and Kubernetes. It is not a hosted service, and several
production-hardening items remain outstanding; those are listed explicitly under
[Limitations](#limitations) rather than claimed as complete.

## Architecture

```text
Customer
   |
   +--> Web form  --> POST /api/v1/channels/support ------------------+
   +--> Gmail     --> POST /api/v1/channels/webhooks/gmail/fetch ----+--> FastAPI
   +--> WhatsApp  --> POST /api/v1/channels/webhooks/whatsapp -------+
                                                                         |
                                                                         v
                                                                 Normalizer
                                                       (PostgreSQL + messages.inbound)
                                                                         |
                                                                         v
                                                                   Kafka (KRaft)
                                                                         |
                                                                         v
                                                       Agent worker (consumer group)
                                                        |-- loads history from PostgreSQL
                                                        |-- OpenRouter chat + 4 tools
                                                        |-- persists reply + metrics
                                                        +--> messages.outbound
                                                                         |
                                                                         v
                                                          Outbound dispatcher
                                                        |-- WhatsApp via Twilio API
                                                        |-- Gmail via Gmail API
                                                        +-- Web: reply already stored;
                                                            client polls transcript API
```

Kafka topics: `messages.inbound`, `messages.outbound`, `tickets.events`,
`agent.metrics`. Topic settings are defined in `app/events/topics.py`.

## Components

### Database and ORM

- `schema.sql` defines eight tables in dependency order: `customers`,
  `customer_identifiers`, `channel_configs`, `conversations`, `messages`, `tickets`,
  `knowledge_base`, and `agent_metrics`.
- Extensions and indexes: pgvector (`CREATE EXTENSION IF NOT EXISTS vector`), an
  IVFFLAT cosine index on `knowledge_base.embedding`, a partial unique index that
  allows one primary identifier per customer, and foreign keys with `ON DELETE`
  rules.
- A `updated_at` trigger function and an `active_conversations` view over
  conversations with status `active`.
- Idempotent seeds for the `web`, `gmail`, and `whatsapp` channel configs
  (`ON CONFLICT (channel_name) DO NOTHING`).
- SQLAlchemy 2.0 models live in `app/models/` on a shared `Base` and map all eight
  tables, including a custom pgvector `Vector` type with bind and result processors.
- `scripts/apply_schema.py` applies `schema.sql` with `asyncpg` and retries until
  PostgreSQL is ready. CI uses it against a `pgvector/pgvector:pg16` service.

### API

- `main.py` creates the FastAPI app with a lifespan handler that disposes the
  engine on shutdown and only calls `init_models()` when `DEBUG=true`.
- `TrustedHostMiddleware` enforces `ALLOWED_HOSTS`; `CORSMiddleware` enforces
  `CORS_ORIGINS` and does not combine wildcard origins with credentials.
- Unexpected exceptions are logged with context and returned as a generic 500 body.
- `GET /api/v1/health` checks the database, memory, and CPU and returns 200 when
  healthy or 503 when degraded/unhealthy, without exposing exception text.
  `GET /api/v1/ready` returns 200 or 503 based on database connectivity.
- `GET /api/v1/conversations/{conversation_id}/messages` returns a chronological
  transcript with `skip`/`limit` pagination, a 404 for unknown conversations, and
  422 validation for malformed UUIDs or limits outside 1-500.

### Channels

- **Web** (`app/channels/web.py`): JSON support form at
  `POST /api/v1/channels/support`, validated with Pydantic, persisted through the
  normalizer, and then enqueued. A self-contained demo form is served at
  `GET /api/v1/channels/support/form`.
- **WhatsApp** (`app/channels/whatsapp.py`, `app/channels/security.py`): Twilio
  webhook with HMAC-SHA1 `X-Twilio-Signature` verification over the request URL and
  sorted form parameters, constant-time comparison, HTTP 403 for invalid signatures,
  HTTP 503 when `TWILIO_AUTH_TOKEN` is missing, and HTTP 400 for missing required
  fields. `GET` echoes the `Challenge` query parameter for setup checks.
- **Gmail** (`app/channels/gmail.py`): OAuth2 installed-app flow with scopes
  `gmail.modify` and `gmail.send`; tokens are stored as JSON, never pickle. The
  `POST /api/v1/channels/webhooks/gmail/fetch` endpoint fetches unread inbox
  messages, parses plain-text or HTML bodies, stores them, and marks processed
  messages as read. An optional `run_gmail_poller` helper exists but is not started
  by default.
- **Outbound delivery**: `app/channels/dispatcher.py` consumes
  `messages.outbound` with group `<KAFKA_GROUP_ID>-dispatcher` and routes through
  `WhatsAppSender`, `GmailSender`, or `WebSender`. For web, the assistant reply is
  already persisted by the worker, so `WebSender` only logs availability and clients
  poll the transcript endpoint.

### Normalizer and persistence

`app/channels/normalizer.py` resolves or creates the customer by channel identifier,
links the same identifier type/value to an existing customer across channels,
reuses the customer's newest open conversation for the same channel (statuses
`active`, `pending`, or `escalated`), and stores the message. It commits the
database transaction before publishing to Kafka and rolls back on persistence
errors, so consumers never receive events for uncommitted rows.

### AI agent

`app/agent/agent.py` runs a function-calling loop against an OpenAI-compatible chat
completions endpoint:

- Loads prior conversation messages in chronological order (excluding the inbound
  message being processed) from a short-lived database session.
- Sends a system prompt, history, and the new user message with four tools defined
  in `app/agent/tools.py`.
- Executes tool calls, appends assistant tool-call and tool-result messages in the
  format expected by the OpenAI SDK, and iterates until a final answer or the
  iteration limit (default 5).
- Persists a metric row in `agent_metrics` (tokens, latency, tool calls, error
  count, heuristic confidence) and publishes a matching event to `agent.metrics` on
  a best-effort basis.

Tools:

| Tool | Behavior |
|---|---|
| `search_knowledge_base` | Embeds the query with `EMBEDDING_MODEL`; searches pgvector using cosine distance; returns title, category, content excerpt, tags, and similarity score. Falls back to case-insensitive text search if embedding fails |
| `get_customer_context` | Returns customer identifiers, recent conversations, and open tickets |
| `create_ticket` | Creates a ticket with priority, SLA deadline, and escalation details; sets the conversation to `escalated`; publishes `tickets.events` best-effort |
| `update_ticket` | Changes status or assignment, sets `resolved_at` when resolved, and optionally records resolution notes; publishes `tickets.events` best-effort |

`app/intelligence/kb_initializer.py` seeds five sample knowledge-base articles
using `EmbeddingService`; it requires working access to the configured embedding
model.

### Workers and configuration

- `python -m app.agent.worker` runs the worker (`<KAFKA_GROUP_ID>`), saves the
  assistant reply, moves an `active` conversation to `pending` without overriding
  `escalated`, and publishes `messages.outbound`.
- `python -m app.channels.dispatcher` runs the dispatcher with its own consumer
  group.
- `app/core/config.py` loads settings with pydantic-settings. `CORS_ORIGINS` and
  `ALLOWED_HOSTS` accept comma-separated values or JSON list strings; `LOG_LEVEL` is
  normalized to uppercase.
- `app/core/logging_config.py` configures structlog with keyword-style events and
  JSON output when `APP_ENV=production`; development uses a readable console format.
- `.env.example` contains placeholders only, including
  `OPENROUTER_API_KEY=your-openrouter-api-key`.

## Event and delivery semantics

- The producer uses `acks=all` and idempotence with aiokafka.
- Message keys are conversation UUIDs, so messages for one conversation land on the
  same partition and retain order within that partition.
- Consumers commit offsets after handling; processing is at-least-once. There are no
  outbound idempotency keys, so a retry or crash after sending but before commit can
  produce a duplicate reply.
- Kafka publication from channel intake happens after the database commit. In the
  `agent_metrics` and `tickets.events` paths, Kafka failures are logged and do not
  fail the request.
- Both the worker and dispatcher subscribe through the shared `KafkaConsumer`
  wrapper, which now subscribes inside `start()` so handlers registered after
  construction are included.

## Infrastructure

- `production/Dockerfile.api` builds the API image (`uvicorn main:app`), while
  `Dockerfile.worker` and `Dockerfile.dispatcher` run their modules through
  `python -m`. All three use two-stage builds and a non-root `appuser`.
- `docker-compose.yml` defines PostgreSQL 16 with pgvector (running `schema.sql` on
  first initialization), Apache Kafka 3.9 in KRaft mode (no ZooKeeper), and the API,
  worker, and dispatcher services with health checks and `depends_on` conditions.
- `production/k8s/` contains Namespace, ConfigMap, Secret example, Deployments for
  API, worker, and dispatcher, a ClusterIP Service, an Ingress, and HPAs. The
  manifests assume externally provided PostgreSQL and Kafka.
- `.github/workflows/ci.yml` runs three jobs on push and pull request to `main`:
  repository hygiene, backend tests against a pgvector service (applying
  `schema.sql` first), and static checks plus Compose validation and image builds.

## Verification

What is verified automatically:

- **Hygiene** (`scripts/ci_hygiene.py`): UTF-8 without BOM, LF endings, final
  newline, no trailing whitespace, no conflict markers, no forbidden credential
  files, and regex checks for common secret formats.
- **Unit tests** (`tests/`): config parsing and logging, eight-table ORM metadata
  and schema invariants, route registration, CORS and trusted-host behavior, health
  and readiness responses (including 503 handling without error leakage), web form
  intake, Twilio signature computation/verification and webhook responses, Gmail
  parsing helpers and fetch flow, agent success/tool-call/iteration-limit/error
  paths, worker and dispatcher handlers, Kafka wrapper lifecycle, Compose and
  Kubernetes manifest consistency, and CI workflow structure.
- **Integration tests** (`tests/test_integration_db.py`, gated on
  `TEST_DATABASE_URL`): schema seeds, normalizer persistence and message ordering,
  commit-before-publish behavior, cross-channel customer linking, the
  `active_conversations` view, ticket tool persistence with Kafka failures,
  pgvector knowledge search, agent metric persistence/statistics, and the partial
  unique primary-identifier constraint. CI runs these against a real PostgreSQL 16
  + pgvector service.
- **Static checks**: Ruff (`ruff check .`) and byte-compilation of application,
  script, and smoke-check sources.
- **Offline smoke check** (`verify_integration.py`): loads configuration, imports
  models and CRUD modules, verifies eight metadata tables, four Kafka topics, four
  agent tools, channel models and Twilio signature helper, and the documented
  FastAPI routes.
- **Packaging**: `docker compose config --quiet` validates the Compose file and CI
  builds the API, worker, and dispatcher images.

What is not verified automatically:

- Live calls to OpenRouter, Twilio, or the Gmail API.
- A deployed Kubernetes cluster or live Kubernetes manifests.
- Real browser OAuth completion for Gmail.
- Load, soak, or 24-hour stress tests.
- End-to-end delivery through real carrier or email providers.

## Hackathon capability mapping

The table maps the hackathon's capability areas to concrete repository artifacts. No
numeric self-score is claimed; judging is left to reviewers.

| Capability area | Where it is implemented | Evidence and caveats |
|---|---|---|
| Web support form | `app/channels/web.py`, `POST /api/v1/channels/support`, `GET /api/v1/channels/support/form` | Pydantic validation, persistence, Kafka enqueue, transcript polling endpoint; replies are pull-only |
| Multi-channel intake | `app/channels/web.py`, `gmail.py`, `whatsapp.py`, `normalizer.py` | Three channels share one normalizer and CRM; Gmail is fetch-triggered; exact-match cross-channel linking |
| Continuous operation | `app/agent/worker.py`, `app/channels/dispatcher.py`, `docker-compose.yml`, `production/k8s/` | Separate long-running worker and dispatcher processes, health/readiness probes, restart policies, HPAs; durability depends on the deployed Kafka/PostgreSQL |
| Agent intelligence | `app/agent/agent.py`, `app/agent/tools.py`, `app/intelligence/embeddings.py` | Four function-calling tools, pgvector RAG with text fallback, conversation history; confidence is a token-based heuristic |
| Autonomy and escalation | `app/agent/tools.py`, `app/crud/ticket.py` | Ticket creation, priority, SLA deadline, status updates, escalation with reason; no human handoff workflow or SLA notifications |
| Event-driven architecture | `app/events/`, Kafka topics, normalizer, worker, dispatcher | Durable log-based messaging with consumer groups; at-least-once delivery, no dead-letter queue |
| Data ownership | `schema.sql`, `app/models/`, `app/crud/` | Own PostgreSQL schema and async CRUD layer with migrations not yet automated |
| Observability | `app/core/logging_config.py`, `app/crud/agent_metric.py`, `agent_metrics` table | Structured logs, DB metrics, Kafka metrics events, health endpoints; no Prometheus metrics endpoint or tracing |
| Packaging and delivery | Dockerfiles, `docker-compose.yml`, `production/k8s/`, `.github/workflows/ci.yml` | CI validates tests, lint, Compose, and image builds; Kubernetes manifests parse-tested only |
| Documentation | `README.md`, `production/README.md`, `production/k8s/README.md`, this document | Documents verified routes, configuration, testing, and limitations |

## Limitations

- **No API authentication or rate limiting.** Conversation transcripts, intake
  endpoints, and the Gmail fetch trigger are reachable by anyone with network
  access and a valid `Host` header.
- **No real-time web delivery.** Web clients must poll the transcript endpoint; no
  WebSocket or SSE stream exists.
- **Gmail ingestion is manual or externally scheduled.** No Gmail push handler or
  persistent poller runs by default, and the fetch endpoint is unauthenticated.
- **Single-threaded identity linking.** Only an identical identifier type and value
  links a customer across channels; each channel has its own conversation thread.
- **At-least-once processing.** Duplicate replies are possible on retries, and there
  is no dead-letter topic or outbound idempotency handling.
- **Reference deployment assets.** Compose uses single-node PostgreSQL and Kafka.
  Kubernetes manifests do not include PostgreSQL, Kafka, ingress controllers, a
  Gmail credential volume, or a metrics adapter for the Kafka lag HPA metric.
- **Heuristic quality signal.** Agent confidence is derived from token usage and is
  not a calibrated correctness measure.
- **Provider dependency.** Responses, embeddings, and knowledge-base seeding depend
  on OpenRouter model availability and your account's access; an embedding failure
  reduces knowledge search to text matching.

## Future improvements

1. Add authentication and authorization (API keys or OIDC), rate limiting, and
   request IDs; protect the Gmail fetch trigger and transcript access.
2. Add SSE or WebSocket delivery for web conversations and browser-facing session
   tokens.
3. Add a scheduled Gmail ingestion job or Gmail Pub/Sub push handling, with
   credential mounting in Kubernetes.
4. Add outbound idempotency keys, dead-letter topics, and a retry policy to move
   closer to effectively-once delivery.
5. Introduce database migrations (for example Alembic) and automated backup and
   restore procedures.
6. Add Prometheus metrics, OpenTelemetry tracing, and dashboards for queue lag,
   latency, and ticket SLAs.
7. Add load, soak, and failure-injection tests, including a 24-hour endurance run.
8. Expand cross-channel identity resolution to normalized phone and email variants,
   with explicit customer merge controls.
9. Add an admin or agent console for conversations, tickets, knowledge-base
   authoring, and metrics.

## Deployment quick reference

- Local and demo stack: [root README](../README.md#quick-start-with-docker-compose)
- Deployment guide: [production/README.md](README.md)
- Kubernetes manifests: [production/k8s/README.md](k8s/README.md)

## Author and license

Written by Sohail Nawaz. Released under the MIT License; see [`LICENSE`](../LICENSE).
