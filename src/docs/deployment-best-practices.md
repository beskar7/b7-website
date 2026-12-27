# Deployment Best Practices

Recommendations for a production install. For a first install, start with [Installation](installation.md).

One Deployment, `capb7-controller-manager` in `capb7-system`, runs the controllers, the `Beskar7Cluster` webhook and the callback endpoint. It talks to the BMCs over Redfish. The hosts talk back to the callback endpoint while they boot.

--8<-- "overview.svg"

## Network

- Put BMCs on their own segment and firewall it to the management cluster.
- Write BMC addresses as IPs or fully qualified names. The manager resolves a hostname as an absolute DNS name, without the pod's search path. An in-cluster BMC is `<service>.<namespace>.svc.cluster.local`.
- The manager ignores `HTTP_PROXY` and `HTTPS_PROXY` for BMCs. If BMCs are only reachable through a proxy, set `--bmc-proxy` (Helm: `bmcProxy`). See [Reaching BMCs through a proxy](security/configuration.md#reaching-bmcs-through-a-proxy).
- Open these paths:

  ```text
  Management cluster -> BMC network:        Redfish over HTTPS (443, or the port in each host's address)
  Hosts (inspector)  -> callback endpoint:  HTTPS, 8082 by default (bootstrap.urlBase)
  Hosts (iPXE)       -> boot and image servers: HTTP or HTTPS
  ```

- Set `bootstrap.urlBase` to an address the hosts can reach. The default is a cluster-internal `.svc` name that PXE-booting hardware cannot resolve. List that address in `callback.externalNames` or `callback.externalIPs` so the serving certificate covers it.
- If the management cluster has no interface on the provisioning network, run a callback-only manager there. See [iPXE Setup](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance).
- Turn on the chart's NetworkPolicy (`networkPolicy.enabled: true`, off by default) or the `config/network-policy` component. It allows ingress on 9443, 8443, 8081 and 8082, and egress for DNS, the API server (443, 6443) and BMCs (8443, 80, 8000). To narrow egress to your BMC subnet, replace it with a full policy of your own, as in [`examples/security/production.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/security/production.yaml). A second policy cannot narrow the first. See [Security Configuration → NetworkPolicy](security/configuration.md#networkpolicy).

## High availability and sizing

The manager is stateless. One replica leads and reconciles. The others take over when it goes away, and every replica serves the webhook and the callbacks. beskar7 publishes no sizing benchmarks. These are the values each install path ships:

| Source | Replicas | CPU request / limit | Memory request / limit |
|---|---|---|---|
| Helm chart default (`controllerManager.*`) | 1 | 10m / 500m | 64Mi / 128Mi |
| kustomize base, release manifest, `clusterctl` | 1 | 200m / 1000m | 256Mi / 1Gi |
| `config/overlays/small` | 2 | 100m / 500m | 128Mi / 512Mi |
| `config/overlays/large` | 3 | 200m / 1000m | 256Mi / 1Gi |
| `config/overlays/extra-large` | 5 | 500m / 2000m | 512Mi / 2Gi |

- Use 3 replicas in production. Raise the limits if `kubectl top pod -n capb7-system` shows throttling or `OOMKilled`. See [Resource Planning](resource-planning.md).
- `extra-large` also spreads pods one per node (it needs 5 nodes), adds a PodDisruptionBudget with `minAvailable: 2` and shortens leader election to lease 20s, renew 15s, retry 3s. The chart ships no PodDisruptionBudget.
- To limit the manager to some namespaces, set `watchNamespaces`. The chart then renders a Role and RoleBinding per namespace instead of a ClusterRole. See [RBAC hardening](security/rbac-hardening.md).
- Do not hand-write a smaller RBAC Role. The manager needs leases, `Beskar7Cluster` status and finalizers, ConfigMaps, Cluster API reads, and create, update, patch and delete on Secrets. A missing rule fails in ways that are hard to trace.

## Production installation

### 1. Prerequisites

cert-manager issues the serving certificate for the webhook and the callback endpoint. It is optional: with `certManager.enabled: false` the chart creates a self-signed certificate itself.

```bash
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.16.2/cert-manager.yaml
```

Cluster API v1.11 or later is required, because the controller reads `cluster.x-k8s.io/v1beta2`. beskar7's CI installs it with clusterctl v1.13.4:

```bash
curl -L https://github.com/kubernetes-sigs/cluster-api/releases/download/v1.13.4/clusterctl-linux-amd64 -o clusterctl
chmod +x clusterctl && sudo mv clusterctl /usr/local/bin/
clusterctl init
```

### 2. Helm values

Helm ignores keys the chart does not define, so a wrong path installs cleanly and gives you the defaults. Every key below exists in `charts/beskar7/values.yaml`.

```yaml
# values-production.yaml
controllerManager:
  replicas: 3
  resources:           # the sizes of config/overlays/large
    limits:
      cpu: 1000m
      memory: 1Gi
    requests:
      cpu: 200m
      memory: 256Mi

bootstrap:
  urlBase: https://beskar7.example.com:8082
callback:
  service:
    type: LoadBalancer
  externalNames:
    - beskar7.example.com

networkPolicy:
  enabled: true
```

The chart has no values for these:

| You may expect | What to do |
|---|---|
| `leaderElection.*`, `inspectionTimeout`, `maxConcurrentReconciles` | Patch the Deployment's `args` (see [Performance tuning](#performance-tuning)). Check the patch after each `helm upgrade`. |
| `metrics.port`, `webhook.port` | Fixed at `:8443` and `9443`. |
| `podDisruptionBudget.*`, `monitoring.serviceMonitor.*` | The chart ships neither. Apply them yourself. |
| `replicaCount`, `image`, `resources` at the top level | They live under `controllerManager`. |

### 3. Certificates

With `certManager.enabled: true` (the default) the chart creates a self-signed `ClusterIssuer` and a `Certificate` for the webhook Service and the names in `callback.externalNames` and `callback.externalIPs`. The defaults:

```yaml
certManager:
  certificate:
    duration: 8760h    # 1 year
    renewBefore: 720h  # 30 days
```

With `certManager.enabled: false` the chart generates a certificate valid for 10 years and reuses it across upgrades.

### 4. Install

Pin the chart version. It equals the release number without the `v`. Look it up in the [CHANGELOG](https://github.com/beskar7/beskar7/blob/v0.17.0/CHANGELOG.md).

```bash
helm repo add beskar7 https://beskar7.github.io/beskar7
helm repo update

helm install beskar7 beskar7/beskar7 \
  --version 0.17.0 \
  --namespace capb7-system \
  --create-namespace \
  --values values-production.yaml
```

With kustomize, deploy an overlay from a checkout of the release tag. `make deploy` resolves the `${BESKAR7_BOOTSTRAP_URL_BASE:=…}` default in the manager's args. A plain `kubectl apply -k` hands the manager that string verbatim.

```bash
make deploy IMG=ghcr.io/beskar7/manager:v0.17.0 DEPLOY_KUSTOMIZATION=config/overlays/large
```

When you write your own overlay (`test/contract/overlays_test.go` checks the shipped ones):

- Add objects and change replicas, resources, scheduling and manager flags only.
- Do not set `namePrefix` or `nameSuffix`. The `Certificate` names the Services literally.
- Append flags with a JSON 6902 `add` to `/spec/template/spec/containers/0/args/-`, as `config/overlays/extra-large/kustomization.yaml` does. A strategic-merge patch replaces the list and drops `--bootstrap-url-base` and `--enable-webhook`.
- Do not set `images`. Keep new labels out of selectors (`includeSelectors: false`).

## Credentials

- Keep each BMC's `username` and `password` in a Secret in the host's namespace, with the `bmc-addresses` annotation. beskar7 reads the annotation from the Secret in the cluster, so a sealed-secret or external-secrets tool must write it there.

  ```yaml
  apiVersion: v1
  kind: Secret
  metadata:
    name: bmc-credentials
    namespace: default
    annotations:
      beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "10.20.0.0/24, *.bmc.example.com"
  type: Opaque
  stringData:
    username: <bmc-user>
    password: <bmc-password>
  ```

- List only the addresses your BMCs really have. Without `bmc-addresses`, the credentials go nowhere and the host reports `CredentialsNotAuthorized`.
- BMCs reached over `http://` or with `insecureSkipVerify: true` also need `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"`. See [Where the credentials may go](security/configuration.md#where-the-credentials-may-go).
- Rotate them on your own schedule. The controller watches the Secret and reconnects.
- For tenants, give each one a namespace and set `watchNamespaces`. A `Beskar7Machine` claims hosts in its own namespace unless you enable host pools (`hostPools.enabled`, off by default).
- Do not cap `secrets` in a tenant's ResourceQuota. The controller creates a `<host>-bootstrap-token` Secret for every host. Use `count/physicalhosts.infrastructure.cluster.x-k8s.io` and `count/beskar7machines.infrastructure.cluster.x-k8s.io` instead.

## Images

- Pin `targetImageDigest` to the SHA-256 of the exact image served at `targetImageURL`. The digest is the only integrity check, since the image may be served over plain HTTP. Or set `targetImageDigestURL` to a versioned checksum file that does not change after publication.
- Serve the inspector (`vmlinuz` and `initrd.img` under `inspectionImageURL`) and the OS image from a server inside the provisioning network.
- Pin the manager by chart version, not by image tag. The tag defaults to the chart's `appVersion`.
- Match the image to `targetImageLayout`: `Generic` for [cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic), the default for Kairos. A Kairos image needs a valid Kairos `#cloud-config` bootstrap. See [`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k3s-node.yaml) and [Building images](building-images.md).

## Monitoring

- The manager serves `/metrics` on `:8443` over HTTPS and requires a Kubernetes bearer token. Neither install path ships a Service for it. [Metrics](metrics.md#prometheus-configuration) has the scrape configuration and the `capb7-metrics-reader` binding.
- Watch these:
  - `controller_runtime_reconcile_errors_total` and `workqueue_depth` (controller-runtime).
  - `beskar7_controller_physicalhost_states_total`: hosts per `state`.
  - `beskar7_controller_beskar7machine_provisioning_duration_seconds`: provisioning time.
- Logs are JSON on stdout. The pod label is `control-plane=controller-manager`. `--zap-log-level=debug` adds detail.
- The pod probes `/healthz` and `/readyz` on 8081. The chart's `livenessProbe` and `readinessProbe` values set them.
- Starter alerts. Adjust the `job` label to your scrape config:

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
      - alert: PhysicalHostsInspectingTooLong
        expr: min_over_time(beskar7_controller_physicalhost_states_total{state="Inspecting"}[15m]) > 0
        labels:
          severity: warning
  ```

## Backup and upgrades

- Everything beskar7 keeps is in Kubernetes objects. Back up the beskar7 objects and the Secrets they reference with your cluster backup tool. Exports contain BMC credentials, so store them like Secrets.

  ```bash
  kubectl get physicalhosts,beskar7machines,beskar7machinetemplates,beskar7clusters,beskar7clustertemplates -A -o yaml > beskar7-objects.yaml
  ```

- Status is a subresource, so applying an export restores `spec`, labels and annotations, not `status`. `clusterctl move` is covered in [Installation](installation.md#clusterctl-move).
- Follow [Upgrading](upgrading.md) for the versions you cross. `helm upgrade` does not upgrade CRDs, so apply them yourself first. Do not use `--reuse-values`.

## Performance tuning

Leader-election and concurrency flags have no chart values. Add them to the manager's `args`. The full set is in [Resource Planning → Performance tuning](resource-planning.md#performance-tuning).

```yaml
args:
- --leader-elect-lease-duration=15s   # default 15s
- --leader-elect-renew-deadline=10s   # default 10s
- --leader-elect-retry-period=2s      # default 2s
- --inspection-timeout=10m            # default 10m; raise for slow POST hardware
- --deployment-timeout=20m            # default 20m; raise for slow storage or large images
- --max-concurrent-reconciles=1       # default 1; raise for larger fleets
```

On a running chart install, add one flag with a JSON patch. Re-apply it after any `helm upgrade` that resets `args`:

```bash
kubectl patch deployment capb7-controller-manager -n capb7-system --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--inspection-timeout=20m"}]'
```

- `--max-concurrent-reconciles` sets the workers for the `Beskar7Machine`, `Beskar7Cluster`, `PhysicalHost`, `PhysicalHostPool` (with `--enable-host-pools`) and Node providerID controllers. Raising it does not add BMC load, because one object is never reconciled twice at once. Raise it so one unreachable BMC, which can hold a worker for the 30-second Redfish timeout, does not stall healthy hosts.
- There is no flag for resync period, cache timeout, QPS or burst. To shrink the cache on a large cluster, use `--watch-namespaces` (Helm: `watchNamespaces`).
- The kustomize manifests set `GOMAXPROCS` from the CPU limit. The chart does not. Set it through `controllerManager.env` if you want it.
