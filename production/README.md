# Deployment Guide

This directory contains container and Kubernetes assets for the Customer Success
Digital FTE. For architecture, API details, configuration variables, and local
development, see the [root README](../README.md). For Kubernetes specifics, see the
[Kubernetes guide](k8s/README.md).

## Contents

| Path | Purpose |
|---|---|
| `Dockerfile.api` | API image, runs `uvicorn main:app --host 0.0.0.0 --port 8000` as non-root `appuser` |
| `Dockerfile.worker` | Worker image, runs `python -m app.agent.worker` as `appuser` |
| `Dockerfile.dispatcher` | Dispatcher image, runs `python -m app.channels.dispatcher` as `appuser` |
| `requirements.txt` | Compatibility shim that includes `../requirements.txt`; the root file is the single source of truth |
| `k8s/` | Namespace, ConfigMap, example Secret, three Deployments, Service, Ingress, and HPAs |
| `HACKATHON_5_FINAL_SUBMISSION.md` | Project write-up: components, verification, and limitations |

## Deployment options

- **Docker Compose** (repository root `docker-compose.yml`): runs PostgreSQL with
  pgvector, a single-node Kafka broker in KRaft mode, the API, the worker, and the
  dispatcher. Intended for local use and demos.
- **Kubernetes** (`production/k8s/`): runs the API, worker, and dispatcher
  Deployments against PostgreSQL and Kafka that you provide. Manifests are reference
  artifacts validated by parsing tests, not by a live cluster in CI.

## Docker Compose

```bash
cp .env.example .env
# Set OPENROUTER_API_KEY and, preferably, POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB.
docker compose up --build -d
docker compose ps
curl http://localhost:8000/api/v1/health
```

On first start, PostgreSQL applies `schema.sql` through
`/docker-entrypoint-initdb.d/001-schema.sql`. The init hook only runs on an empty
database volume. Apply the schema again or recover an existing volume with:

```bash
docker compose exec api python scripts/apply_schema.py
```

Seed sample knowledge-base entries (requires a working embedding model through
OpenRouter):

```bash
docker compose exec api python -m app.intelligence.kb_initializer
```

Useful operations:

```bash
docker compose logs -f api worker dispatcher
docker compose exec postgres psql -U "${POSTGRES_USER:-customer_success}" -d "${POSTGRES_DB:-customer_success_crm}"
docker compose down          # stop, keep the database volume
docker compose down -v       # stop and delete the database volume
```

Notes about the Compose stack:

- Kafka uses `apache/kafka:3.9.0` in KRaft mode with a single broker and replication
  factor 1; internal services connect to `kafka:29092` and the host connects to
  `localhost:9092`. There is no ZooKeeper service.
- The API is reachable on `http://localhost:8000`; PostgreSQL is published on
  `localhost:5432`.
- `ALLOWED_HOSTS` defaults to `localhost,127.0.0.1,api,testserver`. Add your
  hostnames when serving the API through a domain or reverse proxy, or requests will
  receive HTTP 400 from `TrustedHostMiddleware`.
- The `api` health check calls `/api/v1/ready` from inside the container.
- Channel credentials for Twilio and Gmail are optional and passed through from the
  environment; leave them empty if you only use the web channel.
- Gmail OAuth token and credential files are not mounted by Compose. Mount them as a
  volume or copy them into a secret mount and update `GMAIL_CREDENTIALS_FILE` and
  `GMAIL_TOKEN_FILE` if you enable Gmail.

## Building images manually

Run these commands from the repository root:

```bash
docker build -f production/Dockerfile.api -t customer-success-fte-api:latest .
docker build -f production/Dockerfile.worker -t customer-success-fte-worker:latest .
docker build -f production/Dockerfile.dispatcher -t customer-success-fte-dispatcher:latest .
```

Each image uses a two-stage build, installs the root `requirements.txt` into
`/opt/venv`, copies the repository into `/app`, and runs as the non-root `appuser`.
The manifests in `production/k8s/` reference these image names with the `latest`
tag; push them to your registry and update the Deployment `image` fields (or pin
digests) before production use.

## Kubernetes

See [`k8s/README.md`](k8s/README.md) for the full walkthrough. Short version:

