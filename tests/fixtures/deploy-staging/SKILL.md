---
name: deploy-staging
description: Deploy the application to the staging environment using kustomize overlays
---

## Prerequisites

- CI must be green on main branch
- Docker registry credentials must be configured

## Steps

1. Verify CI: `gh run list --branch main --json status`
2. Build container: `docker build --target production -t app:$(git rev-parse --short HEAD)`
3. Push to registry: `docker push registry.internal/app:$(git rev-parse --short HEAD)`
4. Deploy: `kubectl apply -k overlays/staging --server-side`
5. Wait: `kubectl rollout status deployment/app --timeout=300s`
6. Health check: `curl -sf https://staging.example.com/health`

## Troubleshooting

- Auth expired: `gcloud auth login --update-adc`
- Image pull error: verify registry credentials with `docker login`
- Rollback: `kubectl rollout undo deployment/app`
