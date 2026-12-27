# Resource planning

beskar7 publishes no sizing benchmarks, so this page gives no host-count thresholds. Start from a shipped setting, watch the pod, and adjust.

## What drives the load

- **Reconciling `PhysicalHost`s.** Each reconcile connects to the BMC and makes three Redfish reads: the system, its power state and its network addresses. A healthy host is resynced every 5 minutes. BMC latency dominates, not CPU. Every Redfish call has a 30-second timeout.
- **Unreachable BMCs.** An unresponsive BMC holds a reconcile worker for the whole timeout. With the default of one worker per controller, a few of them delay healthy hosts.
- **The informer cache.** The manager caches what it watches, Secrets and ConfigMaps included, so memory grows with the objects in the watched namespaces. `--watch-namespaces` (Helm: `watchNamespaces`) limits the cache.

## Shipped resource settings

| Source | Replicas | CPU request / limit | Memory request / limit | Ephemeral storage request / limit |
|---|---|---|---|---|
| Helm chart default (`controllerManager.resources`) | 1 | 10m / 500m | 64Mi / 128Mi | not set |
| kustomize base, release manifest, `clusterctl` | 1 | 200m / 1000m | 256Mi / 1Gi | 100Mi / 2Gi |
| `config/overlays/small` | 2 | 100m / 500m | 128Mi / 512Mi | 50Mi / 1Gi |
| `config/overlays/large` | 3 | 200m / 1000m | 256Mi / 1Gi | 100Mi / 2Gi |
| `config/overlays/extra-large` | 5 | 500m / 2000m | 512Mi / 2Gi | 200Mi / 4Gi |

The chart default is much smaller than the kustomize base. If the pod is throttled or `OOMKilled`, raise the limits:

```yaml
controllerManager:
  resources:
    limits:
      cpu: 1000m
      memory: 1Gi
    requests:
      cpu: 200m
      memory: 256Mi
```

```bash
kubectl top pod -l control-plane=controller-manager -n capb7-system
kubectl describe pod -l control-plane=controller-manager -n capb7-system | grep -A5 'Last State'
```

The kustomize base also mounts a 100Mi `emptyDir` at `/tmp`, sets `priorityClassName: system-cluster-critical` and sets `GOMAXPROCS` from the CPU limit. The chart does none of these. The image is distroless, so there is no shell to `kubectl exec` into. On a kustomize install, ephemeral-storage pressure shows as an evicted pod.

## Performance tuning

These are manager flags, with defaults from `cmd/manager/main.go`. The chart has values for `watchNamespaces`, `bmcProxy`, `callback.trustedProxies`, `cleaning.imageURL`, `cleaning.timeout`, `nodeProviderID.enabled` and `hostPools.enabled`, and none for most of the flags below. `onboarding.maxConcurrent` renders `--max-concurrent-host-inspections`. Add those to the Deployment's `args` ([Deployment best practices](deployment-best-practices.md#performance-tuning)), or in a kustomize overlay.

```yaml
args:
- --leader-elect=true
- --leader-elect-lease-duration=15s   # default 15s
- --leader-elect-renew-deadline=10s   # default 10s
- --leader-elect-retry-period=2s      # default 2s
# How long a host may stay Inspecting before the machine fails with InspectionTimedOut.
- --inspection-timeout=10m            # default 10m
# How long a host may stay Deploying before the machine fails with DeploymentTimedOut.
- --deployment-timeout=20m            # default 20m
# Reconcile workers per controller.
- --max-concurrent-reconciles=4       # default 1
# From v0.17.0; an older manager exits on this unknown flag. Chart: onboarding.maxConcurrent.
- --max-concurrent-host-inspections=5 # default 5: onboarding runs at once; 0 = no cap
# Scope the informer cache. Empty (default) watches all namespaces.
# --namespace=<ns> is the single-namespace form, exclusive with --watch-namespaces.
- --watch-namespaces=tenant-a,tenant-b
```

From v0.17.0, `--max-concurrent-host-inspections` caps the onboarding runs in progress at once, so registering many hosts together does not boot them all into the inspector together (see [Onboarding cap](physicalhost.md#onboarding-cap)).

`--max-concurrent-reconciles` sets the worker count of the `Beskar7Machine`, `Beskar7Cluster`, `PhysicalHost`, `PhysicalHostPool` (with `--enable-host-pools`) and Node providerID controllers. There is no `--reconciliation-interval` flag; the requeue intervals are fixed.

One worker is enough for a small fleet. Raise it when unreachable BMCs, each burning a 30-second timeout, block reconciles for healthy hosts. It does not add BMC load: controller-runtime never reconciles one object concurrently, so each worker talks to a different BMC.

## Replicas

Run more than one replica for availability, not throughput. Leader election is on and only the leader reconciles. Every replica serves the webhook and the host callbacks. The `extra-large` overlay sets the leader-election timings to 20s, 15s and 3s.

```yaml
controllerManager:
  replicas: 3
```

## Probes

The chart and the kustomize manifest probe `/healthz` and `/readyz` on port 8081.

| Probe | Path | `initialDelaySeconds` | `periodSeconds` | `failureThreshold` |
|---|---|---|---|---|
| Liveness | `/healthz` | 15 | 20 | 3 (Kubernetes default in the chart) |
| Readiness | `/readyz` | 5 | 10 | 3 (Kubernetes default in the chart) |

The chart takes these from the `livenessProbe` and `readinessProbe` values and sets no `timeoutSeconds`, so Kubernetes' 1 second applies. The kustomize base sets `timeoutSeconds: 5`.

## Monitoring

CPU and memory come from the kubelet (cAdvisor), for example `rate(container_cpu_usage_seconds_total{container="manager"}[5m])` and `container_memory_working_set_bytes{container="manager"}`. beskar7's own metrics are in [Metrics](metrics.md).
