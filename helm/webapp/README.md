# bom6csHW Helm chart

Deploys the whole application into the release namespace:

- `python-backend` Deployment, ClusterIP Service and `python-hpa` HPA
- `nginx-frontend` Deployment, NodePort Service and `nginx-config` ConfigMap
- `python-load-generator` Deployment and `load-generator-config` ConfigMap

## Install / upgrade

```bash
./deploy.sh
```

or directly:

```bash
helm upgrade --install webapp ./helm/webapp --namespace bom6cs --create-namespace
```

## Uninstall

```bash
helm uninstall webapp -n bom6cs
```

## Values

| Value | Default |
|---|---|
| `python.image.repository` / `python.image.tag` | `zalan0418/python-homework` / `1.0` |
| `python.replicas` | `2` |
| `python.service.port` | `18437` |
| `python.resources` | requests 100m / 128Mi, limits 500m / 256Mi |
| `hpa.minReplicas` / `hpa.maxReplicas` | `2` / `5` |
| `hpa.targetCPUUtilizationPercentage` | `50` |
| `nginx.image` | `nginx:1.27` |
| `nginx.replicas` | `1` |
| `nginx.service.nodePort` | `31743` |
| `nginx.resources` | requests 50m / 64Mi, limits 250m / 128Mi |
| `loadGenerator.replicas` | `1` |
| `loadGenerator.resources` | requests 50m / 64Mi, limits 200m / 128Mi |
| `loadGenerator.config.requestInterval` | `1` |
| `loadGenerator.config.computeDuration` | `5` |
| `loadGenerator.config.concurrentRequests` | `3` |

The Nginx and load-generator Deployments carry a checksum of their ConfigMap, so a
changed ConfigMap restarts their Pods on `helm upgrade`.
