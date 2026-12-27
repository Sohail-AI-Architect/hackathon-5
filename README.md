<div align="center">

# Customer Success Digital FTE

**A production-grade, 24/7 omnichannel AI customer-support backend for Web, Gmail, and WhatsApp — powered by FastAPI, PostgreSQL + pgvector, Apache Kafka, and OpenAI-compatible LLMs (Groq & OpenRouter).**

[![CI](https://github.com/Sohail-AI-Architect/hackathon-5/actions/workflows/ci.yml/badge.svg)](https://github.com/Sohail-AI-Architect/hackathon-5/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Production_API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL%20%2B%20pgvector-CRM%20%26%20RAG-4169E1?logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-Event%20Bus-231F20?logo=apachekafka&logoColor=white)](https://kafka.apache.org/)
[![Docker Compose](https://img.shields.io/badge/Docker%20Compose-Ready-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f)](LICENSE)

[Overview](#overview) · [Architecture](#architecture) · [Features](#core-capabilities) · [API Reference](#verified-api-reference) · [Quick Start](#quick-start) · [Quality & Security](#quality-testing--security)

</div>

---

## What to try

Start with a synthetic web ticket. Follow the API and storage path before configuring external messaging channels.

[Inspect CI runs](https://github.com/Sohail-AI-Architect/hackathon-5/actions)

## Overview

Customer Success Digital FTE is an event-driven AI support system that turns inbound customer messages into tracked CRM records, AI-assisted responses, and auditable support actions. It is built for teams that need reliable omnichannel intake, LLM-powered assistance, and a production-minded backend foundation.

| Business outcome | How this system delivers it |
|---|---|
| **Always-on omnichannel support** | Accepts Web, Gmail, and WhatsApp messages through FastAPI intake/webhook endpoints and normalizes them into a shared CRM model. |
| **Faster, smarter resolutions** | Runs a RAG-backed AI agent with tool calling (knowledge search, ticket create/update, customer context) using OpenAI-compatible LLM providers. |
| **Scalable, decoupled operations** | Uses Apache Kafka to separate intake, AI processing, and outbound delivery so workers can scale independently. |
| **Provider-agnostic AI integration** | Works with OpenAI-compatible APIs, including Groq and OpenRouter. Live smoke-tested with **Groq `openai/gpt-oss-20b`** (chat + tool calling). |

## Core Capabilities

| Domain | What it delivers | Tech / verification |
|---|---|---|
| **Omnichannel intake** | Web form, WhatsApp webhook (Twilio), Gmail fetch ingestion; normalized customers/conversations/messages. | FastAPI, Pydantic, SQLAlchemy async CRUD, PostgreSQL. |
| **AI support agent** | Context-aware replies, knowledge-base retrieval, ticket creation/status updates, conversation continuity. | OpenAI-compatible client, pgvector RAG, function/tool calling. |
| **Event-driven processing** | Durable async handoff between intake, agent worker, and outbound dispatcher. | Kafka topics (`messages.inbound`, `messages.outbound`, `tickets.events`, `agent.metrics`). |
| **CRM & audit data** | Customers, identifiers, conversations, messages, tickets, knowledge base, agent metrics. | PostgreSQL 16 + pgvector schema, SQLAlchemy models, idempotent seeds. |
| **Operational readiness** | Health/readiness probes, structured logs, Dockerized services, CI quality gates. | Docker Compose, GitHub Actions (3/3 green), pytest/ruff/hygiene checks. |
| **Security controls** | Webhook signature validation, host/CORS allowlists, sanitized errors, secret-safe config. | Twilio HMAC-SHA1 verification, env-driven settings, no committed credentials. |

## Architecture

### System Architecture

```mermaid
flowchart LR
    A["Customers<br/>Web, Gmail, WhatsApp"] --> B["FastAPI Intake<br/>Forms and Webhooks"]
    B --> C["Normalizer and CRM<br/>PostgreSQL + pgvector"]
    B --> D["Kafka Event Bus<br/>messages.inbound"]
    D --> E["AI Agent Worker<br/>RAG + Tool Calling"]
    E --> F["Knowledge and CRM Data<br/>PostgreSQL + pgvector"]
    E --> G["Kafka Event Bus<br/>messages.outbound"]
    G --> H["Channel Dispatcher<br/>WhatsApp, Gmail, Web"]
    H --> I["Customer Reply<br/>Delivered or Polled"]
```

### End-to-End Request Lifecycle

```mermaid
sequenceDiagram
    participant C as "Customer"
    participant API as "FastAPI"
    participant DB as "PostgreSQL"
    participant K as "Kafka"
    participant W as "Agent Worker"
    participant L as "LLM Provider"

    C->>API: "Send support message"
    API->>DB: "Normalize and store customer, conversation, message"
    API->>K: "Publish messages.inbound"
    K->>W: "Deliver inbound event"
    W->>DB: "Load context and knowledge"
    W->>L: "Generate response with tool calling"
    L-->>W: "Tool call: create_support_ticket"
    W->>DB: "Persist ticket, reply, and metrics"
    W->>K: "Publish messages.outbound"
    K-->>C: "Dispatcher delivers or web transcript is polled"
```

## Verified API Reference

| Method | Endpoint | Auth / Security | Purpose |
|---|---|---|---|
| `GET` | `/health` | Host allowlist; no secrets in response | Liveness/health status with safe DB check (returns degraded/unhealthy as 503). |
| `GET` | `/api/v1/ready` | Host allowlist | Readiness probe for runtime dependencies (DB connectivity). |
| `POST` | `/api/v1/channels/support` | CORS + host allowlist; validated JSON payload | Accept web support requests and enqueue processing. |
| `GET` | `/api/v1/channels/support/form` | Host allowlist | Lightweight HTML demo form for local/manual intake testing. |
| `GET` | `/api/v1/channels/webhooks/whatsapp` | Host allowlist | WhatsApp webhook verification/handshake endpoint (challenge response). |
| `POST` | `/api/v1/channels/webhooks/whatsapp` | **Twilio HMAC-SHA1 signature verification** (`X-Twilio-Signature`) | Receive inbound WhatsApp messages securely. |
| `POST` | `/api/v1/channels/webhooks/gmail/fetch` | Host allowlist; server-side Gmail config | Trigger Gmail inbox fetch/normalization (on-demand ingestion). |
| `GET` | `/api/v1/conversations/{id}/messages` | Host allowlist; UUID validation; paginated (`skip`, `limit`) | Retrieve conversation transcript/messages in chronological order. |

> API docs are available at `/docs` and `/redoc` when `DEBUG=true`.

<details>
<summary>Blank configuration checklist</summary>

Copy only the settings you need into local environment files. Keep credentials outside Git.

| Template | Variable | Local value |
| --- | --- | --- |
| [.env.example](.env.example) | `DATABASE_URL` | |
| [.env.example](.env.example) | `OPENROUTER_API_KEY` | |
| [.env.example](.env.example) | `OPENROUTER_BASE_URL` | |
| [.env.example](.env.example) | `OPENROUTER_HTTP_REFERER` | |
| [.env.example](.env.example) | `OPENROUTER_X_TITLE` | |
| [.env.example](.env.example) | `LLM_MODEL` | |
| [.env.example](.env.example) | `EMBEDDING_MODEL` | |
| [.env.example](.env.example) | `KAFKA_BOOTSTRAP_SERVERS` | |
| [.env.example](.env.example) | `KAFKA_GROUP_ID` | |
| [.env.example](.env.example) | `APP_NAME` | |
| [.env.example](.env.example) | `APP_ENV` | |
| [.env.example](.env.example) | `DEBUG` | |
| [.env.example](.env.example) | `LOG_LEVEL` | |
| [.env.example](.env.example) | `CORS_ORIGINS` | |
| [.env.example](.env.example) | `ALLOWED_HOSTS` | |
| [.env.example](.env.example) | `TWILIO_ACCOUNT_SID` | |
| [.env.example](.env.example) | `TWILIO_AUTH_TOKEN` | |
| [.env.example](.env.example) | `TWILIO_WHATSAPP_NUMBER` | |
| [.env.example](.env.example) | `DEFAULT_SENDER_EMAIL` | |
| [.env.example](.env.example) | `GMAIL_CREDENTIALS_FILE` | |
| [.env.example](.env.example) | `GMAIL_TOKEN_FILE` | |

</details>

## Quick Start

### 1. Clone and configure environment

```bash
git clone https://github.com/Sohail-AI-Architect/hackathon-5.git
cd hackathon-5
cp .env.example .env
```

### 2. Configure an LLM provider (placeholders only)

Set values in `.env` (never commit real credentials):

| Provider | `OPENROUTER_BASE_URL` | `OPENROUTER_API_KEY` | `LLM_MODEL` (example) |
|---|---|---|---|
| **OpenRouter** | `https://openrouter.ai/api/v1` | `your-openrouter-api-key` | `openrouter/auto` |
| **Groq (OpenAI-compatible)** | `https://api.groq.com/openai/v1` | `your-groq-api-key` | `openai/gpt-oss-20b` |

> The service uses an OpenAI-compatible client. Any compatible provider can be configured via base URL + API key + model.

### 3. Start the full stack

```bash
docker compose up --build
```

Services started by Compose: PostgreSQL (pgvector), Kafka (KRaft), API, agent worker, and channel dispatcher.

### 4. Verify and test

```bash
# Health
curl http://localhost:8000/health

# Readiness
curl http://localhost:8000/api/v1/ready

# Web intake (sample)
curl -X POST http://localhost:8000/api/v1/channels/support \
  -H "Content-Type: application/json" \
  -d '{"name":"Jane Doe","email":"jane@example.com","subject":"Billing issue","message":"I was charged twice this month."}'
```

Then open `http://localhost:8000/docs` (when `DEBUG=true`) or poll `GET /api/v1/conversations/{id}/messages`.

## Quality, Testing & Security

| Proof area | Verified result |
|---|---|
| **CI pipeline (GitHub Actions)** | **3/3 green** jobs: `Repository hygiene`, `Static & packaging checks`, `Backend tests (pgvector)`. |
| **Automated tests** | `pytest`: **70 passed, 8 skipped** locally (pgvector integration tests gated by `TEST_DATABASE_URL`); **8 live pgvector integration tests run in CI**. |
| **Code quality** | `ruff check .` **All checks passed**; `python -m compileall` passes for app/scripts/tests entrypoints. |
| **Repository hygiene** | `python scripts/ci_hygiene.py` **PASS (90 text files checked)** — UTF-8 (no BOM), LF, final newline, no trailing whitespace, no conflict markers, secret-pattern scan. |
| **Security controls** | Twilio `X-Twilio-Signature` HMAC-SHA1 verification, env-driven CORS/allowed hosts, sanitized 503 health responses, no pickle token loading for Gmail, no committed secrets. |
| **Live LLM smoke test** | Verified with **Groq `openai/gpt-oss-20b`** (real chat response + tool calling) using local `.env` only (not committed). |

## Project Structure

```text
.
├── app/
│   ├── agent/                  # LLM agent, tools, worker
│   ├── api/v1/endpoints/       # Health, channels, conversations APIs
│   ├── channels/                # Web/Gmail/WhatsApp intake + dispatch + security
│   ├── core/                   # Config, DB, logging
│   ├── crud/                   # Async CRUD layer
│   ├── events/                 # Kafka producer/consumer/topics
│   ├── intelligence/           # Embeddings / KB initialization
│   └── models/                 # SQLAlchemy models (8 tables)
├── scripts/                    # Hygiene and schema apply scripts
├── tests/                      # Unit + pgvector integration tests
├── production/                 # Dockerfiles, K8s manifests, deployment docs
├── .github/workflows/ci.yml    # 3-job CI pipeline
├── docker-compose.yml          # Local full-stack deployment
├── schema.sql                  # PostgreSQL + pgvector schema
├── .env.example                # Placeholder-only environment template
└── README.md
```

## Current Scope & Roadmap (Transparent)

**Current scope (implemented):** multi-channel intake (Web/Gmail/WhatsApp), normalized CRM persistence, Kafka-based async processing, RAG/tool-calling agent, conversation transcript API, Docker Compose stack, CI quality gates.

**Roadmap (next production hardening steps):**
- Add authentication/authorization and tenant isolation for API consumers.
- Add dead-letter/retry strategy and idempotency keys for end-to-end exactly-once semantics.
- Add observability dashboards (metrics/tracing) and SLO alerts.
- Add provider fallback/routing policy and cost/latency telemetry per model.

## License & Author

- **License:** MIT — see [LICENSE](LICENSE)
- **Author:** Sohail Nawaz ([Sohail-AI-Architect](https://github.com/Sohail-AI-Architect))

---

<div align="center">
Built for real-world customer operations: <strong>reliable intake</strong> · <strong>AI-assisted resolution</strong> · <strong>production-minded engineering</strong>
</div>
