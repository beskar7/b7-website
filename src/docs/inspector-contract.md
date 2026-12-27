# beskar7 Controller ↔ Inspector Contract

**Contract version: `v5.2`**

This is the wire contract between the beskar7 controller (`github.com/beskar7/beskar7`) and the inspection ramdisk (`beskar7-inspector`). Both repositories pin to a contract version. A change to the wire format, auth, endpoints or cmdline parameters is a contract version bump. It updates this page and the golden fixtures ([§10](#10-versioning-and-anti-drift)).

Within a major version, changes MUST be additive and backward-compatible ([§14](#14-backward-compatibility-policy)). Removing or retyping a field, changing an endpoint's semantics, or changing the ProviderID format (`b7://<ns>/<host>`) or the digest algorithm (`sha256:`) needs a major bump with a deprecation window.

`v5.2` makes the controller start the first boot of the installed OS. Every claim boot carries `beskar7.handoff=power-off` ([§5](#5-kernel-cmdline-parameters)). After a `2xx` on `POST /provisioned`, a `v5.2` inspector sets the UEFI `BootNext` variable to the boot entry of the disk it wrote and powers the host off instead of rebooting ([§9.1](#91-required-steps) step 7). The controller waits for the host to be off and for any pre-boot hook, clears the one-time boot override, powers the host on and only then moves it to `Ready` ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). `/boot` refuses a host whose `/provisioned` report it has applied ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)). It is additive: an older inspector ignores the parameter and reboots, and the controller keeps the old path for a host whose report declares a version below `v5.2`. No endpoint or report field is added.

`v5.1` adds `pciDevices` to the report ([§6](#6-inspection-report-schema-wire-format)): every PCI function the kernel lists, as raw hex IDs with its NUMA node, so `hardwareRequirements` can ask for GPUs, DPUs or other accelerators. An inspector at `v5.1` or later always sends it. It is additive too: a controller older than `v5.1` ignores the field, and no endpoint or cmdline parameter is added.

`v5` adds the `Generic` image layout for cloud images that are not Kairos ([§9.5](#95-generic-layout-v5)). A `v4.x` inspector cannot serve it, so the version is a major one. Nothing changes for a `Kairos` machine, the default: it gets the same `/boot` script as with `v4.6`, and any `v4.x` inspector keeps working for it.

MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

Features added after v4.0 are tagged with the version that introduced them, such as [v4.3]. An implementer needs the tag to know which inspector version a controller feature requires.

---

## 1. Scope and audience

The contract covers the path between a PXE-booted host running the inspector and the controller's callback server: network boot, hardware inspection, bootstrap-data handoff and OS deployment.

It does not cover Redfish/BMC control, the operator's DHCP/TFTP/HTTP boot infrastructure (except the boot nonce that infrastructure carries), or hosting the target OS image. The contract only governs how the inspector finds, verifies and writes that image ([§8.1](#81-target-image-integrity-digest-pinning-not-tls), [§9](#9-inspector-required-behavior-client-contract)).

It is written for inspector implementers, callback-endpoint implementers, and operators wiring the provisioning network.

---

## 2. Provisioning sequence

--8<-- "contract-phases.svg"

1. **Controller: claim and arm** (`Beskar7Machine` reconcile)
    - Claims the `PhysicalHost` (`ConsumerRef`); the host is `InUse`.
    - `triggerInspection` mints the bearer token (plaintext and expiry in the per-host Secret, bound to the machine) and the boot nonce (plaintext and expiry in the same Secret; `status` mirrors the hashes).
    - Redfish `SetBootSourcePXE`, then power on.
2. **Operator DHCP and boot infrastructure** (not beskar7)
    - The host PXE-boots and chainloads its per-host iPXE script, keyed by MAC, over HTTPS. The URL embeds the boot nonce: `GET {api}/api/v1/boot/{ns}/{host}/{nonce}`.
3. **Controller `/boot` endpoint** (nonce-gated, not bearer-gated)
    - Verifies the nonce, consumes it (single use) and renders the kernel command line: `beskar7.api`, `beskar7.namespace`, `beskar7.host`, `beskar7.token`, `beskar7.target`, `beskar7.target-digest`, `beskar7.provider-id`, `beskar7.handoff` [v5.2], `beskar7.ca`.
4. **Inspector ramdisk, Phase 1: enroll and inspect** (always)
    - Probes the hardware (native SMBIOS/DMI, `/sys`, `/proc`) and selects the target disk.
    - `POST {api}/api/v1/inspection/{ns}/{host}` with the bearer token, TLS-verified → `202`.
5. **Controller**
    - On the inspection-complete signal the `PhysicalHost` reconciler moves the host to `Deploying`.
6. **Inspector ramdisk, Phase 2: provision** (when bootstrap data is available)
    - `GET {api}/api/v1/bootstrap/{ns}/{host}` (bearer token, TLS-verified) → user-data.
    - `GET {api}/api/v1/network-data/{ns}/{host}` (bearer token, TLS-verified) → bytes, or `404` [v4.3].
    - Downloads `beskar7.target` (plain HTTP) and verifies its SHA-256 equals `beskar7.target-digest`.
    - Writes the whole-disk image to the selected target disk (dd-equivalent), re-reads the partition table and mounts the image's `COS_OEM` partition.
    - Injects a per-host cloud-config embedding the fetched user-data into `COS_OEM`.
    - Writes `beskar7.provider-id` verbatim to `COS_OEM:/oem/beskar7/provider-id`.
    - Writes the network data, if any, to `COS_OEM:/oem/beskar7/network-data` [v4.3]. On a `404`, removes a network-data file the image already carries.
    - With `beskar7.layout=generic` [v5], replaces the `COS_OEM` steps: adds a `CIDATA` config drive at the end of the target disk and writes `user-data`, `meta-data` and `network-config` to it ([§9.5](#95-generic-layout-v5)).
    - Syncs and unmounts, and zeroes the in-memory user-data and network data.
    - On any failure above: `POST {api}/api/v1/provision-failed/{ns}/{host}` (bearer token, TLS-verified) → `202`, body `{"reason":"<short description>"}` [v4.1].
7. **Inspector: report and hand off**
    - `POST {api}/api/v1/provisioned/{ns}/{host}` (bearer token, TLS-verified) → `202`.
    - `reboot(2)`. The host firmware boots the provisioned OS.
    - With `beskar7.handoff=power-off` [v5.2], the inspector sets `BootNext` to the boot entry of the disk it wrote and powers the host off instead. The controller keeps the host `Deploying` until it has seen it off, waited for any pre-boot hook, cleared the boot override and powered it on ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)).
    - The controller moves the host to `Ready`, sets `Beskar7Machine.Spec.ProviderID`, `Ready=true` and `Initialization.Provisioned=true`, and calls `ClearBootSourceOverride`.

**Success is reported in-band.** The inspector POSTs `/api/v1/provisioned/{ns}/{host}` after the verified write and `COS_OEM` inject, and before `reboot(2)` or the `v5.2` power-off. The controller sets `StateReady`, `ProviderID`, `Status.Ready=true` and `Status.Initialization.Provisioned=true` only on this signal, not at inspection completion. If it never arrives, the deployment-timeout guard (`--deployment-timeout`, default 20 min) fails the machine with `DeploymentTimedOut`.

**Failure is reported promptly** [v4.1]. When Phase 2 fails (image fetch, digest verify, disk write, `COS_OEM` mount or inject), the inspector SHOULD POST `/api/v1/provision-failed/{ns}/{host}` with an advisory `{"reason":"..."}` body before it exits. The controller moves the `PhysicalHost` to `StateError` at once and fails the `Beskar7Machine` (`status.phase=Failed`, `InfrastructureReady=False`, reason `DeploymentFailed`). Cluster API mirrors that into the owning Machine's `InfrastructureReady` condition, so it shows in `kubectl describe machine`. If the call cannot get through, the host times out at `--deployment-timeout` instead.

The real proof that the host joined the cluster is the CAPI `Machine` reaching `Running`. That needs the Kubernetes node to appear in `kubectl get nodes` with a `ProviderID` equal to `b7://<namespace>/<name>`. The controller does not see this.

---

## 3. Trust model (overview)

Each host has two secrets. They are different things.

| Secret | Gates | Lifetime | Reuse | Delivered to the host via |
|---|---|---|---|---|
| **Boot nonce** | `GET /api/v1/boot/...` | ~10 min | Single use. After the first fetch it is served again only to the same client address, within 2 min ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)). | The operator's iPXE script URL. The nonce is the capability. |
| **Bearer token** | `POST /inspection`, `GET /bootstrap`, `GET /network-data` [v4.3], `POST /provisioned`, `POST /provision-failed` | 60 min (`auth.TokenLifetime`), cut to 5 min (`auth.TokenReadyGrace`) once the host is `Ready` (from v5.2: once it applies the `/provisioned` report) or its machine has failed terminally. From then on only `/provisioned` and `/provision-failed` accept it | Multi-use | The kernel cmdline, rendered by `/boot` |

A booting host holds no bearer token, so `/boot`, which hands the token out, cannot be bearer-gated. Possession of the unguessable 256-bit nonce is the authorization. A MAC address or network position is not.

Both secrets come from `crypto/rand`. They live only in the per-host Secret `<hostName>-bootstrap-token` (owned by the `PhysicalHost`, garbage-collected with it) and in host memory. The Secret also holds each secret's expiry and the name of the `Beskar7Machine` they were minted for. It is the only thing the controller checks a presented token or nonce against. A presented secret is accepted only when all of these hold:

- the host's `ConsumerRef` names that same machine, in the host's own namespace;
- the Secret's controller owner reference names that `PhysicalHost` by UID. A Secret anyone else created under the name authenticates nothing, and the controller never takes it over;
- the Secret carries a readable expiry that is still in the future.

`PhysicalHost.Status.Bootstrap` mirrors the SHA-256 hashes and expiries for operators and tooling. It is never an input to authentication. The primitives are in `internal/auth/token.go`.

**Token lifetime.** The token is minted with `auth.TokenLifetime`, plus however much `--inspection-timeout` exceeds its 10-minute default. A later `/boot` for the same claim hands it out again only if more than the nonce lifetime plus the inspection timeout is left. Otherwise the controller mints a fresh one. So `/boot` never renders a token that could expire before inspection ends.

**Token cut.** The controller brings the token's expiry forward to at most 5 minutes from now (`auth.TokenReadyGrace`), without changing the token, when:

- the claiming `Beskar7Machine` sees the host `Ready`. From `v5.2` the cut comes when the host applies the `/provisioned` report of a `v5.2` inspector instead, because a pre-boot hook can hold the first boot in between. That leaves time for the inspector to retry a `POST /provisioned` whose `202` was lost ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal), [§9.1](#91-required-steps));
- the machine fails terminally. That leaves time to retry a `POST /provision-failed` ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)).

The failure cut waits while the host is in an `Error` about its BMC rather than one the run reported, because a `/provisioned` report can land on such a host ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). It follows once the host leaves that `Error`.

A cut token opens only `POST /provisioned` and `POST /provision-failed`, the two routes the grace is for. `POST /inspection`, `GET /bootstrap` and `GET /network-data` answer it with the opaque `401` of an expired token, so a late inspector of a failed machine stops before it writes the disk ([§9.2](#92-phase-1-phase-2-transition-bootstrap-readiness)). The two `GET`s refuse a failed machine from the moment it is marked failed, without waiting for the cut.

**Bound annotations.** `POST /inspection`, `/provisioned` and `/provision-failed` do not write status. Each leaves an annotation on the `PhysicalHost`, and the `PhysicalHost` reconciler turns it into state. Next to each annotation the handler writes a binding in the same patch: an HMAC-SHA256 keyed by the token the caller presented. It covers the annotation's key and value, the host, the machine and boot nonce of the claim, and, for the hardware report, the digest of the stored report. The reconciler recomputes the binding from the Secret and acts only on a match. So the right to patch `PhysicalHost` objects does not let anyone mark a host `Ready`, inject a hardware report or fail a run.

This is controller-side only. The wire is unchanged and an inspector needs no change. The controller and any callback-only instance (`--controllers=none`) MUST run the same version.

---

## 4. Endpoints

The controller's callback server serves all eight endpoints on one HTTPS listener (default `:8082`, set with `--inspection-port`; `SetupCallbackServer` in `controllers/callback_server.go`), next to an open `/healthz`. TLS is mandatory and the listener speaks HTTP/1.1 only.

| Endpoint | Auth | Purpose |
|---|---|---|
| [`GET /api/v1/boot/{ns}/{host}/{nonce}`](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering) | Boot nonce | Render the iPXE script and kernel cmdline |
| [`POST /api/v1/inspection/{ns}/{host}`](#42-post-apiv1inspectionnamespacehostname-hardware-report) | Bearer | Hardware report |
| [`GET /api/v1/bootstrap/{ns}/{host}`](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data) | Bearer | CAPI bootstrap user-data |
| [`POST /api/v1/provisioned/{ns}/{host}`](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal) | Bearer | Deployment succeeded |
| [`POST /api/v1/provision-failed/{ns}/{host}`](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal) [v4.1] | Bearer | Deployment failed |
| [`GET /api/v1/network-data/{ns}/{host}`](#46-get-apiv1network-datanamespacehostname-per-host-network-data) [v4.3] | Bearer | Per-host network data |
| [`POST /api/v1/cleaned/{ns}/{host}`](#47-post-apiv1cleanednamespacehostname-disks-wiped) [v4.4] | Cleaning token | Disks wiped |
| [`POST /api/v1/clean-failed/{ns}/{host}`](#48-post-apiv1clean-failednamespacehostname-wipe-failed) [v4.4] | Cleaning token | Wipe failed |

### 4.1 `GET /api/v1/boot/{namespace}/{hostName}/{nonce}` — boot-param rendering

**Auth.** The `{nonce}` path segment. It is verified in constant time against the boot nonce in the host's bootstrap-token Secret, within the expiry stored with it, and only while the machine the Secret is bound to still claims the host ([§3](#3-trust-model-overview)). `/boot` is not bearer-gated.

**On success.** Marks the nonce consumed (unless it already is, [§7](#7-single-use-semantics-boot-nonce)), records which client consumed it, and returns the iPXE script with the [§5](#5-kernel-cmdline-parameters) parameters.

**Re-serving a consumed nonce.** A later fetch of the same nonce (a NIC retry, or a concurrent fetch that lost the consume race) succeeds only if both hold:

- it comes from the same client address as the fetch that consumed the nonce;
- it comes within 2 minutes of that consume (`auth.BootNonceRetryWindow`).

It MUST then return content identical to the first response. The client address is the one the rate limiter uses: the peer address, or the right-most untrusted `X-Forwarded-For` entry when the peer is in `--trusted-proxies`. Any other fetch of a consumed nonce gets the opaque failure.

**Failure.** One opaque response covers all of these: no such host, host not claimed by the machine the nonce was minted for, wrong nonce (including one a newer mint replaced), expired, and consumed but not re-served to this request. There is no oracle. The controller MUST NOT log the nonce, the URL or the `{nonce}` path value. It MAY log the nonce hash.

**After the report** [v5.2]. Once the host has applied a `/provisioned` report for the claim, `/boot` answers the claim's nonce with the opaque failure, re-serve included. A host that PXE boots after the install, because its firmware ignored `BootNext`, gets no inspector, and the firmware moves on to the disk.

**Rate limiting.** The route is ungated, so it MUST be rate-limited per source IP and SHOULD be limited per `{namespace}/{hostName}`. The controller allows each client address 1 request per second with a burst of 5, and answers the excess with `429`. Every other failure is a `404` with the body `not found`. Behind a load balancer that rewrites the source address, set `--trusted-proxies`, or all booting hosts share one bucket.

**Size.** The kernel keeps at most 2047 bytes of command line, including the `vmlinuz ` that iPXE puts in front, and drops what comes after. When the line is longer, `/boot` leaves out the `console=` parameters. If that is not enough, the render fails with the opaque `404`, and the manager logs `kernel command line too long` with the size. See [Keep the callback CA small](ipxe-setup.md#keep-the-callback-ca-small).

**Boot variants.**

| Boot | When | Parameters rendered |
|---|---|---|
| Claim | A claimed host | All of [§5](#5-kernel-cmdline-parameters) |
| Cleaning [v4.4] | Host in state `Cleaning`. The nonce is checked against the cleaning run's credentials ([§4.7](#47-post-apiv1cleanednamespacehostname-disks-wiped)) and lives as long as `--cleaning-timeout`. The script boots the inspector from `--cleaning-image-url`. | `beskar7.api`, `beskar7.namespace`, `beskar7.host`, `beskar7.token`, `beskar7.mode=clean`, `beskar7.ca`, optional `BOOTIF`, `loglevel=5`, optional `console=` |
| Inspect [v4.5] | An onboarding run: an unclaimed host in state `Onboarding` with `status.inspection.phase: Booting`. The nonce is the run's. The script boots the inspector from the `spec.inspection.imageURL` the run was started with. | `beskar7.api`, `beskar7.namespace`, `beskar7.host`, `beskar7.token`, `beskar7.mode=inspect`, `beskar7.ca`, optional `BOOTIF`, `loglevel=5`, optional `console=`, in that order (`test/contract/golden_inspect_boot_cmdline.txt`, which sets no `console=`) |

A cleaning or inspect boot renders no target image, digest, layout, hostname, disk, static IP or provider ID.

**Rendered output** (`Content-Type: text/plain`) for a claim: a complete iPXE script that boots the inspector image directly. It does not chainload another script.

```ipxe
#!ipxe
kernel {InspectionImageURL}/vmlinuz beskar7.api={api} beskar7.namespace={ns} beskar7.host={host} beskar7.token={token} beskar7.target={target} beskar7.target-digest={digest} beskar7.provider-id={providerID} beskar7.handoff=power-off beskar7.ca={base64CA} [beskar7.layout=generic beskar7.hostname={machine}] [beskar7.disk={disk}] [beskar7.ip={ip}] [BOOTIF={01-mac}] loglevel=5 [console={c} ...]
initrd {InspectionImageURL}/initrd.img
boot
```

`test/contract/golden_boot_cmdline.txt` pins the exact bytes for a `Kairos` machine, `test/contract/golden_generic_boot_cmdline.txt` for a `Generic` one.

**The booting NIC's MAC.** The operator's first-stage iPXE (the one that fetches the `/boot` URL after DHCP+TFTP) SHOULD append `?mac=${net0/mac}`. `/boot` accepts only a well-formed colon-separated MAC and omits anything else, so nothing can be injected into the cmdline. It renders the value as `BOOTIF=01-<mac-with-dashes>`. The inspector uses it to configure the right interface on a multi-NIC host ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)). Without a valid `mac`, the inspector uses its single NIC, or races DHCP on all links of a multi-NIC host.

**Where each value comes from.**

| Placeholder | Source |
|---|---|
| `{InspectionImageURL}` | `Beskar7Machine.Spec.InspectionImageURL` of the consuming machine, found through the host's `ConsumerRef`. It is the base URL serving the inspector `vmlinuz` and `initrd.img`, and MUST be an `http://` or `https://` URL with a host. HTTPS is the supported choice ([§8](#8-tls-and-reachability)). If it is empty or invalid, `/boot` returns the opaque failure. |
| `{base64CA}` | The callback CA, base64-encoded ([§5](#5-kernel-cmdline-parameters), [§8](#8-tls-and-reachability)). |
| `{target}` | `Beskar7Machine.Spec.TargetImageURL`, the whole-disk raw image URL. |
| `{digest}` | The machine's effective digest, `sha256:<hex>`. It is `Spec.TargetImageDigest` or, when the machine sets `Spec.TargetImageDigestURL`, the `Status.TargetImageDigest` the controller resolved and pinned before claiming a host. The wire parameter is the same either way. |
| `beskar7.handoff=power-off` [v5.2] | Rendered on every claim boot, right after `beskar7.provider-id` and before `beskar7.ca`. It is always `power-off`. |
| `{providerID}` | `b7://{ns}/{host}`, the exact string `providerID(PhysicalHost.Namespace, PhysicalHost.Name)` returns. It is also what `Beskar7Machine.Spec.ProviderID` gets once the host is ready. Always rendered. |
| `[beskar7.layout=generic beskar7.hostname]` [v5] | Rendered right after `beskar7.ca`, only for a machine with `Spec.TargetImageLayout: Generic`. `{machine}` is the name of the Cluster API `Machine` that owns the `Beskar7Machine`. A `Generic` machine without an owner `Machine` gets the opaque failure. |
| `[beskar7.disk]` | `Beskar7Machine.Spec.TargetDisk`, rendered after `beskar7.ca` (after `beskar7.hostname` on a `Generic` machine) when set. |
| `[beskar7.ip]` | `Beskar7Machine.Spec.StaticIP`, rendered after `beskar7.disk` when set, or in its place without it. |

If the target URL or digest is empty, or the digest is not canonical, `/boot` returns the opaque failure. A host MUST NOT be booted without a pinned target. A `ConsumerRef` naming another namespace resolves to no consumer, unless `--enable-host-pools` is on and the claim came through a `PhysicalHostPool` that still grants that namespace ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)).

### 4.2 `POST /api/v1/inspection/{namespace}/{hostName}` — hardware report

**Auth.** `Authorization: Bearer <token>`. All of these MUST hold:

- the token's SHA-256 matches the SHA-256 of the token in the host's bootstrap-token Secret;
- the expiry stored with it is in the future;
- the host's `ConsumerRef` names the machine the Secret is bound to ([§3](#3-trust-model-overview); `auth.RequireBearer` + `newBearerTokenVerifier`).

Any failure is the same opaque `401`, including a host nobody claims and a token whose run is over ([§3](#3-trust-model-overview)).

**Inspect mode** [v4.5]. The host of an onboarding run is unclaimed, so that rule cannot hold for it. The inspector presents `beskar7.token` exactly as in a provisioning run. On a host in state `Onboarding` whose `status.inspection.phase` is `Booting`, the controller instead accepts the onboarding run's token. That token's `<host>-bootstrap-token` Secret carries `purpose: inspect` and a `run-id` equal to `status.inspection.runID`, and the host has no `consumerRef`. The token is accepted on this route and no other. Once the run has ended, any report gets the `401` above.

**Body.** JSON, the `InspectionReportRequest` of [§6](#6-inspection-report-schema-wire-format). The limit is 1 MiB (`inspectionMaxBodyBytes`); a larger body gets `413`, and a body that is not valid JSON, or has a field of the wrong JSON type outside `pciDevices`, gets `400`. `namespace` and `hostName` come from the URL. The body MAY carry them too, but they are ignored.

**Invalid `pciDevices`** [v5.1]. A value that is not a list, a list with more than 2048 entries, or one with an entry that breaks the [§6.1](#61-validation-rules-the-inspector-must-satisfy) rules or has a wrong JSON type never fails the report. The controller stores the rest of the report, answers `202` and treats the list as `[]`, not readable. It never truncates the list, because a shortened list would undercount a `pciDevices` requirement. It logs the rule the list broke and the first bad entry. A `pciDevices` requirement that fails on such a list says the list was discarded, and the same reason is in `status.inspectionReport.pciDevicesError`.

**Success.** `202 Accepted` with `{"status":"accepted"}`. The inspector MUST treat `202` as success. It is not `200` because the report is only stored and the reconciler signalled. The `PhysicalHost` reconciler writes `Status.InspectionReport` and `InspectionPhase` asynchronously, whether or not it can reach the host's BMC.

**Controller action.** Stores the report in a ConfigMap and annotates the host with a reference to it plus a binding that covers the stored report ([§3](#3-trust-model-overview)). The reconciler ignores and removes a reference whose binding does not hold, including one whose ConfigMap was rewritten after binding.

### 4.3 `GET /api/v1/bootstrap/{namespace}/{hostName}` — CAPI bootstrap user-data

**Auth.** The same bearer token as [§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report).

**Success.** `200` with the raw CAPI bootstrap user-data (the CAPI Secret's `data["value"]`), `Content-Type: application/octet-stream`, `Cache-Control: no-store`. It is the cloud-init or Ignition payload and **may contain cluster join secrets**. See `controllers/bootstrap_credentials.go`.

| Status | Meaning |
|---|---|
| `401` | Opaque. The bearer gate failed, including a host whose `ConsumerRef` does not name the machine the token was minted for, a token whose run is over ([§3](#3-trust-model-overview)), and a machine that has failed. |
| `404` | Opaque. Any failure in the resolution chain: host → `ConsumerRef` → `Beskar7Machine` → owner `Machine` → `Spec.Bootstrap.DataSecretName` → Secret. This includes data that is not ready yet. |
| `500` | The Secret is oversize. |

The `ConsumerRef` step resolves only inside the host's own namespace, and only to the machine the host's bootstrap-token Secret is bound to. A `ConsumerRef.Namespace` naming another namespace counts as no consumer, so a host never serves another namespace's bootstrap data, and a re-pointed `ConsumerRef` never serves another machine's. The one exception is a claim made through a `PhysicalHostPool` with `--enable-host-pools` on. The machine may then be in a namespace the pool still grants, and the Secret is bound to that machine's UID.

**Accepted report gate.** The controller serves the bytes only while the host is `Deploying`, which means the machine has checked this run's report against its `hardwareRequirements` and accepted it. Until then it answers the same opaque `404`, which the inspector polls ([§9.2](#92-phase-1-phase-2-transition-bootstrap-readiness)). A host whose report was rejected never gets a `200`: its machine has failed, so the next poll gets `401` and the inspector aborts with the disk untouched. The gate covers every layout.

**Layout gate** [v5]. For a machine with `spec.targetImageLayout: Generic`, the controller serves the bytes only once the host holds this run's report (`status.inspectionPhase: Complete`) and that report declared a `contractVersion` of `v5` or later ([§6](#6-inspection-report-schema-wire-format)). Until then it answers the same opaque `404`, which the inspector polls ([§9.2](#92-phase-1-phase-2-transition-bootstrap-readiness)). A report with no `contractVersion`, or a lower one, never passes: the machine fails with `InspectorContractUnsupported`. The next poll of a failed machine's inspector gets a `401` ([§3](#3-trust-model-overview)), and the inspector aborts with the disk untouched. This check does not apply to a `Kairos` machine.

### 4.4 `POST /api/v1/provisioned/{namespace}/{hostName}` — provisioning-complete signal

The inspector calls this after the verified whole-disk write and `COS_OEM` inject succeed, and before `reboot(2)`, or before the power-off of a `v5.2` handoff ([§9.1](#91-required-steps) step 7).

**Auth.** `Authorization: Bearer <token>`, the same per-host token as [§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report).

**Body.** Advisory `{"status":"provisioned"}`. The authenticated POST is the signal. The controller reads and discards the body (capped at 64 KiB). A missing or non-JSON body is not rejected.

**Success.** `202 Accepted` with `{"status":"accepted"}`.

**Failure and retry.** An expired or invalid bearer gets an opaque `401`. An internal error gets an opaque `500`. The call is idempotent, because the controller accepts a repeat for a host already in `StateReady`. So the inspector SHOULD retry a transport-level failure or a transient status (`408`, `429`, `5xx`) with bounded backoff. A response lost after the controller took the call must not stop a host that deployed. Any other status, or a call still failing after the retries, is fatal. The inspector MUST NOT continue to `reboot(2)`, or to the power-off of the `v5.2` handoff ([§9.1](#91-required-steps) step 5.6). A `401`/`403` means the token expired during a long deploy. Once the host is `Ready` (from v5.2: once it has applied the report), the token keeps authenticating for 5 more minutes ([§3](#3-trust-model-overview)), which covers those retries.

**Controller action.** Patches `ProvisionedRequestAnnotation="provisioned"` (with its binding) onto the `PhysicalHost`. The reconciler reads it on its next pass, before it contacts the BMC (the report does not need it). It moves `State` from `StateDeploying` to `StateReady` and clears the annotation once status shows `StateReady`. The handler never writes `PhysicalHost.Status`. The reconciler ignores and removes an annotation without a valid binding.

The report is honoured on a host that is:

- `StateDeploying`, or already `StateReady` (a duplicate);
- claimed and in a BMC-level `StateError` (credentials, certificate, TLS configuration) that interrupted `StateDeploying`. The inspector does not need the BMC, so the deployment went on. The host goes to `StateReady`, not back to `StateInUse`;
- claimed and still `StateInspecting`. A controller or callback-only instance from before the accepted report gate ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)) serves `/bootstrap` without waiting for the inspection report to be validated, so the whole deployment can finish before the host reaches `StateDeploying`. The controller keeps the report until the host reaches `StateDeploying` and applies it then. It drops the report if the host never gets there (hardware fails `HardwareRequirementsNotMet`, or the host is released), or if the report arrived before the run's inspection report.

If a `/provision-failed` report ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)) waits on the same host, the controller applies that one instead. One inspector run sends only one of the two, so this only guards a conflict. A `/provision-failed` that arrives after the host applied this report is not honoured.

Any other host still gets `202` but no state transition. The inspector sees `202` either way.

**Power-off handoff** [v5.2]. With `beskar7.handoff=power-off` the inspector powers the host off after a `2xx` ([§9.1](#91-required-steps) step 7). For a host whose inspection report declares a `contractVersion` of `v5.2` or later, the controller then:

1. keeps the host `Deploying` when it applies the report, with the `InstalledOSBooted` condition saying what it waits for, and stops the deployment timeout;
2. waits until the BMC reports the host off, and forces it off when it is still on 5 minutes after the report (a lost `2xx` leaves the inspector parked);
3. waits while the host carries a pre-boot hook ([PhysicalHost → Holding a boot](physicalhost.md#holding-a-boot));
4. clears the one-time boot override, which would win over `BootNext`, and powers the host on. A BMC that refuses the clear does not stop the power-on: should the host PXE boot, `/boot` refuses it ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering));
5. moves the host to `Ready`.

These steps need the BMC: a BMC fault makes the machine wait, not fail. For an older inspector, or a report without `contractVersion`, the host goes to `Ready` when the report is applied, as before, and the inspector reboots by itself. While the host waits, a later `/provision-failed` or a repeat of this report changes nothing.

The inspector MUST call this endpoint after zeroing the in-memory user-data buffer and before `reboot(2)` or the `v5.2` power-off. Without the call the controller cannot confirm the deployment, and the host ends in `DeploymentTimedOut`.

### 4.5 `POST /api/v1/provision-failed/{namespace}/{hostName}` — deploy-failure signal

[v4.1] The inspector SHOULD call this when Phase 2 fails at any step (image fetch, digest verify, disk write, `COS_OEM` mount or inject, user-data injection), so the controller fails the host at once instead of waiting for the deployment timeout.

**Auth.** `Authorization: Bearer <token>`, the same per-host token as [§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report) to [§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal).

**Body.** Advisory `{"reason":"<short failure description>"}`. The reason is a hint for the operator and never drives control flow. The controller sanitizes it before storing: it strips control characters and newlines, caps it at 256 characters and prepends `inspector reported deploy failure: `. A missing, empty or non-JSON body gives a generic message. The body is capped at 64 KiB, and an oversized body is not rejected.

**Success.** `202 Accepted` with `{"status":"accepted"}`.

**Failure.** `401` on an expired or invalid bearer, and `500` on an internal error, both opaque. A controller older than v4.1 answers `404`. Once the controller has failed the machine, the token keeps authenticating for 5 more minutes ([§3](#3-trust-model-overview)), which covers retries of this call.

**Controller action.** Patches `ProvisionFailedRequestAnnotation` (sanitized reason, plus its binding) onto the `PhysicalHost`. The reconciler reads it on its next pass, before it contacts the BMC. It moves `State` to `StateError`, sets `Status.ErrorMessage` and clears the annotation. It ignores and removes an annotation without a valid binding. The `Beskar7MachineReconciler` then marks the machine terminally failed (`status.phase=Failed`, `InfrastructureReady=False`, reason `DeploymentFailed`).

The report is honoured on a host that is:

- `StateDeploying`;
- claimed and still `StateInspecting`. An inspector that found no target disk ([§9.1](#91-required-steps) step 2) reports that right after its inspection report, before it polls `/bootstrap`. An instance from before the accepted report gate ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)) also serves `/bootstrap` early, so a deploy step can fail before the controller has validated the inspection report. The report is held and applied or dropped as for [§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal);
- claimed and in a BMC-level `StateError` that interrupted `StateDeploying`, as for [§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal).

Any other host gets `202` but no state transition.

**Inspector requirements.**

- The inspector MUST call this on any Phase 2 deploy-step error (image fetch, digest verify, disk write, `COS_OEM` mount or inject), then exit. It MUST NOT continue to the provisioned POST, `reboot(2)` or the `v5.2` power-off.
- The inspector SHOULD retry transient failures as for [§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal).
- A failing provisioned callback is not a deploy-step error. The disk is complete by then and the controller may have taken the call ([§9.1](#91-required-steps) step 5.6), so the inspector does not call this endpoint for it.
- The inspector MUST tolerate a `404` (a controller without this endpoint). Treat it as "endpoint unavailable", do not retry it as an error, and let the deployment timeout surface the failure.

### 4.6 `GET /api/v1/network-data/{namespace}/{hostName}`: per-host network data

[v4.3] Serves the network configuration the installed OS uses on a claimed host. It carries addresses that cannot travel in the bootstrap data, which the bootstrap provider renders per `Machine` before beskar7 claims a host.

**Auth.** The same bearer token as [§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report), under the same rule as [§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data): only a token bound to the machine that claims the host is served. Both handlers resolve the host the same way.

**Source.** The key `networkData` of the Secret that `PhysicalHost.spec.networkDataSecretRef` names, in the host's namespace.

- The Secret MUST carry the annotation `beskar7.infrastructure.cluster.x-k8s.io/network-data-host: <hostName>`, or it is refused. The annotation is on the Secret because anyone who can patch a `PhysicalHost` could otherwise point it at any Secret in the namespace.
- The Secret MAY carry `beskar7.infrastructure.cluster.x-k8s.io/network-data-consumer: <uid>`. When it does and the host is claimed, the value MUST equal `spec.consumerRef.uid`, or the Secret is refused. This stops a host claimed again from being served the previous claim's network before the Secret is rendered again. An unclaimed host skips this check.
- The controller publishes the result of the same checks on the host's `NetworkDataReady` condition.

**Responses.**

| Status | Meaning |
|---|---|
| `200` | The `networkData` bytes, verbatim and never parsed, at most 64 KiB (`Content-Type: application/octet-stream`, `Cache-Control: no-store`). Cloud-init `network-config` v2 by convention. The controller does not check the format. |
| `404` | Only "no network data": the host has no `networkDataSecretRef`. A v4.2 controller has no such route and also answers `404`, which reads the same to the inspector. |
| `401` | The bearer gate, and any resolution failure after it: host not found, credentials not bound to a claiming machine, the claim changed during the request, or the machine is gone or has failed. These are not `404`s (unlike on `/bootstrap`), because here a `404` means "install without the file". |
| `409` | The ref is set but the controller cannot serve it: the Secret is missing, does not opt in for this host, names another consumer, has no non-empty `networkData` key, or is over the cap. The endpoint checks this on its own live read of the Secret. The condition is for operators and is never an input. |
| `500` | The Secret could not be read (a transient API error). |

**Controller side.** A host whose ref is set and whose `NetworkDataReady` is not `True` for its current generation is not claimed. A claimed host whose condition goes `False` is not booted. Its `Beskar7Machine` waits with `InfrastructureReady=False`, reason `WaitingForNetworkData`. So `409` only happens when the Secret changes between that check and the fetch.

**Inspector requirements.** The inspector MUST call this in Phase 2 after `/bootstrap` returns `200` and before the disk write ([§9.1](#91-required-steps) step 4), so a refusal never costs a wiped disk. It holds the bytes in memory and never logs them.

| Response | Inspector action |
|---|---|
| `200` | Write the bytes as [§9.1](#91-required-steps) step 5.4 says. |
| `404` | Write no file. Remove any `/oem/beskar7/network-data` the image already carries (an image captured from a provisioned disk has the source host's file). Go on. |
| `409` | Call `/provision-failed` ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)) and leave the disk untouched. The host MUST NOT be installed without the network it was given. |
| `401`/`403` | Abort, as on `/bootstrap`. |
| `5xx` or network error | Retry with backoff within `beskar7.timeout`, then call `/provision-failed` and leave the disk untouched. |

**Compatibility.** A v4.3 controller with a v4.2 inspector never has the endpoint called, so a host that references network data installs without the file. The controller docs give the minimum inspector version for `networkDataSecretRef`. A v4.2 controller with a v4.3 inspector gets `404` and writes no file.

### 4.7 `POST /api/v1/cleaned/{namespace}/{hostName}`: disks wiped

[v4.4] The inspector of a cleaning boot (`beskar7.mode=clean`) reports that every disk is wiped ([§9.3](#93-clean-mode-v44)).

**Auth.** Bearer, but only the token of the host's cleaning run. The bootstrap-token Secret holds it with `purpose: clean` and no consumer, and the host is unclaimed and in `Cleaning`. No claim's token is accepted here. The cleaning token is accepted on no other bearer-gated route ([§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report) to [§4.6](#46-get-apiv1network-datanamespacehostname-per-host-network-data)), so a cleaning boot can never reach bootstrap data. It lives `auth.CleaningTokenLifetime` (30 min) and is removed when the run ends.

**Body.** Advisory `{"status":"cleaned"}`.

**Success.** `202 Accepted`. The handler leaves a bound annotation ([§3](#3-trust-model-overview)). The `PhysicalHost` controller sets `HostCleaned=True`, clears the boot override, forces the host off and moves it to `Available`. A report on a host that is not `Cleaning` is acknowledged and ignored.

**Failure.** Opaque `401`. `500` when the host cannot be annotated.

**Inspector requirements.** Call it only after every disk is wiped. Retry a transport failure or `5xx` as for [§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal). After a `2xx` the inspector MAY power off. The controller forces the host off either way.

### 4.8 `POST /api/v1/clean-failed/{namespace}/{hostName}`: wipe failed

[v4.4] Same auth as [§4.7](#47-post-apiv1cleanednamespacehostname-disks-wiped). The body is `{"reason":"<short description>"}`, sanitized and stored like [§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)'s with the prefix `inspector reported clean failure: `.

The controller moves the host to `Error` with `HostCleaned=False`, reason `CleaningFailed`, and holds it there. An unclaimed host in that `Error` is never made `Available` until the operator sets a new `spec.cleaning.request` (a new run) or `spec.cleaning.mode: Disabled` (release without a wipe).

The inspector SHOULD call it when any disk could not be wiped, then exit.

---

## 5. Kernel cmdline parameters

`/boot` renders these into the inspector's kernel cmdline. The inspector parses them from `/proc/cmdline`.

| Param | Required | Meaning |
|---|---|---|
| `beskar7.api` | yes | Externally reachable HTTPS base URL of the callback server, for example `https://beskar7.example.com:8082`. MUST NOT be a `*.svc` cluster-internal name ([§8](#8-tls-and-reachability)). |
| `beskar7.namespace` | yes | `PhysicalHost` namespace, used in the endpoint paths. |
| `beskar7.host` | yes | `PhysicalHost` name. |
| `beskar7.token` | yes | The per-host bearer token (43-char `base64url`, no padding). **Secret.** |
| `beskar7.target` | yes, except with `beskar7.mode` | `Beskar7Machine.Spec.TargetImageURL`: the whole-disk raw image the inspector writes to the target disk. A Kairos image, or with `beskar7.layout=generic` a cloud image [v5]. MUST be `http://` or `https://`. Plain HTTP is allowed because integrity comes from `beskar7.target-digest`, not TLS ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)). |
| `beskar7.target-digest` | yes, except with `beskar7.mode` | The expected SHA-256 of the bytes at `beskar7.target`, matching `^sha256:[0-9a-f]{64}$`. It is `Spec.TargetImageDigest`, or the `Status.TargetImageDigest` pinned from `Spec.TargetImageDigestURL`. The inspector cannot tell which. The inspector MUST verify the written image against it and MUST refuse to boot (mount, inject, reboot) a non-matching image ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)). It is the only integrity and authenticity anchor for the OS image. |
| `beskar7.provider-id` | yes [v4.2], except with `beskar7.mode` | `b7://{PhysicalHost.Namespace}/{PhysicalHost.Name}`. Always rendered. The inspector MUST write it verbatim (no trailing newline, mode `0600`, root-owned) to `/oem/beskar7/provider-id` on `COS_OEM`, in the same mount session as `99_beskar7.yaml` ([§9.1](#91-required-steps) step 5.4). This lets a shared bootstrap template produce a per-host kubelet `--provider-id`, which templated `MachineDeployment` pools and multi-replica control planes need (see [Beskar7Machine → ProviderID & Node association](beskar7machine.md#providerid-node-association)). The controller checks it against `^b7://[a-z0-9.-]+/[a-z0-9.-]+$` (`validateProviderID`). |
| `beskar7.ca` | yes | Base64-encoded PEM of the CA the inspector uses to verify the callback's TLS certificate. Inline only. `/boot` reads it from the manager's callback cert dir: `ca.crt` if present (cert-manager and the chart's self-signed path both provide it), else `tls.crt`. The kernel's command line bounds it: 2047 bytes for all parameters together ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)). The encoded CA should stay under about 1500 bytes, so a chain does not fit, nor does an RSA-4096 certificate. This CA verifies only the callback endpoints ([§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report) to [§4.8](#48-post-apiv1clean-failednamespacehostname-wipe-failed)), never `beskar7.target`. See [§8](#8-tls-and-reachability). |
| `beskar7.handoff` | no [v5.2] | What the inspector does after a `2xx` on `/provisioned` ([§9.1](#91-required-steps) step 7). Absent means `reboot(2)`, as before `v5.2`. `power-off` means: set `BootNext` to the boot entry of the disk just written, then power the host off, so the controller starts the first boot of the installed OS ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). Rendered on every claim boot, right after `beskar7.provider-id` and before `beskar7.ca`, and only as `power-off`. The inspector MUST refuse any other value: it calls no endpoint and touches no disk. An older inspector ignores it and reboots, and the controller keeps the old path for its host. Not rendered with `beskar7.mode`. |
| `beskar7.layout` | no [v5] | How the per-host data lands on the target disk. Absent means `kairos`: the `COS_OEM` inject of [§9.1](#91-required-steps) step 5. `generic` means the `CIDATA` config drive of [§9.5](#95-generic-layout-v5). The controller only ever renders `generic`. The inspector MUST accept `kairos` as the same as absent, and MUST refuse any other value: it calls no endpoint and touches no disk. A `v4.x` inspector ignores the parameter, which is why `/bootstrap` has the layout gate ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)). |
| `beskar7.hostname` | with `beskar7.layout=generic` [v5] | The name of the owner `Machine`, rendered right after `beskar7.layout=generic` and never without it. The inspector writes it as `local-hostname` in the config drive's `meta-data`. It is a single DNS label (`[a-z0-9-]`, at most 63 characters). The controller refuses any other `Machine` name before it claims a host. An inspector given `beskar7.layout=generic` without it MUST fail closed, as for an unknown layout. |
| `beskar7.disk` | no | Operator pin for the target disk: a device path (`/dev/nvme0n1`, or a `/dev/disk/by-id/...` or `/dev/disk/by-path/...` link) or a kernel name (`sda`). From `Beskar7Machine.Spec.TargetDisk`, rendered after `beskar7.ca`. Without it, the inspector picks the smallest eligible disk ([§9.1](#91-required-steps) step 2). With it, the inspector MUST resolve it once to its canonical whole-disk kernel device (`/dev/<kname>`) and use that node for both validation and the write, so there is no re-lookup race. It MUST abort, with no fallback to auto-selection, if the device is missing, not a block device, not a whole disk (a partition, `dm`, loop), removable, read-only, or backing the running ramdisk. The beskar7-inspector initramfs has no udev, so nothing creates those links in it. Since inspector `v0.9.0` it works out the names udev would give each disk from sysfs and takes the disk with exactly the pinned name. A name that no disk, or several disks, have aborts the run. Up to `v0.8.0` a pin by link fails as missing. The write is capped at the pinned disk's capacity, so an image that does not fit aborts as a size-limit breach ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)). |
| `beskar7.mode` | no [v4.4] | `clean` on a cleaning boot ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering), [§9.3](#93-clean-mode-v44)), `inspect` on an onboarding boot [v4.5] ([§9.4](#94-inspect-mode-v45)). Absent means a provisioning run. In clean and inspect mode the inspector MUST NOT require `beskar7.target`, `beskar7.target-digest`, `beskar7.provider-id`, `beskar7.disk`, `beskar7.ip`, `beskar7.layout`, `beskar7.hostname` or `beskar7.handoff`, and MUST NOT act on them if present. Any other value MUST be refused: the inspector calls no endpoint and touches no disk. A v4.4 inspector therefore refuses `inspect`. |
| `beskar7.timeout` | no | Inspector-side overall timeout in seconds. The controller does not render it. |
| `beskar7.debug` | no | `true` asks for verbose console logging. The log format is not part of the contract and the inspector has no shell. The controller does not render it. |
| `BOOTIF` | no | The provisioning NIC's MAC in pxelinux/iPXE form, `01-aa-bb-cc-dd-ee-ff`. It is the established netboot convention, not a `beskar7.*` key. `/boot` renders it from the `?mac=` query ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)). The inspector DHCP-configures the matching interface. It is the deterministic way to pick a network. Without it, see [§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking). |
| `beskar7.ip` | no | Static network for DHCP-less or VLAN-pinned networks, from `Beskar7Machine.Spec.StaticIP`. The format is `<ip>::[<gw>]:<mask>[:<dns>]`. `<ip>` is a dotted IPv4. `<gw>` is an optional dotted IPv4 gateway (omit it for a gateway-less net). `<mask>` is a dotted netmask or a CIDR prefix length (`0`–`32`). `<dns>` is an optional dotted IPv4 resolver. When present, the inspector configures the NIC selected by `BOOTIF` statically and skips DHCP. A multi-NIC host with `beskar7.ip` but no `BOOTIF` MUST be rejected ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)). `/boot` fails the render with the opaque `404` if the value is invalid. |
| `console` | no [v4.6] | The kernel's own parameter, not a `beskar7.*` key. The inspector does not parse it. One `console=` per entry of `PhysicalHost.spec.inspector.console` (at most 4, for example `console=tty0 console=ttyS0,115200n8`), rendered last on the kernel line of a claim's, a cleaning and an inspect boot, in the order given. The last one is `/dev/console`. The kernel writes to every console listed, so the order only decides where an inspector's stdout goes. Without it the kernel uses its default console, usually VGA only, and a serial console shows nothing after iPXE. Each value matches `^[A-Za-z][A-Za-z0-9]{0,15}(,[0-9]{1,7}([noe][5-8]?r?)?)?$`. The CRD checks it and `/boot` checks it again. An invalid value fails the render with the opaque `404`. |
| `loglevel` | no [v4.6] | The kernel's own console log level, not a `beskar7.*` key. Always rendered as `loglevel=5`, after every other parameter except `console=`, on every boot. The kernel prints its `Kernel command line:` notice (level 5, which includes `beskar7.token`) only below the log level, so `5` keeps it off every console that might be recorded: VGA, serial, a BMC's virtual KVM. Warnings (level 4) and worse still show. The line stays in the kernel's ring buffer. It does not filter the inspector's own output, which the inspector writes to the console devices directly. |

The only secret on the cmdline is `beskar7.token`. That is acceptable for a single-purpose, short-lived inspection ramdisk. The inspector MUST NOT persist the cmdline to durable logs. The token cannot leak into the provisioned OS's `/proc/cmdline`: the host reboots through its firmware, so the target OS boots with its own cmdline and no `beskar7.*` parameters.

---

## 6. Inspection report schema (wire format)

The POST body of [§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report). The controller decodes it into `InspectionReportRequest` (`controllers/inspection_handler.go`). Every field is optional except `pciDevices`, which an inspector at `v5.1` or later always sends, `[]` included. Each of its entries has all five fields, `numaNode` `0` included. Unknown fields are ignored.

```jsonc
{
  "manufacturer": "string",
  "model": "string",
  "serialNumber": "string",
  "bootModeDetected": "UEFI" | "Legacy",
  "firmwareVersion": "string",
  "cpus": [
    { "id": "string", "vendor": "string", "model": "string",
      "cores": 0, "threads": 0, "frequency": "string" }
  ],
  "memory": [
    { "id": "string", "type": "string", "capacity": "32GiB", "speed": "string" }
  ],
  "disks": [
    { "name": "string", "model": "string", "sizeGB": 0,
      "type": "HDD" | "SSD" | "NVMe", "serialNumber": "string" }
  ],
  "nics": [
    { "name": "string", "macAddress": "string", "driver": "string",
      "speed": "string", "ipAddresses": ["string"] }
  ],
  "contractVersion": "v4.5",   // v4.5, optional
  "systemUUID": "string",      // v4.5, optional
  "bootMACAddress": "string",  // v4.5, optional
  "targetDisk": "string",      // v4.5, optional
  "pciDevices": [              // v5.1 or later, always sent; [] when none or not readable
    { "address": "0000:17:00.0", "vendorID": "10de", "deviceID": "2331",
      "classCode": "030200", "numaNode": 0 }
  ]
}
```

**Optional fields** [v4.5]. The inspector SHOULD send these on every report, in a provisioning run and in inspect mode, and omit any it cannot determine. The controller tolerates their absence and records them in `PhysicalHost.status.inspectionReport`.

| Field | Content |
|---|---|
| `contractVersion` | The contract version the inspector implements (its `CONTRACT_VERSION`), `v` plus the number, for example `v5`. The controller records a value that matches `^v[0-9]{1,4}(\.[0-9]{1,4}){0,2}$` and stores anything else as `""`. Required in practice for a `Generic` machine, see below. |
| `systemUUID` | The SMBIOS Type 1 UUID, as Linux exposes it in `/sys/class/dmi/id/product_uuid`: 36 characters, lower-case hex, `8-4-4-4-12`, with the first three fields decoded little-endian (SMBIOS 2.6 and later). Omitted when the firmware reports all zeros (not present) or all `FF` (not set). |
| `bootMACAddress` | The MAC of the provisioning NIC the inspector brought up ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)), in the `nics[].macAddress` form. It is the `BOOTIF` NIC when `BOOTIF` is rendered. Otherwise it is the single NIC, or on a multi-NIC host the DHCP-race winner, which need not be the NIC the firmware PXE-booted from. Omitted in `--dry-run`. |
| `targetDisk` | The `disks[].name` of the disk the [§9.1](#91-required-steps) step 2 selection picks. It is the resolved pin when `beskar7.disk` is rendered. Otherwise (every inspect-mode run, and a provisioning run without a pin) it is the auto-selected smallest eligible disk. It says nothing about whether the image fits. Omitted when no disk qualifies. In inspect mode that is not a failure and the report is still posted. |

**PCI devices** [v5.1]. An inspector at `v5.1` or later MUST send `pciDevices` on every report, in a provisioning run and in inspect mode. It has one entry per PCI function under `/sys/bus/pci/devices`, sorted by `address` as a plain string. Bridges (class `06`) and SR-IOV virtual functions are listed too. Each entry carries:

| Field | Content |
|---|---|
| `address` | The sysfs directory name, `domain:bus:device.function` (`0000:17:00.0`). The domain has at least 4 hex digits and can have more: Intel VMD puts NVMe drives in domains such as `10000`. |
| `vendorID`, `deviceID` | The `vendor` and `device` files, 4 lower-case hex digits without `0x` (`10de`, `2331`). |
| `classCode` | The `class` file, 6 lower-case hex digits without `0x`: class, subclass and programming interface (`030200`). |
| `numaNode` | The `numa_node` file, or `-1` when the kernel does not know it or the file cannot be read. Always sent, because `0` is a real node. |

The probe reads only the `vendor`, `device`, `class` and `numa_node` files of each function. It MUST NOT open `config`, `resource*` or `rom`, load a driver or touch a device. There are no names, because the ramdisk ships no `pci.ids`. GPUs and accelerators show up by class (`03`, `12`). DPUs show up by vendor and device ID, because on the host they are network controllers (`02`). A vendor ID alone can match more than the cards: `10de` also matches NVSwitch bridges and GPU audio functions, so counting GPUs needs the class too.

| Report | Meaning |
|---|---|
| `pciDevices` with entries | Every PCI function of the host. |
| `[]` | The inspector found no PCI devices, or could not read `/sys/bus/pci/devices` or one function. Inspection goes on. |
| no `pciDevices` | An inspector older than `v5.1`. |

The list is complete or it is `[]`, never partial, because a partial list would undercount a requirement. A function whose `vendor`, `device` or `class` file returns `ENOENT` or `ENODEV` during the scan was removed (hot unplug, a VF torn down) and is skipped. Any other error reading one of those three files makes the whole list `[]`. An error reading `numa_node` never does: it only sets that entry's `numaNode` to `-1`. A bare-metal host always has PCI functions, bridges at least, so `[]` in practice means a read failed. The inspector SHOULD log the read error.

A controller at `v5.1` or later keeps a missing list apart from an empty one, and a missing `numaNode` apart from node `0`. It treats a list that breaks [§6.1](#61-validation-rules-the-inspector-must-satisfy) as `[]` ([§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report)). A `hardwareRequirements.pciDevices` entry checked against a missing or empty list fails with a reason that says the report lists no PCI devices, never as "found 0". A controller older than `v5.1` ignores the field. The controller records the list in `status.inspectionReport.pciDevices`.

**`contractVersion` and the `Generic` layout** [v5]. An inspector that declares no version, or one below `v5`, cannot write the config drive. For a machine with `spec.targetImageLayout: Generic`, the controller then fails the machine with `InfrastructureReady=False`, reason `InspectorContractUnsupported`, and does not move the host to `Deploying`. It compares the major number after `v`. A `Kairos` machine ignores the field.

### 6.1 Validation rules the inspector MUST satisfy

The controller checks the report against `Beskar7Machine.Spec.HardwareRequirements` (`checkHardwareRequirements` in `controllers/beskar7machine_inspection.go`). For it to evaluate correctly:

- **CPU cores.** The controller sums `cpus[].cores` for `MinCPUCores`. Emit one entry per physical CPU package with that package's real core count. Do not emit one entry per logical processor, and do not repeat a per-socket count.
- **Memory.** `memory[].capacity` MUST carry a unit suffix: `GB`, `GiB`, `MB`, `MiB`, `TB` or `TiB` (`parseMemoryCapacityGB`). A bare integer is rejected. Emit one entry per populated DIMM where SMBIOS Type 17 exposes it.
- **Disk size.** `disks[].sizeGB` is summed for `MinDiskGB`. Emit integer GB.
- **NIC IPs.** `nics[].ipAddresses` MUST be a JSON array of individual address strings, not one comma-joined string.
- **v4.5 optional fields.** `bootMACAddress` MUST equal the `macAddress` of one `nics[]` entry. `targetDisk` MUST equal the `name` of one `disks[]` entry. `systemUUID` MUST be the 36-character lower-case form above. A value the inspector cannot determine is omitted, never sent empty or guessed.
- **PCI devices** [v5.1]. From an inspector at `v5.1` or later `pciDevices` is always present and lists every PCI function, bridges and virtual functions included. Each `address` appears once, and the addresses are strictly increasing, compared as plain strings. In each entry `address` is lower-case `dddd:bb:dd.f` with a domain of 4 to 8 digits, `vendorID` and `deviceID` are 4 and `classCode` is 6 lower-case hex digits without `0x`, and `numaNode` is always present and `-1` or more. There are at most 2048 entries. The controller never truncates: a list over the cap, or with an entry that breaks these rules, is treated as `[]` ([§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report)), so the inspector sends the whole list or `[]`. When `/sys/bus/pci/devices`, or a function the scan did not see removed, cannot be read, the inspector sends `[]`, never `null`.

---

## 7. Single-use semantics (boot nonce)

- **Consume.** The first successful `/boot` fetch consumes the nonce by setting `Status.Bootstrap.BootNonceConsumedAt` together with `Status.Bootstrap.BootNonceConsumedHash`, the hash of the nonce consumed. The write MUST be atomic (optimistic-locked) so two concurrent fetches cannot both see a fresh nonce. The annotation writes of the other callbacks drop optimistic locking because they have a single writer. Here a `Conflict` is the wanted outcome and MUST be enforced. The controller writes the record directly. It is the one place a callback handler writes `PhysicalHost` status.
- **One record, one nonce.** The nonce in the Secret counts as consumed only while its SHA-256 equals `BootNonceConsumedHash`. `Status.Bootstrap` outlives a claim, so a re-claimed host's fresh nonce sits next to the record of the previous one. That old record MUST NOT count for the fresh nonce. Nothing clears the record, because a reconciler clearing it without an optimistic lock could erase a consume `/boot` had just recorded. The fresh nonce's first fetch replaces it. A record with no `BootNonceConsumedHash` is read the safe way: `/boot` records the current nonce's consume afresh, and the controller never reuses a nonce such a record might describe.
- **Re-serve.** The record also names the consuming client (`Status.Bootstrap.BootNonceConsumedClientHash`, an HMAC-SHA256 of the client address keyed with the nonce, so it reveals nothing to anyone without the nonce). A second fetch from that same client within 2 minutes of the consume (a race loser, or a legitimate retry) is allowed and MUST return identical content ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)). Any other fetch of a consumed nonce gets the opaque failure, even before expiry. So a nonce read off the provisioning network is worthless once the host has fetched it, unless the reader can also send from the host's address within those 2 minutes. A record that names no client re-serves to nobody.
- **Re-provision.** A reboot, an inspection-timeout retry or a delete-and-recreate MUST mint a fresh nonce and a fresh bearer token. There is no "un-consume".

---

## 8. TLS and reachability

- **HTTPS only.** All eight endpoints are HTTPS-only. The inspector MUST verify the callback server's certificate against the CA delivered inline in `beskar7.ca`. It MUST NOT offer or use an insecure-skip-verify option for the inspection POST or bootstrap GET, because those carry or return cluster join secrets. This matches the `RedfishConnection` rule that `InsecureSkipVerify` and `caBundleSecretRef` are mutually exclusive (`controllers/bmc_access.go`).
- **External reachability.** The host reaches the callback over an externally routable address (LoadBalancer, NodePort or Ingress), not cluster DNS. `beskar7.api` MUST be that address, and the serving certificate MUST have a SAN covering it. The `--bootstrap-url-base` default (`https://capb7-controller-manager.capb7-system.svc:8082`) is unreachable from bare metal, so operators MUST override it. The manager logs a warning at startup when it contains `.svc`.
- **Serving-cert structure.** The inspector verifies with rustls/webpki, which is stricter than OpenSSL. The serving certificate MUST be a non-CA leaf (`basicConstraints: CA:FALSE`, `extendedKeyUsage: serverAuth`) issued by a separate CA, and `beskar7.ca` MUST be that issuing CA, not the leaf. A single self-signed cert that is its own CA (`CA:TRUE`), used as both the served cert and `beskar7.ca`, is rejected at the TLS handshake even though `curl` accepts it. cert-manager and the chart's self-signed path (`genCA` + `genSignedCert`, with `ca.crt` in the Secret) both satisfy this. A hand-rolled cert dir with only a self-signed `tls.crt` and no `ca.crt` does not.
- **Chainload hop.** The operator's boot infrastructure serves the per-host iPXE script (with the `/boot/...{nonce}` URL) and the kernel and initrd. That hop MUST be HTTPS. Plain HTTP exposes the nonce, and a plain-HTTP kernel or initrd is an OS-image MITM. The controller does not enforce this: it renders the `InspectionImageURL` it is given, `http://` included. See [iPXE setup](ipxe-setup.md).
- **Trust on first use for `/boot`.** The `/boot` fetch happens before the inspector has the CA, because `/boot` delivers it. That one request is trust-on-first-use for the callback cert. This is acceptable because `/boot` carries no host secret beyond the nonce, which is already on the wire by assumption, and every later call verifies against the delivered CA. The inspector MUST NOT cache the cert it saw as a trust anchor across boots.

### 8.1 Target-image integrity (digest pinning, not TLS)

The OS image (`beskar7.target`) is a separate trust domain. A content digest protects it, not transport security.

- **Digest only.** The image MAY be served over plain HTTP. Its integrity and authenticity come entirely from `beskar7.target-digest` ([§5](#5-kernel-cmdline-parameters)), which reaches the inspector over the verified path that delivered the rest of the cmdline. There is no signature, so the digest is the only thing binding the bytes to the operator. The operator MUST compute it over the exact artifact served at `beskar7.target`: a pinned, immutable image, never a mutable `latest`-style URL.
- **Scheme and redirects.** `beskar7.target` MUST be `http://` or `https://`. The inspector MUST reject any other scheme (`file://`, `unix://`, ...) and MUST NOT follow a redirect that changes scheme or host to a non-`http(s)` target. The digest check MUST hold across any redirect it follows. This stops a plain-HTTP MITM from redirecting the fetch to a local path or an internal address (SSRF).
- **No public roots.** The inspector's TLS trust store holds only the cmdline-delivered callback CA. It has no public webpki roots, so it MUST NOT try to verify a TLS certificate for the image host. The digest is the only integrity check on the image fetch.
- **Stream to disk, gate the reboot.** The image is a multi-GB raw disk, so the inspector MUST NOT buffer it in RAM or tmpfs. It streams the download straight to the target disk and computes the SHA-256 over the same stream. When the write completes, it compares the digest to `beskar7.target-digest` with a full-length exact comparison. Constant time is not required, because the digest is public. The gate is on the boot decision, not the write: only a matching digest lets the inspector mount `COS_OEM`, inject the user-data and reboot. On a mismatch, short read or size-limit breach the inspector MUST abort. It MUST NOT mount the image, inject the user-data or reboot. The disk stays unbootable by design. The host falls back to PXE and the next attempt mints a fresh nonce ([§7](#7-single-use-semantics-boot-nonce)) and overwrites the disk. Writing unverified bytes is safe because the image holds no secret and the host never boots it.
- **Size bound.** The inspector MUST enforce a maximum image size (a build default) and abort the download when it is exceeded. The bound SHOULD also be capped by the selected disk's capacity, because an image larger than the disk can never deploy. A plain-HTTP MITM cannot forge the digest, but without a bound it can serve an endless body to fill the disk or stall provisioning.
- **Digest format.** `beskar7.target-digest` MUST match `^sha256:[0-9a-f]{64}$` (lower-cased before comparing). The inspector MUST reject a malformed, truncated or non-`sha256:` digest. Another algorithm is a contract bump, not a client extension.

Ironic, Metal³ and Tinkerbell treat the image the same way: a public, non-secret artifact pinned by checksum. This is acceptable only because the image holds no secret. The per-host secret (the CAPI join data) arrives separately over the verified-TLS `/bootstrap` GET and is injected locally ([§9](#9-inspector-required-behavior-client-contract)). It is never part of the published image.

### 8.2 Network bring-up (the inspector configures its own networking)

The inspector boots with the provisioning NIC down and unaddressed. It MUST configure networking itself in Phase 1, before the inspection POST.

- **No kernel `ip=`.** The inspector MUST NOT rely on the kernel's `ip=` autoconfiguration. The inspector ships a minimal initramfs and loads NIC drivers as modules after boot, which is past the kernel's ipconfig stage. The inspector brings the link up and gets an address itself.
- **DHCP is the default.** The inspector runs a one-shot DHCP exchange on the provisioning NIC (by construction the DHCP/PXE network the host booted from), then applies the lease and the default route. It does this natively, with no `dhclient` or `udhcpc`.
- **NIC selection.** `BOOTIF` ([§5](#5-kernel-cmdline-parameters)) picks the NIC. It is the MAC of the interface that PXE-booted, rendered from the operator iPXE's `?mac=` query, and it is the recommended path. Without `BOOTIF`:
    - A single-NIC host uses its one NIC.
    - A multi-NIC host brings every link up, runs DHCP on all of them at once and applies the winner. It prefers a lease with a default gateway, then the lowest-sorted interface name. Only the winner stays addressed and the others go back down.

  `BOOTIF` removes the ambiguity, and it is the way to pin a specific network when several offer gatewayed leases.

- **DNS.** The inspector writes the DHCP option-6 servers to `/etc/resolv.conf`, so a hostname `beskar7.api` resolves. Operators SHOULD still use an IP-literal `beskar7.api` (the controller renders `--bootstrap-url-base` verbatim), because a hostname relies on a DHCP-supplied resolver. Confidentiality does not depend on it. A misdirected hostname fails the TLS check ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)) instead of leaking the join secret. If DHCP offers no option-6 servers, no `/etc/resolv.conf` is written and a hostname `beskar7.api` fails at the report POST.
- **Trust.** DHCP is unauthenticated and the provisioning L2 is semi-trusted. A rogue DHCP server can deny or misdirect provisioning, but it cannot read the join secret. The verified-TLS `/bootstrap` GET against the cmdline-delivered CA protects that, not the network.
- **Static network** (`beskar7.ip`). For DHCP-less or VLAN-pinned networks. When `beskar7.ip` is set, the inspector configures the selected NIC statically (address, gateway, mask, optional resolver) and skips DHCP entirely. NIC selection still follows `BOOTIF`. A multi-NIC host with `beskar7.ip` and no `BOOTIF` is ambiguous and MUST be rejected. Single-NIC hosts work without `BOOTIF`. The trust model is the same as for DHCP.

VLAN-tagged provisioning networks are not supported ([§11](#11-deferred-and-open-items)).

---

## 9. Inspector required behavior (client contract)

### 9.0 Role of the inspector

The inspector is the only component that runs on the bare-metal host. The BMC/Redfish channel does power and boot-source control only, and the controller runs in the management cluster. Everything that needs the host itself belongs to the inspector: reading firmware inventory, choosing a disk, writing the OS, planting the join secret.

It runs in two phases:

- **Phase 1: enroll and inspect (always).** Parse the cmdline, probe hardware from firmware, select a target disk and POST the report. This populates `PhysicalHost.Status`, lets the controller check `HardwareRequirements` and records which disk will be written. Phase 1 changes nothing on the host's disks.
- **Phase 2: provision (only when bootstrap data is ready).** Fetch the CAPI bootstrap user-data, write the digest-pinned image to the selected disk, inject a per-host config embedding that user-data into the image's `COS_OEM` partition (or, with `beskar7.layout=generic`, write it to a config drive, [§9.5](#95-generic-layout-v5)) and reboot into the provisioned OS (with `beskar7.handoff=power-off` [v5.2], power off and let the controller start it). Phase 2 is the only destructive phase and the only one that handles the join secret.

`--dry-run` runs Phase 1 only (steps 1–3 below). It changes nothing and never reboots or powers off. It is the CI and report-only mode.

Inspect mode (`beskar7.mode=inspect`, [v4.5]) is the production form of Phase 1 only, for a host nobody has claimed ([§9.4](#94-inspect-mode-v45)).

### 9.1 Required steps

The inspector MUST:

1. Parse the [§5](#5-kernel-cmdline-parameters) params from `/proc/cmdline`, then bring up the provisioning network ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)): load the NIC driver, select the interface, get an address by DHCP, apply the lease and default route, and write any DHCP-supplied DNS to `/etc/resolv.conf`. (`--dry-run` skips this, because the CI host is already networked.)
2. Probe hardware natively (SMBIOS/DMI via `/sys/firmware/dmi/tables`, plus `/sys` and `/proc`) and build the [§6](#6-inspection-report-schema-wire-format) report so that it satisfies [§6.1](#61-validation-rules-the-inspector-must-satisfy). Then **select the target disk**:
    - If `beskar7.disk` is set, resolve it once to its canonical whole-disk kernel node ([§5](#5-kernel-cmdline-parameters)) and use exactly that device. Abort if it is missing, not a block device, not a whole disk, removable, read-only or backing the running ramdisk. Never fall back silently.
    - Otherwise auto-select the smallest eligible whole disk. Exclude partitions, virtual devices (`loop`, `ram`, `zram`, `dm`, `md`), removable and USB media, read-only or empty devices, and any device backing the running ramdisk.

    The inspector selects before it posts the report, so it does not know the image size yet. It never sees `MinDiskGB`, which the controller checks against the report's summed `disks[].sizeGB`. The write settles whether the image fits: it is capped at the selected disk's capacity ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)), so an image too large aborts there as a size-limit breach. The inspector reports that through `/provision-failed` ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)) with the reason `image too large`. The inspector MUST log (non-secret) which disk it chose and why, and MUST refuse to provision if no disk qualifies.

3. `POST` the report to `{api}/api/v1/inspection/{ns}/{host}` with the bearer token over verified TLS. Treat `202` as success. Retry transient failures with backoff.
4. *(Phase 2)* `GET {api}/api/v1/bootstrap/{ns}/{host}` with the same token over verified TLS to fetch the CAPI user-data. Then [v4.3] `GET {api}/api/v1/network-data/{ns}/{host}` the same way and keep the bytes in memory, before the disk write, handling the status as [§4.6](#46-get-apiv1network-datanamespacehostname-per-host-network-data) says.
5. *(Phase 2)* Deploy the OS to the selected disk. With `beskar7.layout=generic` [v5], steps 1, 2, 6 and 7 below apply as written and [§9.5](#95-generic-layout-v5) replaces steps 3, 4, 5 and 8.
    1. Stream `beskar7.target` (scheme and redirects restricted per [§8.1](#81-target-image-integrity-digest-pinning-not-tls)) directly to the target disk. Compute its SHA-256 incrementally and enforce the [§8.1](#81-target-image-integrity-digest-pinning-not-tls) size bound. Do not buffer the image in RAM or tmpfs.
    2. After the write, verify the computed digest against `beskar7.target-digest` (full-length exact comparison). On a mismatch, short read or size-limit breach, abort. MUST NOT mount, inject, reboot or power off. The next attempt recovers the unbootable disk ([§7](#7-single-use-semantics-boot-nonce), [§8.1](#81-target-image-integrity-digest-pinning-not-tls)).
    3. Re-read the selected disk's partition table and find the `COS_OEM` partition **by enumerating that disk's own partitions only**, not by a system-wide filesystem-label scan. The partition carrying the `COS_OEM` label MUST have the selected disk as its parent block device, and the inspector MUST verify that before mounting. If the disk has no `COS_OEM` partition after the write, abort. MUST NOT search other disks or mount a `COS_OEM` from another device, because a pre-existing or attacker-supplied disk could carry that label and capture the join secret. Mount the verified partition with `nodev,nosuid,noexec` and write the fetched user-data as a single numbered Kairos cloud-config file, `99_beskar7.yaml`. The `99_` prefix orders it after the image's built-in OEM configs, so the per-host config wins. The bootstrap Secret's `data["value"]` is placed byte-for-byte and MUST already be a valid Kairos `#cloud-config` ([§11](#11-deferred-and-open-items)). The inspector places the user-data and does not transcode it. It MUST write it only to the verified `COS_OEM` partition, never to the ramdisk's durable storage or logs. The file MUST be root-owned with mode `0600`.
    4. [v4.2] On the same mounted partition, write `beskar7.provider-id` verbatim to `/oem/beskar7/provider-id`: exactly the cmdline value (`b7://{ns}/{host}`), no trailing newline, mode `0600`, root-owned. Use the same mount session as step 3, before `fsync` and unmount. It is non-secret, so it MAY be logged, but SHOULD NOT be routinely.

        [v4.3] If step 4 fetched network data (`200`), write it verbatim to `/oem/beskar7/network-data` in the same mount session, mode `0600`, root-owned. On `404`, write no file and remove any `/oem/beskar7/network-data` the image already carries, so the host never comes up with another host's addresses. MUST NOT log the bytes.

    5. `fsync` the written files and their containing directory, unmount `COS_OEM` and zero the in-memory user-data buffer. The partition MUST be unmounted and the buffer zeroed before the provisioned callback fires. The network data also comes from a Secret, so the inspector SHOULD zero its buffer too.
    6. `POST` the provisioning-complete callback to `{api}/api/v1/provisioned/{ns}/{host}` with the same token over verified TLS ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). Treat any `2xx` (`202`) as success. The deploy is already committed, so the only open question is whether the controller has been told. The call is idempotent, so the inspector SHOULD retry a transport-level failure or a transient status (`408`, `429`, `5xx`) with bounded backoff. The reference inspector makes up to 12 attempts of up to 30 s each. It waits 0.5 s before the first retry and doubles the wait up to 8 s. It starts a retry only if that attempt can end within 150 s of the first one starting. Any other status, such as a `401`/`403` from a token that expired during a long deploy ([§3](#3-trust-model-overview)), or a call still failing once the retries run out, is fatal. The inspector MUST NOT proceed to `reboot(2)`, or to the power-off of the `v5.2` handoff. It stops with the disk as it is, and step 5.8 does not apply. The controller then fails the machine with `DeploymentTimedOut`. If it took a call whose responses were all lost, it has marked the machine provisioned for a host that never boots, and the `MachineHealthCheck`'s `nodeStartupTimeoutSeconds` replaces it ([§13](#13-node-join-timeout)).
    7. `reboot(2)`. On every path the `COS_OEM` partition MUST be unmounted before it. The firmware boots the provisioned OS, and Kairos applies the injected config on first boot.

        **With `beskar7.handoff=power-off`** [v5.2] the inspector does not reboot. It sets the UEFI `BootNext` variable to the boot entry of the disk it wrote, then powers the host off. A `BootNext` it cannot write is logged and does not stop the power-off: the disk's boot entry and the `/boot` refusal ([§4.1](#41-get-apiv1bootnamespacehostnamenonce-boot-param-rendering)) still bring the host to the disk. If the power-off fails, the inspector parks, and the controller forces the host off ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)).

    8. **Failure cleanup.** If a step fails while `COS_OEM` is mounted (the `99_beskar7.yaml`, `provider-id` or `network-data` write, or `fsync`), the inspector MUST remove the partial `99_beskar7.yaml` and any partial `provider-id` and `network-data` files, and unmount `COS_OEM` before it stops. It MUST NOT leave the join secret on an abandoned mounted partition or in a partial file. It MUST still zero the user-data buffer. A failed provisioned callback (step 5.6) is not a cleanup trigger. Both files are complete and `COS_OEM` is unmounted by then, and the controller may have taken the call. So the inspector leaves the disk as it is and does not call `/provision-failed`. The join secret stays on the disk until the host is re-provisioned, as after any release (see [`SECURITY.md`](https://github.com/beskar7/beskar7/blob/v0.17.0/SECURITY.md): no disk sanitization on host release).

6. Never log the bearer token, the nonce, the cmdline or the bootstrap or user-data bytes. The bearer token and join secret MUST NOT reach swap or any durable medium. The ramdisk MUST run swapless, or the inspector MUST `mlock` and zero those buffers.
7. Provide a `--dry-run` mode that does steps 1–3 and exits, without fetching bootstrap data, writing a disk, posting the provisioned callback, rebooting or powering off.

!!! note "Who consumes `provider-id`"
    beskar7 only writes the artifact. Turning it into a kubelet `--provider-id` is the operator's job. The verified pattern is a yip-format stage baked into the target image ([`examples/kairos-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-providerid-stage.yaml)). A `#cloud-config` `stages:` block in the bootstrap Secret does not work, because Kairos silently ignores it. The stage must run before the distro first starts, because `Node.spec.providerID` is immutable after registration. On k0s, [`examples/kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-providerid-stage.yaml) consumes the same artifact and patches the Node right after it registers. The Kairos k0s provider drops the kubelet flag, and setting a still-empty `providerID` is allowed.

### 9.2 Phase 1 → Phase 2 transition (bootstrap readiness)

The CAPI bootstrap provider produces the user-data asynchronously, so it may not exist when Phase 1 ends. `/bootstrap` returns the same opaque `404` for "not ready" and for real resolution failures ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)). So the inspector MUST poll:

- A `404` or `5xx` on `GET /bootstrap` means not ready yet. Retry with backoff. A `200` with user-data starts Phase 2 (step 5).
- Bound the poll by `beskar7.timeout` (or a build default). On timeout the inspector MUST NOT write the disk. It stops or powers off, which is a non-destructive failure the controller sees as an inspection or provisioning timeout. The controller mints a fresh nonce and token on the next attempt ([§7](#7-single-use-semantics-boot-nonce)).
- A `401`/`403` is not retryable. It means an expired or wrong bearer token (the 60-minute lifetime, [§3](#3-trust-model-overview)). The inspector MUST abort. The controller has to re-provision with a fresh token.
- The inspector keeps no state between attempts. The controller re-drives a timed-out host (re-PXE, fresh nonce and token, re-inspect). The inspector never retries across reboots.

### 9.3 Clean mode (v4.4)

With `beskar7.mode=clean` the inspector:

1. Brings up the network ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)). It MUST NOT call `/inspection`, `/bootstrap` or `/network-data`, and MUST NOT fetch or write any image.
2. Waits for the disk list to settle. For every whole disk that target selection would accept (physical, non-removable, writable, not backing the running ramdisk), it zeroes at least the first and last 8 MiB of the disk and of every partition on it. The disk's last range removes the GPT backup header, and the partition ranges remove filesystem, RAID and LVM signatures. Nothing stale boots or assembles afterwards. The data blocks stay on the disk and are recoverable, including `/oem/99_beskar7.yaml` with the previous join secret. This is **not** a secure erase and MUST NOT be described as one. No eligible disk at all is a failure.
3. Calls `/cleaned` ([§4.7](#47-post-apiv1cleanednamespacehostname-disks-wiped)) when every disk was wiped, or `/clean-failed` ([§4.8](#48-post-apiv1clean-failednamespacehostname-wipe-failed)) when any was not.

A run that reports nothing within `--cleaning-timeout` (default 20 min) fails with `HostCleaned=False`, reason `CleaningTimedOut`. The controller holds the host like a reported failure.

### 9.4 Inspect mode (v4.5)

With `beskar7.mode=inspect` the inspector runs Phase 1 for an unclaimed host, so the report is on the `PhysicalHost` before any claim. The controller boots it for an onboarding run ([PhysicalHost → Onboarding](physicalhost.md#onboarding)). The inspector:

1. Parses the cmdline without requiring `beskar7.target`, `beskar7.target-digest` or `beskar7.provider-id`, and acts on none of them, nor on `beskar7.disk` or `beskar7.ip`, if present ([§5](#5-kernel-cmdline-parameters)). It brings up the network ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)). An inspect boot carries no `beskar7.ip`, so this is DHCP.
2. Probes the hardware, selects the target disk as [§9.1](#91-required-steps) step 2 does (always by auto-selection, since no `beskar7.disk` is rendered) without writing it, and builds the [§6](#6-inspection-report-schema-wire-format) report with the v4.5 fields. No eligible disk is not a failure. `targetDisk` is omitted.
3. `POST`s the report to `/inspection` ([§4.2](#42-post-apiv1inspectionnamespacehostname-hardware-report)) as in [§9.1](#91-required-steps) step 3: `202` is success, a transient failure is retried with backoff within `beskar7.timeout`, and a `401` ends the run without a retry.
4. SHOULD power the host off once the report is accepted or the inspector gives up. Ending the run is the controller's job: it forces the host off through the BMC once it has applied the report, or on its onboarding timeout. The power-off only keeps the host from sitting in the ramdisk until then.

In inspect mode the inspector MUST NOT call `/bootstrap`, `/network-data`, `/provisioned`, `/provision-failed`, `/cleaned` or `/clean-failed`. It MUST NOT fetch or write any image, and MUST NOT write, wipe or partition any disk, write the ESP or change the firmware boot entries. There is no failure callback. An inspector that cannot report stops or powers off, and the controller ends the run on its onboarding timeout (`--onboarding-timeout`, default 10 min).

**Older inspectors.** A v4.3 or older inspector fails `MissingRequired` on the absent `beskar7.target`. A v4.4 inspector refuses `beskar7.mode=inspect` as an unknown value ([§5](#5-kernel-cmdline-parameters)). Neither reports or touches a disk, so the controller sees an onboarding timeout and nothing on the host has changed.

### 9.5 Generic layout (v5)

With `beskar7.layout=generic` the image is a plain cloud image (Ubuntu, Debian, RHEL-like). It has no `COS_OEM` and reads its first-boot configuration with cloud-init. The inspector hands cloud-init the per-host data on a NoCloud config drive: a small vfat partition labelled `CIDATA` that it adds at the end of the target disk. [`golden_config_drive_artifact.json`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_config_drive_artifact.json) pins the artifact.

The image's cloud-init MUST have `NoCloud` in its datasource list. Generic cloud images do. Builds for one cloud, such as Ubuntu's AWS or Azure images, pin that cloud's datasource and ignore `CIDATA`.

After [§9.1](#91-required-steps) step 5.2 (the digest matched), the inspector MUST:

1. Re-read the partition table of the selected target disk. It MUST be GPT or MBR. Anything else aborts. On GPT, move the backup header from the end of the image to the end of the disk before adding a partition.
2. Add one partition at the end of the disk: 8 MiB, never more than 16 MiB, starting on a 1 MiB boundary and ending at the last usable sector.

    | Table | Partition |
    |---|---|
    | GPT | Type `EBD0A0A2-B9E5-4433-87C0-68B6B72699C7` (basic data), name `CIDATA`. |
    | MBR | A free primary slot, type `0x0e`. |

    No free space or no free MBR slot aborts. So does an MBR image on a disk with more than 2^32 sectors (2 TiB with 512-byte sectors). Use a GPT image there. The space between the image and the drive stays free for cloud-init's `growpart`.

3. Find the new partition by enumerating the target disk's own partitions, and verify that its parent is the selected disk, as for `COS_OEM` ([§9.1](#91-required-steps) step 5.3). Create a vfat filesystem labelled `CIDATA` and mount it with `nodev,nosuid,noexec`.
4. Write these files to its root:

    | File | Content |
    |---|---|
    | `user-data` | The `/bootstrap` bytes, verbatim. |
    | `meta-data` | A YAML mapping with exactly three keys: `instance-id` and `provider-id`, both `beskar7.provider-id`, and `local-hostname`, which is `beskar7.hostname`. |
    | `network-config` | The [§4.6](#46-get-apiv1network-datanamespacehostname-per-host-network-data) network data, verbatim, only when it was fetched (`200`). On a `404` the file is not written and cloud-init uses its default, DHCP on the first NIC. |

    vfat has no file modes, so these files cannot be `0600`. Whoever can mount the drive can read the join secret, which on the installed OS is root. The inspector MUST NOT log the user-data or network-data bytes.

5. `fsync` the files and the directory, unmount, and zero the in-memory user-data and network-data buffers, before the provisioned callback.
6. Clean up if a step fails after the partition was added, in this order: unmount the drive, zero the partition's whole range, then delete its table entry. If the unmount or the zeroing failed, keep the entry, so a release wipe ([§9.3](#93-clean-mode-v44)) can still find and zero it. Zero the buffers and report through `/provision-failed` ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)) with a reason that names the config drive.

**What the controller checks first.** A `Generic` machine fails terminally, before anything is written, when:

- its owner `Machine` name is not a single DNS label (`InvalidMachineHostname`, before a host is claimed);
- its bootstrap Secret has a `format` key with a value other than `cloud-config` (`BootstrapFormatUnsupported`). The controller never parses `value`;
- the report declares a contract below `v5` ([§6](#6-inspection-report-schema-wire-format)).

**Node name and ProviderID.** cloud-init exposes the `meta-data` keys to `## template: jinja` user-data as `{{ ds.meta_data.provider_id }}` and `{{ ds.meta_data.local_hostname }}`, so one shared template can set the kubelet's `provider-id` and the node name per host. See [Beskar7Machine → Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

The drive stays on the disk after the first boot, like `COS_OEM`. A `Metadata` wipe on release zeroes 8 MiB at each end of every partition, so it zeroes the whole drive.

---

## 10. Versioning and anti-drift

This page carries the contract version, and both repositories record the version they implement. Byte-pinned golden fixtures live in [`test/contract/`](https://github.com/beskar7/beskar7/tree/v0.17.0/test/contract) (see its [`README.md`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/README.md)). A schema change on either side fails a test and forces a coordinated contract bump.

| Fixture | Guard | What it pins |
|---|---|---|
| [`golden_inspection_report.json`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_inspection_report.json) | `controllers/contract_test.go` | A canonical [§6](#6-inspection-report-schema-wire-format) report. The test decodes it leniently (as production does) and strictly (`DisallowUnknownFields`, the forward-drift catch), round-trips it, runs `buildInspectionReport` and runs `parseMemoryCapacityGB` over the memory entries. It also decodes a copy without the four v4.5 fields, which is what an older inspector sends. The inspector round-trips the same bytes in a serde test. |
| [`golden_boot_cmdline.txt`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_boot_cmdline.txt) | `TestBuildBootIPXEScript_GoldenCmdline` | The byte-exact `/boot` render, including `beskar7.provider-id`, `beskar7.handoff=power-off` [v5.2] and `loglevel=5`. Any reorder, rename or stray space fails. |
| [`golden_provider_id_artifact.json`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_provider_id_artifact.json) | `TestGoldenProviderIDArtifact_MatchesComputedValue` | The `/oem/beskar7/provider-id` artifact: path, content, mode, owner, no trailing newline. The test asserts the content equals the real `providerID()` output. It does not prove the inspector writes those bytes. That is the inspector's own test. |
| [`golden_network_data_artifact.json`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_network_data_artifact.json) [v4.3] | `TestGoldenNetworkDataArtifact_MatchesHandler` | The `/network-data` endpoint and the `/oem/beskar7/network-data` artifact: Secret key, opt-in annotation, cap, status per case, path, mode, owner, content. The test drives the real handler. |
| [`golden_inspect_boot_cmdline.txt`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_inspect_boot_cmdline.txt) [v4.5] | `TestBuildRunIPXEScript_GoldenInspectCmdline` | The byte-exact inspect-boot render. The inspector's cmdline tests parse it. |
| [`golden_generic_boot_cmdline.txt`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_generic_boot_cmdline.txt) [v5] | `TestBuildBootIPXEScript_GoldenGenericCmdline` | The byte-exact `/boot` render for a `Generic` machine. |
| [`golden_config_drive_artifact.json`](https://github.com/beskar7/beskar7/blob/v0.17.0/test/contract/golden_config_drive_artifact.json) [v5] | `TestGoldenConfigDriveArtifact_MatchesComputedValue` | The `CIDATA` config drive: placement, size, partition types, mount options, files and `meta-data` keys. It does not prove the inspector writes the drive. That is the inspector's own test. |

Not covered yet: a fixture for the shape of the `99_beskar7.yaml` file on `COS_OEM` (name, mode, owner; the content is operator-supplied), and request and response guards for `/provisioned` and `/provision-failed`. A regression to a system-wide `COS_OEM` label scan would still pass silently, so "no test failed" does not prove the deploy contract held for those surfaces. The inspector's own `target_disk` tests cover [§9.1](#91-required-steps) step 2: a pinned but ineligible disk aborts with no fallback, and auto-selection picks the smallest eligible whole disk and skips the ramdisk-backing device.

### 10.1 Version history

An inspector needs the version column to know what a controller feature requires. Every `v4.x` row is additive and backward-compatible with the one before.

| Version | Adds |
|---|---|
| **v1** | The boot-nonce and bearer-token trust model, three HTTPS endpoints (`/boot`, `/inspection`, `/bootstrap`), the [§6](#6-inspection-report-schema-wire-format) report, inline `beskar7.ca`. The handoff was kexec into a kernel and initrd image. v2 replaced that. |
| **v2** | Whole-disk image deployment instead of kexec. `beskar7.target-digest` and the digest-pinning model ([§8.1](#81-target-image-integrity-digest-pinning-not-tls)). Optional `beskar7.disk`. The disk-selection policy. The `99_beskar7.yaml` inject into `COS_OEM`. |
| **v3** | Optional `beskar7.ip` for static networks ([§8.2](#82-network-bring-up-the-inspector-configures-its-own-networking)). |
| **v4** | `POST /provisioned` ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). `StateDeploying`. `Spec.ProviderID`, `Status.Ready` and `Status.Initialization.Provisioned` are set only on that callback. `TokenLifetime` is 60 min. |
| **v4.1** | `POST /provision-failed` ([§4.5](#45-post-apiv1provision-failednamespacehostname-deploy-failure-signal)). |
| **v4.2** | Required `beskar7.provider-id` and the `/oem/beskar7/provider-id` artifact. |
| **v4.3** | `GET /network-data` ([§4.6](#46-get-apiv1network-datanamespacehostname-per-host-network-data)) and the `/oem/beskar7/network-data` artifact. |
| **v4.4** | Opt-in disk wipe on release (`spec.cleaning.mode: Metadata`). `beskar7.mode=clean`, `/cleaned` and `/clean-failed` ([§4.7](#47-post-apiv1cleanednamespacehostname-disks-wiped), [§4.8](#48-post-apiv1clean-failednamespacehostname-wipe-failed), [§9.3](#93-clean-mode-v44)). A v4.3 inspector booted for cleaning fails `MissingRequired` and never touches the disks, so hosts that opt in need a v4.4 inspector. |
| **v4.5** | `beskar7.mode=inspect` ([§9.4](#94-inspect-mode-v45)) and the four optional report fields ([§6](#6-inspection-report-schema-wire-format)). The controller renders inspect boots from beskar7 `v0.16.0` on. |
| **v4.6** | `loglevel=5` on every boot and one `console=` per `spec.inspector.console` entry ([§5](#5-kernel-cmdline-parameters)). The inspector ignores both as unknown keys, so only its `CONTRACT_VERSION` changes. |
| **v5** | The `Generic` image layout ([§9.5](#95-generic-layout-v5)): `beskar7.layout`, `beskar7.hostname`, the `CIDATA` config drive, and the layout gate on `/bootstrap`. No new endpoint or report field. A `Kairos` machine renders the `v4.6` script, so `v4.x` inspectors keep working for it. |
| **v5.1** | `pciDevices` in the [§6](#6-inspection-report-schema-wire-format) report, always sent: every PCI function as `address`, `vendorID`, `deviceID`, `classCode` and `numaNode`. The golden report fixture gains it. No endpoint or cmdline parameter added, and a `v5` controller ignores the field. |
| **v5.2** | `beskar7.handoff=power-off` on every claim boot ([§5](#5-kernel-cmdline-parameters)). After `/provisioned` the inspector sets `BootNext` and powers the host off, and the controller starts the first boot of the installed OS ([§4.4](#44-post-apiv1provisionednamespacehostname-provisioning-complete-signal)). The claim boot fixtures gain the parameter. No endpoint or report field added. An older inspector ignores the parameter and reboots. |

---

## 11. Deferred and open items

- **Redfish virtual-media nonce delivery.** Delivering the nonce out-of-band through the BMC would remove the pre-consumption L2 exposure. It needs per-vendor virtual-media support that `internal/redfish/` does not have. Revisit only if a non-single-purpose provisioning OS reuses the cmdline-token channel.
- **MAC learning.** beskar7 MAY pin the provisioning-NIC MAC into status from `InspectionReport.NICs` for inventory. It MUST NOT become a required spec field, because it duplicates the operator's DHCP mapping and is not a trust anchor.
- **VLAN-tagged provisioning networks.** Not supported. A later version can add it without changing the Phase 1 flow.
- **kexec.** The inspector hands off to the host firmware: a reboot, or from `v5.2` a power-off followed by the controller's power-on (one POST cycle either way). A later version MAY `kexec` into the written OS to skip the POST. That is an optimization, never a requirement.
- **Other image types.** Ignition images (Flatcar) and formats other than raw (`qcow2`) are not supported.
- **Bootstrap format.** The controller's `/bootstrap` and the inspector's inject are byte-verbatim. beskar7 never inspects or transcodes the CAPI bootstrap Secret's `data["value"]`. It lands as-is in `99_beskar7.yaml`, or in `user-data` with the `Generic` layout. So for a `Kairos` machine the Secret MUST already be a valid Kairos `#cloud-config` with the cluster-join directives, and for a `Generic` one cloud-init user-data. Mapping formats is the bootstrap provider's or the in-image Kairos agent's job. Two patterns:
    - **Standalone / k3s (validated).** Hand-author a Kairos `#cloud-config` Secret with a `k3s:` stanza and reference it from `Machine.Spec.Bootstrap.DataSecretName`. See [`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k3s-node.yaml).
    - **Kairos bootstrap provider.** `cluster-api-provider-kairos` emits Kairos cloud-config. The [cluster templates](cluster-templates.md) use it.
- **Failure recovery.** [§8.1](#81-target-image-integrity-digest-pinning-not-tls) aborts on a digest mismatch, and `--deployment-timeout` (default 20 min, from `PhysicalHost.Status.DeployingTimestamp`) turns a silent deploy abort into a terminal `DeploymentTimedOut`. An inspector that fails after the disk write without being able to report it (a `COS_OEM` failure, a network partition, a provisioned callback failing after its retries) times out at the controller and is re-driven with a fresh nonce and token ([§7](#7-single-use-semantics-boot-nonce)). A provisioned callback the controller took but whose responses were all lost leaves the machine provisioned on a host that never boots. `nodeStartupTimeoutSeconds` remediates that ([§13](#13-node-join-timeout), [§9.1](#91-required-steps) step 5.6). An image that writes cleanly but never becomes a joining node leaves the `Machine` in `Pending` until the node registers with `ProviderID=b7://...`. Retry policy is in [§12](#12-retry-policy) and the node-join timeout in [§13](#13-node-join-timeout).

---

## 12. Retry policy

The controller has no provisioning-retry loop. Provisioning failures are terminal on the `Beskar7Machine`, and CAPI handles remediation. A reprovision overwrites the whole disk, so it must be an explicit remediation decision. A second retry authority inside beskar7 would also fight CAPI's.

1. **Terminal on failure.** `InspectionTimedOut`, `DeploymentTimedOut` and `DeploymentFailed` go through `markTerminalFailure` and stop requeueing. Once `status.phase` is `Failed` the controller stops reconciling the machine. It can still be deleted, which is how CAPI replaces it. See [API reference → Conditions and the CAPI mirror](api-reference.md#conditions-and-the-capi-mirror) for how this shows as `InfrastructureReady=False` on the owning `Machine`.
2. **Re-drive mints fresh credentials.** When CAPI recreates the Machine or a released host is claimed again, `triggerInspection` mints a fresh single-use boot nonce (`BootNonceLifetime`, 10 min) and a fresh bearer token (`TokenLifetime`, 60 min). A consumed nonce stays spent ([§7](#7-single-use-semantics-boot-nonce)). A nonce that expires unconsumed (the host never PXE-booted) is re-minted on a later reconcile.
3. **Attempt limits belong to CAPI.** Cap attempts across delete-recreate cycles with `MachineHealthCheck` (`spec.remediation.triggerIf.unhealthyLessThanOrEqualTo` or `unhealthyInRange`, in the `cluster.x-k8s.io/v1beta2` schema) and the `MachineDeployment` or control plane `remediationStrategy`. See [`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/machinehealthcheck.yaml).
4. **`--deployment-timeout`** (default 20 min) bounds one `Deploying` phase and is meant to exceed a worst-case whole-disk write. `POST /provision-failed` short-circuits it whenever the inspector can still report. Size it as:

    ```text
    --deployment-timeout  >=  (image bytes / slowest provisioning-LAN throughput)
                              + COS_OEM inject + reboot margin
    ```

    A 3.5 GB image over a saturated 100 Mbit segment needs about 5 min of transfer alone. On slow networks, raise the timeout before it shows up as a spurious `DeploymentTimedOut`.

## 13. Node-join timeout

CAPI's `MachineHealthCheck.spec.checks.nodeStartupTimeoutSeconds` handles it. Recommended: `2700` (45 minutes). beskar7 runs no workload-cluster watch.

A node registering with `ProviderID=b7://<ns>/<host>` is visible only with the workload kubeconfig, which an infrastructure provider does not hold. CAPI core already associates Nodes with Machines.

- **Value.** `nodeStartupTimeoutSeconds: 2700` is the inspection timeout plus the deploy timeout plus 15 minutes. CAPI counts from the latest of the Machine's creation, the control plane's initialisation and the Machine's `InfrastructureReady` turning `True`. A `Beskar7Machine` keeps that condition `False` until its host is provisioned. So the timeout has to cover the 30 in-band minutes as well as the join. In lab runs a Kairos host reboots through firmware, auto-installs on first boot (recovery, reset, reboot, active), then the distro starts and the kubelet registers. That takes about 2–3 minutes. The 15 minutes leave margin for slow POST, large-disk expansion, a slow control plane and waiting before inspection. See [Beskar7Machine → Remediating with a `MachineHealthCheck`](beskar7machine.md#remediating-with-a-machinehealthcheck).
- **Envelope.** Inspection (10 min) and deploy (20 min) are in-band and beskar7-owned. The node join happens after the inspector is gone and needs no token. With 15 min for the join, the worst case is about 45 min. The 60 min `TokenLifetime` covers the in-band 30 min with margin.
- **Machine stuck at `Provisioned`.** If a Machine sits at `Provisioned` and never reaches `Running`, the cause is almost always a ProviderID mismatch, not a timeout. See [CAPI Machine stuck at `Provisioned`, never reaches `Running`](troubleshooting.md#capi-machine-stuck-at-provisioned-never-reaches-running-node-not-associated).

## 14. Backward-compatibility policy

How a controller tolerates an inspector on another version, and what a major version forbids.

- **Within a major version, changes MUST be additive and backward-compatible:**
    - a new endpoint: the peer tolerates a `404`;
    - a new optional cmdline parameter: the peer ignores unknown `/proc/cmdline` keys;
    - a new optional report field: the production lenient decode ignores it. The strict golden test is a deliberate forward-drift catch, not a runtime break.
- **A controller at `v4.x` tolerates an inspector at `v4.y` for all additive deltas.** For example, a v4.1 inspector ignores `beskar7.provider-id` and never writes `/oem/beskar7/provider-id`. An operator opts into a feature by upgrading controller, inspector and bootstrap template together.
- **Why `v5` is a major bump.** An older inspector would ignore `beskar7.layout`, write the whole disk, then abort on the missing `COS_OEM`. A new optional parameter is additive only when ignoring it does no harm. The controller keeps the harm out with the layout gate ([§4.3](#43-get-apiv1bootstrapnamespacehostname-capi-bootstrap-user-data)). For `Kairos` machines a `v5` controller serves any `v4.x` inspector.
- **`v5.1` and `v5.2` are minor bumps.** An older inspector ignores `beskar7.handoff` and reboots by itself, and the controller keeps the old path for a host whose report declares less than `v5.2`. An older inspector sends no `pciDevices`, so a `hardwareRequirements.pciDevices` entry fails on its report.
- **Breaking changes need a major bump and a deprecation window.** Breaking means removing or retyping a field, changing an endpoint's semantics, changing the ProviderID format (`b7://<ns>/<host>`) or changing the digest algorithm (`sha256:`).
