# Kubernetes Deployment Guide

This directory contains all Kubernetes manifests for deploying the Customer Success Digital FTE.

## Prerequisites

- Kubernetes cluster (1.24+)
- kubectl configured with cluster access
- PostgreSQL database (external or in-cluster)
- Kafka cluster (external or in-cluster)
- Container images built and pushed to registry

## Directory Structure

```
k8s/
├── namespace.yaml          # Dedicated namespace
├── configmap.yaml          # Application configuration
├── secrets.yaml            # Sensitive configuration (edit before applying)
├── deployment-api.yaml     # FastAPI deployment
├── deployment-worker.yaml  # Message processor worker deployment
├── service.yaml            # API service (ClusterIP)
├── ingress.yaml            # Ingress for external access (optional)
├── hpa.yaml                # Horizontal Pod Autoscalers
└── README.md               # This file
```

## Deployment Steps

### 1. Update Configuration Files

Before applying, update placeholders in:

- **secrets.yaml**: Replace all `xxx` values with actual secrets
- **ingress.yaml**: Replace `api.yourdomain.com` with your actual domain

### 2. Build and Push Docker Images

```bash
# Build API image
docker build -f Dockerfile.api -t yourregistry/customer-success-fte-api:latest .

# Build Worker image
docker build -f Dockerfile.worker -t yourregistry/customer-success-fte-worker:latest .

# Push to registry
docker push yourregistry/customer-success-fte-api:latest
docker push yourregistry/customer-success-fte-worker:latest
```

### 3. Apply Kubernetes Manifests

Apply in order:

```bash
# Create namespace
kubectl apply -f namespace.yaml

# Create ConfigMap and Secrets
kubectl apply -f configmap.yaml
kubectl apply -f secrets.yaml

# Deploy applications
kubectl apply -f deployment-api.yaml
kubectl apply -f deployment-worker.yaml

# Create service
kubectl apply -f service.yaml

# Optional: Setup ingress
kubectl apply -f ingress.yaml

# Setup autoscaling
kubectl apply -f hpa.yaml
```

### 4. Verify Deployment

```bash
# Check pods
kubectl get pods -n customer-success-fte

# Check deployments
kubectl get deployments -n customer-success-fte

# Check services
kubectl get services -n customer-success-fte

# Check HPA status
kubectl get hpa -n customer-success-fte

# View logs
kubectl logs -f deployment/customer-success-api -n customer-success-fte
kubectl logs -f deployment/customer-success-worker -n customer-success-fte
```

### 5. Initialize Database Schema

Run database migrations:

```bash
# Exec into a pod and run schema.sql
kubectl exec -it deploy/customer-success-api -n customer-success-fte -- \
  psql $DATABASE_URL -f /app/schema.sql
```

### 6. Seed Knowledge Base

```bash
kubectl exec -it deploy/customer-success-api -n customer-success-fte -- \
  python -m app.intelligence.kb_initializer
```

## Production Considerations

1. **Secrets Management**: Use sealed secrets or external secret manager (AWS Secrets Manager, Vault)
2. **Database**: Use managed PostgreSQL (RDS, CloudSQL) with connection pooling (PgBouncer)
3. **Kafka**: Ensure Kafka cluster is accessible from Kubernetes
4. **Ingress**: Configure proper TLS certificates and hostnames
5. **Resource Limits**: Adjust CPU/memory based on load testing
6. **Monitoring**: Set up Prometheus metrics scraping and Grafana dashboards
7. **Logging**: Configure centralized logging (EFK stack)

## Scaling

The application uses Horizontal Pod Autoscalers:

- **API**: Scales 2-10 pods based on CPU (70%) and Memory (80%)
- **Worker**: Scales 2-20 pods based on CPU (80%) and Kafka consumer lag (1000 messages)

Adjust thresholds in `hpa.yaml` as needed.

## Troubleshooting

### Pods not starting
```bash
kubectl describe pod <pod-name> -n customer-success-fte
kubectl logs <pod-name> -n customer-success-fte
```

### Secrets missing
```bash
kubectl get secrets -n customer-success-fte
kubectl describe secret customer-success-secrets -n customer-success-fte
```

### Ingress not working
```bash
kubectl describe ingress customer-success-ingress -n customer-success-fte
```

## Cleanup

```bash
kubectl delete -f .
kubectl delete namespace customer-success-fte
```
