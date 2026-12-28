# Monitoring and Metrics

The manager registers the metrics below (`internal/metrics/metrics.go`) in the controller-runtime registry, next to the usual `controller_runtime_*`, `workqueue_*` and Go runtime metrics. The state gauges are computed at each scrape by `internal/metrics/state_collector.go`. The callback server (`:8082`) and onboarding runs have no metrics of their own. Use the controller log and the `PhysicalHost` conditions and events for them.

## How the state gauges are computed

`physicalhost_states_total`, `physicalhost_availability`, `beskar7machine_states_total`, `beskar7cluster_states_total` and `beskar7cluster_failure_domains_total` (all with the `beskar7_controller_` prefix) are computed from the manager's cache at each scrape:

- Only the leader exports them. A standby replica and a callback-only manager (`--controllers=none`) have no such series, so a sum over all pods counts each object once.
- A namespace has series while it holds at least one object of the kind. Every state is then exported, at 0 when no object is in it. When the last object is deleted, the series end instead of staying at 0. Use `absent()` to alert on that.

## Metrics

All metrics also carry a `namespace` label unless the table says otherwise.

| Name | Type | Labels | Meaning |
|---|---|---|---|
| `beskar7_controller_reconciliation_total` | counter | `controller`, `outcome` | Reconciles. Only `Beskar7Cluster` records it, so `controller` is always `beskar7cluster`. `outcome`: `success`, `error`, `not_found`. For the other controllers use `controller_runtime_reconcile_total`. |
| `beskar7_controller_reconciliation_duration_seconds` | histogram | `controller`, `outcome` | Reconcile time, `Beskar7Cluster` only. Default buckets. |
| `beskar7_controller_errors_total` | counter | `controller`, `error_type` | Errors by controller (`physicalhost`, `beskar7machine`, `beskar7cluster`). `error_type`: `transient`, `validation`, `connection`, `unknown`. The `PhysicalHost` controller records `validation`, `connection` and `transient`, the `Beskar7Machine` controller `transient` and the `Beskar7Cluster` controller `unknown`. |
| `beskar7_controller_physicalhost_states_total` | gauge | `state` | Hosts per `status.state`: `Available`, `InUse`, `Inspecting`, `Deploying`, `Ready`, `Cleaning`, `Onboarding`, `Error`, and `""` for a host with no state yet. `Enrolling` and `Unknown` exist in the API but are always 0. |
| `beskar7_controller_physicalhost_availability` | gauge | | Hosts in `Available` divided by all hosts in the namespace. A namespace without hosts has no series. |
| `beskar7_controller_physicalhost_power_operations_total` | counter | `operation`, `outcome` | Power calls. `operation`: `power_on`, `power_off` (`power_reset` is defined but never recorded). `outcome`: `success`, `failed`. |
| `beskar7_controller_physicalhost_redfish_connections_total` | counter | `outcome`, `error_type` | Redfish connection attempts by the `PhysicalHost` controller. `outcome`: `success`, `failed`. `error_type` is empty on success and `connection` on failure. |
| `beskar7_controller_physicalhost_cleaning_total` | counter | `outcome` | Finished cleaning runs (`spec.cleaning.mode: Metadata`). `outcome`: `cleaned`, `failed`, `timed_out`, `skipped`. |
| `beskar7_controller_physicalhost_cleaning_duration_seconds` | histogram | `outcome` | Cleaning boot to outcome. Buckets 30 s to 30 min. 0 for a run skipped before it booted. |
| `beskar7_controller_beskar7machine_states_total` | gauge | `phase` | Machines per `status.phase`: `Pending`, `Inspecting`, `Provisioning`, `Provisioned`, `Failed`, and `""` for none yet. |
| `beskar7_controller_beskar7machine_provisioning_duration_seconds` | histogram | `outcome` | Machine creation to first `Ready` (`success`), or to a terminal failure before it was ever `Ready` (`failed`). A machine that was provisioned before is not counted again, for example after `clusterctl move` or when it fails later. For late failures use the `Failed` phase of `beskar7_controller_beskar7machine_states_total`. Buckets 30 s to 1 h. |
| `beskar7_controller_beskar7cluster_states_total` | gauge | `ready` | Clusters by readiness (`true`, `false`). |
| `beskar7_controller_beskar7cluster_failure_domains_total` | gauge | `cluster` | Failure domains in the cluster's `status.failureDomains`, 0 when it has none. The series ends when the cluster is deleted. |
| `beskar7_controller_beskar7cluster_failure_domain_discovery_total` | counter | `outcome` | Discovery runs. `outcome`: `success`, `failed`. |
| `beskar7_host_claim_attempts_total` | counter | `outcome`, `conflict_reason` | Claim attempts. `outcome`: `success`, `conflict` (lost an optimistic-lock race, `conflict_reason="optimistic_lock"`), `no_hosts`, `error`. `conflict_reason` is `none` otherwise. |
| `beskar7_host_claim_duration_seconds` | histogram | `outcome` | Claim search to claim patch. Same `outcome` values. Default buckets. |
| `beskar7_controller_target_image_digest_resolutions_total` | counter | `outcome` | Attempts to resolve a `targetImageDigestURL`. Outcomes below. |
| `beskar7_controller_target_image_digest_resolution_duration_seconds` | histogram | `outcome` | Duration of one attempt. Buckets 0.05 s to 12.5 s. |

### Target Image Digest Metrics

