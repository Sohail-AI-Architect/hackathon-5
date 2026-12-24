# Kubernetes Deployment Guide

This directory contains reference Kubernetes manifests for the API, agent worker,
and outbound dispatcher. PostgreSQL with pgvector and Kafka are expected to be
provisioned separately (managed services or your own cluster workloads); the
manifests here do not deploy them, and CI validates the YAML with parsing tests
rather than a live cluster.

For application overview, configuration, and local Docker Compose instructions, see
the [root README](../../README.md) and the [deployment guide](../README.md).

## Prerequisites

- Kubernetes 1.24 or newer with `kubectl` access
- An nginx ingress controller and, for automatic TLS, cert-manager with a
  `letsencrypt-prod` ClusterIssuer (or adjust `ingress.yaml` for your setup)
- A reachable PostgreSQL database with the `vector` extension
- A reachable Kafka cluster
- Container images for the API, worker, and dispatcher pushed to a registry (or
  loaded into Minikube)

## Files

```text
k8s/
├── namespace.yaml              # Namespace customer-success-fte
├── configmap.yaml              # Non-secret application configuration
├── secrets.example.yaml        # Example Secret keys with placeholders only (do not apply as-is)
├── deployment-api.yaml         # FastAPI Deployment (2 replicas, probes, port 8000)
├── deployment-worker.yaml      # Agent worker Deployment (2 replicas)
├── deployment-dispatcher.yaml  # Outbound dispatcher Deployment (2 replicas)
├── service.yaml                # ClusterIP Service for the API (port 80 -> 8000)
├── ingress.yaml                # nginx Ingress for api.yourdomain.com
├── hpa.yaml                    # HPAs for API, dispatcher, and worker
└── README.md                   # This file
```

`secrets.yaml` is intentionally absent and gitignored. Never commit real Secret
manifests; create the Secret directly in the cluster.

## Deployment steps

### 1. Build and push images

The Deployments reference `customer-success-fte-api:latest`,
`customer-success-fte-worker:latest`, and `customer-success-fte-dispatcher:latest`
with `imagePullPolicy: IfNotPresent`. For a local cluster such as Minikube, build
from the repository root and load the images:

```bash
docker build -f production/Dockerfile.api -t customer-success-fte-api:latest .
docker build -f production/Dockerfile.worker -t customer-success-fte-worker:latest .
docker build -f production/Dockerfile.dispatcher -t customer-success-fte-dispatcher:latest .

minikube image load customer-success-fte-api:latest
minikube image load customer-success-fte-worker:latest
minikube image load customer-success-fte-dispatcher:latest
```

For a remote cluster, tag and push the images to your registry, then update the
`image` fields in the three Deployment files (pinning a version or digest is
recommended over `latest`).

### 2. Configure and create the namespace and ConfigMap

Edit `configmap.yaml` first:

- Set `CORS_ORIGINS` to your web origin.
- Set `ALLOWED_HOSTS` to your API hostname plus `localhost`, `127.0.0.1`, and `api`.
  The probes target `/api/v1/ready` and `/api/v1/health` with `Host: localhost`, so
  removing `localhost` from `ALLOWED_HOSTS` makes probes fail.
- Set `OPENROUTER_HTTP_REFERER` to your site URL.
- Verify `KAFKA_BOOTSTRAP_SERVERS` points at your Kafka bootstrap endpoint.
- Update `GMAIL_CREDENTIALS_FILE` and `GMAIL_TOKEN_FILE` if you mount Gmail OAuth
  files at a different path.

```bash
kubectl apply -f production/k8s/namespace.yaml
kubectl apply -f production/k8s/configmap.yaml
```

Then update the placeholder hostname in `production/k8s/ingress.yaml` and the
certificate/TLS settings if they differ from `cert-manager.io/cluster-issuer:
letsencrypt-prod`.

### 3. Create the Secret

Create `customer-success-secrets` directly in the cluster. At minimum it needs
`DATABASE_URL` and `OPENROUTER_API_KEY`; Twilio and sender values are optional and
are referenced with `optional: true` in the Deployments.

```bash
kubectl create secret generic customer-success-secrets \
  -n customer-success-fte \
  --from-literal=DATABASE_URL='postgresql+asyncpg://USER:PASSWORD@HOST:5432/DB' \
  --from-literal=OPENROUTER_API_KEY='your-openrouter-api-key' \
  --from-literal=TWILIO_ACCOUNT_SID='your-twilio-account-sid' \
  --from-literal=TWILIO_AUTH_TOKEN='your-twilio-auth-token' \
  --from-literal=TWILIO_WHATSAPP_NUMBER='+14155238886' \
  --from-literal=DEFAULT_SENDER_EMAIL='support@example.com'
```

Omit Twilio or sender values you do not use. `secrets.example.yaml` shows the same
keys with placeholders for reference only.

Gmail additionally needs OAuth files inside the containers
(`/app/secrets/gmail_credentials.json` and `/app/secrets/gmail_token.json` by
default). The manifests do not mount these files; create a Secret or volume and add
the corresponding `volumeMounts` to the API and dispatcher Deployments if you enable
Gmail. The first token must be generated through the interactive OAuth flow on a
machine with a browser.

### 4. Apply the schema

Database initialization is explicit; `DEBUG=false` means the API does not create
tables at startup. Run the schema script from the repository or from the API
container after the Deployment is running:

```bash
# Option A: from the API pod (scripts/ and asyncpg are included in the image)
kubectl exec -n customer-success-fte deploy/customer-success-api -- \
  python scripts/apply_schema.py --retries 10 --delay 2

# Option B: from a machine with network access to the database
DATABASE_URL='postgresql+asyncpg://USER:PASSWORD@HOST:5432/DB' \
  python scripts/apply_schema.py
```

