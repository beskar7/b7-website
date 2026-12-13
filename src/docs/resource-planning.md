# Resource Planning and Sizing Guide

> **Audience:** Operators

This page lists the resource settings beskar7 ships, what drives the manager's load, and the flags that tune it. beskar7 publishes no sizing benchmarks, so this page gives no host-count thresholds, memory formulas or CPU baselines. Start from a shipped setting, watch the pod, and adjust.

## What drives the load

- **Reconciling PhysicalHosts.** Each `PhysicalHost` reconcile connects to the BMC and makes three Redfish reads: the system, its power state and its network addresses. A healthy host is resynced every 5 minutes. The cost is dominated by BMC latency, not CPU. Every Redfish call has a 30-second timeout.
- **Unreachable BMCs.** A BMC that does not answer holds a reconcile worker for the timeout. With the default of one worker per controller, a few unreachable BMCs delay healthy hosts. See [Performance tuning](#performance-tuning).
- **The informer cache.** The manager caches the objects it watches, including Secrets and ConfigMaps. Memory grows with the number of objects in the watched namespaces. `--watch-namespaces` (Helm: `watchNamespaces`) limits the cache to the namespaces you list.
- **Callbacks, webhook and metrics.** The callback endpoint serves the hosts' inspection and provisioning requests, the webhook serves `Beskar7Cluster` admission, and metrics are scraped from `:8443`.

## Shipped resource settings

| Source | Replicas | CPU request / limit | Memory request / limit | Ephemeral storage request / limit |
|---|---|---|---|---|
| Helm chart default (`controllerManager.resources`) | 1 | 10m / 500m | 64Mi / 128Mi | not set |
| kustomize base, release manifest, `clusterctl` (`config/manager/manager.yaml`) | 1 | 200m / 1000m | 256Mi / 1Gi | 100Mi / 2Gi |
| `config/overlays/small` | 2 | 100m / 500m | 128Mi / 512Mi | 50Mi / 1Gi |
| `config/overlays/large` | 3 | 200m / 1000m | 256Mi / 1Gi | 100Mi / 2Gi |
| `config/overlays/extra-large` | 5 | 500m / 2000m | 512Mi / 2Gi | 200Mi / 4Gi |

The Helm default is much smaller than the kustomize base. Neither comes with a documented fleet size. The overlays are described in [Deployment Best Practices](deployment-best-practices.md#4-install).

Set the resources through the chart in `controllerManager.resources`:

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

The kustomize base also mounts a 100Mi `emptyDir` at `/tmp` and sets `priorityClassName: system-cluster-critical`. The chart does neither.

### GOMAXPROCS

The kustomize manifest sets `GOMAXPROCS` from the container's CPU limit through the downward API:

```yaml
env:
- name: GOMAXPROCS
  valueFrom:
    resourceFieldRef:
      resource: limits.cpu
```

The chart does not set it. Add the same entry under `controllerManager.env` if you want it.

## Performance tuning

These are manager flags, with their defaults in `cmd/manager/main.go`. The chart has values for some of them (`watchNamespaces`, `bmcProxy`, `callback.trustedProxies`, `cleaning.imageURL`, `cleaning.timeout`, `nodeProviderID.enabled`, `hostPools.enabled`) and none for the flags below; for those, patch the Deployment's `args` (an example is in [Deployment Best Practices](deployment-best-practices.md#performance-tuning)), or add them in a kustomize overlay as the overlays do.

```yaml
args:
- --leader-elect=true
- --leader-elect-lease-duration=15s   # default 15s
- --leader-elect-renew-deadline=10s   # default 10s
- --leader-elect-retry-period=2s      # default 2s
# How long a host may stay Inspecting before the machine fails with InspectionTimedOut.
# Default 10m; raise it for hardware with a slow POST or a slow first boot.
- --inspection-timeout=10m
# How long a host may stay Deploying before the machine fails with DeploymentTimedOut.
# Default 20m; raise it for slow storage or large images.
- --deployment-timeout=20m
# Reconcile workers per controller. Default 1.
- --max-concurrent-reconciles=4
# Scope the informer cache to these namespaces. Empty (default) watches all of them.
# --namespace=<ns> is the single-namespace form, exclusive with --watch-namespaces.
- --watch-namespaces=tenant-a,tenant-b
```

`--max-concurrent-reconciles` sets the worker count of the `Beskar7Machine`, `Beskar7Cluster`, `PhysicalHost` and Node providerID controllers. There is no `--reconciliation-interval` flag; the requeue intervals are fixed in the controllers.

The single-worker default is adequate for small fleets. Raise it when the 5-minute resync cannot keep up with your host count, or, more often, when unreachable BMCs that burn 30-second timeouts block reconciles for healthy hosts. It is safe with respect to BMC load: controller-runtime never reconciles the same object concurrently, so distinct workers act on distinct `PhysicalHost`s and therefore distinct BMCs. Size it to the number of hosts you expect to reconcile in parallel.

## Probes

The chart and the kustomize manifest probe `/healthz` and `/readyz` on port 8081. The chart takes the settings from the `livenessProbe` and `readinessProbe` values; it sets no `timeoutSeconds`, so Kubernetes' default of 1 second applies. The kustomize base sets `timeoutSeconds: 5`.

| Probe | Path | `initialDelaySeconds` | `periodSeconds` | `failureThreshold` |
|---|---|---|---|---|
| Liveness | `/healthz` | 15 | 20 | 3 (Kubernetes default in the chart) |
| Readiness | `/readyz` | 5 | 10 | 3 (Kubernetes default in the chart) |

## Scaling

### Replicas

Run more than one replica for availability, not for throughput. Leader election is on (`--leader-elect`), and only the leader runs the reconcilers; the other replicas take over when it goes away. Every replica serves the webhook and the host callbacks. To process more hosts in parallel, raise `--max-concurrent-reconciles`.

```yaml
controllerManager:
  replicas: 3
```

The leader-election timings are `--leader-elect-lease-duration`, `--leader-elect-renew-deadline` and `--leader-elect-retry-period`. The `extra-large` overlay sets them to 20s, 15s and 3s.

### Resources

Raise the requests and limits in `controllerManager.resources`, or use a size overlay on a kustomize install.

## Monitoring resource usage

Container metrics come from the kubelet (cAdvisor), not from beskar7:

```promql
# CPU
rate(container_cpu_usage_seconds_total{container="manager"}[5m])

# Memory
container_memory_working_set_bytes{container="manager"}
```

Alerts on throttling and memory pressure:

```yaml
- alert: Beskar7CPUThrottling
  expr: rate(container_cpu_cfs_throttled_seconds_total{container="manager"}[5m]) > 0.1
  for: 5m
  annotations:
    summary: "beskar7 controller is CPU throttled"

- alert: Beskar7HighMemoryUsage
  expr: container_memory_working_set_bytes{container="manager"} / container_spec_memory_limit_bytes{container="manager"} > 0.8
  for: 10m
  annotations:
    summary: "beskar7 controller memory is above 80% of its limit"
```

For beskar7's own metrics, see [Metrics](metrics.md).

## Troubleshooting resource issues

The manager image is `distroless/static:nonroot`: it has no shell and no coreutils, so `kubectl exec` into it cannot run `cat` or `du`. Read usage from `kubectl top` and from the pod's status and events.

### OOMKilled pods

```bash
kubectl top pod -l control-plane=controller-manager -n capb7-system
kubectl describe pod -l control-plane=controller-manager -n capb7-system | grep -A5 'Last State'
```

Raise the memory limit in `controllerManager.resources`. To change a running install at once:

```bash
kubectl patch deployment capb7-controller-manager -n capb7-system \
  --patch '{"spec":{"template":{"spec":{"containers":[{"name":"manager","resources":{"limits":{"memory":"1Gi"}}}]}}}}'
```

### CPU throttling

```bash
kubectl top pod -l control-plane=controller-manager -n capb7-system

kubectl patch deployment capb7-controller-manager -n capb7-system \
  --patch '{"spec":{"template":{"spec":{"containers":[{"name":"manager","resources":{"limits":{"cpu":"1000m"}}}]}}}}'
```

### Ephemeral storage

On the kustomize install, ephemeral-storage pressure shows up as an evicted pod. Read it from the pod's events:

```bash
kubectl describe pod -l control-plane=controller-manager -n capb7-system | grep -A5 Events
```

Raise `ephemeral-storage` in the container's limits the same way. The chart sets no ephemeral-storage limit.
