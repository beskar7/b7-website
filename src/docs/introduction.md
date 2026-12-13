# Concepts

> **Audience:** Operators · Developers

beskar7 is a Cluster API (CAPI) infrastructure provider for bare-metal machines. It manages the lifecycle of physical servers through six CRD kinds. This page explains what each kind represents and how they work together.

## PhysicalHost

`PhysicalHost` is the inventory record for a single bare-metal server. It carries the Redfish BMC connection details (`redfishConnection.address` + `redfishConnection.credentialsSecretRef`), the observed power state, any hardware requirements the server must satisfy, and the inspection report collected by the `beskar7-inspector` image after a PXE boot. A host moves through `Available`, `InUse`, `Inspecting`, `Deploying` and `Ready` while a `Beskar7Machine` holds it, and shows `Error` when something fails. On release it returns to `Available`, or goes through `Cleaning` first when `spec.cleaning.mode` is `Metadata`. See [State Management](state-management.md). The `ConsumerRef` field is the claim lock — only the `Beskar7MachineReconciler` writes it.

## Beskar7Machine

`Beskar7Machine` is the CAPI infrastructure-machine resource. One `Beskar7Machine` maps to one Kubernetes node. It finds a compatible `PhysicalHost`, claims it, triggers the inspection boot via Redfish + iPXE, validates the returned hardware report against `spec.hardwareRequirements`, and — once validation passes — writes a digest-pinned whole-disk image to the target disk and injects a per-host cloud-config into the image's `COS_OEM` partition before rebooting into it. The provisioning workflow is driven by `spec.inspectionImageURL`, `spec.targetImageURL`, and `spec.targetImageDigest` (or `spec.targetImageDigestURL`, a checksum file the controller reads once, before it claims a host). `Beskar7Machine` gets its bootstrap data (a Kairos `#cloud-config` carrying the cluster-join directives) from the CAPI `Machine` object's `spec.bootstrap.dataSecretName`; the manager serves that data over HTTPS at `GET /api/v1/bootstrap/{namespace}/{hostName}`, which the inspector — not the target OS — fetches and embeds into the image.

## Beskar7MachineTemplate

`Beskar7MachineTemplate` is consumed by `KubeadmControlPlane` and `MachineDeployment` objects to mint `Beskar7Machine` resources. It carries the same spec fields as `Beskar7Machine`. Templates survive `clusterctl move` through the owner reference to the `Cluster` that CAPI sets on every template a `KubeadmControlPlane` or `MachineSet` references; all six beskar7 CRDs carry the `clusterctl.cluster.x-k8s.io` label that makes `clusterctl move` discover them in the first place (see [Installation](installation.md#clusterctl-move)).

## Beskar7Cluster

`Beskar7Cluster` is the CAPI infrastructure-cluster resource. It tracks the control-plane endpoint (`spec.controlPlaneEndpoint`) and reports failure domains derived from the `topology.kubernetes.io/zone` label on the `PhysicalHost`s in its namespace. The `Beskar7ClusterReconciler` does not provision machines; it provides the cluster-level infrastructure binding that CAPI's core controller reads.

## Beskar7ClusterTemplate

`Beskar7ClusterTemplate` exists so beskar7 can be used from a Cluster API [`ClusterClass`](https://cluster-api.sigs.k8s.io/tasks/experimental-features/cluster-class/): the class points at one, and CAPI's topology controller creates a `Beskar7Cluster` per `Cluster` from it. Like `Beskar7MachineTemplate` it has no controller — templates are inert. Its `spec.template.spec` is normally empty, because the only field a `Beskar7Cluster` carries is the control-plane endpoint, which beskar7 does not discover — each cluster supplies its own via a `ClusterClass` variable patch or directly on `Cluster.spec.controlPlaneEndpoint`. See [Beskar7ClusterTemplate](beskar7clustertemplate.md).

## PhysicalHostPool

`PhysicalHostPool` is cluster-scoped and off by default (the manager's `--enable-host-pools` flag). It lets a `Beskar7Machine` that sets `spec.poolRef` claim a `PhysicalHost` in another namespace, while the hosts and their BMC Secrets stay in an admin namespace. Without a pool, a machine claims hosts in its own namespace only. See [PhysicalHostPool](physicalhostpool.md).

## How a node gets provisioned

1. A `Beskar7Machine` is created (by a `MachineDeployment` or directly).
2. The reconciler finds an `Available` `PhysicalHost` that matches the machine's `hostSelector` and failure domain, and claims it (sets `ConsumerRef`). With `hardwareRequirements.matchAt: Claim` it also skips hosts whose stored inspection report does not meet the requirements.
3. It mints a per-host bearer token and sets a one-time PXE boot flag via Redfish, then powers on the host.
4. The host PXE-boots the inspection image (`beskar7-inspector`), which posts hardware details to `POST /api/v1/inspection/{namespace}/{hostName}` on the manager.
5. The controller validates the report against `hardwareRequirements`. On failure the `Beskar7Machine` fails with `HardwareRequirementsNotMet`; delete and recreate it after you fix the requirements or the hardware.
6. On success the inspector fetches the machine's bootstrap data from `GET /api/v1/bootstrap/{namespace}/{hostName}`, streams the digest-verified whole-disk image to the target disk, injects the bootstrap data into the image's `COS_OEM` partition, and reboots the host into the provisioned OS via host firmware (no `kexec`). Once the inspector confirms the write with `POST /api/v1/provisioned/{namespace}/{hostName}`, the `Beskar7Machine` sets `Status.Ready = true` and the node joins the cluster.

## Where to go next

**Operators**

- [Installation guide](installation.md) — prerequisites, Helm install, manifest install, verification.
- [iPXE Setup](ipxe-setup.md) — DHCP and HTTP boot server configuration.
- [State Management](state-management.md) — PhysicalHost lifecycle and recovery.

**Developers**

- [Development setup](development-setup.md) — clone, build, test.
- [Architecture](architecture.md) — controller flow, callback endpoint, Redfish integration.
- [API Reference](api-reference.md) — every CRD field.