`schema.sql` is idempotent for the extension, table creation uses `IF NOT EXISTS`,
and it seeds the `web`, `gmail`, and `whatsapp` channel configs with
`ON CONFLICT DO NOTHING`.

Optionally seed the sample knowledge base (requires database access and a working
`OPENROUTER_API_KEY` / embedding model):

```bash
kubectl exec -n customer-success-fte deploy/customer-success-api -- \
  python -m app.intelligence.kb_initializer
```

### 5. Deploy the applications

```bash
kubectl apply -f production/k8s/deployment-api.yaml
kubectl apply -f production/k8s/deployment-worker.yaml
kubectl apply -f production/k8s/deployment-dispatcher.yaml
kubectl apply -f production/k8s/service.yaml

# Optional: external access and autoscaling
kubectl apply -f production/k8s/ingress.yaml
kubectl apply -f production/k8s/hpa.yaml
```

### 6. Verify

```bash
kubectl get pods -n customer-success-fte
kubectl get deployments,svc,ingress,hpa -n customer-success-fte
kubectl logs -f deployment/customer-success-api -n customer-success-fte
kubectl logs -f deployment/customer-success-worker -n customer-success-fte
kubectl logs -f deployment/customer-success-dispatcher -n customer-success-fte

# Local access without Ingress:
kubectl port-forward -n customer-success-fte svc/customer-success-api-service 8000:80

curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/ready
```

The API container listens on port 8000 and runs as the non-root `appuser`. The
worker and dispatcher containers have no network ports; they connect to PostgreSQL
and Kafka. Keep `replicas` at 2 or more for the worker and dispatcher if you want
rolling availability; each replica joins its service's consumer group.

## Scaling

HPAs in `hpa.yaml`:

| Deployment | Replicas | Metrics |
|---|---|---|
| `customer-success-api` | 2-10 | CPU 70%, memory 80% |
| `customer-success-dispatcher` | 2-10 | CPU 75% |
| `customer-success-worker` | 2-20 | CPU 80%, external metric `kafka_consumer_lag` for topic `messages.inbound` target 1000 |

The external Kafka lag metric requires an external metrics adapter (for example
KEDA or a Prometheus adapter exposing `kafka_consumer_lag`). Without one, the
worker HPA cannot use that metric and effectively scales on CPU; remove the
`External` metric if you do not run an adapter. Cluster nodes also need a metrics
server for CPU and memory HPA metrics.

Workers share the `<KAFKA_GROUP_ID>` consumer group and dispatchers share
`<KAFKA_GROUP_ID>-dispatcher`, so replicas split partitions. Conversation keys keep
messages for one conversation ordered on one partition, and processing remains
at-least-once.

## Production notes

- **Secrets**: use your platform's secret manager or sealed secrets; do not keep a
  `secrets.yaml` file in the repository. Restrict who can read the Secret and rotate
  credentials by updating it and restarting the Deployments.
- **Database and Kafka**: use managed or highly available services, configure
  backups, and confirm Kafka replication and retention. The Compose services are
  single-node development stand-ins.
- **Ingress and TLS**: `ingress.yaml` uses nginx with a cert-manager issuer and host
  `api.yourdomain.com`; replace it with your own hostname and certificate setup.
  When Twilio calls the WhatsApp webhook through the Ingress, make sure the URL and
  scheme seen by the API match what Twilio signs (set proxy forwarding headers
  appropriately) or signature verification will fail with 403.
- **Authentication**: the API has no user authentication. Restrict ingress access
  or add an authenticating gateway before exposing transcripts or the Gmail fetch
  endpoint publicly.
- **Observability**: logs render as JSON when `APP_ENV=production`. There is no
  Prometheus metrics endpoint, tracing, or dead-letter queue in this version.
- **Resource tuning**: requests and limits in the Deployments are starting points;
  adjust them after measuring real workloads.
- **Image freshness**: `imagePullPolicy: IfNotPresent` with `:latest` can leave old
  images on nodes. Prefer versioned tags or digests for production rollouts.

## Troubleshooting

- **Pods not starting**: `kubectl describe pod <pod> -n customer-success-fte` and
  `kubectl logs <pod> -n customer-success-fte`.
- **API probe failures**: confirm `localhost` is present in `ALLOWED_HOSTS` in the
  ConfigMap and that the database is reachable; `/api/v1/ready` returns 503 when
  the database query fails.
- **Pods stuck waiting on configuration**: confirm the `customer-success-config`
  ConfigMap and `customer-success-secrets` Secret exist in the namespace and contain
  the keys referenced by the Deployments.
- **Signature errors on WhatsApp**: confirm Twilio requests reach the API over the
  exact public URL that Twilio signs and that `TWILIO_AUTH_TOKEN` matches the Twilio
  account or sandbox.
- **HPA shows unknown metrics**: confirm the metrics server is installed and, for
  the worker's Kafka lag metric, that an external metrics adapter exposes
  `kafka_consumer_lag`.

## Cleanup

```bash
kubectl delete -f production/k8s/deployment-api.yaml \
  -f production/k8s/deployment-worker.yaml \
  -f production/k8s/deployment-dispatcher.yaml \
  -f production/k8s/service.yaml \
  -f production/k8s/ingress.yaml \
  -f production/k8s/hpa.yaml \
  -f production/k8s/configmap.yaml \
  --ignore-not-found

kubectl delete namespace customer-success-fte --ignore-not-found
```

Deleting the namespace also removes the Secret and any resources left in it.
External PostgreSQL and Kafka resources are not managed by these manifests.
