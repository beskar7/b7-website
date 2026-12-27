# Beskar7Machine

`Beskar7Machine` is the Cluster API infrastructure machine. It claims one `PhysicalHost`, boots it into the inspector, has the inspector write your OS image, and reports the host as a node. One `Beskar7Machine` is one Kubernetes node. You rarely write one by hand: a [`Beskar7MachineTemplate`](beskar7machinetemplate.md) creates them.

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: Beskar7Machine
metadata:
  name: control-plane-01
  namespace: default
  labels:
    cluster.x-k8s.io/cluster-name: production-cluster
spec:
  inspectionImageURL: "https://boot-server.local/inspector"
  targetImageURL:     "http://boot-server.local/images/kairos-alpine-v2.8.1.raw"
  targetImageDigest:  "sha256:<64-hex-digest-of-the-image>"
  hardwareRequirements:
    minCPUCores: 4
    minMemoryGB: 16
    minDiskGB:   100
  hostSelector:
    matchLabels:
      node-role: control-plane
```

Namespaced, category `cluster-api`. `clusterctl move` moves a machine through its owner reference to the `Machine` (see [Installation](installation.md#clusterctl-move)). The full field reference is in the [API Reference](api-reference.md#beskar7machine).

## Fields

| Field | Type | Default | What it does |
|---|---|---|---|
| `inspectionImageURL` | string | required | Base URL that serves the inspector's `vmlinuz` and `initrd.img`. Matches `^https?://[^\s]+$`. |
| `targetImageURL` | string | required | The whole-disk raw OS image. Matches `^https?://[^\s]+$`. |
| `targetImageDigest` | string | | `sha256:<64 hex>` of the image. The inspector refuses a mismatch ([inspector contract](inspector-contract.md) §8.1). |
| `targetImageDigestURL` | string | | HTTPS URL of a checksum file, instead of the digest. Max 2048 characters. See [below](#naming-the-digest-by-url-targetimagedigesturl). |
| `targetImageLayout` | `Kairos` or `Generic` | `Kairos` | Where the per-host data goes on the disk. `Generic` is for cloud images. Immutable on a machine. See [below](#cloud-images-targetimagelayout-generic). |
| `targetDisk` | string | smallest eligible disk | Disk to write to: a kernel name (`/dev/nvme0n1`, `sda`) or, with inspector `v0.9.0` or later, a `/dev/disk/by-id` or `/dev/disk/by-path` link. An older inspector fails the run on a link. A link, unlike a kernel name, does not move to another disk between boots. The inspector aborts if the disk is missing or not eligible. |
| `staticIP` | string | DHCP | Static address for the provisioning NIC, as `<ip>::<gw>:<mask>[:<dns>]`, for example `192.168.150.10::192.168.150.1:255.255.255.0`. |
| `hardwareRequirements` | object | none | `minCPUCores`, `minMemoryGB`, `minDiskGB` (each at least 1), `pciDevices` and `matchAt`. |
| `hardwareRequirements.pciDevices` | list | none | PCI devices the host must have, such as GPUs. At most 16 entries. Needs inspector `v0.9.0`. See [below](#pci-device-requirement). |
| `hardwareRequirements.matchAt` | `Inspection` or `Claim` | `Inspection` | When the minimums are checked. See [below](#matching-hardware-at-claim-hardwarerequirementsmatchat-claim). |
| `hostSelector` | label selector | any host | Only claim hosts with matching labels. |
| `poolRef` | string | none | Claim from a `PhysicalHostPool`, possibly in another namespace. Immutable on a machine. See [PhysicalHostPool](physicalhostpool.md). |
| `providerID` | string | | Set by the controller when the host is `Ready`. Do not set it. |

Set exactly one of `targetImageDigest` and `targetImageDigestURL`. A CRD rule enforces this, so it applies to templates too.

`minDiskGB` is checked against the sum of all inspected disks. Two 100 GB disks satisfy `minDiskGB: 150`. No field checks the size of the one target disk.

## Cloud images: `targetImageLayout: Generic`

`targetImageLayout` says where the inspector puts the bootstrap data, provider ID and network data after it writes the image:

| Layout | Where | Images |
|---|---|---|
| `Kairos` (default) | The image's `COS_OEM` partition. | Kairos |
| `Generic` | A cloud-init config drive: an 8 MiB partition labelled `CIDATA` that the inspector adds at the end of the disk. | Ubuntu, Debian and RHEL-like cloud images |

```yaml
spec:
  targetImageURL:    "http://boot-server.local/images/ubuntu-24.04-server-cloudimg-amd64.raw"
  targetImageDigest: "sha256:<64-hex-digest-of-the-raw-image>"
  targetImageLayout: Generic
```

You cannot change the layout of an existing machine. Unset and `Kairos` count as the same value.

!!! note
    This layout has run end to end in the maintainers' VM lab with Ubuntu 24.04, Debian 13 and Rocky Linux 9. Try it on a few of your own hosts first.

### What it needs

| Requirement | Otherwise |
|---|---|
| Inspector `v0.8.0` (contract `v5`) or later. | `InspectorContractUnsupported`, before anything is written to the disk. |
| An owner `Machine` whose name is a single DNS label: lowercase letters, digits and `-`, at most 63 characters, no dots. | `InvalidMachineHostname`, before a host is claimed. |
| A bootstrap Secret in `cloud-config` format. A Secret without a `format` key passes. | `BootstrapFormatUnsupported`, right after the claim. |

All three failures are terminal. `Kairos` machines are not checked for any of them.

Cluster API shortens the Machine names it generates for a `MachineDeployment` or a `KubeadmControlPlane` to 63 characters. For those, only a dot in the cluster or pool name fails them.

### Picking an image

- It must be a raw whole-disk image. Convert a qcow2 with `qemu-img convert -O raw`, and pin the digest of the raw file.
- Its cloud-init must have `NoCloud` in its datasource list. Images built for one cloud, such as Ubuntu's AWS or Azure images, ignore the config drive.
- Its kernel must have drivers for the host's NIC and disk controller. Some cloud images ship a smaller kernel for virtual machines. Debian's `genericcloud` image leaves out most physical NIC drivers. Use Debian's `generic` image instead. The machine still reaches `Provisioned` with the wrong image, because the inspector reports before the OS boots.
- Use a GPT image on disks over 2 TiB.

### Node name and provider ID

The config drive's `meta-data` carries `local-hostname` (the `Machine`'s name) and `provider-id` (`b7://<namespace>/<host>`). Cluster API's kubeadm bootstrap provider renders cloud-init jinja templates, so one `KubeadmConfigTemplate` can read both per host:

```yaml
joinConfiguration:
  nodeRegistration:
    name: "{{ ds.meta_data.local_hostname }}"
    kubeletExtraArgs:
      - name: provider-id
        value: "{{ ds.meta_data.provider_id }}"
```

Instead of the `provider-id` argument, you can let [the controller set it](#the-controller-sets-it-opt-in). A worker pool example is [`examples/generic-cloud-image.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/generic-cloud-image.yaml).

The config drive has no file permissions, so the join secret in `user-data` is readable by anyone who can mount it. On the installed OS that is root. See [Security](security/index.md#what-is-not-enforced). The wire details are in the [inspector contract §9.5](inspector-contract.md#95-generic-layout-v5).

## Naming the digest by URL: `targetImageDigestURL`

The image may travel over plain HTTP, so the digest is the only thing that vouches for it. Instead of pasting it, you can point at a checksum file and let the controller read it:

```yaml
spec:
  targetImageURL:       "http://boot-server.local/images/kairos-alpine-v2.8.1.raw"
  targetImageDigestURL: "https://boot-server.local/images/kairos-alpine-v2.8.1/SHA256SUMS"
```

With a pasted digest, you decide which image is trusted. With a URL, whoever can write that file decides. TLS protects the connection, not the file. Use the URL form when the same process publishes the image and the file, on a host you control. Point it at a versioned file that never changes (`.../kairos-alpine-v2.8.1/SHA256SUMS`, not `.../latest/SHA256SUMS`), or machines in one `MachineDeployment` can end up with different images.

The file can contain GNU `sha256sum` lines (`<64 hex>  <name>` or `<64 hex> *<name>`), BSD lines (`SHA256 (<name>) = <64 hex>`), or one bare 64-hex digest. Blank lines and `#` lines are ignored. The controller uses the entry named like the last path segment of `targetImageURL`. It is an error if there is no such entry, two entries disagree, or the entry is not a SHA-256 digest.

When the controller reads it:

- Once per machine, before the machine claims a host. A URL that does not resolve never holds hardware.
- The result goes to `status.targetImageDigest`, and `/boot` hands that pinned digest to the inspector as `beskar7.target-digest`. A later change to the file only affects machines created after it.
- If you change `targetImageDigestURL` while the machine has no host, the controller resolves the new URL. Once it holds a host, the pin stays. Delete the machine and let its owner create a replacement.
- Once the host has been `Ready`, the file is never read again.

If it does not resolve, the machine reports `InfrastructureReady=False` with reason `WaitingForTargetImageDigest`. This is not terminal. The message names the URL's host and one reason (`HTTP 404`, `no entry for "<name>"`, `TLS certificate not trusted`, `timed out after 10s`, and so on). The controller retries after 30 seconds, then 1, 2, 4 and every 5 minutes. Fixing the file is picked up at the next attempt.

Limits of the fetch:

- HTTPS only, certificate checked against the manager's system roots (a private CA must be in the image), TLS 1.2 or later.
- No credentials in the URL, status `200` only, 10 seconds total, body at most 64 KiB.
- At most 3 redirects, each to the same scheme, host and port.
- The manager's `HTTPS_PROXY` and `NO_PROXY` apply. See [Security](security/index.md#image-digest-from-a-checksum-url-targetimagedigesturl).

## Steering the claim: `hostSelector` and failure domains

A machine claims the first `Available` `PhysicalHost` in its namespace. Two things narrow that, and both must match:

- `spec.hostSelector` is a label selector (`matchLabels` and `matchExpressions`) over the host's labels. Give a control plane and a worker pool different labels and they draw from separate hosts. See [`examples/host-selector.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/host-selector.yaml).
- `Machine.spec.failureDomain` restricts the claim to hosts with that `topology.kubernetes.io/zone` label. A host without the label is never a candidate.

```yaml
# on the PhysicalHosts
metadata:
  labels:
    node-role: control-plane
---
# in the Beskar7MachineTemplate
spec:
  template:
    spec:
      hostSelector:
        matchLabels:
          node-role: control-plane
```

Placement applies to a fresh claim only. A host the machine already holds is never re-checked, so relabelling moves future claims, not running nodes.

If hosts are `Available` but none fits, `PhysicalHostAssociated=False` carries `NoMatchingPhysicalHost`. An empty inventory reports `WaitingForPhysicalHost`. The machine retries every minute, and sooner when a host becomes `Available`. A selector that cannot be parsed, such as an unknown operator, is terminal: `InvalidHostSelector`.

## Matching hardware at claim: `hardwareRequirements.matchAt: Claim`

| `matchAt` | Behaviour |
|---|---|
| `Inspection` (default) | The minimums are checked against the report of this claim's own inspection. A miss is terminal: `HardwareRequirementsNotMet`. The disk is untouched: the inspector gets the bootstrap data, and starts writing, only after the check passes. In `v0.16.1` and earlier it did not wait for the check, so a miss could still erase the disk. |
| `Claim` | The minimums also filter the claim. Only a host that already has an inspection report meeting them is a candidate. |

```yaml
spec:
  hardwareRequirements:
    matchAt: Claim
    minCPUCores: 16
    minMemoryGB: 64
```

A host gets a report from an earlier claim or from an [onboarding run](physicalhost.md#onboarding). A host with neither is skipped. Releasing a host keeps its report, but a wipe drops it. So a host with `spec.cleaning.mode: Metadata`, which includes every `PhysicalHostPool` member, needs a new onboarding run after each wipe before it matches.

When no host qualifies, the machine waits with `NoMatchingPhysicalHost`. The message says how many hosts were skipped for having no report and how many for a report that falls short. This is not terminal. The fresh report from the claim's own run is still validated after inspection, and a miss there is terminal. `matchAt: Claim` does nothing unless a minimum or a `pciDevices` entry is set.

A `pciDevices` entry filters the claim too, so a host whose stored report lists no PCI devices is skipped. That includes every report stored before you upgraded the controller and the inspector to handle `pciDevices`: inspect those hosts again, for example with a new [onboarding request](physicalhost.md#onboarding). The wait message counts these hosts apart from those that fall short.

## PCI device requirement

*From v0.17.0.* `spec.hardwareRequirements.pciDevices` asks for PCI devices, such as GPUs or DPUs, by the raw IDs in the inspection report. It needs an inspector at contract `v5.1` or later (inspector `v0.9.0`).

```yaml
spec:
  hardwareRequirements:
    pciDevices:
      - vendorID: "10de"     # NVIDIA
        classCode: "0302"    # 3D controllers, any programming interface
        minCount: 2
      - vendorID: "15b3"     # Mellanox
        deviceID: "101d"     # ConnectX-6 Dx
        minCount: 1
```

- Each entry sets `minCount` (at least 1) and at least one of `vendorID`, `deviceID` and `classCode`. There can be at most 16 entries.
- A device counts for an entry when it matches every field the entry sets. `vendorID` and `deviceID` match exactly. `classCode` is a prefix of 2, 4 or 6 digits. All are lower-case hex without `0x`. Quote them, because YAML reads `0302` as a number.
- Every entry must be met. Entries are counted apart, so one device can count towards several.
- The report lists PCI functions, not cards. A GPU often has an audio function with the same vendor ID, and a two-port NIC has two functions, so set `classCode` or `deviceID` too, not only `vendorID`. SR-IOV virtual functions count.
- `lspci -nn` on a host prints the class, vendor and device IDs.

A report that lists no PCI devices fails every entry with `report lists no PCI devices`, because it says nothing about the hardware: the inspector is older than `v5.1`, could not read the devices, or sent a list that breaks the contract. In the last case the message adds why the list was discarded, and so does `PhysicalHost.status.inspectionReport.pciDevicesError`.

## Reconcile flow

Each step lines up with a state of the claimed `PhysicalHost` (see [State Management](state-management.md)).

1. Wait until the owner `Machine` has an owner reference to this machine.
2. With `targetImageLayout: Generic`, check that the `Machine`'s name can be a hostname (see [above](#cloud-images-targetimagelayout-generic)). If the spec uses `targetImageDigestURL`, resolve and pin the digest (see [above](#naming-the-digest-by-url-targetimagedigesturl)). Nothing is claimed until it resolves.
3. Find the host: by `spec.providerID` if set, else the host whose `spec.consumerRef` names this machine, else claim an `Available` host that matches the selector, failure domain and `matchAt`. Concurrent claims use an optimistic-locking patch, and the loser requeues.
4. Check bootstrap data. If `Machine.Spec.Bootstrap.DataSecretName` is unset, wait (`WaitingForBootstrapData`). If the Secret does not exist, fail with `BootstrapDataUnavailable`. With `Generic`, fail with `BootstrapFormatUnsupported` if its format is not `cloud-config`. The check stops once the machine is provisioned, so deleting the Secret later does not fail a running node.
5. Start inspection once the host is `InUse`: mint the per-host bearer token and boot nonce in `<host>-bootstrap-token`, set PXE as the boot source, power the host on (or restart it if it is already on), and set the signed `inspection-request: inspect` annotation. See [PhysicalHost → Inspection requests](physicalhost.md#inspection-requests).
6. Wait for inspection. After `--inspection-timeout` (default 10 minutes) the machine fails with `InspectionTimedOut`.
7. Validate the report against `hardwareRequirements`, counting the devices in `report.pciDevices` for each `pciDevices` entry. A miss fails the machine with `HardwareRequirementsNotMet`. With `Generic`, a report from an inspector older than contract `v5` fails it with `InspectorContractUnsupported`.
8. Signal `inspect-complete`. The host moves to `Deploying`. Until then `/bootstrap` answers `404` and the inspector keeps polling it. Then the inspector writes the image and reports back (see [inspector contract](inspector-contract.md)).
9. Wait for deployment. After `--deployment-timeout` (default 20 minutes) the machine fails with `DeploymentTimedOut`. A `/provision-failed` report fails it with `DeploymentFailed`.
10. When the host reaches `Ready`, set `spec.providerID` and set `InfrastructureReady=True`, `status.ready=true` and `status.initialization.provisioned=true`. The host's callback token is cut to 5 minutes.
11. Optional: link the workload Node (see [ProviderID & Node association](#providerid-node-association)).

Until the host is provisioned, `InfrastructureReady` stays `False` with reason `PhysicalHostNotReady`.

## Conditions

All conditions are standard `metav1.Condition` entries. A `True` condition also carries a reason. `Ready` is a summary of `InfrastructureReady`, `PhysicalHostAssociated` and `BootstrapDataReady`. Cluster API mirrors it into the owning `Machine`'s `InfrastructureReady` condition (see [API Reference → Conditions and the CAPI mirror](api-reference.md#conditions-and-the-capi-mirror)).

| Type | Meaning | True reason | Other reasons |
|---|---|---|---|
| `Ready` | Summary of the three above. | Derived. | Derived. |
| `InfrastructureReady` | The host is `Ready` and `providerID` is set. | `Provisioned` | Not terminal: `PhysicalHostNotReady`, `WaitingForBMC`, `WaitingForTargetImageDigest`, `WaitingForNetworkData`, `WaitingForBootHook`, `BootstrapCredentialsConflict`, `WaitingForHostAdoption`. Terminal: see [Terminal failures](#terminal-failures). |
| `PhysicalHostAssociated` | A host is claimed. | `PhysicalHostAssociated` | `WaitingForPhysicalHost`, `NoMatchingPhysicalHost`, `PhysicalHostAssociationFailed`, `PoolNotAvailable`, `InvalidHostSelector` (terminal). |
| `BootstrapDataReady` | The bootstrap Secret is named and exists. | `BootstrapDataReady` | `WaitingForBootstrapData`, `BootstrapDataUnavailable` (terminal), `BootstrapFormatUnsupported` (terminal). |
| `PoolClaimValid` | A host claimed through `poolRef` in another namespace is still in the pool and the pool still grants this namespace. Not part of `Ready`. | `PoolClaimValid` | `PoolGrantRevoked` (see [PhysicalHostPool](physicalhostpool.md#rules)). |
| `NodeProviderIDReady` | The workload Node carries this machine's `providerID`. Only set when the `Beskar7Cluster` opted in. Not part of `Ready`. | `NodeProviderIDSet` | `NodeNotFound`, `NodeProviderIDMismatch`, `WorkloadClusterUnreachable`. None is terminal. |
| `Paused` | See [Paused](#paused). | `Paused` | `NotPaused` |

What the non-terminal `InfrastructureReady` reasons mean:

| Reason | Meaning |
|---|---|
| `PhysicalHostNotReady` | A host is claimed and not provisioned yet. |
| `WaitingForBMC` | The host cannot reach its BMC, or its credentials Secret does not authorise the BMC's address. See [below](#a-bmc-outage-is-not-a-terminal-failure). |
| `WaitingForTargetImageDigest` | The checksum file does not resolve yet. No host is claimed. |
| `WaitingForNetworkData` | The host's network data Secret cannot be served yet. The host is not booted. See [API Reference](api-reference.md#specnetworkdatasecretref). |
| `WaitingForBootHook` | The claimed host carries a `pre-boot.hook.beskar7.infrastructure.cluster.x-k8s.io/` annotation. The host is not booted until its owners remove it. See [PhysicalHost → Holding a boot](physicalhost.md#holding-a-boot). |
| `BootstrapCredentialsConflict` | A Secret the host does not own sits under its `<host>-bootstrap-token` name. Delete it and the next pass creates the host's own. |
| `WaitingForHostAdoption` | The host named by `providerID` is `InUse`, as right after `clusterctl move`. The machine adopts it without re-inspecting. |

## Paused

The machine is paused when `Cluster.spec.paused` is true (`clusterctl move` sets it on the source cluster) or when the `cluster.x-k8s.io/paused` annotation is on the `Beskar7Machine` itself. An annotation on the `Cluster` object is not checked. While paused, the reconciler returns at once, and a machine being deleted does not finish deleting until it is unpaused. See [Upgrading](upgrading.md).

## Terminal failures

A terminal failure sets `status.phase: Failed`, `status.ready: false`, and `InfrastructureReady=False` with one of the reasons below. The controller then stops reconciling the machine, except to delete it. There is no `status.failureReason`. Cluster API mirrors `Ready` into the `Machine`, where a `MachineHealthCheck` can act on it (see [below](#remediating-with-a-machinehealthcheck)).

| Reason | Trigger |
|---|---|
| `BootstrapDataUnavailable` | The Secret named by `Machine.Spec.Bootstrap.DataSecretName` does not exist. Checked only until the machine is provisioned. |
| `BootstrapFormatUnsupported` | A `Generic` machine's bootstrap Secret has a `format` other than `cloud-config`, such as `ignition`. |
| `InspectorContractUnsupported` | A `Generic` machine's inspector declared no contract version, or one below `v5`. Update the inspector files at `inspectionImageURL`. |
| `InvalidMachineHostname` | A `Generic` machine's owner `Machine` name is not a single DNS label. Rename what generates it, such as the `MachineDeployment`, and roll it. |
| `HardwareRequirementsNotMet` | The inspection report is below `hardwareRequirements` (CPU, memory, disk or PCI devices). |
| `InvalidHostSelector` | `spec.hostSelector` cannot be parsed. Fix the template and roll the machine. |
| `InspectionTimedOut` | No inspection report within `--inspection-timeout` (default 10 minutes). |
| `InspectionFailed` | The host reported `inspectionPhase=Failed`. The `PhysicalHost` controller does not set that phase in v0.17.0, so a failed inspection ends as `InspectionTimedOut`. |
| `DeploymentTimedOut` | The host stayed in `Deploying` longer than `--deployment-timeout` (default 20 minutes). |
| `DeploymentFailed` | The inspector reported `POST /api/v1/provision-failed`: image fetch, digest check, disk write, or the `COS_OEM` inject or config drive failed. |
| `PhysicalHostError` | The claimed host went to `Error` for a BMC-level reason that needs a change to clear: missing or refused credentials, a rejected certificate, a malformed address, a BMC with no `ComputerSystem`, or the `insecureSkipVerify`/CA-bundle conflict. Only before inspection, while the host is `InUse`. An unreachable BMC is not one of these. |

To recover, delete the `Beskar7Machine` and its owner `Machine`. The host returns to `Available`.

A failed machine keeps its host claimed until deleted, so the first reconcile after the failure shortens the host's callback token to 5 minutes. That covers the inspector's retries of a lost `/provision-failed` reply. During that time the token opens only `/provisioned` and `/provision-failed`: the inspection report, `/bootstrap` and `/network-data` answer `401` at once, so an inspector that comes back late cannot install a machine that has already failed. After the 5 minutes, all callbacks get `401`. The cut waits while the host is in an `Error` about its BMC.

### A BMC outage is not a terminal failure

An unreachable BMC (refused connection, no route, DNS failure, timeout, 502/503/504) usually clears by itself. The `PhysicalHost` reports `RedfishConnectionReady=False` with reason `BMCUnreachable` and retries every 15 seconds. What the machine does depends on how far it got:

| Host was | Machine does |
|---|---|
| `InUse` (before inspection) | Waits with `InfrastructureReady=False`, reason `WaitingForBMC`. Rechecks every 30 seconds and when the host changes. Starts inspection once the host is back at `InUse`. |
| `Inspecting`, `Deploying` or `Ready` | Carries on. The inspector and the installed OS do not need the BMC. A host can finish provisioning during the outage, except that with an inspector of contract `v5.2` or later the host then waits in `Deploying` for the BMC to power it on, and the machine waits with it. A provisioned machine stays `Ready`. The timeouts keep running. |
| Failed by the run (`/provision-failed`, inspection timeout) | Fails with `DeploymentFailed` or `InspectionTimedOut` as usual. |

A credentials Secret that does not authorise the BMC's address is handled the same way. The host sends nothing to the BMC and reports `CredentialsNotAuthorized`. This does not clear by itself. Annotate the Secret and the host recovers at once, with no reprovisioning. See [PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc).

`WaitingForBMC` still counts as `InfrastructureReady=False`, so a `MachineHealthCheck` counts the outage against its timeouts like any other provisioning time.

### Remediating with a `MachineHealthCheck`

beskar7 never retries a failed machine ([inspector contract §12](inspector-contract.md#12-retry-policy)). Replacing it is a `MachineHealthCheck`'s job. [`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/machinehealthcheck.yaml) is the recommended one. The check sees only status and duration, never the reason, in two ways:

- An `unhealthyMachineConditions` entry on `InfrastructureReady`. The `Machine`'s condition is `False` from the moment the `Machine` exists until the host is provisioned. Waiting for a host, bootstrap data, a digest or the BMC all count, and so does a terminal failure.
- `nodeStartupTimeoutSeconds`. It replaces a `Machine` that still has no Node after the timeout, counted from the `Machine`'s creation, so it also runs during provisioning. Cluster API defaults it to 600 seconds, which replaces machines that are still deploying.

Nothing bounds a wait for a free host, bootstrap data or a BMC. Set the timeouts above what provisioning needs:

| Check | Recommended | Why |
|---|---|---|
| `nodeStartupTimeoutSeconds` | `2700` (45 min) | `--inspection-timeout` + `--deployment-timeout` + 15 minutes for waiting and for the Node to register. |
| `unhealthyMachineConditions`: `InfrastructureReady` `False` | `5400` (90 min) | Twice the above. A worker created with its cluster waits for the control plane's own provisioning run first. |

Raise both whenever you raise either flag. Also:

- A machine that fails while provisioning is replaced when `nodeStartupTimeoutSeconds` runs out, however early it failed.
- A machine that fails after its Node joined is replaced by the `InfrastructureReady` check, 90 minutes later. A BMC fault does not fail a provisioned machine. Annotate the `Machine` with `cluster.x-k8s.io/skip-remediation` if you want to decide by hand.
- A pool with more replicas than free hosts is replaced over and over. Size it to the inventory.
- A [pre-boot hook](physicalhost.md#holding-a-boot) on the claimed host holds the machine before `InfrastructureReady` is `True`, so the hold counts against `nodeStartupTimeoutSeconds`. Size it for provisioning plus the longest hold you expect.
- `timeoutSeconds: 0` on the `InfrastructureReady` check replaces every machine the first time the check sees it.

## Deletion

On delete the controller finds the claimed host by `spec.consumerRef`, not by `providerID`, so a machine deleted before inspection finishes still releases its host. Then:

1. Best effort: clear the boot override and power the host off. The power-off is graceful (`SetPowerState(Off)`) for a `Ready` host, and forced (`ForcePowerOff`) for `Inspecting`, `Deploying` or `Error`, because the inspector ignores the ACPI power button.
2. For a graceful shutdown, confirm the host is `Off` before releasing it. The time of the request is kept in the annotation `infrastructure.cluster.x-k8s.io/release-power-off-requested-at`, and the power state is read every 5 seconds. If the host is still on 90 seconds after the request, the controller sends `ForcePowerOff` once and releases it. A manager restart does not restart the 90 seconds.
3. Clear `consumerRef` on the host with an optimistic-locking patch, so no other machine can claim it while a force-off is still due.
4. Remove the finalizer `beskar7machine.infrastructure.cluster.x-k8s.io`.

BMC errors are logged and do not block deletion. Before the BMC accepts the shutdown request, an error releases the host at once. After it, the controller retries for 30 seconds past the 90 and then releases the host with a log line saying it was not confirmed off. A paused machine does not delete, but the 90 seconds keep running.

To skip the Redfish steps and end a wait in progress, annotate the machine `infrastructure.cluster.x-k8s.io/force-release: "true"`. Use it only when the BMC is permanently unreachable.

## ProviderID format

`b7://<namespace>/<physicalhost-name>`. The name is the `PhysicalHost`'s, not the machine's.

## ProviderID & Node association

Setting `spec.providerID` makes the infrastructure ready, and the `Machine` goes to `Provisioned`. It reaches `Running` only when CAPI finds a Node whose `spec.providerID` is exactly equal. If nothing sets it, the Node is `Ready` but the `Machine` stays at `Provisioned`. See [Troubleshooting → CAPI Machine stuck at Provisioned](troubleshooting.md#capi-machine-stuck-at-provisioned-never-reaches-running-node-not-associated).

There are two ways to set it: let the controller do it, or set it on the node. For cloud images, the bootstrap template reads it from the [config drive](#node-name-and-provider-id).

### The controller sets it (opt-in)

Turn it on per cluster:

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: Beskar7Cluster
spec:
  setNodeProviderID: true
```

The operator has to allow it first. The manager flag `--enable-node-provider-id` (Helm: `nodeProviderID.enabled`) is off by default. Without it the manager never connects to a workload cluster. Read [Setting `Node.spec.providerID`](security/index.md#setting-nodespecproviderid-on-workload-clusters) before enabling it. For a `ClusterClass`, put the switch on the `Beskar7ClusterTemplate`.

Once the host is `Ready` and until the `Machine` has a `nodeRef`, a separate controller reads the workload Node named after the `Machine` and:

| Node's `spec.providerID` | Controller does |
|---|---|
| empty | Sets it to `b7://<namespace>/<host-name>`. |
| already equal | Nothing. |
| anything else | Leaves it and reports `NodeProviderIDMismatch` with both values. |

It reaches the workload cluster with the `<cluster>-kubeconfig` Secret, which is the admin kubeconfig. Each call has a 5 second deadline. Limits:

- The Node must be named after the `Machine`. kubeadm does this. k3s and k0s on Kairos name the Node after the hostname, so the machine shows `NodeNotFound` until one of the routes below sets the value.
- k3s registers `k3s://<hostname>` by default and that cannot be changed later. Use the k3s route below, or the machine shows `NodeProviderIDMismatch`.

### Setting it on the node

Tell the kubelet the value beskar7 assigns, before it first registers. The value is only known once you know which `PhysicalHost` the machine uses, so put it in the per-machine bootstrap config.

k3s (see [`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k3s-node.yaml)):

```yaml
k3s:
  enabled: true
  args:
    - "--kubelet-arg=provider-id=b7://<namespace>/<host-name>"
```

kubeadm (use `joinConfiguration` for workers and extra control planes):

```yaml
initConfiguration:
  nodeRegistration:
    kubeletExtraArgs:
      provider-id: "b7://<namespace>/<host-name>"
```

Other distros: set the kubelet `--provider-id` flag to the same value.

### Templated pools

This section is for `Kairos` images. For `Generic` ones, see [Node name and provider ID](#node-name-and-provider-id).

A shared `Beskar7MachineTemplate` cannot know which host a replica will claim. The inspector writes the right value to `/oem/beskar7/provider-id` during provisioning (contract v4.2), and an image-side stage turns it into the kubelet flag. One image and one template then serve every replica. Examples: [k3s](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-providerid-stage.yaml) and [k0s](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-providerid-stage.yaml). [Building a target image](building-images.md) shows how to bake them into `COS_OEM`.

Two constraints fail silently if ignored:

- The stage must be a yip config in the image's `/oem` (top-level `name:` plus `stages:`). Kairos ignores a `stages:` block inside a `#cloud-config` bootstrap Secret.
- It must run before the distro first starts. A Node's `providerID` is immutable once set, so a node that joined without the flag has to be re-provisioned.

k0s has no working kubelet-flag route. Its stage patches `Node.spec.providerID` from `/oem/beskar7/provider-id` right after the node registers, using the node's own kubelet kubeconfig, which workers have too. A k0s image also needs [`examples/kairos-k0s-start-gate.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-start-gate.yaml), or a k0s control plane does not form (see [Building a target image → k0s: the start gate](building-images.md#k0s-the-start-gate)).

## Print columns

`kubectl get beskar7machine` shows `Cluster`, `Machine`, `Phase`, and `Age`.

## See also

- [API Reference: Beskar7Machine](api-reference.md#beskar7machine)
- [State Management](state-management.md)
- [Architecture](architecture.md)
- [Beskar7MachineTemplate](beskar7machinetemplate.md)
- [Troubleshooting](troubleshooting.md)
