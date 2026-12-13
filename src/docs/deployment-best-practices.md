# Deployment Best Practices

> **Audience:** Operators

This page covers a production deployment of beskar7: network layout, sizing, installation, hardening, monitoring and day-two operations. For the first install, start with [Installation](installation.md).

## Deployment architecture

One manager Deployment, `capb7-controller-manager` in the `capb7-system` namespace, runs the controllers, the `Beskar7Cluster` webhook and the host-callback endpoint. It talks to the BMCs over Redfish. The hosts talk back to the callback endpoint while they boot.

--8<-- "overview.svg"

## Plan before you deploy

### Network

**BMC network:**

- Put BMCs on a dedicated network segment, isolated from production workloads.
- Limit BMC access with firewall rules to the management cluster.
- Write BMC addresses as IP addresses or fully qualified names. The manager resolves a BMC hostname as an absolute DNS name, without its pod's search path, so `bmc1.lab` must resolve as written and an in-cluster BMC is `<service>.<namespace>.svc.cluster.local`.
- The manager reaches each BMC directly. Its `HTTP_PROXY` and `HTTPS_PROXY` environment is never used for BMC connections. If BMCs are reachable only through a proxy, set `--bmc-proxy` (Helm value `bmcProxy`). See [Reaching BMCs through a proxy](security/configuration.md#reaching-bmcs-through-a-proxy).

**Required network paths:**

```text
Management cluster -> BMC network:        Redfish over HTTPS (443, or the port in each host's address)
Hosts (inspector)  -> callback endpoint:  HTTPS, 8082 by default (bootstrap.urlBase)
Hosts (iPXE)       -> boot and image servers: HTTP or HTTPS
```

Hosts reach the callback endpoint while they PXE-boot, before they join any cluster network. The chart's default `bootstrap.urlBase` is a cluster-internal `.svc` address that real hardware cannot reach. Set it to an address the hosts can reach, and list that address in `callback.externalNames` or `callback.externalIPs` so the serving certificate covers it. If the management cluster has no interface on the provisioning network, run a callback-only manager there; see [iPXE Setup](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance).

### Resources

The manager is stateless: its state is the Kubernetes objects. beskar7 publishes no sizing benchmarks. These are the values the install paths ship:

| Source | Replicas | CPU request / limit | Memory request / limit |
|---|---|---|---|
| Helm chart default (`controllerManager.*`) | 1 | 10m / 500m | 64Mi / 128Mi |
| kustomize base, release manifest, `clusterctl` (`config/manager`) | 1 | 200m / 1000m | 256Mi / 1Gi |
| `config/overlays/small` | 2 | 100m / 500m | 128Mi / 512Mi |
| `config/overlays/large` | 3 | 200m / 1000m | 256Mi / 1Gi |
| `config/overlays/extra-large` | 5 | 500m / 2000m | 512Mi / 2Gi |

The chart default and the kustomize base differ. Watch `kubectl top pod -n capb7-system` and raise the limits if the pod is throttled or `OOMKilled`. See [Resource Planning](resource-planning.md).

### Security

- **RBAC:** install through the chart or the release manifest, which ship the RBAC generated from the controllers' markers. To narrow the scope to named namespaces, set `watchNamespaces`; see [RBAC hardening](security/rbac-hardening.md).
- **Network:** isolate the BMC network, serve the callback endpoint on the provisioning network only, and turn on the chart's NetworkPolicy (below).
- **Credentials:** keep each BMC's username and password in a Secret in the host's namespace, annotated with the addresses it may be sent to (see [Secret management](#secret-management)). Rotate them on your own schedule; the controller watches the Secret and reconnects.

## Production installation

### 1. Prerequisites

**cert-manager** issues the serving certificate for the webhook and the callback endpoint. It is optional: with `certManager.enabled: false` the chart creates a self-signed certificate itself.

```bash
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.16.2/cert-manager.crds.yaml
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.16.2/cert-manager.yaml
kubectl get pods -n cert-manager
```

**Cluster API** v1.11 or later, because the controller reads `cluster.x-k8s.io/v1beta2`. The `v1.13.4` clusterctl is what beskar7's CI installs it with:

```bash
curl -L https://github.com/kubernetes-sigs/cluster-api/releases/download/v1.13.4/clusterctl-linux-amd64 -o clusterctl
chmod +x clusterctl
sudo mv clusterctl /usr/local/bin/
clusterctl init
```

### 2. Namespace and RBAC

`helm install --create-namespace` creates `capb7-system`, and the chart and the release manifest create the RBAC. Do not hand-write a "minimal" Role: the manager needs leader-election leases, `Beskar7Cluster` status and finalizers, ConfigMaps, Cluster API reads, and create, update, patch and delete on Secrets (it writes the per-host `<host>-bootstrap-token` Secrets). A missing rule fails in ways that are hard to trace to RBAC.

To narrow the scope rather than the verbs, set `watchNamespaces` in the chart. The chart then renders a Role and RoleBinding in each listed namespace instead of a ClusterRole. See [RBAC hardening](security/rbac-hardening.md).

### 3. Helm values

Helm silently ignores keys the chart does not define, so a values file with wrong paths installs cleanly and gives you the defaults. Every key below exists in `charts/beskar7/values.yaml`; check there before adding others.

```yaml
# values-production.yaml
controllerManager:
  replicas: 3          # one leader, two standbys
  resources:           # the sizes of config/overlays/large
    limits:
      cpu: 1000m
      memory: 1Gi
    requests:
      cpu: 200m
      memory: 256Mi

# An address the hosts can reach during PXE boot, covered by the serving certificate.
bootstrap:
  urlBase: https://beskar7.example.com:8082
callback:
  service:
    type: LoadBalancer
  externalNames:
    - beskar7.example.com

# Rules are fixed in the chart; this is on/off only.
networkPolicy:
  enabled: true
```

The image tag defaults to the chart's `appVersion`. Pin the chart version on the command line (below), not the tag.

**Not settable through this chart:**

| You may expect | What the chart does |
|---|---|
| `replicaCount`, `image`, `resources` at the top level | They live under `controllerManager`. |
| `leaderElection.*`, `inspectionTimeout`, `maxConcurrentReconciles` | There are no values for them. The Deployment passes `--leader-elect` and the flags that the chart's own values render (`watchNamespaces`, `bmcProxy`, `callback.trustedProxies`, `cleaning.*`, `nodeProviderID.enabled`, `hostPools.enabled`). Other manager flags need a patch to the Deployment's `args` (see [Performance tuning](#performance-tuning)); check it after each `helm upgrade`. |
| `metrics.enabled`, `metrics.port` | `--metrics-bind-address=:8443` is fixed in the Deployment. `monitoring.enabled` only toggles a line in the post-install notes. |
| `webhook.port` | `--webhook-port=9443` is fixed. `webhook.service.port` and `webhook.service.targetPort` are the knobs. |
| `webhook.certManager.enabled` | It is the top-level `certManager.enabled`. |
| `networkPolicy.ingress` | The rules are not templated. |
| `podDisruptionBudget.*`, `monitoring.serviceMonitor.*` | The chart ships neither a PodDisruptionBudget nor a ServiceMonitor template (the `serviceMonitor` keys in `values.yaml` are not read). Apply them yourself. |

### 4. Install

**Helm (recommended):**

```bash
helm repo add beskar7 https://beskar7.github.io/beskar7
helm repo update

helm install beskar7 beskar7/beskar7 \
  --version 0.15.1 \
  --namespace capb7-system \
  --create-namespace \
  --values values-production.yaml

kubectl get pods -n capb7-system
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations | grep capb7
```

The chart version equals the release number without the `v`. Look up the latest in the [CHANGELOG](https://github.com/beskar7/beskar7/blob/v0.15.1/CHANGELOG.md).

**Kustomize:**

The repository ships three size overlays on top of `config/default`:

| Overlay | Replicas | Scheduling | Manager limits (CPU / memory) |
|---|---|---|---|
| `config/overlays/small` | 2 | default | 500m / 512Mi |
| `config/overlays/large` | 3 | spread across nodes (preferred) | 1000m / 1Gi |
| `config/overlays/extra-large` | 5 | one per node (needs at least 5 nodes), spread across zones; a PodDisruptionBudget with `minAvailable: 2`; leader-election lease 20s, renew 15s, retry 3s | 2000m / 2Gi |

One replica is the leader and reconciles; the others take over when it goes away. Every replica serves the webhook and the inspector callbacks. Deploy an overlay from a checkout of the release tag with `make deploy`, which also resolves the `${BESKAR7_BOOTSTRAP_URL_BASE:=…}` default in the manager's args. A plain `kubectl apply -k` would hand the manager that string verbatim:

```bash
make deploy IMG=ghcr.io/beskar7/manager:v0.15.1 DEPLOY_KUSTOMIZATION=config/overlays/large
```

To write your own overlay, copy one of them. An overlay may add objects and change replicas, resources, scheduling and manager flags, and nothing else. The shipped ones are checked for this by `test/contract/overlays_test.go`.

- **No `namePrefix` or `nameSuffix`.** The cert-manager `Certificate` names the webhook and callback Services literally, so renamed Services no longer match their serving certificate.
- **Append manager flags; never replace `args`.** A strategic-merge patch replaces the whole list and drops `--bootstrap-url-base` and `--enable-webhook`. Use a JSON 6902 `add` to `/spec/template/spec/containers/0/args/-`, as `config/overlays/extra-large/kustomization.yaml` does, and only with flags the manager defines (`manager --help`).
- **No `images` entry.** The image comes from `config/default`.
- **Keep new labels out of selectors** (`includeSelectors: false`). `Deployment.spec.selector` is immutable, so a changed selector fails the next `kubectl apply`.

## Security hardening

### Pod Security Standards

The manager's pod runs as non-root with a read-only root filesystem, all capabilities dropped and the `RuntimeDefault` seccomp profile, so the namespace can enforce the `restricted` profile:

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: capb7-system
  labels:
    pod-security.kubernetes.io/enforce: restricted
    pod-security.kubernetes.io/audit: restricted
    pod-security.kubernetes.io/warn: restricted
```

### Network policies

Turn on the built-in policy: `networkPolicy.enabled: true` for the chart (it is off by default), or the `config/network-policy` component for kustomize. It allows ingress on 9443, 8443, 8081 and 8082, and egress for DNS, the API server (443, 6443) and BMCs (8443, 80, 8000). To narrow its egress to your BMC subnet, replace it with a full policy of your own, as in [`examples/security/production.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/security/production.yaml). See [Security Configuration → NetworkPolicy](security/configuration.md#networkpolicy) for why a second policy cannot narrow the first.

### Certificates

With `certManager.enabled: true` (the default) the chart creates a self-signed `ClusterIssuer` and a `Certificate` that covers the webhook Service and the names in `callback.externalNames` and `callback.externalIPs`. Set its lifetime in the values:

```yaml
certManager:
  certificate:
    duration: 8760h    # 1 year (default)
    renewBefore: 720h  # 30 days (default)
```

The issuer is always the self-signed `ClusterIssuer` the chart creates (`certManager.issuer.name`). With `certManager.enabled: false` the chart generates a self-signed certificate itself, valid for 10 years and reused across upgrades, so cert-manager is not needed.

### Secret management

Keep the BMC credentials in a Secret in the host's namespace, with the keys `username` and `password`. beskar7 reads the annotations from the Secret the cluster holds, so whatever tool writes it (a sealed-secret controller, an external-secrets operator) must put them there:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: bmc-credentials
  namespace: default
  annotations:
    # Required: the BMC addresses these credentials may be sent to.
    beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "10.20.0.0/24, *.bmc.example.com"
type: Opaque
stringData:
  username: <bmc-user>
  password: <bmc-password>
```

Without `bmc-addresses` the controller sends the credentials nowhere and the host reports `RedfishConnectionReady=False` with reason `CredentialsNotAuthorized`. BMCs reached over `http://` or with `insecureSkipVerify: true` also need `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"`. List only the addresses your BMCs really have. See [Security Configuration → Where the credentials may go](security/configuration.md#where-the-credentials-may-go).

## Monitoring and observability

### Metrics

The manager serves `/metrics` on `:8443` over HTTPS and requires a Kubernetes-authenticated bearer token. Neither install path ships a Service for that port. [Metrics](metrics.md#prometheus-configuration) shows the scrape configuration and the `capb7-metrics-reader` binding.

beskar7 metrics are named `beskar7_controller_<name>`; see [Metrics](metrics.md) for the full list. Metrics worth watching:

- `controller_runtime_reconcile_total` and `controller_runtime_reconcile_errors_total`: reconcile attempts and errors (controller-runtime, no prefix).
- `workqueue_depth`: work queue depth (controller-runtime).
- `beskar7_controller_physicalhost_states_total`: the number of PhysicalHosts in each `state`, per `namespace` (a gauge).
- `beskar7_controller_beskar7machine_provisioning_duration_seconds`: Beskar7Machine provisioning time.

### Logging

The manager logs JSON, one object per line, to stdout. Collect it with your cluster's log pipeline; the pod label `control-plane=controller-manager` selects it. For the development console encoder with stack traces from Warn, pass `--zap-devel=true`; for more detail, `--zap-log-level=debug`.

### Health checks

The Deployment probes `/healthz` and `/readyz` on port 8081. The chart takes the probe settings from the `livenessProbe` and `readinessProbe` values; the defaults are:

```yaml
livenessProbe:
  httpGet:
    path: /healthz
    port: 8081
  initialDelaySeconds: 15
  periodSeconds: 20

readinessProbe:
  httpGet:
    path: /readyz
    port: 8081
  initialDelaySeconds: 5
  periodSeconds: 10
```

### Alerting rules

Adjust the `job` label to your scrape configuration:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: beskar7-alerts
  namespace: capb7-system
spec:
  groups:
  - name: beskar7.rules
    rules:
    - alert: Beskar7ControllerDown
      expr: up{job="capb7-controller-manager"} == 0
      for: 5m
      labels:
        severity: critical
      annotations:
        summary: "beskar7 controller is down"

    - alert: HighReconciliationErrors
      expr: rate(controller_runtime_reconcile_errors_total[5m]) > 0.1
      for: 2m
      labels:
        severity: warning
      annotations:
        summary: "High reconciliation error rate"
        description: "Reconcile error rate is {{ $value }} errors/sec"

    - alert: PhysicalHostsInspectingTooLong
      # Hosts are in Inspecting for the whole window. An inspection that does not
      # finish fails the machine after --inspection-timeout (10m by default).
      expr: min_over_time(beskar7_controller_physicalhost_states_total{state="Inspecting"}[15m]) > 0
      labels:
        severity: warning
      annotations:
        summary: "PhysicalHosts have been in Inspecting for 15 minutes"
```

## Operational procedures

### Backup and recovery

Everything beskar7 keeps is in Kubernetes objects. Back up the beskar7 objects and the Secrets they reference with the tool you use for the rest of the cluster. A manual export looks like this; the files contain BMC credentials, so store them as you store Secrets:

```bash
kubectl get physicalhosts,beskar7machines,beskar7machinetemplates,beskar7clusters,beskar7clustertemplates -A -o yaml > beskar7-objects.yaml
kubectl get secret <bmc-credentials-secret> -n <ns> -o yaml > bmc-credentials.yaml
```

To restore, install the chart (its `crds/` directory installs the CRDs), then apply the objects. Status is a subresource, so applying an export restores `spec`, labels and annotations, not `status`.

`clusterctl move` moves `Beskar7Cluster`, `Beskar7Machine`, `Beskar7MachineTemplate` and the `PhysicalHost`s of the namespace to another management cluster; see [Installation](installation.md#clusterctl-move).

### Upgrades

Follow the section of the [upgrade guide](upgrading.md) for the versions you are moving between. Most releases have steps to take before the controller changes, and a release that adds a field needs its CRDs applied first. `helm upgrade` alone is not enough: Helm installs the CRDs in a chart's `crds/` directory on the first install and never upgrades them, so a new status field is pruned from every write until you apply the CRDs yourself. Do not use `--reuse-values`; see [Preserving your values across the upgrade](upgrading.md#preserving-your-values-across-the-upgrade).

**Rolling upgrade (Helm), once the guide's earlier steps and the CRDs are done:**

```bash
helm repo update

helm upgrade beskar7 beskar7/beskar7 \
  --namespace capb7-system \
  --values values-production.yaml \
  --version <chart-version>

kubectl rollout status deployment/capb7-controller-manager -n capb7-system
```

**Rollback:**

```bash
helm rollback beskar7 --namespace capb7-system
kubectl get pods -n capb7-system
```

Helm does not roll CRDs back either. Check the upgrade guide before rolling back across a release that changed them.

### Scaling

**Replicas.** Set them in the values so an upgrade keeps them, and pass the file every time:

```yaml
controllerManager:
  replicas: 5
```

```bash
helm upgrade beskar7 beskar7/beskar7 \
  --namespace capb7-system \
  --values values-production.yaml \
  --version <chart-version>
```

For an immediate change, `kubectl scale deployment capb7-controller-manager --replicas=5 -n capb7-system` works too; keep the values file in step so the next upgrade does not disagree.

**Resources.** Change `controllerManager.resources` in the values. To change a running install at once:

```bash
kubectl patch deployment capb7-controller-manager -n capb7-system --type=strategic \
  -p '{"spec":{"template":{"spec":{"containers":[{"name":"manager","resources":{"requests":{"cpu":"500m","memory":"512Mi"},"limits":{"cpu":"2000m","memory":"2Gi"}}}]}}}}'
```

### Common diagnostics

```bash
kubectl get pods -n capb7-system
kubectl logs -n capb7-system -l control-plane=controller-manager

# Webhooks and certificates
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations | grep capb7
kubectl get certificate -n capb7-system

# Hosts
kubectl get physicalhost -A
kubectl describe physicalhost <name> -n <ns>
```

To read the metrics by hand (the port is HTTPS; the token must belong to a ServiceAccount bound to the `capb7-metrics-reader` ClusterRole; there is no metrics Service, so port-forward the Deployment):

```bash
kubectl port-forward -n capb7-system deployment/capb7-controller-manager 8443:8443
TOKEN=$(kubectl create token -n monitoring prometheus)
curl -k -H "Authorization: Bearer $TOKEN" https://localhost:8443/metrics
```

For more, see [Troubleshooting](troubleshooting.md).

## Multi-tenancy

beskar7 isolates tenants by namespace. A `Beskar7Machine` claims a `PhysicalHost` in its own namespace, unless you turn on host pools (`hostPools.enabled`, off by default; see [PhysicalHostPool](physicalhostpool.md)). BMC credentials Secrets are read from the host's namespace.

- Give each tenant a namespace for its `PhysicalHost`s, `Beskar7Machine`s and credentials Secrets.
- To keep the manager out of other namespaces, set `watchNamespaces` to the tenants' namespaces. Objects elsewhere are ignored.
- A credentials Secret authorises only the addresses in its `bmc-addresses` annotation, so a user who can edit a `PhysicalHost` cannot send the credentials to another address.

A Role for a tenant's users:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  namespace: tenant-a
  name: tenant-a-beskar7-user
rules:
- apiGroups: ["infrastructure.cluster.x-k8s.io"]
  resources: ["physicalhosts", "beskar7machines"]
  verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
```

Do not cap `secrets` with a ResourceQuota: the controller creates a `<host>-bootstrap-token` Secret for every host. To limit objects, use a `count/` quota:

```yaml
apiVersion: v1
kind: ResourceQuota
metadata:
  name: tenant-a-quota
  namespace: tenant-a
spec:
  hard:
    count/physicalhosts.infrastructure.cluster.x-k8s.io: "10"
    count/beskar7machines.infrastructure.cluster.x-k8s.io: "20"
```

## Performance tuning

The manager has leader-election timing flags and reconcile-concurrency flags. The full set is in [Resource Planning → Performance tuning](resource-planning.md#performance-tuning); the ones that matter here are:

```yaml
args:
- --leader-elect=true
- --leader-elect-lease-duration=15s   # default 15s
- --leader-elect-renew-deadline=10s   # default 10s
- --leader-elect-retry-period=2s      # default 2s
- --inspection-timeout=10m            # default 10m; raise for slow-POST hardware
- --deployment-timeout=20m            # default 20m; raise for slow storage or large images
- --max-concurrent-reconciles=1       # default 1; raise for larger fleets
```

With the chart, add a flag to a running install with a JSON patch, and re-apply it after each `helm upgrade` if the upgrade resets the Deployment's `args`:

```bash
kubectl patch deployment capb7-controller-manager -n capb7-system --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--inspection-timeout=20m"}]'
```

`--max-concurrent-reconciles` sets the reconcile worker count of the `Beskar7Machine`, `Beskar7Cluster`, `PhysicalHost` and Node providerID controllers. The default `1` matches controller-runtime. There is no `--worker-count` or `--resync-period` flag.

Raising it is safe with respect to BMC load: controller-runtime never reconciles the same object concurrently, so distinct workers always act on distinct `PhysicalHost`s and therefore distinct BMCs. The usual reason to raise it is fault isolation rather than throughput. With one worker, a single unreachable BMC can occupy it for a full 30-second Redfish timeout and stall reconciles for healthy hosts.

### Caching and rate limiting

The informer cache and the API client use controller-runtime defaults. The manager reads no environment variables for resync period, cache sync timeout, QPS or burst, and exposes no flags for them. To scope the cache to specific namespaces, which reduces memory and watch load on large clusters, use `--watch-namespaces` (Helm: `watchNamespaces`). See [RBAC hardening](security/rbac-hardening.md).

The kustomize manifests set `GOMAXPROCS` from the CPU limit through the downward API (`config/manager/manager.yaml`). The chart does not; set it through `controllerManager.env` if you want it.