The manager fetches a `spec.targetImageDigestURL` checksum file once, before it claims a host (see [Beskar7Machine → Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl)). Both metrics count attempts, one per fetch. Nothing is counted when the digest is already pinned, while a machine waits out its backoff, or when the machine sets `spec.targetImageDigest`. Labels never carry the URL, host, file name or digest.

| `outcome` | Meaning |
|---|---|
| `success` | The file named the image and its digest is pinned. |
| `invalid_spec` | Nothing was fetched: the URL is not `https://` or has credentials, `targetImageURL` has no file name, or neither digest field is set. |
| `fetch_error` | No response: the name did not resolve, the connection failed, or the request failed another way. |
| `tls_error` | The certificate is not trusted, is for another host or has expired, or the server does not speak TLS. |
| `timeout` | The attempt hit its 10 second cap. |
| `redirect_refused` | A redirect to another scheme, host or port, or more than three. |
| `http_status` | The server answered anything but `200`. |
| `too_large` | The file is over 64 KiB. |
| `no_entry` | The file has no entry for the image's file name. |
| `invalid_entry` | The entry is not a SHA-256 digest, or two entries disagree. |
| `canceled` | The manager was shutting down. Not a fault of the file. |

Every outcome but `success` leaves the machine at `WaitingForTargetImageDigest`. The condition message says which. See [Troubleshooting](troubleshooting.md#beskar7machine-reports-waitingfortargetimagedigest). A `timeout` lands in the 12.5 s bucket. A failing machine retries after 30 seconds, then 1, 2, 4 and every 5 minutes, so each retry adds a count.

## Prometheus Configuration

`/metrics` is served on `:8443` (`--metrics-bind-address`) over HTTPS with a self-signed certificate. The kube-apiserver authenticates each scrape (TokenReview and SubjectAccessReview), so the scraper's ServiceAccount must be bound to the `capb7-metrics-reader` ClusterRole. For local development, `--secure-metrics=false` serves plain HTTP with no authentication. See [Security configuration](security/configuration.md).

Neither install ships a Service for `:8443` or a `ServiceMonitor`. The chart's `monitoring.*` values are not read by any template. Create a Service that targets the manager pod's 8443 and names the port `https-metrics`, or scrape the pod directly. Then:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: prometheus-metrics-reader
subjects:
- kind: ServiceAccount
  name: prometheus
  namespace: monitoring
roleRef:
  kind: ClusterRole
  name: capb7-metrics-reader
  apiGroup: rbac.authorization.k8s.io
---
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: beskar7-controller
  namespace: capb7-system
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: beskar7
  endpoints:
    - port: https-metrics
      scheme: https
      bearerTokenFile: /var/run/secrets/kubernetes.io/serviceaccount/token
      tlsConfig:
        insecureSkipVerify: true     # the certificate is self-signed
      interval: 30s
```

Without the Prometheus Operator, point a static scrape config at the pod on port 8443 with the ServiceAccount's bearer token.

## Example queries

Hosts per state:

```promql
sum by (state) (beskar7_controller_physicalhost_states_total)
```

Share of hosts available, per namespace:

```promql
beskar7_controller_physicalhost_availability
```

p95 time to a Ready machine:

```promql
histogram_quantile(0.95, sum by (le) (rate(beskar7_controller_beskar7machine_provisioning_duration_seconds_bucket{outcome="success"}[1h])))
```

Machines starved of hosts versus racing for one:

```promql
sum by (outcome) (increase(beskar7_host_claim_attempts_total{outcome=~"no_hosts|conflict"}[1h]))
```

BMC connection failures:

```promql
sum by (namespace) (rate(beskar7_controller_physicalhost_redfish_connections_total{outcome="failed"}[10m]))
```

## Alerts

```yaml
- alert: Beskar7HighErrorRate
  expr: rate(beskar7_controller_errors_total[5m]) > 0.1
  for: 2m

- alert: Beskar7NoReconciliation
  expr: sum(rate(controller_runtime_reconcile_total{controller=~"physicalhost|beskar7machine|beskar7cluster"}[10m])) == 0
  for: 15m

- alert: Beskar7LowHostAvailability
  expr: beskar7_controller_physicalhost_availability < 0.2
  for: 5m

- alert: Beskar7SlowProvisioning
  expr: histogram_quantile(0.95, rate(beskar7_controller_beskar7machine_provisioning_duration_seconds_bucket[10m])) > 1800
  for: 10m

- alert: Beskar7TargetImageDigestNotResolving
  expr: sum by (namespace, outcome) (increase(beskar7_controller_target_image_digest_resolutions_total{outcome!~"success|canceled"}[15m])) > 0

- alert: Beskar7SlowChecksumServer
  expr: histogram_quantile(0.95, sum by (le) (rate(beskar7_controller_target_image_digest_resolution_duration_seconds_bucket{outcome="success"}[1h]))) > 5
  for: 30m
```

`increase()` misses the first sample of a new series. A failing machine retries within 5 minutes, so `Beskar7TargetImageDigestNotResolving` fires on the next attempt. Attempts are rare, so the p95 in `Beskar7SlowChecksumServer` is noisy on a small cluster. Alert on `outcome="timeout"` if that bothers you.

For requeues and queue depth, use the controller-runtime metrics (`workqueue_*`, `controller_runtime_reconcile_total{result="requeue"}`). beskar7 has no counter of its own for them.

beskar7 does not export hardware health. Combine host states with your own BMC metrics.
