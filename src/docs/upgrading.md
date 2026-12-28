# Upgrading beskar7

Find the section for the release you are on and read every section up to the one you are moving to. Each section lists only what you must do and what you will see change. Full detail is in the [CHANGELOG](https://github.com/beskar7/beskar7/blob/v0.17.0/CHANGELOG.md).

Target `v0.17.0`. Do not stop on `v0.6.0`: it cannot patch objects `v0.5.0` wrote (see [`v0.6.0` → `v0.6.1`](#v060-v061-unfreezes-objects)).

## How to upgrade

Every release follows the same order:

1. Apply the CRDs. Helm does not upgrade CRDs, and an old CRD silently drops new fields.
2. Upgrade the controller, and every callback-only instance (`--controllers=none`) with it. It is the same image.
3. Update the inspector only if the section says so.

=== "Helm"

    Replace `0.17.0` with the version you are moving to:

    ```bash
    helm repo update
    helm pull beskar7/beskar7 --version 0.17.0 --untar --untardir ./beskar7-0.17.0
    kubectl apply -f ./beskar7-0.17.0/beskar7/crds/
    helm upgrade beskar7 beskar7/beskar7 -n capb7-system --version 0.17.0 --reset-then-reuse-values
    ```

=== "Release manifest"

    The manifest lists the CRDs before the Deployment, so one apply does both:

    ```bash
    kubectl apply -f https://github.com/beskar7/beskar7/releases/download/v0.17.0/beskar7-manifests-v0.17.0.yaml
    ```

=== "clusterctl"

    ```bash
    clusterctl upgrade apply --infrastructure capb7-system/beskar7:v0.17.0
    ```

    clusterctl does not update a NetworkPolicy you applied by hand.

A controller restart does not interrupt provisioning. Avoid upgrading while a host is `Inspecting` or `Deploying`, because the inspector is writing a disk and calling back.

Skipping releases:

- From `v0.9.x` you can go straight to the latest. Do each section's manual steps, installing the target version wherever its commands name an older one.
- From `v0.8.x` or earlier, stop on `v0.9.x` first.
- From `v0.4.x`, `v0.5.0` and earlier, read the breaking sections below.

### Preserving your values across the upgrade

Do not use `helm upgrade --reuse-values`. It ignores the new chart's `values.yaml`, so keys added since your install are missing and the upgrade fails to render or drops a setting. Use one of these:

```bash
# Helm 3.14+: your overrides on top of the NEW chart's defaults.
helm upgrade beskar7 beskar7/beskar7 -n capb7-system --version 0.17.0 --reset-then-reuse-values

# Any Helm version: keep your settings in a file and pass it every time.
helm upgrade beskar7 beskar7/beskar7 -n capb7-system --version 0.17.0 -f my-beskar7-values.yaml
```

`helm get values beskar7 -n capb7-system` shows what you set.

## Matching the inspector to the controller

The controller and inspector share a versioned wire contract. A controller on contract `vN` needs an inspector that speaks `vN`. Within a major version changes are additive, so a controller tolerates an older inspector. It just lacks the newer capability. A `v5` controller (v0.16.0 and later) also works with any `v4.x` inspector, except for machines with `targetImageLayout: Generic`, which need `v5` (inspector v0.8.0 or later). PCI device requirements and the first boot started by beskar7 need `v5.1` and `v5.2` (inspector v0.9.0 or later). See the [backward-compatibility policy](inspector-contract.md#14-backward-compatibility-policy).

The running controller does not report its contract version. Look it up from the release:

| beskar7 release | contract |
|---|---|
| `v0.17.0` | `v5.2` |
| `v0.16.1`, `v0.16.0` | `v5` |
| `v0.15.1`, `v0.15.0` | `v4.6` |
| `v0.14.0` | `v4.5` |
| `v0.13.0`, `v0.12.0` | `v4.4` |
| `v0.11.0` | `v4.3` |
| `v0.4.0` to `v0.10.2` | `v4.2` |
| `v0.4.0-alpha.9` | `v4.2` |
| `v0.4.0-alpha.8` | `v4.1` |
| `v0.4.0-alpha.7` | `v4` |

From a source checkout of a tag from `v0.4.0-alpha.9` on: `git show v0.17.0:test/contract/VERSION`. Earlier tags: `git show v0.4.0-alpha.8:docs/inspector-contract.md | head -5`.

Inspector images are tagged by contract:

```bash
docker pull ghcr.io/beskar7/beskar7-inspector:contract-v5.2
```

That tag is inspector `v0.9.0`. `contract-v5` is `v0.8.0`, `contract-v4.6` is `v0.7.0`, `contract-v4.5` is `v0.6.0`, and `contract-v4.4` is `v0.5.1` and `v0.5.2`. Up to `v0.5.0` the image is `ghcr.io/projectbeskar/beskar7-inspector`. After updating the inspector, replace its `vmlinuz` and `initrd.img` on your boot server.

## `v0.16.1` → `v0.17.0`: contract `v5.2`, first boot started by beskar7

Apply the CRDs before the controller, as in [How to upgrade](#how-to-upgrade). `Beskar7Machine` and `Beskar7MachineTemplate` gain `spec.hardwareRequirements.pciDevices`. `PhysicalHost` gains `spec.inspection.policy` and, in `status.inspectionReport`, `pciDevices` and `pciDevicesError`.

The contract moves to `v5.2`. It only adds to `v5`, so the inspector you run today keeps working: it reboots the host into the installed OS itself, as before. Three features need inspector `v0.9.0` (`contract-v5.2`):

- **`hardwareRequirements.pciDevices`.** With an older inspector the requirement fails with "report lists no PCI devices". With `matchAt: Claim` the machine waits instead (`NoMatchingPhysicalHost`), because no report stored before the upgrade lists PCI devices. After you upgrade the inspector, inspect those hosts again, for example with a new [`spec.inspection.request`](physicalhost.md#onboarding).
- **The first boot started by beskar7.** The inspector powers the host off after it writes the disk, and the controller powers it on again once no [pre-boot hook](physicalhost.md#holding-a-boot) is left. The host stays `Deploying` until then, and the `InstalledOSBooted` condition says what it waits for. The BMC must be reachable at that point.
- **A `/dev/disk/by-id` or `/dev/disk/by-path` link as `targetDisk`.** An older inspector fails the run on it, so upgrade the inspector before you change a pin.

**Upgrade the controller first, then the inspector.** If a `v0.16.x` controller booted a host into inspector `v0.9.0`, let that host reach `Ready` before you upgrade the controller. Otherwise the new controller waits for a power-off that never comes, and after 5 minutes it forces off a host that is already running its OS, then powers it on again.

A host that fails `hardwareRequirements` now keeps its disk. `/bootstrap` answers `404` until the machine has accepted the host's inspection report. Before, the inspector could write the disk while the check was still running.

Check these before you upgrade:

- **Callback-only instances (`--controllers=none`).** Upgrade them too: an older one still serves the bootstrap data before the hardware check.
- **A long kernel command line.** The inspector's kernel keeps 2047 bytes of command line and used to drop the rest silently, a disk pin for example. `/boot` now answers `404` instead, the manager logs `kernel command line too long`, and the machine fails with `InspectionTimedOut`. Every install also takes 26 bytes more than with `v0.16.1`. The callback CA takes most of the space. **An install that only just fits today can get a `404` on every boot after the upgrade.** The new default certificate makes up for the 26 bytes. If you use another one, check it before you upgrade: see [Keep the callback CA small](ipxe-setup.md#keep-the-callback-ca-small).
- **A new default certificate.** The certificate cert-manager issues for the webhook and the callback server has no common name any more, which makes the callback CA smaller. As at every renewal, hosts that are being provisioned, cleaned or onboarded at that moment fail, so upgrade while there are none. Then:
    - `clusterctl upgrade` creates the `Certificate` `capb7-serving-cert` again without the changes you made to it. **If you added your external address by hand, add it again right after the upgrade**: until then hosts refuse the callback server. If you never added one, cert-manager keeps the old certificate until its next renewal, so have it issue the new one now: `kubectl delete secret capb7-webhook-server-cert -n capb7-system`.
    - `kubectl apply` also resets `spec.dnsNames`, so add your external names again. It keeps IP addresses you added.
    - Helm needs no extra step.
    - If you built iPXE with the default certificate (`TRUST=`), build it again with the new one.
    - If a callback-only instance uses a copy of the default certificate, copy the new files over.

    Certificates from your own CA and the chart's `certManager.enabled: false` don't change.

- **Manager downtime.** A new deployment now waits while the in-cluster manager is down, even if a callback-only instance still answers. The inspector waits for a limited time (30 minutes by default). After that it gives up, and the machine later fails with `DeploymentTimedOut`.
- **Onboarding cap.** At most 5 onboarding runs are in progress at once, `spec.inspection.request` runs included. Set the chart value `onboarding.maxConcurrent: 0` (flag `--max-concurrent-host-inspections=0`) to keep the old behaviour.
- **`insecureSkipVerify: true` together with `caBundleSecretRef`.** Remove one of the two from the `PhysicalHost`. If the credentials Secret doesn't carry `bmc-insecure-transport: "true"`, a machine that claimed such a host used to wait for that annotation (`WaitingForBMC`). If its inspection hasn't started, it now fails with `PhysicalHostError`.
- **Cleaning and onboarding timeouts.** A BMC that keeps refusing the boot now ends the run once `--cleaning-timeout` or `--onboarding-timeout` has passed.
- **`clusterctl generate cluster` without `--flavor`** now renders a kubeadm cluster on a cloud image. See [Cluster templates](cluster-templates.md).
- **Metrics alerts.** Some failed `Beskar7Cluster` reconciles used to count as successes. They now count as errors, so an alert on `beskar7_controller_reconciliation_total` or `beskar7_controller_errors_total` may fire more often.
- **State gauges.** A namespace whose last host, machine or cluster is deleted no longer has series for that kind, where it had zeros. An alert that compares one of these gauges to `0` stops matching there: use `absent()`, or `sum(...) or vector(0)`. See [Metrics](metrics.md#how-the-state-gauges-are-computed).
- **`status.addresses` is empty.** The controllers no longer read addresses from the BMC, because a BMC rarely knows the IP of the installed OS and usually reported placeholders such as `0.0.0.0`. `PhysicalHost.status.addresses` and `Beskar7Machine.status.addresses` stay in the API, empty, and the first reconcile after the upgrade clears what an earlier release stored. New `Machine`s get no addresses; the node's are on its `Node`. Cluster API doesn't clear a `Machine`'s addresses when the `Beskar7Machine` has none, so an existing `Machine` keeps the old ones. To remove them, use `kubectl edit machine <name> --subresource=status`.
- **Kairos clusters with several control-plane nodes need cluster-api-provider-kairos `v0.3.0` or later.** An older version lets another control-plane node join only if the `Machine` has an address, which it could get only from a BMC that reported the real one. `v0.3.0` uses the `Node`'s address instead. Upgrade it first. On a k0s cluster, then also remove the old addresses from the existing control-plane `Machine`s, as above, after the beskar7 upgrade and before you add or replace a control-plane node.

Coming from `v0.16.0` or earlier, go straight to `v0.17.0` and follow the sections below too.

## `v0.16.0` → `v0.16.1`: UEFI PXE boot, Kairos endpoint rule

An in-place controller upgrade with nothing to apply first: no CRD, API, RBAC, chart template or contract change (still `v5`), so keep your inspector. The one-time PXE boot now asks the BMC for UEFI when the BMC reports a boot mode; see [Hardware compatibility](hardware-compatibility.md).

The Kairos ClusterClasses `beskar7-kairos-k0s` and `beskar7-kairos-k3s` now reject a `controlPlaneEndpoint` change. A class you applied from `v0.16.0` doesn't have the rule: apply the class from the `v0.16.1` release again to get it.

## `v0.15.1` → `v0.16.0`: cloud images, onboarding runs, cluster templates

1. Apply the CRDs first. `Beskar7Machine` and `Beskar7MachineTemplate` gain `spec.targetImageLayout`.
2. Keep your inspector if you only use Kairos images. They get the same boot script as before. The contract moves to `v5`, and machines with `targetImageLayout: Generic` need inspector `v0.8.0` (`contract-v5`) or later. With an older one they fail with `InspectorContractUnsupported` before anything is written to the disk. See [Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

What you will see change:

- A new `spec.inspection.request` on an `Available`, unclaimed host now starts an [onboarding run](physicalhost.md#onboarding). A request you set on `v0.15.x` was never acted on, so such a host boots the inspector once after the upgrade. Remove the request first if you don't want that. The new `--onboarding-timeout` flag (default `10m`, chart value `onboarding.timeout`) ends a run with no report.
- `status.inspectionReport.contractVersion` must look like `v5` or `v4.6`. An older stored value that does not is cleared.
- A missing bootstrap Secret no longer fails a machine that is already provisioned.

New in this release: [cluster templates](cluster-templates.md) for `clusterctl generate cluster`.

## `v0.15.0` → `v0.15.1`: security fixes

Nothing to apply first: no CRD, RBAC, chart or contract change (still `v4.6`). Keep your inspector. The images fix six Go and `golang.org/x/net` advisories that every earlier release carries. Upgrade callback-only instances too.

From `v0.14.0` or earlier, go straight to `v0.15.1` and follow the sections below, including the `v0.15.0` CRDs.

## `v0.14.0` → `v0.15.0`: onboarding fields, NetworkPolicy opt-in

1. Apply the CRDs first. `PhysicalHost` gains `spec.inspection`, `status.inspection` and four `status.inspectionReport` fields. An old CRD drops the report fields without an error.
2. Keep your inspector. The contract moves to `v4.6`, which only adds `console=` and `loglevel=5` to the kernel command line. Any `v4.x` inspector ignores them.
3. If you install with `kubectl apply -k` or `kubectl apply -f`, delete the three old NetworkPolicies. The release manifests no longer ship them, and `kubectl apply` does not remove them. They never matched the manager pod, so traffic does not change. clusterctl removes them on upgrade, and Helm never had them.

   ```bash
   kubectl delete networkpolicy -n capb7-system \
     capb7-manager-network-policy capb7-allow-monitoring capb7-security-monitoring
   ```

   Do this before you enable the new policy (kustomize component `config/network-policy`, see [NetworkPolicy](security/configuration.md#networkpolicy)). It reuses the name `capb7-manager-network-policy`.

If you use the chart's policy (`networkPolicy.enabled`), you will see these changes:

- Metrics on `:8443` are allowed from any source, not only from namespaces labelled `name: monitoring`. A scrape still needs the metrics-reader ClusterRole.
- The policy selects the pod by the release's selector labels. `<release>-allow-monitoring` is gone.
- Egress allows TCP 6443 as well as 443, and the LDAP ports are dropped. `nodeProviderID.apiServerPorts` now defaults to `[]`.

If you applied the policy by hand on a clusterctl install, re-apply it from the new tag on every upgrade.

A rollback to `v0.14.0` keeps serving runs in flight. The controller does not start onboarding runs in `v0.15.x`, so you will not see an `Onboarding` host.

## `v0.13.0` → `v0.14.0`: host pools

1. Apply the CRDs first. The release adds the cluster-scoped `PhysicalHostPool` and new fields on `PhysicalHost` and `Beskar7Machine`.
2. Host pools stay off until you start the manager with `--enable-host-pools` (Helm `hostPools.enabled`, kustomize component `config/host-pools`). That adds a ClusterRole that reads `physicalhostpools` and `namespaces`. See [PhysicalHostPool](physicalhostpool.md).
3. The new `--namespace` flag scopes the manager like `--watch-namespaces=<ns>`. Setting both is a startup error.

Behaviour change, with host pools on or off: a host's inspection report is dropped when its wipe starts. In `v0.12.0` and `v0.13.0` it stayed.

- After its next release, a host with `spec.cleaning.mode: Metadata` has no report.
- A machine with `hardwareRequirements.matchAt: Claim` skips such a host and waits with `PhysicalHostAssociated=False` (`NoMatchingPhysicalHost`). Nothing inspects an `Available` host, so `matchAt: Claim` never matches a `Metadata` host.
- If you combine the two, pick hosts with `hostSelector` labels instead.

Change any `targetDisk` pin on a `Beskar7Machine` or `Beskar7MachineTemplate` to a kernel name (`/dev/nvme0n1`, `sda`), or leave it empty. The `v0.13.0` docs recommended `/dev/disk/by-id` and `by-path` pins. They fail the provisioning run, because the inspector has no udev ([#350](https://github.com/beskar7/beskar7/issues/350)). A kernel name can point at a different disk on a host with several disks of one kind. Inspector `v0.9.0` and later accept these links.

The contract moves to `v4.5`. Your `v0.5.2` inspector keeps working, and upgrading to `v0.6.0` is optional.

## `v0.12.0` → `v0.13.0`: moved to `github.com/beskar7`

The repositories moved from `github.com/projectbeskar` on 2026-11-18. This release changes where things are published and nothing else: no API, CRD, RBAC, contract or behaviour change. The old URLs redirect, and releases up to `v0.12.0` stay where they were.

| | Up to `v0.12.0` | From `v0.13.0` |
|---|---|---|
| Manager image | `ghcr.io/projectbeskar/beskar7/beskar7` | `ghcr.io/beskar7/manager` |
| Mock images | `ghcr.io/projectbeskar/beskar7/mock-redfish`, `…/mock-inspector` | `ghcr.io/beskar7/mock-redfish`, `ghcr.io/beskar7/mock-inspector` |
| Inspector image | `ghcr.io/projectbeskar/beskar7-inspector` (up to `v0.5.0`) | `ghcr.io/beskar7/beskar7-inspector` (`v0.5.1` and later) |
| Helm repository | `https://projectbeskar.github.io/beskar7` (no charts after `0.12.0`) | `https://beskar7.github.io/beskar7` |
| clusterctl provider URL | `https://github.com/projectbeskar/beskar7/releases/latest/infrastructure-components.yaml` | `https://github.com/beskar7/beskar7/releases/latest/infrastructure-components.yaml` |
| Signing identity | `github.com/projectbeskar/beskar7` release workflow | `github.com/beskar7/beskar7` release workflow |
| Go module | `github.com/projectbeskar/beskar7` | `github.com/beskar7/beskar7` |

What to do:

1. **Helm.** Switch the repository, then upgrade. There are no CRD changes.

   ```bash
   helm repo add beskar7 https://beskar7.github.io/beskar7 --force-update
   helm repo update
   helm upgrade beskar7 beskar7/beskar7 -n capb7-system --version 0.13.0 --reset-then-reuse-values
   ```

   If your values set `controllerManager.image.repository`, change it to `ghcr.io/beskar7/manager` (or your mirror) first. `--reset-then-reuse-values` keeps your value, and the old path has no `v0.13.0` image.

2. **Release manifest or kustomize.** Apply the new manifest. An overlay whose `images:` entry sets `newName: ghcr.io/projectbeskar/beskar7/beskar7` needs the new name.
3. **Callback-only instances** from your own manifests: set the image to `ghcr.io/beskar7/manager:v0.13.0`.
4. **Mirrors and admission policies** that copy or allow `ghcr.io/projectbeskar/…`: add `ghcr.io/beskar7/manager`, and `ghcr.io/beskar7/beskar7-inspector` if you mirror the inspector. Accept the new signing identity. The regexp in [Verify release artifacts](installation.md#verify-release-artifacts) accepts both orgs, but a policy pinned to the old identity rejects `v0.13.0`.
5. **clusterctl.** The old URL still works through GitHub's redirect. Update it anyway in `~/.cluster-api/clusterctl.yaml`:

   ```yaml
   providers:
     - name: beskar7
       type: InfrastructureProvider
       url: https://github.com/beskar7/beskar7/releases/latest/infrastructure-components.yaml
   ```

6. **Go code** that imports this module: change the import paths, then run `go get github.com/beskar7/beskar7@v0.13.0` and `go mod tidy`.

The inspector's boot files come from your boot server, so `inspectionImageURL` and `--cleaning-image-url` do not change. Inspector `v0.5.1` behaves like `v0.5.0`, and `v0.5.0` keeps working.

From `v0.11.0` or earlier, also do the [`v0.11.0` → `v0.12.0`](#v0110-v0120-disk-wipe-node-providerid-events) steps, and switch the Helm repository first.

## `v0.11.0` → `v0.12.0`: disk wipe, Node providerID, events

Two opt-in features, both off by default: a disk wipe when a `PhysicalHost` is released, and setting `Node.spec.providerID` on the workload cluster. Nothing changes until you turn one on. Every install needs the CRDs first, and the RBAC rules below if you maintain the manager's Role by hand.

From `v0.10.2` or earlier, also do [`v0.10.2` → `v0.11.0`](#v0102-v0110-network-data-claim-time-matching).

1. **Apply the CRDs first.** The changes are optional fields only: `PhysicalHost` gains `spec.cleaning` and `status.cleaning` (and a `Cleaning` state and `HostCleaned` condition), and `Beskar7Cluster` and `Beskar7ClusterTemplate` gain `spec.setNodeProviderID`. Upgrade callback-only instances to `v0.12.0` too. Their Role is unchanged.
2. **RBAC, only for a hand-maintained Role.** The generated role and the chart already carry both rules. Add:
    - `create` and `patch` on `events` in `events.k8s.io`, next to the core-group rule (still needed for leader election). Without it the PhysicalHost controller's events are dropped.
    - `patch` on `cluster.x-k8s.io` `clusters`, used only with `--enable-node-provider-id`.
3. **Before you set `spec.cleaning.mode: Metadata` on any host:**
    - Upgrade every callback-only instance to `v0.12.0`.
    - Serve inspector `v0.5.0`'s `vmlinuz` and `initrd.img`, and point `--cleaning-image-url` (Helm `cleaning.imageURL`) at their base URL. Without the URL, a `Metadata` host stays `Cleaning` with `HostCleaned=False` (`CleaningNotConfigured`). With an older inspector the run times out after `--cleaning-timeout` (default `20m`, Helm `cleaning.timeout`) and the host is held in `Error`.

   Setting `Metadata` on an `Available` host does not wipe it. The wipe runs at its next release. A host created with `Metadata`, or arriving through `clusterctl move`, is wiped once before it is first `Available`. The wipe is not a secure erase. See [Disk cleaning on release](physicalhost.md#disk-cleaning-on-release).

4. **Node providerID** needs `--enable-node-provider-id` (Helm `nodeProviderID.enabled`), and then only works for a `Beskar7Cluster` with `spec.setNodeProviderID: true`. Read [Setting `Node.spec.providerID`](security/index.md#setting-nodespecproviderid-on-workload-clusters) first. The per-distro image stages and `/oem/beskar7/provider-id` stay the default.

What you will see: a fourth controller, `beskar7machine-nodeproviderid`, in metrics and logs even with the flag off. Some `Ready`-path log lines moved to `V(1)`.

## `v0.10.2` → `v0.11.0`: network data, claim-time matching

Upgrade promptly: every earlier release carries Go standard library advisories GO-2026-6859 (an HTTP/1 server crash reachable through the callback, webhook and metrics servers) and GO-2026-6809 (`crypto/x509`).

From `v0.10.1` or earlier, do the sections between your release and `v0.10.2` first. From `v0.9.x` you can go straight to `v0.11.0`.

### 1. Apply the CRDs first

`PhysicalHost` gains `spec.networkDataSecretRef` (and a `NetworkDataReady` condition). `Beskar7Machine` and `Beskar7MachineTemplate` gain `spec.hardwareRequirements.matchAt` (`Inspection` or `Claim`, default `Inspection`). The chart's RBAC and the manager's RBAC do not change.

### 2. A callback-only instance reads Secrets live; upgrade it before its Role

Skip this step if you do not run a callback-only instance.

The instance now reads Secrets by name instead of caching them, so its Role needs only `get` on `secrets`. Order matters. An instance on `v0.10.2` or earlier under a `get`-only Role cannot sync its Secret cache, and its callback routes stop answering: no host can boot, report or fetch bootstrap data. The other order is safe.

1. Upgrade the instance to this release and restart it. Its flags do not change.
2. From a checkout of this release, apply the Role in every namespace its `--watch-namespaces` lists. If several instances share a Role, upgrade all of them first.

   ```bash
   kubectl apply -n <namespace> -k config/rbac/callback-only/watched-namespace
   ```

3. Check the grants (you need permission to impersonate). Expect yes, no, no:

   ```bash
   for verb in get list watch; do
     kubectl auth can-i "$verb" secrets -n <namespace> --as=system:serviceaccount:capb7-system:capb7-callback
   done
   ```

   Then PXE-boot a host and watch it reach `Ready`. The instance log should show no `forbidden`.

To go back to `v0.10.2` or earlier, apply that release's Role first, then move the instance.

### 3. Network data needs inspector `v0.4.0`

`PhysicalHost.spec.networkDataSecretRef` is optional. Before you set it on any host, upgrade the inspector to `v0.4.0` (contract `v4.3`) and replace the `vmlinuz` and `initrd.img` on your boot server. A `v4.2` inspector never fetches the network data. The host still installs without it, and `NetworkDataReady` reads `True` anyway.

Once you set the field:

- The Secret needs the annotation `beskar7.infrastructure.cluster.x-k8s.io/network-data-host: <host name>` and a non-empty `networkData` key of at most 64 KiB. Otherwise `NetworkDataReady` is `False`.
- A host with `NetworkDataReady` not `True` is not claimed. A machine already holding it waits with `InfrastructureReady=False (WaitingForNetworkData)`, and nothing is wiped.

### 4. Behaviour changes

- **A released host that ignores the graceful shutdown is forced off.** Deleting a `Beskar7Machine` whose host is `Ready` now waits until the host reads `Off`. If the host is still on 90 seconds after the request, the controller sends `ForcePowerOff` once. If the BMC cannot be reached, it releases the host after 30 more seconds. Machine deletion takes as long as the OS needs to shut down, and about two minutes at most. The `force-release` annotation still ends the wait. Allow for this in any timeout of your own around `Machine` removal.
- **`PhysicalHost` computes `status.bootstrap.url`.** The annotation `infrastructure.cluster.x-k8s.io/bootstrap-url` is retired, and the controller removes it. Tooling that sets it has no effect. Read `status.bootstrap.url`.
- **`matchAt: Claim` is opt-in.** A host is a claim candidate only if it already holds a report that meets `minCPUCores`, `minMemoryGB` and `minDiskGB`. When none does, the machine waits with `NoMatchingPhysicalHost`. See [Matching hardware at claim](beskar7machine.md#matching-hardware-at-claim-hardwarerequirementsmatchat-claim).
- **Metrics.** `beskar7_controller_beskar7machine_states_total` also counts `Provisioning` machines and machines with no phase. New `beskar7_controller_target_image_digest_*` series are listed under [metrics](metrics.md#target-image-digest-metrics).

Go code that embeds the reconcilers: `BootstrapURLBase` moved from `Beskar7MachineReconciler` to `PhysicalHostReconciler`.

Going back to `v0.10.2` needs no CRD step. The old controller ignores the new fields. Return the callback-only Role to `v0.10.2`'s first.

## `v0.10.1` → `v0.10.2`: security fixes, HTTP/1.1 only

A security release with no CRD, API, RBAC, chart or contract change (still `v4.2`). It is an in-place controller upgrade, so apply nothing first. Upgrade promptly: every earlier release carries 13 Go standard library advisories, four of them HTTP/2 server bugs that the callback endpoint (`:8082`) reached before checking any bearer token.

- From `v0.10.0`, do [`v0.10.0` → `v0.10.1`](#v0100-v0101-targetimagedigesturl) first. From `v0.9.x`, follow [`v0.9.x` → `v0.10.0`](#v09x-v0100-callback-integrity-bmc-transport-rbac) and install `v0.10.2` wherever it names `v0.10.1` or `v0.10.0`.
- Keep your inspector. On physical servers use `v0.3.4` or later.
- Upgrade callback-only instances in the same window. Until you can, firewall `:8082` to the provisioning network. The chart's NetworkPolicy (off by default) allows 8082 from any source.

What you will see: the callback endpoint (`:8082`), the webhook server (`:9443`) and the metrics endpoint (`:8443`) now advertise only `http/1.1` and never serve HTTP/2. There is no flag to turn it back on. A client that offers only `h2` is refused at the TLS handshake (`no application protocol`). That includes an Ingress or proxy in front of `:8082` set to speak only HTTP/2 to the manager. Set it to HTTP/1.1. See [HTTP/1.1 only](security/index.md#http11-only-on-the-callback-webhook-and-metrics-servers).

```bash
# The callback server now prints "1.1"; an earlier release prints "2".
curl --http2 -sk -o /dev/null -w '%{http_version}\n' https://<callback-host-and-port>/healthz
```

## `v0.10.0` → `v0.10.1`: targetImageDigestURL

Adds one optional field. Nothing is required unless you want it. From `v0.9.x`, go straight to `v0.10.1` through the [`v0.9.x` → `v0.10.0`](#v09x-v0100-callback-integrity-bmc-transport-rbac) steps.

- `Beskar7Machine` and `Beskar7MachineTemplate` gain `spec.targetImageDigestURL`, an `https://` URL of a `sha256sum`-style file the controller reads instead of you pasting the digest. See [Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl), and read the [trust trade-off](security/index.md#image-digest-from-a-checksum-url-targetimagedigesturl) first.
- `spec.targetImageDigest` is no longer required. A CEL rule requires exactly one of the two. Both set, or neither, is refused at admission.
- New status fields `status.targetImageDigest` and `status.targetImageDigestURL`, and an `InfrastructureReady` reason `WaitingForTargetImageDigest`.

Steps:

1. Apply the CRDs before the controller. If the stored CRD lacks `status.targetImageDigest`, the API server prunes the pin, and a machine that names its digest by URL never claims a host.
2. If you use the field, upgrade a callback-only instance to `v0.10.1` first. It serves `/boot`, which renders the digest. An instance on `v0.10.0` finds none and refuses the host.
3. The controller makes one HTTPS request per such machine and uses `HTTP_PROXY`/`HTTPS_PROXY` if set. The chart's NetworkPolicy allows TCP 443 and 8443. A checksum server on another port needs a rule of its own.
4. You cannot go back to an older controller while a machine uses `targetImageDigestURL`. Replace such machines with ones that set `spec.targetImageDigest` first.

Also fixed, nothing to do: a routine write conflict on `inspect-complete` and `timeout` no longer shows as `Reconciler error`, and a duplicate `inspect` request can no longer restart an inspection that already has its report. See [Inspection requests](physicalhost.md#inspection-requests).

## `v0.9.x` → `v0.10.0`: callback integrity, BMC transport, RBAC

No contract change (still `v4.2`) and no schema change to existing fields. `PhysicalHost` gains `status.bootstrap.bootNonceConsumedClientHash`, so the CRDs go first. Any `v4.2` inspector works. On physical servers use `v0.3.4` or later, which has the bare-metal NIC and storage drivers and reports a missing target disk at once ([Hardware Compatibility](hardware-compatibility.md#host-hardware-nics-and-storage)).

Do steps 2 to 4 before you upgrade. They are safe on `v0.9.x`. Steps 1, 5 and 6 apply to every install. Steps 7 and 8 apply only to the installs named in their headings.

### 1. Start from `v0.9.x`, not straight from `v0.8.x`

`v0.9.0` moved callback credentials into the per-host `<host>-bootstrap-token` Secret. `v0.9.x` carried runs in flight across that change. `v0.10.0` does not. A host whose credentials are still in the `v0.8.x` form gets `401` on every callback:

| Host state at the upgrade | What happens |
|---|---|
| `Inspecting` or `Deploying` | The inspector treats the `401` as fatal. The machine fails at its timeout (`InspectionTimedOut` or `DeploymentTimedOut`) and its `MachineHealthCheck` replaces it, or you delete it. |
| `InUse` | Nothing lost. The next reconcile mints fresh credentials and boots the host into the inspector. |
| `Ready`, or not claimed | Nothing. |

From `v0.8.x` or earlier, do [`v0.8.0` → `v0.9.0`](#v080-v090-bmc-credentials-endpoint-security-fixes) first and let `v0.9.x` reconcile every machine. See [troubleshooting issue 10](troubleshooting.md#inspection-or-bootstrap-callback-returns-401-unauthorized).

### 2. Write in-cluster BMC names fully qualified

The manager resolves a BMC hostname as an absolute DNS name and no longer uses its pod's DNS search path. IP addresses and names that resolve as written (`bmc-07.example.com`) are unaffected. An in-cluster BMC behind a Service, or a bare host name, must be written in full: `<service>.<namespace>.svc.cluster.local`, with your cluster domain. Do this in both places, and make them agree literally:

- each `PhysicalHost`'s `spec.redfishConnection.address`
- the credentials Secret's `bmc-addresses` annotation

```bash
kubectl annotate secret <credentials-secret> -n <namespace> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses="mock-redfish.my-ns.svc.cluster.local, 10.20.0.0/24"
kubectl patch physicalhost <host> -n <namespace> --type=merge \
  -p '{"spec":{"redfishConnection":{"address":"https://mock-redfish.my-ns.svc.cluster.local:8443"}}}'
```

A name you miss is not fatal. The host reports `RedfishConnectionReady=False` (`BMCUnreachable`), a `Beskar7Machine` waits (`WaitingForBMC`), and the host recovers once the name is fixed. See [troubleshooting issue 15](troubleshooting.md#beskar7machine-reports-waitingforbmc).

### 3. Name the CA Secret on the credentials Secret

For every host that sets `spec.redfishConnection.caBundleSecretRef`, annotate its credentials Secret with the name of that CA Secret. Use the CA your BMCs really chain to, not whatever a host says today. Hosts that share a credentials Secret but name different CA Secrets need separate credentials Secrets, or one shared CA Secret.

```bash
kubectl annotate secret <credentials-secret> -n <namespace> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret=<ca-secret>
```

A host whose CA Secret does not match is not contacted and reports `CredentialsNotAuthorized`. It keeps its state, and annotating the Secret recovers it within seconds. See [troubleshooting issue 17](troubleshooting.md#physicalhost-reports-credentialsnotauthorized).

### 4. Check for proxy variables on the manager

Up to `v0.9.x`, `HTTP_PROXY`/`HTTPS_PROXY` in the manager's environment (Helm `controllerManager.env`, or a patched Deployment) sent BMC connections through the proxy. From `v0.10.0`, BMC connections are direct unless you set `--bmc-proxy` (Helm `bmcProxy`).

```bash
# Prints nothing if no proxy variable is set on the Deployment:
kubectl get deployment capb7-controller-manager -n capb7-system \
  -o jsonpath='{range .spec.template.spec.containers[*].env[*]}{.name}{"\n"}{end}' | grep -i proxy
```

Also look at the running pod's spec, in case a variable arrives through `envFrom`. If you set none, do nothing. If your BMCs are reachable only through a proxy, set `--bmc-proxy=http://[user:password@]host[:port]` (or `https://`) with the upgrade in step 6. A `v0.9.x` manager does not know the flag. Differences from the environment variables:

- Every BMC connection goes through it. There is no `NO_PROXY`.
- The proxy resolves the BMC's name, so prefer IP addresses in `address` and `bmc-addresses`.
- Credentials for an `http://` BMC cross the proxy in clear. An `https://` BMC is tunnelled with `CONNECT`.
- An `https://` proxy is verified against the system roots. A proxy behind a private CA must be reached as `http://`.

A callback-only instance never connects to a BMC and rejects `--bmc-proxy`. See [Reaching BMCs through a proxy](security/configuration.md#reaching-bmcs-through-a-proxy).

### 5. Wait until no host is `Inspecting` or `Deploying`

```bash
kubectl get physicalhosts -A | grep -E 'Inspecting|Deploying'   # wait until this prints nothing
```

A run in flight does not survive. A callback signal written without a binding is dropped, the machine fails at its timeout, and a boot nonce consumed under `v0.9.x` is refused with `404` if the host retries. A callback-only instance left on `v0.9.x` writes unbound signals that the new controller drops, so upgrade it in the same window. A caught run ends in a timeout and is not reprovisioned. Its `MachineHealthCheck` replaces the machine, or you delete it.

### 6. Apply the CRDs, then upgrade

Follow [How to upgrade](#how-to-upgrade) for `v0.10.0`. Without the new CRD field, `/boot` serves a consumed nonce to nobody and a host that retries its chainload ends in `InspectionTimedOut`. Upgrade every callback-only instance in the same window.

For a BMC proxy (step 4) on a Helm install, add `--set bmcProxy=http://proxy.example.com:3128`. On a manifest install, add the flag to the Deployment. A later apply of a release manifest resets the arguments, so repeat this after every upgrade or keep it in a kustomize overlay.

```bash
kubectl patch deployment capb7-controller-manager -n capb7-system --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--bmc-proxy=http://proxy.example.com:3128"}]'
```

### 7. Move a callback-only instance to its own role

Only if you run `--controllers=none`. The repository now ships a least-privilege identity: ServiceAccount `capb7-callback` in `capb7-system`, plus a per-namespace Role and RoleBinding. The manager's own account can change Secrets, and this process sits on the provisioning network, so move it. From a checkout of the `v0.10.0` tag:

```bash
kubectl apply -k config/rbac/callback-only
kubectl apply -n <namespace> -k config/rbac/callback-only/watched-namespace   # once per namespace in --watch-namespaces
kubectl -n capb7-system create token capb7-callback --duration=24h > /etc/beskar7/token
```

Point the instance's kubeconfig at that account (`users[].user.tokenFile: /etc/beskar7/token`, refreshed before it expires) and restart it. It must run with `--watch-namespaces` listing exactly the namespaces you bound. Without it the cache lists cluster-wide, the Role forbids that, and the instance never becomes ready. See [iPXE setup](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance).

The callback server now reloads its serving certificate. After a renewal, new connections get the new certificate without a restart.

### 8. Rebuild a `config/rbac/namespace-scoped` kustomize install

Only for kustomize installs of that overlay. Helm's `watchNamespaces` is not affected. The old overlay set `namespace: capb7-system`, which moved every per-namespace watch Role into `capb7-system` so the manager held nothing in the namespaces it watches. The overlay no longer sets it. Rebuild your overlay from the recipe in its [README](https://github.com/beskar7/beskar7/blob/v0.16.0/config/rbac/namespace-scoped/README.md), set no `namespace:` in it, and check it as in [RBAC hardening → Verification](security/rbac-hardening.md#verification).

The manager also lost its cluster-wide read on `clusterroles` and `clusterrolebindings`. A chart install loses its `capb7-manager-clusterscope` pair on `helm upgrade`. A kustomize install of the namespace-scoped topology leaves two objects behind, because `kubectl apply` does not prune. Delete them:

```bash
kubectl delete clusterrolebinding manager-clusterscope-rolebinding
kubectl delete clusterrole manager-clusterscope-role
```

### 9. Check the result

```bash
# Prints nothing when all is well (steps 2 to 4):
kubectl get physicalhosts -A -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name}{"\t"}{.status.conditions[?(@.type=="RedfishConnectionReady")].reason}{"\n"}{end}' | grep -E 'CredentialsNotAuthorized|BMCUnreachable'
```

Hosts that report these recover on their own once you fix the name, annotation or proxy. It is not a terminal failure.

### Also in this release

- **`/boot` re-serves a consumed nonce only to the client that fetched it first, and only for 2 minutes.** The client is the connection's peer address, or the right-most untrusted `X-Forwarded-For` entry when the peer is in `--trusted-proxies` (Helm `callback.trustedProxies`). If a proxy or load balancer hides host addresses, all hosts share one address. Preserve the source address (Helm `callback.service.externalTrafficPolicy: Local`) or list the proxy. A host that retries later, or from another address, gets `404` and needs a new attempt. See [iPXE setup](ipxe-setup.md#preserve-the-client-address-or-the-rate-limiter-will-bite).
- **The callback token is cut to 5 minutes once the host is `Ready` or its machine fails terminally.** A tool of yours that reuses a run's token afterwards gets `401`.
- **A `<host>-bootstrap-token` Secret the host does not own is never used.** One you created by hand, or one a deleted host left behind, makes the `Beskar7Machine` report `InfrastructureReady=False` (`BootstrapCredentialsConflict`) until you delete it.
- **A claim restarts a host that is already on, and a release force-powers-off a host that was mid-run.** A `Ready` host is still shut down gracefully. The restart is not a clean shutdown, so do not leave a machine running something you care about as an available `PhysicalHost`.
- **`kubectl get beskar7clusters` shows the endpoint in effect** in its `Endpoint` column.
- **Removed** condition reasons `SecretGetFailed`, `SecretNotFound` and `MissingSecretData`, which nothing set. Only Go code importing `api/v1beta2` is affected.

## `v0.8.0` → `v0.9.0`: BMC credentials, endpoint, security fixes

No CRD-schema change and no contract change (still `v4.2`). Three things need you, and the first two go before the upgrade.

1. **Annotate every BMC credentials Secret.** A Secret named by `spec.redfishConnection.credentialsSecretRef` is used only if it says where its credentials may go. `v0.8.0` ignores the annotations, so add them first.

   - `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` (required): addresses separated by commas or whitespace. Allowed: IP addresses, CIDRs (IPv4 no wider than `/8`, IPv6 no wider than `/32`), hostnames, and `*.suffix` wildcards (not over a public suffix such as `*.com`). One malformed entry makes the whole list authorise nothing.
   - `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"`: also required when a host using the Secret has an `http://` address or `insecureSkipVerify: true`.

   Build each list from the addresses your BMCs really have. Do not copy what the `PhysicalHost` objects say today. Prefer IP addresses or fully qualified names under a domain you control ([Where the credentials may go](security/configuration.md#where-the-credentials-may-go)).

   ```bash
   kubectl annotate secret <credentials-secret> -n <namespace> --overwrite \
     beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses="10.20.0.0/24, bmc-07.example.com"
   # Only where a host uses http:// or insecureSkipVerify: true:
   kubectl annotate secret <credentials-secret> -n <namespace> --overwrite \
     beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport="true"
   ```

   A Secret you miss is not fatal. Its hosts report `RedfishConnectionReady=False` (`CredentialsNotAuthorized`) and keep their state. Annotating recovers them. See [troubleshooting issue 17](troubleshooting.md#physicalhost-reports-credentialsnotauthorized).

2. **Set the control-plane endpoint explicitly**, if you relied on discovery. `Beskar7Cluster` no longer derives it from a control-plane Machine's address. It comes from `Cluster.spec.controlPlaneEndpoint`, otherwise `Beskar7Cluster.spec.controlPlaneEndpoint`, and both need a host and a port. Without either, `ControlPlaneEndpointReady=False`. Running Machines are not affected. For a `ClusterClass`, template it through a variable or set it on the topology Cluster, as [`examples/clusterclass.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/clusterclass.yaml) does.

   ```bash
   kubectl get beskar7clusters -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,HOST:.spec.controlPlaneEndpoint.host,PORT:.spec.controlPlaneEndpoint.port'
   kubectl get clusters -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,HOST:.spec.controlPlaneEndpoint.host,PORT:.spec.controlPlaneEndpoint.port'
   ```

3. **Upgrade with no host `Inspecting` or `Deploying`.** Callback credentials now live only in the per-host `<host>-bootstrap-token` Secret. A run in flight gets `401` until the new leader reconciles its machine, then fails with `InspectionTimedOut` or `DeploymentTimedOut`. Tokens minted earlier stop working on `Ready` hosts, which is harmless. The `bootstrap-token` and `boot-nonce` annotations are removed from every `PhysicalHost`. `status.bootstrap` only mirrors the Secret, so a tool that wrote those annotations must use the Secret.

   ```bash
   kubectl get physicalhosts -A | grep -E 'Inspecting|Deploying'   # wait until this prints nothing
   ```

Then follow [How to upgrade](#how-to-upgrade) for `v0.9.0`, and check that no host reports `CredentialsNotAuthorized` and no `Beskar7Cluster` reports `ControlPlaneEndpointReady=False`.

Also in this release, nothing to do: `clusterctl move` is safe for provisioned clusters (see [`clusterctl move`](installation.md#clusterctl-move)), and a BMC credential rotation no longer fails a serving machine. New condition reasons are `CredentialsNotAuthorized` and `WaitingForHostAdoption`.

## `v0.7.0` → `v0.8.0`: Redfish fix, k0s image fix

No API or contract change (still `v4.2`). Apply the new CRDs. `Beskar7MachineTemplate` gains the optional `spec.template.metadata`.

- Hosts stuck in `Error` before inspection are fixed by upgrading. Earlier releases failed every read on a BMC that returns `OperatingSystem` as a link. Affected hosts recover on the next reconcile.
- **k0s users, this one is not delivered by the controller.** The shipped ProviderID example (`examples/kairos-k0s-providerid-stage.yaml`) made every k0s worker start a stray `k0s controller` from its second boot, leaving the node `NotReady`. The stage is baked into your target image, so rebuild the image with the corrected stage and re-provision affected workers. Images built from the example in `v0.4.4` through `v0.7.0` have the bug. For a node you cannot re-image yet, see [troubleshooting issue 16](troubleshooting.md#k0s-worker-goes-notready-after-a-reboot-and-never-rejoins-another-k0s-process-is-still-running). Control-plane nodes and k3s images are unaffected.

## `v0.6.x` → `v0.7.0`: Beskar7ClusterTemplate

Apply the new CRDs. No API, schema or contract change. The new CRD, `Beskar7ClusterTemplate`, lets a `ClusterClass` use beskar7 ([docs](beskar7clustertemplate.md)). If you skip the CRD apply, only `ClusterClass` use fails.

## `v0.6.0` → `v0.6.1`: unfreezes objects

No API, CRD or contract change. Upgrade the controller image.

`v0.6.0` cannot patch objects `v0.5.0` wrote. `v0.5.0` stored `True` conditions without a `reason`, and the `v0.6.0` CRDs require one, so the API server rejects every status patch:

```text
status.conditions[0].reason: Invalid value: "": conditions[0].reason in body should be at least 1 chars long
```

The object freezes. It still looks healthy in `kubectl get`, and the manager logs `Reconciler error` and `failed to patch ...` on every pass. `v0.6.1` repairs such conditions in place. To unfreeze without upgrading, clear them. They are derived state, so nothing is lost:

```bash
for kind in beskar7machine beskar7cluster physicalhost; do
  for obj in $(kubectl get "$kind" -n <namespace> -o name); do
    kubectl patch "$obj" -n <namespace> --subresource=status --type=merge -p '{"status":{"conditions":[]}}'
  done
done
```

## `v0.5.0` → `v0.6.x`: native conditions, `failureReason` removed

Breaking for anything that reads `status`. The API stays `infrastructure.cluster.x-k8s.io/v1beta2`, so no tear-down is needed. Apply the new CRDs before the new controller. No inspector or bootstrap-template change (contract stays `v4.2`). Install the current release, not `v0.6.0`.

What changes:

- **Conditions are native `metav1.Condition`.** There is no `severity` field, and every condition, `True` ones included, carries a `reason`.
- **`Beskar7Machine` and `Beskar7Cluster` gain `Ready` and `Paused` conditions.** CAPI mirrors `Ready` into the owning `Machine` or `Cluster`. See [Conditions and the CAPI mirror](api-reference.md#conditions-and-the-capi-mirror). `PhysicalHost` gains neither.
- **`HostAvailable` goes `False` (reason `HostClaimed`) while a consumer holds the host**, and back on release. A `kubectl wait --for=condition=HostAvailable` now sees that.
- **`status.failureReason` and `status.failureMessage` are gone.** A terminal failure is `status.phase: Failed` plus `InfrastructureReady=False` with a reason. The reason strings are unchanged (`InspectionTimedOut`, `InspectionFailed`, `DeploymentTimedOut`, `DeploymentFailed`, `HardwareRequirementsNotMet`, `InvalidHostSelector`, `BootstrapDataUnavailable`, `PhysicalHostError`). Switch scripts, dashboards and alerts:

  ```bash
  kubectl get beskar7machine -A -o json | jq -r '
    .items[]
    | select(.status.phase == "Failed")
    | [.metadata.namespace, .metadata.name,
       (.status.conditions[]? | select(.type=="InfrastructureReady") | .reason),
       (.status.conditions[]? | select(.type=="InfrastructureReady") | .message)]
    | @tsv'
  ```

- **`MachineHealthCheck` needs the v1beta2 schema and longer timeouts.** CAPI v1.11+ does not read `failureReason`. It sees a failed machine only through the mirrored `InfrastructureReady` condition and, while there is no Node, `nodeStartupTimeoutSeconds`. A machine still provisioning looks the same as a failed one, so both timeouts must outlast a whole provisioning run:

  ```yaml
  spec:
    checks:
      nodeStartupTimeoutSeconds: 2700   # --inspection-timeout + --deployment-timeout + 15m
      unhealthyMachineConditions:
        - type: InfrastructureReady
          status: "False"
          timeoutSeconds: 5400          # twice nodeStartupTimeoutSeconds
  ```

  CAPI v1.11+ also renamed the `MachineHealthCheck` fields (`spec.nodeStartupTimeout` → `spec.checks.nodeStartupTimeoutSeconds`, `spec.maxUnhealthy`/`unhealthyRange` → `spec.remediation.triggerIf.unhealthyLessThanOrEqualTo`/`unhealthyInRange`, `spec.unhealthyConditions` → `spec.checks.unhealthyNodeConditions`). Convert a hand-written one using [`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/machinehealthcheck.yaml). The derivation is in [Remediating with a `MachineHealthCheck`](beskar7machine.md#remediating-with-a-machinehealthcheck).

- **`Cluster.spec.paused` is now honoured**, as is the `cluster.x-k8s.io/paused` annotation on the `Beskar7Machine` or `Beskar7Cluster`. You no longer annotate beskar7 objects by hand before `clusterctl move`. The annotation on the `Cluster` object itself is no longer checked. If you paused that way, switch:

  ```bash
  kubectl patch cluster <name> -n <namespace> --type=merge -p '{"spec":{"paused":true}}'
  # or pause one object only:
  kubectl annotate beskar7machine <name> -n <namespace> cluster.x-k8s.io/paused=""
  ```

  `PhysicalHost` pauses on its own annotation only, as before.

- **Go API:** `Beskar7Machine.spec.providerID` is `string`, not `*string`. The YAML is unchanged.

A machine already `Failed` stays `Failed` ([Terminal failures](beskar7machine.md#terminal-failures)).

```bash
# 1. CRDs, then the controller. See "How to upgrade". From v0.8.x or earlier, stop on v0.9.x first.
# 2. Convert hand-maintained MachineHealthChecks (above).
# 3. Find the removed fields in your own tooling:
grep -rn "failureReason\|failureMessage" your-tooling/
```

## `v0.4.4` → `v0.5.0`: API renamed to `v1beta2`

Breaking. The four CRDs serve only `v1beta2`, the `v1beta1` schema renamed with no field change. There is no conversion webhook, so nothing carries over. Cluster API v1.11 or newer is required. No inspector or bootstrap-template change (contract stays `v4.2`).

Existing `v1beta1` objects cannot be read, and applying the new CRDs fails while `v1beta1` is a stored version. Tear down, replace, re-create:

```bash
# 1. Tear down. Deleting the Cluster releases the hosts. Wait for its Machines to disappear first.
kubectl delete cluster --all -A
kubectl delete physicalhost --all -A

# 2. Replace the CRDs.
kubectl delete crd beskar7clusters.infrastructure.cluster.x-k8s.io \
  beskar7machines.infrastructure.cluster.x-k8s.io \
  beskar7machinetemplates.infrastructure.cluster.x-k8s.io \
  physicalhosts.infrastructure.cluster.x-k8s.io
# then apply the v0.5.0 CRDs (chart crds/ directory or the release manifest)

# 3. Remove the v0.4.x install (it lives in beskar7-system) and install v0.5.0 into capb7-system:
#    helm uninstall beskar7 -n beskar7-system && kubectl delete namespace beskar7-system
#    helm install beskar7 beskar7/beskar7 --namespace capb7-system --create-namespace ...
#    (or `kubectl delete -f` the old manifest, then apply the new one / `clusterctl init`).

# 4. Re-apply your PhysicalHosts and cluster manifests with apiVersion v1beta2.
```

What changes on your side:

- Every manifest: `apiVersion: infrastructure.cluster.x-k8s.io/v1beta1` becomes `v1beta2`. That includes the `Cluster`'s `infrastructureRef` and the `Beskar7MachineTemplate` references in `KubeadmControlPlane` and `MachineDeployment`.
- **Components are renamed `capb7-…`** (Deployment and callback Service `capb7-controller-manager`, ServiceAccount `capb7-manager`, `capb7-webhook-service`, `capb7-serving-cert`). Update automation that names the old `beskar7-…` objects.
- **The install namespace is `capb7-system`** (was `beskar7-system`), and the default `--bootstrap-url-base` is `https://capb7-controller-manager.capb7-system.svc:8082`.
- The CRDs carry the `cluster.x-k8s.io/v1beta2: v1beta2` contract label (not `PhysicalHost`) and the clusterctl labels. Replacing the CRDs installs them, and the old manual `kubectl label … cluster.x-k8s.io/v1beta2-` step is moot. Read [Installation](installation.md#clusterctl-move) before moving a namespace.
- Release-manifest installs get a `capb7-controller-manager` Service for the callback server on `:8082`, so a manifest install can provision hosts. Webhook paths moved with the version, and the chart and manifest ship the matching configuration.
- `clusterctl init --infrastructure beskar7` works from `v0.5.0` on ([Installation](installation.md#install)).

## `v0.4.3` → `v0.4.4`: contract label, `hostSelector`

Apply the new CRDs first (they add `spec.hostSelector` to `Beskar7Machine` and `Beskar7MachineTemplate`), then the controller. No inspector change. The CRDs no longer claim the `cluster.x-k8s.io/v1beta2` contract, because on CAPI v1.11+ that made CAPI fail to read `status.failureDomains`. On Helm-installed CRDs, remove the label by hand. `helm upgrade` never touches CRDs, and `kubectl apply` does not strip a label it never recorded:

```bash
kubectl label crd beskar7clusters.infrastructure.cluster.x-k8s.io \
  beskar7machines.infrastructure.cluster.x-k8s.io \
  beskar7machinetemplates.infrastructure.cluster.x-k8s.io \
  physicalhosts.infrastructure.cluster.x-k8s.io \
  cluster.x-k8s.io/v1beta2-
```

Check: `kubectl get crd beskar7clusters.infrastructure.cluster.x-k8s.io -o jsonpath='{.metadata.labels}'` should leave only `cluster.x-k8s.io/v1beta1: v1beta1`. Failure-domain placement then works on CAPI v1.11+.

## `v0.4.2` → `v0.4.3`: hosts can be provisioned more than once

No API, CRD or contract change, and no manual step. Upgrade normally. Before `v0.4.3`, a released host kept its old inspection and deploy timestamps, so the next machine to claim it failed within seconds with `InspectionTimedOut`. That hit `MachineDeployment` replacements, rebuilds on the same hosts and `MachineHealthCheck` remediation. Affected hosts recover on their own once the new controller runs. A `Beskar7Machine` already marked `InspectionTimedOut` is terminal: delete and recreate it.

## `v0.4.1` → `v0.4.2`: one-time step for `kubectl apply` installs

No API, CRD or contract change. Helm users upgrade normally.

If you installed with `kubectl apply -f beskar7-manifests-*.yaml`: up to `v0.4.1` the manifest put an immutable, per-release version label in `Deployment.spec.selector`, so re-applying never worked (`spec.selector ... field is immutable`). The same label in the webhook Service selector could leave it with no endpoints, which blocks every `Beskar7Cluster` create, update and delete. `v0.4.2` removes the label. Getting there needs one manual step, and your CRs and hosts are untouched:

```bash
# 1. Delete the two objects whose selectors changed.
kubectl -n beskar7-system delete deployment beskar7-controller-manager
kubectl -n beskar7-system delete service beskar7-webhook-service

# 2. Apply the new manifest.
kubectl apply -f https://github.com/beskar7/beskar7/releases/download/v0.4.2/beskar7-manifests-v0.4.2.yaml

# 3. Confirm the webhook Service has an endpoint.
kubectl -n beskar7-system get endpoints beskar7-webhook-service
```

A `Beskar7Cluster` stuck deleting clears once admission works again. Do not remove its finalizer by hand.

## `v0.4.0` → `v0.4.1`: chart fix

No CRD or contract change. The `v0.4.0` chart failed to upgrade with `--reuse-values` (`nil pointer evaluating interface {}.service`), because the `callback` and `bootstrap` maps were missing. `v0.4.1` tolerates that. Upgrade with `--reset-then-reuse-values`.

Worth checking: `/boot` is rate-limited per source address. A LoadBalancer or NodePort Service with the default `externalTrafficPolicy: Cluster` SNATs every host to a node IP, so the whole fleet shares one 1 r/s bucket. Set `callback.service.externalTrafficPolicy: Local` or `callback.trustedProxies`. See [iPXE setup](ipxe-setup.md).

## `v0.4.0-alpha.9` → `v0.4.0`: no API changes

A straight image and chart upgrade. `--devel` is no longer needed.

If you run templated `MachineDeployment` pools, the per-host ProviderID stage documented before `v0.4.0` never ran, because Kairos ignores a `stages:` block in `#cloud-config`. Use the yip config baked into the target image: [`examples/kairos-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-providerid-stage.yaml). Nodes that joined without it keep `k3s://<hostname>`. `Node.spec.providerID` is immutable, so re-provision them to get `b7://<ns>/<host>`.

## `v0.4.0-alpha.8` → `v0.4.0`: breaking

Contract `v4.2` is frozen. Upgrade the inspector to a `contract-v4.2` build. A `v4.1` inspector keeps working but will not write `/oem/beskar7/provider-id`. Edit existing CRs before applying the new CRDs, or they fail validation:

1. **`caBundleSecretRef` is a string, not an object.** Find affected hosts:

   ```yaml
   # BEFORE (alpha.8 and earlier)
   caBundleSecretRef:
     name: my-bmc-ca
   # AFTER
   caBundleSecretRef: my-bmc-ca
   ```

   ```bash
   kubectl get physicalhosts -A -o json \
     | jq -r '.items[] | select(.spec.redfishConnection.caBundleSecretRef | type == "object")
              | "\(.metadata.namespace)/\(.metadata.name) -> \(.spec.redfishConnection.caBundleSecretRef.name)"'
   ```

2. **`Beskar7Machine.spec.configurationURL` was removed.** It was never consumed. Remove it from manifests and templates: `grep -rn "configurationURL" your-manifests/`.
3. **Numeric fields are `int32`** (`minCPUCores`, `minMemoryGB`, `minDiskGB`, `cores`, `threads`, `sizeGB`). Only matters if you generate manifests programmatically.

Then apply the CRDs, upgrade the controller, and replace the inspector artifacts on your boot server:

```bash
REL=https://github.com/beskar7/beskar7-inspector/releases/latest/download
curl -fsSLO $REL/vmlinuz && curl -fsSLO $REL/initrd.img && curl -fsSLO $REL/sha256sums.txt
sha256sum -c sha256sums.txt --ignore-missing
```

## Older releases

- **Earlier `v0.4.0-alpha.*`:** upgrade to the latest alpha directly. There is no skip-version path between alphas, and several contain breaking API changes. Read the CHANGELOG entries between your version and the target, listed under Changed → BREAKING.
- **`v0.3.x` → `v0.4.x`:** there is no in-place upgrade. The provisioning model changed to iPXE inspection plus a digest-pinned whole-disk image write, and the v0.3 fields (`osFamily`, `imageURL`, `configURL`, `provisioningMode`, `bootMode`) are gone. Stand up v0.4 alongside and re-provision hosts into it.

## Rolling back

Roll the controller back with `helm rollback`. CRDs do not roll back, and a CRD that was narrowed (for example `caBundleSecretRef` object to string) rejects an older controller's writes. To roll back across a breaking CRD change, re-apply the CRDs from the older release tag first.

## Troubleshooting an upgrade

| Symptom | Likely cause |
|---|---|
| `unknown field "spec.targetImageDigest"` | The CRDs are older than the controller. Apply the CRDs first. |
| CRs rejected on CRD apply | Fix the CRs before upgrading. See the breaking sections above. |
| Hosts provision but Machines stay `Provisioned` | ProviderID mismatch. See [Troubleshooting: Node not associated](troubleshooting.md#capi-machine-stuck-at-provisioned-never-reaches-running-node-not-associated). |
| Inspector never posts a report | Contract mismatch. Check `contract-version.txt`. |
| `conditions[0].reason in body should be at least 1 chars long`, or status frozen | `v0.6.0` cannot patch conditions `v0.5.0` wrote. See [`v0.6.0` → `v0.6.1`](#v060-v061-unfreezes-objects). |
| `.status.failureReason` reads empty | Expected from `v0.6.0`. Read `.status.phase` and the `InfrastructureReady` condition. See [`v0.5.0` → `v0.6.x`](#v050-v06x-native-conditions-failurereason-removed). |
| `MachineHealthCheck` stopped remediating | Its `unhealthyConditions` and `maxUnhealthy` are v1beta1 fields CAPI v1.11+ ignores. See [`v0.5.0` → `v0.6.x`](#v050-v06x-native-conditions-failurereason-removed) and [`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/machinehealthcheck.yaml). |
