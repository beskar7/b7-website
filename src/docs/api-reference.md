# API reference

beskar7 serves one API: `infrastructure.cluster.x-k8s.io/v1beta2`. It is the only version; there is no conversion webhook (see [Upgrading](upgrading.md)).

This page is the overview. For every field with its type, default and validation, read the [generated CRD reference](reference/crd-reference.md). For behavior and examples, read the page for each kind.

## The six kinds

| Kind | Short name | Scope | What it is |
|---|---|---|---|
| [`PhysicalHost`](physicalhost.md) | `ph` | Namespaced | One bare-metal server: BMC connection, power state, inspection report. |
| [`PhysicalHostPool`](physicalhostpool.md) | `php` | Cluster | Lets machines in other namespaces claim labelled hosts. |
| [`Beskar7Machine`](beskar7machine.md) | none | Namespaced | The CAPI infrastructure machine. Claims a host, inspects it, writes the image. |
| [`Beskar7MachineTemplate`](beskar7machinetemplate.md) | `b7mt` | Namespaced | Template that `KubeadmControlPlane` and `MachineDeployment` use to create machines. |
| [`Beskar7Cluster`](beskar7cluster.md) | none | Namespaced | The CAPI infrastructure cluster: control-plane endpoint and failure domains. |
| [`Beskar7ClusterTemplate`](beskar7clustertemplate.md) | `b7ct` | Namespaced | Template that a `ClusterClass` uses to create a `Beskar7Cluster` per cluster. |

## How they fit together

- A `Beskar7Machine` claims one `PhysicalHost` by setting its `spec.consumerRef`. Deleting the machine releases the host.
- With `spec.poolRef`, the machine claims from a `PhysicalHostPool` and can use hosts in other namespaces.
- Cluster API creates machines from a `Beskar7MachineTemplate` and clusters from a `Beskar7ClusterTemplate`.
- A `Beskar7Cluster` publishes failure domains from the `topology.kubernetes.io/zone` label on hosts in its namespace.

## PhysicalHost

`kubectl get physicalhost` shows `State`, `Ready`, `Inspected` and `Age`. Fields, states and conditions are on the [PhysicalHost](physicalhost.md) page.

#### `spec.networkDataSecretRef`