```bash
kubectl apply -f production/k8s/namespace.yaml
kubectl apply -f production/k8s/configmap.yaml
# Create customer-success-secrets directly in the cluster; never commit it.
kubectl create secret generic customer-success-secrets \
  -n customer-success-fte \
  --from-literal=DATABASE_URL='postgresql+asyncpg://USER:PASSWORD@HOST:5432/DB' \
  --from-literal=OPENROUTER_API_KEY='your-openrouter-api-key'
kubectl apply -f production/k8s/deployment-api.yaml \
  -f production/k8s/deployment-worker.yaml \
  -f production/k8s/deployment-dispatcher.yaml \
  -f production/k8s/service.yaml
# Apply ingress.yaml and hpa.yaml once hostnames, TLS, and cluster add-ons are ready.
```

The manifests do not deploy PostgreSQL, Kafka, or the nginx ingress controller. They
expect those to exist and to be reachable from the cluster. `production/k8s/secrets.yaml`
is intentionally not tracked; `secrets.example.yaml` documents the expected keys with
placeholders only.

## Production checklist

1. **Rotate credentials.** Change the OpenRouter key, database password, Twilio
   auth token, and any other secrets used during development. Use the same values
   only through a secret manager or cluster Secret, never in git.
2. **Disable debug mode.** Set `APP_ENV=production` and `DEBUG=false` so `/docs` and
   `/redoc` are off and the API does not attempt `init_models()` at startup.
3. **Apply the schema explicitly.** Run `python scripts/apply_schema.py` (from the
   API container or a release job) before rolling out new versions. `schema.sql` is
   the canonical database definition and seeds the `web`, `gmail`, and `whatsapp`
   channel configs idempotently.
4. **Use managed PostgreSQL with pgvector.** Confirm the `vector` extension is
   available and sized for 1536-dimension embeddings. The schema creates an IVFFLAT
   cosine index; tune lists/ivfflat probes for your data volume.
5. **Use a durable Kafka cluster.** The Compose broker is for development only.
   Configure replication, retention, and authentication for Kafka in production.
6. **Restrict HTTP exposure.** Set `ALLOWED_HOSTS` and `CORS_ORIGINS` to your real
   domains, terminate TLS at the ingress, and place authentication/rate limiting in
   front of the API. The application itself currently has no user authentication,
   including on the Gmail fetch endpoint and conversation transcripts.
7. **Configure channel credentials.** Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
   and `TWILIO_WHATSAPP_NUMBER` for WhatsApp, and provide Gmail OAuth files through a
   mounted secret plus `GMAIL_CREDENTIALS_FILE`, `GMAIL_TOKEN_FILE`, and
   `DEFAULT_SENDER_EMAIL` for Gmail. Point the Twilio webhook at
   `https://<api-host>/api/v1/channels/webhooks/whatsapp` and schedule
   `POST /api/v1/channels/webhooks/gmail/fetch` if you use Gmail.
8. **Monitor health and logs.** Wire `/api/v1/health` (liveness) and `/api/v1/ready`
   (readiness) into your probes. Both query the database; unexpected error details
   are logged but not returned. Logs are JSON when `APP_ENV=production`.
9. **Seed or import knowledge base content.** Either run
   `python -m app.intelligence.kb_initializer` or import your own articles with
   1536-dimension embeddings. Search falls back to text matching when an embedding
   call fails, which is less accurate.
10. **Plan capacity and failure handling.** Workers and dispatchers are stateless
    and can scale horizontally within their consumer groups. Delivery is
    at-least-once: duplicate replies are possible after retries or crashes, and
    there is no dead-letter queue or outbound idempotency key yet.

## Operational limitations

- Web clients poll `GET /api/v1/conversations/{id}/messages`; there is no WebSocket
  or SSE push.
- Gmail ingestion happens only when the fetch endpoint or an external scheduler
  invokes it. No background poller or Pub/Sub push handler is deployed by default.
- Cross-channel customer linking matches the same identifier type and value (for
  example an email address seen on web and Gmail). It does not merge different
  identifiers.
- The Kubernetes worker HPA includes an external `kafka_consumer_lag` metric. Without
  an external metrics adapter (for example KEDA or a Prometheus adapter), only the
  CPU metric is usable.
- Kubernetes manifests mount no Gmail credential volume; add one if Gmail is enabled.
- CI validates lint, tests, schema application against pgvector, Compose
  configuration, and image builds, but does not run live provider calls, Kubernetes
  deployments, or load tests.

## Related documents

- [Root README](../README.md)
- [Kubernetes guide](k8s/README.md)
- [Final submission write-up](HACKATHON_5_FINAL_SUBMISSION.md)
- [License](../LICENSE)
