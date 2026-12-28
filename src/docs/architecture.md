# Architecture

beskar7 is a Cluster API infrastructure provider for bare-metal hosts. It turns a host on with Redfish, network-boots it with iPXE into an inspection image, and has that image write a whole-disk OS image to the target disk.

## Overview

One manager binary runs the controllers, the `Beskar7Cluster` webhook and the callback server that hosts talk to while they boot.

--8<-- "overview.svg"

## Components

| Component | What it does |
|---|---|
| `PhysicalHost` controller | Connects to the BMC, tracks power state and host state, stores the inspection report, runs disk wipes and [onboarding runs](physicalhost.md#onboarding), and powers the host off when the object is deleted. It does not provision anything. See [State management](state-management.md). |
| `Beskar7Machine` controller | Claims an `Available` host, boots it into the inspector, checks the report against `hardwareRequirements`, and sets `providerID` and readiness when the host is provisioned. On deletion it releases the host. See [Beskar7Machine](beskar7machine.md). |
| `Beskar7Cluster` controller | Copies the control plane endpoint from the `Cluster` (or from its own spec) into status. Publishes the `topology.kubernetes.io/zone` values of the hosts as failure domains. See [Beskar7Cluster](beskar7cluster.md). |
| `NodeProviderID` controller | Sets `providerID` on workload cluster Nodes. It acts only on clusters that opt in. See [Beskar7Machine → ProviderID & Node association](beskar7machine.md#providerid-node-association). |
| `PhysicalHostPool` controller | Runs only with `--enable-host-pools`. See [PhysicalHostPool](physicalhostpool.md). |
| Callback server | HTTPS on port 8082 (`--inspection-port`). Serves the inspector. Every instance runs it, including a callback-only one (`--controllers=none`). |
| `beskar7-inspector` | Static Rust binary used as the initramfs `/init`. Lives in [its own repository](https://github.com/beskar7/beskar7-inspector). |

Controllers talk to BMCs through a small Redfish client over `stmcginnis/gofish`. It reads system info and power state, sets power state, sets a one-time PXE boot, restarts the system and lists network addresses. It does no virtual media, BIOS or vendor-specific work.

### Callback routes

All routes are under `/api/v1/`. The wire contract is in the [Inspector contract](inspector-contract.md).

| Route | Auth | Purpose |
|---|---|---|
| `GET /boot/{namespace}/{hostName}/{nonce}` | Single-use boot nonce, rate limited | Renders the inspector's boot script and kernel cmdline |
| `POST /inspection/{namespace}/{hostName}` | Bearer token | Receives the hardware report |
| `GET /bootstrap/{namespace}/{hostName}` | Bearer token | Serves the machine's bootstrap data |
| `GET /network-data/{namespace}/{hostName}` | Bearer token | Serves the host's network data, when `spec.networkDataSecretRef` is set |
| `POST /provisioned/{namespace}/{hostName}` | Bearer token | The inspector wrote the image |
| `POST /provision-failed/{namespace}/{hostName}` | Bearer token | The provisioning run failed |
| `POST /cleaned/{namespace}/{hostName}` | Cleaning token | A disk wipe finished |
| `POST /clean-failed/{namespace}/{hostName}` | Cleaning token | A disk wipe failed |

`/healthz` is open. The handlers never write `PhysicalHost` status. They leave an annotation, and the `PhysicalHost` controller applies it. See [Security](security/index.md#annotations-written-by-callbacks-and-controllers-are-bound-to-the-per-host-token).

## Inspection workflow

Each phase of a provisioning run, from claim to a booted OS:

--8<-- "contract-phases.svg"

1. A `Beskar7Machine` claims an `Available` `PhysicalHost`. A claim honours `spec.hostSelector`, the Machine's failure domain and `spec.poolRef`.
2. The controller mints a per-host bearer token and a single-use boot nonce, sets a one-time PXE boot and powers the host on.
3. The host runs DHCP and iPXE, and fetches its boot script from `/boot`. The script carries the kernel cmdline with the callback address, token and target image.
4. The inspector brings up the NIC, probes the hardware and picks the target disk.
5. The inspector posts its report to `/inspection`. The handler stores it in a ConfigMap and annotates the `PhysicalHost`. The `PhysicalHost` controller moves it into status.
6. The `Beskar7Machine` controller checks the report against `minCPUCores`, `minMemoryGB`, `minDiskGB` and `pciDevices`. A miss fails the machine. A match moves the host to `Deploying`.
7. The inspector fetches the bootstrap data from `/bootstrap`, streams the digest-pinned image to the disk and checks its SHA-256. It writes the bootstrap data into the image's `COS_OEM` partition, or to a config drive with [`targetImageLayout: Generic`](beskar7machine.md#cloud-images-targetimagelayout-generic).
8. The inspector posts `/provisioned`. With inspector v0.9.0 (contract v5.2) it then sets the next boot to the installed OS and powers the host off. The controller waits for the power-off (it forces it after 5 minutes), waits for any pre-boot hooks, clears the boot override and powers the host on. The host stays `Deploying` with `InstalledOSBooted=False` until then. An older inspector reboots the host itself. The firmware boots the new OS directly, with no `kexec`.
9. The host goes to `Ready`. The machine sets `providerID`, `status.ready` and `status.initialization.provisioned`, and the node joins the cluster.

The timeline with the `PhysicalHost` state at each step:

--8<-- "boot-sequence.svg"

Two machines can race for one host. The claim is a single write with an optimistic lock, so the loser retries with another host.

## When something fails

Failures end in a condition or in `Error` on the host, not in a retry loop. Check these in order:

- **No report within `--inspection-timeout` (default 10m):** the machine fails with `InspectionTimedOut` and the host goes to `Error` until it is released.
- **Hardware too small, or no matching PCI device:** the machine fails with `HardwareRequirementsNotMet`. Lower the requirement or use other hardware, then recreate the machine.
- **Deployment takes longer than `--deployment-timeout` (default 20m):** the machine fails with `DeploymentTimedOut`.
- **The inspector reports `/provision-failed`:** the host goes to `Error` and the machine fails with `DeploymentFailed`.
- **BMC unreachable:** `RedfishConnectionReady=False` with reason `BMCUnreachable`, retried every 15 seconds. A machine already holding the host waits (`WaitingForBMC`) and does not fail.
- **Credentials rejected or not authorised for the address:** `RedfishConnectionReady=False` with a reason such as `CredentialsNotAuthorized`. See [PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc).

A failed machine is not retried. Delete and recreate it. See [State management](state-management.md#recovery) and [Troubleshooting](troubleshooting.md).

## Security and networking

- The bearer token is 32 random bytes, stored in the `<host>-bootstrap-token` Secret. It lasts 60 minutes and is cut to 5 minutes once the host is `Ready` or the machine fails, and then only `/provisioned` and `/provision-failed` accept it. Details are in [Security](security/index.md).
- BMC credentials go only to the addresses listed in the Secret's `bmc-addresses` annotation. See [Where the credentials may go](security/configuration.md#where-the-credentials-may-go).
- Keep three networks apart: management (manager to BMCs), provisioning (hosts to boot servers and the callback endpoint) and production.

## Observability

- Metrics are served on `:8443` over HTTPS with a Kubernetes bearer token. See [Metrics](metrics.md).
- Logs are structured and carry the host and machine names.
- Events are emitted on the `PhysicalHost`: `AdoptedProvisionedClaim`, `DeletingClaimedHost`, and `CleaningStarted`, `CleaningBooted`, `CleaningFinished`, `CleaningFailed`, `CleaningSkipped` and `CleaningRequestIgnored` (see [PhysicalHost → Disk cleaning on release](physicalhost.md#disk-cleaning-on-release)), and `OnboardingStarted`, `OnboardingBooted`, `OnboardingFinished`, `OnboardingTimedOut`, `OnboardingFailed` and `OnboardingRequestIgnored`, plus `OnboardingWaiting` from v0.17.0 (see [PhysicalHost → Onboarding](physicalhost.md#onboarding)). Other transitions show in conditions.