Name of a Secret in the host's namespace with the installed OS's network config in the `networkData` key (cloud-init `network-config` v2 by convention, at most 64 KiB). On a Kairos image the inspector writes it to `/oem/beskar7/network-data` and the image decides how to apply it. With [`targetImageLayout: Generic`](beskar7machine.md#cloud-images-targetimagelayout-generic) it becomes the config drive's `network-config`, which cloud-init applies. It needs inspector `v0.4.0` or later; an older inspector never fetches it.

The Secret must carry these annotations:

| Annotation | Required | Value |
|---|---|---|
| `beskar7.infrastructure.cluster.x-k8s.io/network-data-host` | yes | The host's name. Without it the Secret is refused and `NetworkDataReady` is `False`. |
| `beskar7.infrastructure.cluster.x-k8s.io/network-data-consumer` | no | A claim UID. While the host is claimed it must equal `spec.consumerRef.uid`, so a Secret rendered for an earlier claim is not served again. |

While `NetworkDataReady` is not `True`, no machine claims the host. A machine already holding it does not boot it and waits with `WaitingForNetworkData`.

## PhysicalHostPool

`kubectl get php` shows `Members`, `Available`, `Claimed` and `Age`. The manager watches pools only with `--enable-host-pools`. See [PhysicalHostPool](physicalhostpool.md).

## Beskar7Machine

`kubectl get beskar7machine` shows `Cluster`, `Machine`, `Phase` and `Age`. See [Beskar7Machine](beskar7machine.md).

`Beskar7MachineSpec` requires exactly one of `targetImageDigest` and `targetImageDigestURL`. A CEL rule refuses both or neither, and `Beskar7MachineTemplate` enforces the same rule. `targetImageLayout` and `poolRef` are immutable on a `Beskar7Machine`, not on a template.

## Beskar7MachineTemplate

A schema only: no controller, no webhook, no immutability check. `spec.template.spec` is a `Beskar7MachineSpec`. See [Beskar7MachineTemplate](beskar7machinetemplate.md).

## Beskar7Cluster

`kubectl get beskar7cluster` shows `Cluster`, `Ready`, `Endpoint` and `Age`. See [Beskar7Cluster](beskar7cluster.md).

It is the only kind with admission webhooks, one validating and one defaulting, with `failurePolicy: Fail`. Once `controlPlaneEndpoint` has a host or a port, both are required. The host must be an IP address or a DNS subdomain and the port 1 to 65535. The defaulting webhook sets `port` to `6443` when only `host` is set. The other kinds are validated by their schema and controllers.

## Beskar7ClusterTemplate

A schema only: no controller, no webhook, no status. Normally `spec.template.spec` is empty. See [Beskar7ClusterTemplate](beskar7clustertemplate.md).

## Conditions and the CAPI mirror

All kinds with a controller publish native `[]metav1.Condition` in `status.conditions` (at most 32). There is no `severity`, and every condition carries a `reason`, `True` included.

`Beskar7Machine` and `Beskar7Cluster` follow the Cluster API contract, which reads two things:

1. `status.initialization.provisioned`. Cluster API copies it to `infrastructureProvisioned` on the `Machine` or `Cluster`.
2. The object's own `Ready` condition. Cluster API mirrors it, reason and message included, into the owning `Machine` or `Cluster` as its `InfrastructureReady` condition.

`Ready` is a summary the controller recomputes on every reconcile. The worst status of its inputs wins. A `Beskar7Machine` also has its own `InfrastructureReady` condition, which is one input to that summary. It shares a name with the `Machine`'s mirrored condition but is a different condition. A `MachineHealthCheck` keys on the `Machine`'s. See [Beskar7Machine: terminal failures](beskar7machine.md#terminal-failures).

| Kind | Conditions |
|---|---|
| `PhysicalHost` | `RedfishConnectionReady`, `HostAvailable`, `HostInspected`, `NetworkDataReady`, `HostCleaned`, `HardwareInventoried`, and from v0.17.0 `InspectorBooted` and `InstalledOSBooted`. No `Ready` summary and no `Paused`. See [PhysicalHost: conditions](physicalhost.md#conditions). |
| `Beskar7Machine` | `Ready` (summary of `InfrastructureReady`, `PhysicalHostAssociated`, `BootstrapDataReady`), `PoolClaimValid`, `NodeProviderIDReady`, `Paused`. See [Beskar7Machine](beskar7machine.md#conditions). |
| `Beskar7Cluster` | `Ready` (tracks `ControlPlaneEndpointReady`), `ControlPlaneEndpointReady`, `Paused`. |
| `PhysicalHostPool` | `ClaimsValid`: `True` with `PoolClaimValid`, `False` with `PoolGrantRevoked`. |

There are no `failureReason` or `failureMessage` fields. A terminal failure is `status.phase: Failed` plus `InfrastructureReady=False` with a reason.

## Phases and states

| Field | Values |
|---|---|
| `PhysicalHost.status.state` | `Available`, `InUse`, `Inspecting`, `Deploying`, `Ready`, `Cleaning`, `Onboarding`, `Error`. Empty until the first BMC contact. `Unknown` and `Enrolling` are defined but never set. See [State management](state-management.md). |
| `PhysicalHost.status.inspectionPhase` | `Pending`, `Booting`, `InProgress`, `Complete`, `Failed`, `Timeout`. The controller writes `Booting`, `Complete` and `Timeout`. |
| `PhysicalHost.status.inspection.phase` | `Pending`, `Booting`, `Complete`, `Timeout`, `Failed`, for the last onboarding run. See [Onboarding](physicalhost.md#onboarding). |
| `Beskar7Machine.status.phase` | `Pending`, `Inspecting`, `Provisioning`, `Provisioned`, `Failed`. `Provisioning` means the host is `Deploying`. |

## Labels and annotations you set

| Where | Key | Effect |
|---|---|---|
| any resource | `cluster.x-k8s.io/paused` annotation | Pauses reconciliation. A `Beskar7Machine` and a `Beskar7Cluster` also pause on `Cluster.spec.paused`. A `PhysicalHost` has no owning `Cluster`, so only the annotation counts. |
| `Beskar7Machine` | `infrastructure.cluster.x-k8s.io/force-release: "true"` annotation | Before deletion, skips the BMC power-off and boot clear. Use it only when the BMC is gone for good. |
| BMC credentials Secret | `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses`, `bmc-insecure-transport`, `bmc-ca-secret` annotations | Say where the credentials may be sent. See [Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc). |
| network data Secret | `network-data-host`, `network-data-consumer` annotations | See [`spec.networkDataSecretRef`](#specnetworkdatasecretref). |
| `PhysicalHost` | `topology.kubernetes.io/zone` label | Becomes a failure domain on the `Beskar7Cluster`. A machine with a failure domain claims only hosts with this label value. |
| `PhysicalHost` | `pool.beskar7.infrastructure.cluster.x-k8s.io/<pool>` label, any value | Puts the host in a pool. See [PhysicalHostPool](physicalhostpool.md#the-pieces). |

The controller owns the other annotations on a host (inspection and provisioning requests, each with a `-binding`). Do not set them.

## CAPI contract labels

The CRDs carry these labels, generated from kubebuilder markers on each type:

```yaml
metadata:
  labels:
    cluster.x-k8s.io/provider: infrastructure-beskar7
    cluster.x-k8s.io/v1beta2: v1beta2                 # Beskar7Cluster, Beskar7Machine, Beskar7MachineTemplate
    clusterctl.cluster.x-k8s.io: ""
    clusterctl.cluster.x-k8s.io/move-hierarchy: ""    # PhysicalHost only
```

- `cluster.x-k8s.io/v1beta2` names the contract version and tells Cluster API which apiVersion to use for beskar7 objects. `PhysicalHost` is not a contract resource and has none.
- `clusterctl.cluster.x-k8s.io` makes `clusterctl move` discover the CRD. A Helm or manifest install never runs clusterctl, so the CRDs carry it themselves.
- `clusterctl.cluster.x-k8s.io/move-hierarchy` is on `PhysicalHost` only. Nothing owns a host, so without it a move would leave every host behind. See [Installation](installation.md#clusterctl-move).

## Common types

`MachineAddress` has `type` (`Hostname`, `InternalIP`, `ExternalIP`, `InternalDNS` or `ExternalDNS`) and `address`. `ObjectReference` is the standard Kubernetes one.

## See also

- [State management](state-management.md)
- [Architecture](architecture.md)
- [Examples](https://github.com/beskar7/beskar7/tree/v0.17.0/examples)
