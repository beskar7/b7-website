# Installation

This page installs beskar7 into an existing cluster. To build from source, see [Development setup](development-setup.md).

## Prerequisites

- Kubernetes v1.31+.
- [Cluster API](https://cluster-api.sigs.k8s.io/user/quick-start.html) v1.11+. The controller reads the `cluster.x-k8s.io/v1beta2` API.
- [cert-manager](https://cert-manager.io/docs/installation/) v1.16+. It issues the webhook and callback certificates. Skip this if you install with `clusterctl`, which installs it for you.
- A boot network that bare-metal hosts reach: DHCP and TFTP for iPXE, an HTTPS server for the inspector's kernel and initrd, and a dynamic boot service that maps each host's MAC to its boot nonce. See [iPXE setup](ipxe-setup.md).
- The [`beskar7-inspector`](https://github.com/beskar7/beskar7-inspector) boot files on that boot server.

```bash
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.16.2/cert-manager.yaml
kubectl get pods -n cert-manager    # wait until they are Running
```

## Install

Hosts reach the callback server on `:8082` while they PXE-boot, before they join any cluster network. The default address is cluster-internal and real hardware cannot reach it. Before you go to production, [set an external address](#configuration).

=== "Helm"

    ```bash
    helm repo add beskar7 https://beskar7.github.io/beskar7
    helm repo update
    helm install beskar7 beskar7/beskar7 --version 0.17.0 \
      --namespace capb7-system --create-namespace
    ```

    The chart version is the release version without the `v`. `helm search repo beskar7 --versions` lists what the repository serves.

    To expose the callback server to the provisioning network at install time:

    ```bash
    helm install beskar7 beskar7/beskar7 --version 0.17.0 \
      --namespace capb7-system --create-namespace \
      --set callback.service.type=LoadBalancer \
      --set bootstrap.urlBase=https://beskar7.example.com:8082 \
      --set 'callback.externalNames={beskar7.example.com}'
    ```

=== "clusterctl"


    Every release from v0.5.0 on publishes `infrastructure-components.yaml` and `metadata.yaml`, so `clusterctl init` installs beskar7 like any infrastructure provider. beskar7 is not in clusterctl's built-in list yet, so declare it in `~/.cluster-api/clusterctl.yaml`:

    ```yaml
    providers:
      - name: beskar7
        type: InfrastructureProvider
        url: https://github.com/beskar7/beskar7/releases/latest/infrastructure-components.yaml
    ```

    Then initialise the management cluster. `clusterctl` installs cert-manager and the core providers itself.

    ```bash
    export BESKAR7_BOOTSTRAP_URL_BASE=https://beskar7.example.com:8082   # optional
    clusterctl init --infrastructure beskar7
    ```

    `clusterctl init --infrastructure beskar7:<version>` pins a release.

    This install creates the `capb7-system` namespace, a `ClusterIP` Service `capb7-controller-manager` on `:8082`, and a cert-manager `Certificate` named `capb7-serving-cert`. To expose the callback server, patch the Service to `LoadBalancer` or `NodePort`, or put an Ingress in front. Then add the external name to the `Certificate`'s `spec.dnsNames` or `spec.ipAddresses`. If the management cluster has no route to the provisioning network, run a [callback-only manager](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance) there instead.

    `clusterctl upgrade` drops the changes you made to the `Certificate`, so make them again after every upgrade.

    To install a build from a source checkout, run `make clusterctl-override VERSION=v0.17.99-dev` in the [beskar7 repository](https://github.com/beskar7/beskar7), with a version no release uses. The major and minor version must be a series listed in `metadata.yaml`. It writes `~/.cluster-api/overrides/infrastructure-beskar7/v0.17.99-dev/`. The components then name the image `ghcr.io/beskar7/manager:v0.17.99-dev`, which does not exist, so add an `images:` entry for `infrastructure-beskar7` to your clusterctl config that points at the image you built. Then run `clusterctl init --infrastructure beskar7:v0.17.99-dev`. Never use a released version: clusterctl reads the override before GitHub, so it would replace that release in every later `clusterctl init`, `generate cluster` and `upgrade` on the machine.

=== "Manifest"

    ```bash
    kubectl apply -f https://github.com/beskar7/beskar7/releases/download/v0.17.0/beskar7-manifests-v0.17.0.yaml
    ```

    This applies the CRDs, RBAC and the controller Deployment into `capb7-system`, with the default `bootstrap.urlBase`. Do not apply `infrastructure-components.yaml` directly. It keeps `${…}` placeholders for `clusterctl` to fill in.

## Verify

```bash
kubectl get pods -n capb7-system
kubectl get certificate -n capb7-system
```

The controller pod should be `Running` within a minute, and the `Certificate` `Ready`.

## Configuration

For all Helm values, see [`values.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/charts/beskar7/values.yaml).

| Value | What it does |
|---|---|
| `bootstrap.urlBase` | Address hosts use to reach the callback server. Defaults to `https://capb7-controller-manager.<namespace>.svc:8082` (from `fullnameOverride`, default `capb7`), which hosts cannot reach. Set it to an external address. |
| `callback.service.type` | `ClusterIP` (default), `LoadBalancer` or `NodePort`. Or leave it and use your own Ingress. |
| `callback.externalNames`, `callback.externalIPs` | Names and IPs the serving certificate must cover. The host in `bootstrap.urlBase` must be one of them. The inspector has no way to skip certificate checks. |
| `callback.service.externalTrafficPolicy` | Set `Local` to keep each host's real source address. See [rate limiting](ipxe-setup.md#preserve-the-client-address-or-the-rate-limiter-will-bite). |
| `watchNamespaces` | Limit the manager to these namespaces. Empty watches all. |
| `networkPolicy.enabled` | Restrict traffic to the manager. Off by default. |
| `onboarding.timeout` | How long an [onboarding run](physicalhost.md#onboarding) may take. Default `10m`. |
| `hostPools.enabled` | Allow claims across namespaces through a [`PhysicalHostPool`](physicalhostpool.md). |
| `certManager.enabled` | `false` uses a self-signed serving certificate generated once. |

!!! warning
    Do not expose `:8082` to the internet. The `/boot` endpoint is protected only by a single-use nonce and a rate limit. Restrict it to the provisioning network with `loadBalancerSourceRanges`, a `NetworkPolicy` or a firewall.

With `certManager.enabled=false`, changing `callback.externalNames` or `callback.externalIPs` after the first install does not renew the certificate. Delete the Secret named in `certManager.certificate.secretName` to regenerate it.

## `clusterctl move`

With a [clusterctl install](#install) the provider inventory and labels are in place, and `clusterctl move` works as for any provider. The rest of this section is for Helm and manifest installs.

`clusterctl move` only follows CRDs that carry the `clusterctl.cluster.x-k8s.io` label. The beskar7 CRDs carry it already. `Beskar7Cluster`, `Beskar7Machine` and `Beskar7MachineTemplate` move through their owner references to the `Cluster`. A `PhysicalHost` has no owner, so its CRD also carries `clusterctl.cluster.x-k8s.io/move-hierarchy`. With it, every `PhysicalHost` in the namespace moves, together with the bootstrap-token Secret and inspection-result ConfigMap it owns.

Before you move a namespace:

1. **Install beskar7 on the target cluster first.** A Helm or manifest install is not in clusterctl's provider inventory, so clusterctl cannot check the target. It creates the objects there, and fails if the CRDs are missing.
2. **Bring the BMC credentials along.** The Secret in `credentialsSecretRef`, and any `caBundleSecretRef` Secret, belong to you, not to the host. Label them so clusterctl moves them:

    ```bash
    kubectl label secret bmc-credentials -n <namespace> clusterctl.cluster.x-k8s.io/move=""
    ```

    A moved Secret keeps its annotations. If you create one by hand on the target, copy the `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` annotation (and `bmc-insecure-transport`, if the source has it). Without them the moved hosts report `RedfishConnectionReady = False (CredentialsNotAuthorized)`. They stay `Ready` and their machines stay `Provisioned`. See [PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc).

3. **Re-apply the CRDs on an existing install.** `helm upgrade` never touches CRDs, so older ones lack the labels. See [Upgrading](upgrading.md).

What happens during the move:

- **Pausing.** `clusterctl move` sets `spec.paused: true` on the source `Cluster`. `Beskar7Cluster` and `Beskar7Machine` honour it, so nothing powers a host off during the move. It is cleared on the target afterwards.
- **`PhysicalHost` keeps reconciling.** It has no `Cluster` and ignores `spec.paused`. Only its own `cluster.x-k8s.io/paused` annotation pauses it. That is deliberate: a move never carries `.status`, so a moved host lands with an empty `status.state`. The controller sees that its consumer's `spec.providerID` names the host and restores `status.state: Ready` without calling the BMC. The paused `Beskar7Machine` therefore does not re-inspect hardware that is already serving.
- **Status is lost.** Only `spec` and `metadata` cross. `status.inspectionReport` and the run timestamps are not rebuilt. Save the report first if you want it: `kubectl get physicalhost <name> -o jsonpath='{.status.inspectionReport}'`.
- **Unclaimed hosts with `spec.cleaning.mode: Metadata`** are wiped again on the target before they become `Available`. See [Disk cleaning on release](physicalhost.md#disk-cleaning-on-release).
- **Only finished machines move.** `clusterctl move` refuses to start while any `Machine` has no `status.nodeRef`.
- **The source delete does not power the host off.** The mover sets the `clusterctl.cluster.x-k8s.io/delete-for-move` annotation before deleting the source `Beskar7Machine`. The controller then skips the power-off and the claim release, so the hardware keeps serving under the pair on the target.

To pause one `Beskar7Machine` or `Beskar7Cluster` on its own, annotate that object. Annotating the owning `Cluster` has no such effect (see [Beskar7Machine → Paused](beskar7machine.md#paused)).

```bash
kubectl annotate -n <namespace> beskar7machine <name> cluster.x-k8s.io/paused=""
kubectl annotate -n <namespace> beskar7machine <name> cluster.x-k8s.io/paused-   # unpause
```

Rehearse a move on a lab cluster before you rely on it for a live workload cluster.

## Verify release artifacts

What a release signs:

| Artifact | Signature | Releases |
|---|---|---|
| Container images (`manager`, `mock-redfish`, `mock-inspector`) | keyless [cosign](https://docs.sigstore.dev/) signature | `v0.4.0-alpha.9` and later |
| SPDX SBOM of the manager image | signed cosign attestation on the image. The same SBOM is the `sbom.spdx.json` asset. | `v0.4.0-alpha.9` and later |
| `checksums.txt` (SHA-256 of the manifests, `metadata.yaml` and the templates) | keyless cosign bundle, `checksums.txt.cosign.bundle` | `v0.17.0` and later. Earlier `checksums.txt` files are not signed. |
| Build provenance (SLSA) | none: the images are built without a provenance attestation | none |

Keyless signing binds each signature to the release workflow run that made it. There is no long-lived key. The identity is the workflow file at the release tag, so verify against the exact tag you install. Releases up to `v0.12.0` were built in `github.com/projectbeskar/beskar7`, later ones in `github.com/beskar7/beskar7`. Images before `v0.4.0-alpha.9` carry no signature.

Verify an image before you deploy it (`v0.13.0` and later):

```bash
TAG=v0.17.0
IMAGE=ghcr.io/beskar7/manager:$TAG
IDENTITY=https://github.com/beskar7/beskar7/.github/workflows/release.yml@refs/tags/$TAG

cosign verify "$IMAGE" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

# The SBOM attestation, manager image only:
cosign verify-attestation --type spdxjson "$IMAGE" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

For `v0.4.0-alpha.9` to `v0.12.0`, use `IMAGE=ghcr.io/projectbeskar/beskar7/beskar7:$TAG` and `IDENTITY=https://github.com/projectbeskar/beskar7/.github/workflows/release.yml@refs/tags/$TAG`.

For a release that ships `checksums.txt.cosign.bundle`, verify the checksum file, then the files it lists:

```bash
cosign verify-blob checksums.txt --bundle checksums.txt.cosign.bundle \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
sha256sum -c checksums.txt --ignore-missing
```

A failed verification means the artifact was not produced by this project's release workflow for that tag. Do not deploy it.

The `beskar7-inspector` boot files (`vmlinuz`, `initrd.img`) ship with `sha256sums.txt` and its signature, `sha256sums.txt.cosign.bundle`. The inspector's [install guide](https://github.com/beskar7/beskar7-inspector/blob/main/docs/install.md#verify-the-files) has the commands.

## Next steps

- [Quick start](quick-start.md): enrol a host and provision a node.
- [iPXE setup](ipxe-setup.md): DHCP, the HTTPS boot server and the dynamic boot service.
- [Cluster templates](cluster-templates.md): generate a whole cluster with clusterctl.
- [Concepts](introduction.md): the CRD kinds.
