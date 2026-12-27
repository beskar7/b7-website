# PhysicalHost

A `PhysicalHost` is one bare-metal server and its BMC connection. A `Beskar7Machine` claims it, and the host's controller moves it through inspection, deployment and release. Short name `ph`, namespaced.

For the other kinds, see the [API reference](api-reference.md#physicalhost). For every field's type and validation, see the [generated reference](reference/crd-reference.md#physicalhost).

## Example

Create the credentials Secret first. It must be in the host's namespace, and it says which BMC addresses it may be sent to.

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: bmc-credentials
  namespace: default
  annotations:
    beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "192.168.1.100"
type: Opaque
stringData:
  username: "admin"
  password: "changeme"
---
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHost
metadata:
  name: server-01
  namespace: default
  labels:
    topology.kubernetes.io/zone: rack-1   # becomes a failure domain
spec:
  redfishConnection:
    address: "https://192.168.1.100"
    credentialsSecretRef: "bmc-credentials"
```

## Spec

| Field | Meaning |
|---|---|
| `redfishConnection.address` | Redfish URL, `http://` or `https://`. No userinfo, query or fragment. Required. |
| `redfishConnection.credentialsSecretRef` | Secret with `username` and `password`. Required. |
| `redfishConnection.insecureSkipVerify` | Skip TLS verification. Default `false`. Excludes `caBundleSecretRef`. |
| `redfishConnection.caBundleSecretRef` | Secret with PEM CAs in `ca.crt` (or `tls.crt`). |
| `consumerRef`, `consumerPool` | Set by the controller when a machine claims the host. Do not set them. |
| `networkDataSecretRef` | Secret with the installed OS's network config. See [`spec.networkDataSecretRef`](api-reference.md#specnetworkdatasecretref). |
| `cleaning.mode` | `Disabled` (default) or `Metadata`. See [Disk cleaning](#disk-cleaning-on-release). |
| `cleaning.request` | New non-empty value retries a failed wipe. |
| `inspector.console` | Kernel consoles for the inspector. See [Inspector console](#inspector-console). |
| `inspection.imageURL`, `inspection.request` | Inspect an unclaimed host before any claim. See [Onboarding](#onboarding). |
| `inspection.policy` | `OnDemand` (default) or `OnRegistration`. See [Onboarding policy](#onboarding-policy). |

## Status

| Field | Meaning |
|---|---|
| `state` | See [Lifecycle](#lifecycle). Empty until the first BMC contact. |
| `ready` | The host answers over Redfish and has a state. |
| `observedPowerState` | Last Redfish power state. |
| `errorMessage` | Set in `Error`, cleared on recovery. |
| `hardwareDetails` | Manufacturer, model, serial and health from Redfish. |
| `addresses` | Not filled in. Earlier releases copied addresses from the BMC; the controller now clears any value left from then. |
| `inspectionReport` | Hardware report from the inspector. Kept on release, dropped by a wipe. |
| `inspectionPhase` | `Booting`, `Complete` or `Timeout` for a claim's run. |
| `bootstrap` | Bootstrap URL and a read-only mirror of the callback credentials. See [Callback credentials](#callback-credentials). |
| `cleaning`, `inspection` | Run timestamps and the last request seen. |

## Binding the credentials to their BMC

The Secret decides where its credentials may go. Otherwise anyone who can edit a host could point it at their own endpoint and receive the BMC password. The annotations go on the Secret, never on the host:

| Annotation | Required | Meaning |
|---|---|---|
| `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` | always | BMC addresses the credentials may be sent to, separated by commas or whitespace. |
| `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport` | for `http://` or `insecureSkipVerify: true` | Exactly `"true"`. |
| `beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret` | with `caBundleSecretRef` | Name of the CA Secret. The host's `caBundleSecretRef` must equal it. |

The host part of `address` is matched against each `bmc-addresses` entry, without DNS lookups:

| Entry | Matches | Does not match |
|---|---|---|
| `10.0.0.5`, `2001:db8::1` | that IP | anything else |
| `10.0.0.0/24` | IPs in the range | hostnames, even `10.0.0.5.nip.io` |
| `bmc01.example.com` | that name, case-insensitive | subdomains |
| `*.bmc.example.com` | `r1.bmc.example.com`, `a.r1.bmc.example.com` | `bmc.example.com`, IPs |

- One malformed entry authorises nothing, so a typo shows up as a refusal.
- CIDRs wider than /8 (IPv4) or /32 (IPv6) are rejected, and so are wildcards over a public suffix such as `*.com` or `*.lab`.
- List real BMC addresses. Do not copy whatever a host currently says.
- Hostnames resolve as absolute DNS names, without the pod's search path. Write an in-cluster BMC fully qualified, for example `mock-redfish.my-namespace.svc.cluster.local`, in both `address` and `bmc-addresses`. Behind `--bmc-proxy` the proxy resolves the name instead ([details](security/configuration.md#reaching-bmcs-through-a-proxy)).
- Credentials go only to the address's scheme, host and port. A redirect elsewhere, or a link in a BMC response to another host, is refused. The call then fails with `RedfishConnectionFailed` or `RedfishQueryFailed`.

If the Secret does not authorise the address, or the host's `caBundleSecretRef`, the controller sends no request. `RedfishConnectionReady` is `False` with `CredentialsNotAuthorized`, and the message names the annotation to add. An unclaimed or `InUse` host goes to `Error` and is not claimed. An `Inspecting`, `Deploying` or `Ready` host keeps its state. A machine holding the host waits with `WaitingForBMC`. Annotating the Secret recovers the host at once.

Setting `caBundleSecretRef` together with `insecureSkipVerify: true` gives `InsecureCABundleConflict`. Fix the spec. The controller checks again every 5 minutes.

## Lifecycle

--8<-- "host-states.svg"

| From | To | When |
|---|---|---|
| created | `Available` | BMC reachable, no consumer. |
| `Available` | `InUse` | A `Beskar7Machine` sets `spec.consumerRef`. |
| `InUse` | `Inspecting` | The machine sends the signed `inspect` request. |
| `Inspecting` | `Deploying` | The report arrived and passed validation. |
| `Inspecting` | `Error` | Inspection timeout, 10 minutes by default. |
| `Deploying` | `Ready` | The inspector posts `/api/v1/provisioned`. With an inspector of contract `v5.2` or later the host stays `Deploying` until the controller has powered it on into the installed OS (`InstalledOSBooted`). |
| `Deploying` | `Error` | The inspector posts `/api/v1/provision-failed`. |
| `Inspecting` | stays, then `Ready` or `Error` | `/provisioned` or `/provision-failed` arrived before `Deploying`. The host keeps `Inspecting` until it reaches `Deploying`, then takes the outcome. |
| `InUse` or unclaimed | `Error` | BMC unreachable, TLS conflict, missing or unauthorised credentials. |
| `Inspecting`, `Deploying` or `Ready` | stays | Same BMC problems. Only `RedfishConnectionReady` reports them and the run goes on. |
| `Error` | `Available`, or `InUse` if claimed | You fix the spec or the BMC recovers. |
| `Error` after a failed run | stays | A claimed host keeps this error until release. |
| any claimed state | `Available` | The machine is deleted and `cleaning.mode` is `Disabled`. |
| any claimed state | `Cleaning` | The machine is deleted and `cleaning.mode` is `Metadata`. |
| `Available` | `Onboarding` | A new `inspection.request` on an unclaimed host, or `inspection.policy: OnRegistration` with no run yet. |
| `Onboarding` | `Available` | The report is applied, the run times out (also when the BMC keeps refusing the boot), the BMC refuses the boot or the power-on, or `spec.inspection` is removed. |
| `Cleaning` | `Available` | The inspector posts `/api/v1/cleaned` and the host is powered off. |
| `Cleaning` | `Error` | `/clean-failed`, or `--cleaning-timeout` (also when the BMC keeps refusing the boot). Held until a new `cleaning.request` or `cleaning.mode: Disabled`. |

Details and the full table: [State management](state-management.md).

## Disk cleaning on release

By default a released host goes straight back to `Available` with its disks as they were. That includes the previous OS and the join secret in `/oem/99_beskar7.yaml`. Set `spec.cleaning.mode: Metadata` to wipe the metadata on its disks first. The setting is on the host, so the machine that held it cannot turn it off.

1. On release the host goes to `Cleaning`. `HostCleaned` is `False` (`CleaningPending`) and `HostAvailable` is `False` (`HostCleaning`). Machine deletion does not wait for the wipe.
2. Once the BMC answers, the controller mints cleaning credentials in `<host>-bootstrap-token` (`purpose: clean`), sets a one-time PXE boot and powers the host on, or restarts it.
3. `/boot` serves the inspector from `--cleaning-image-url` with `beskar7.mode=clean`. It zeroes the first and last 8 MiB of every eligible disk and every partition on it, then posts `/api/v1/cleaned`. A disk is eligible when it is physical, not removable, writable and does not back the running system. Removable, read-only, virtual (`loop`, `dm-*`, `md*`) and empty devices are skipped. The cleaning token works on `/cleaned` and `/clean-failed` only.
4. The controller clears the boot override, powers the host off, removes the credentials and sets the host `Available` (`HostCleaned=True`).

This is a metadata reset, not sanitisation or a secure erase. It removes partition tables, GPT backups and filesystem, RAID and LVM signatures. The data blocks stay on the disk and are recoverable, and skipped disks are not touched. Use it to reuse a host within one trust domain. Before a host moves between tenants that do not trust each other, or is decommissioned, take it out of use and sanitise its disks out of band with a method suited to the media ([SECURITY.md](https://github.com/beskar7/beskar7/blob/v0.17.0/SECURITY.md#known-limitations-by-design-not-vulnerabilities)).

A run that reports `/clean-failed`, or says nothing within `--cleaning-timeout` (default `20m`), leaves the host in `Error` (`CleaningFailed` or `CleaningTimedOut`). A BMC that keeps refusing the boot ends the run the same way once `--cleaning-timeout` has passed since the run started, or since the first refused boot after a BMC outage. A passing fault (a connection error, a timeout or HTTP `502`, `503` or `504`) is retried every 15 seconds, and `RedfishConnectionReady=False` (`BMCUnreachable`) says why. Any other error is retried with a growing delay of up to 30 minutes. `InspectorBooted=False` (`BootPending`, then `BootTimedOut`) shows the wait, and the controller tries once to force the host off. It never becomes `Available` unwiped. To go on:

- Set `spec.cleaning.request` to a new non-empty value to run the wipe again.
- Or set `cleaning.mode: Disabled` to release it as it is (`CleaningSkipped`). Setting `Disabled` during a run stops the run the same way.

```bash
kubectl patch physicalhost <host> --type merge -p '{"spec":{"cleaning":{"request":"retry-'"$(date +%s)"'"}}}'
```

A request starts a run only when the host is held after a failed run. At any other time it is copied to `status.cleaning.observedRequest`, and a `CleaningRequestIgnored` warning event says why.

Without `--cleaning-image-url` (chart value `cleaning.imageURL`), a host with `Metadata` waits in `Cleaning` with `CleaningNotConfigured`.

Other cases:

- An unclaimed host with `Metadata` and no state is wiped once before it is first `Available`. That covers a new host and a host moved by `clusterctl move`, which drops `status`.
- Setting `Metadata` on an `Available` host does not wipe it. The wipe runs at its next release. A pool member is the exception: a pool claims only hosts with `HostCleaned=True`, so it is wiped once ([PhysicalHostPool](physicalhostpool.md)).
- A wipe drops `status.inspectionReport`. `hardwareRequirements.matchAt: Claim` then matches nothing until a new report exists.

## Onboarding

An onboarding run inspects an `Available`, unclaimed host, so its hardware is on `status.inspectionReport` before any machine claims it. Use it for inventory, or so that a machine with [`hardwareRequirements.matchAt: Claim`](beskar7machine.md#matching-hardware-at-claim-hardwarerequirementsmatchat-claim) has a report to match. It writes nothing to the disks.

```yaml
spec:
  inspection:
    imageURL: https://boot-server.example.com/inspector   # inspector at contract v4.5 or later
    request: "2026-12-17"                                 # any new value starts one run
```

1. The host goes to `Onboarding`. No machine can claim it. `HostAvailable` and `HardwareInventoried` are `False` (`OnboardingInProgress`).
2. The controller mints credentials for the run, sets a one-time PXE boot and powers the host on, or restarts it.
3. The inspector boots in inspect mode, posts its report and powers off.
4. The controller stores the report, forces the host off and makes it `Available` again, with `HardwareInventoried=True`.

A run always ends with the host `Available`. When it ends without a report, an earlier report stays:

| Outcome | `HardwareInventoried` reason | `status.inspection.phase` |
|---|---|---|
| No report within `--onboarding-timeout` (default `10m`, chart value `onboarding.timeout`). An inspector older than contract `v4.5` always ends here. | `OnboardingTimedOut` | `Timeout` |
| The BMC kept refusing the PXE boot or the power-on with a passing fault (a connection error, a timeout or HTTP `502`, `503` or `504`) until `--onboarding-timeout` had passed since the run started, or since the first refused boot after a BMC outage. The boot is tried again every 15 seconds meanwhile, and the run stays `Booting` with `RedfishConnectionReady=False` (`BMCUnreachable`). | `OnboardingTimedOut` (`InspectorBooted=False`, `BootTimedOut`) | `Timeout` |
| The BMC refused the PXE boot or the power-on with any other error. | `OnboardingFailed` | `Failed` |
| You removed `spec.inspection` during the run. | condition removed | `Failed` |

The controller never retries. Set a new `request` to try again.

- **Ignored requests.** A new `request` on a host that is claimed, being cleaned, held after a failed wipe, or already in a run never starts one later. The controller copies it to `status.inspection.observedRequest` and emits an `OnboardingRequestIgnored` warning event with the reason.
- **BMC outage.** The host stays `Onboarding` until the BMC answers, because the controller has to force it off first.
- **Wipes.** A cleaning run drops the report (`HardwareInventoried=False`, `ReportCleared`) and clears `status.inspection.runID`. Set a new `request` after it to get a new report, or use [`policy: OnRegistration`](#onboarding-policy).
- **Paused hosts** start no run.
- **`clusterctl move`** drops `status`, so a host with a `request` runs once more on the target. Clear `request` before the move if you don't want that.

Whoever can edit a `PhysicalHost` picks the inspector, and with it the report. Give that right to operators only.

### Onboarding policy

*From v0.17.0.* The v0.16 CRDs have no `spec.inspection.policy` field; every run there starts from a `request`.

`spec.inspection.policy` says when a host is onboarded. `OnDemand`, the default, runs only on a new `request`, as above. `OnRegistration` also starts one run on its own once the host is `Available` and unclaimed and `status.inspection.runID` is empty:

```yaml
spec:
  inspection:
    imageURL: https://boot-server.example.com/inspector
    policy: OnRegistration   # onboard on its own; default OnDemand
```

An `OnRegistration` host is onboarded when it is registered, when an existing host gets the policy and has no run yet, and again after each cleaning run, because that clears `runID`. A run that ends `Timeout` or `Failed` keeps its `runID`, so it is not retried on its own. Set a new `request` to try again.

An `OnRegistration` host is claimable only once an onboarding run has applied its report (`HardwareInventoried=True`). Before its run, during it, after a cleaning run, and after a run that ends `Timeout` or `Failed`, claims skip it. A waiting `Beskar7Machine` says why in its `PhysicalHostAssociated` condition and is woken as soon as the host is `Available` again. After a failed run, fix the cause and set a new `request`, or set `policy: OnDemand` to use the host without a report. Keep `OnDemand` for hosts that must be claimable at once.

### Onboarding cap

*From v0.17.0.* The v0.16 managers have no `--max-concurrent-host-inspections` flag and exit if given one, and charts 0.16.0 and 0.16.1 ignore `onboarding.maxConcurrent`.

`--max-concurrent-host-inspections` (default `5`, chart value `onboarding.maxConcurrent`) caps how many onboarding runs are in progress at once, so registering many hosts together does not boot them all into the inspector at the same time. It counts every run, on `request` or by policy, across all the hosts the manager watches. A run held by a BMC outage (`RedfishConnectionReady=False`) or a pause boots nothing, so it does not count until its BMC answers or the pause ends. Cleaning runs are not counted. `0` means no cap. A value below `0` stops the manager at startup.

A host over the cap stays `Available` and waits. Its `request` is not used up, `status.inspection.message` says `Waiting for a free onboarding slot (N/N running)`, a `Normal` event `OnboardingWaiting` is emitted once when it starts waiting, and the controller looks at it again every 30 seconds.

## Holding a boot

*From v0.17.0.* Pre-boot hooks are not in v0.16.x, which boots a host regardless of these annotations.

Another controller can make beskar7 wait before it boots a host, for example until the host's switch port is back on the boot network, a DHCP entry for its MAC exists, or a firmware update through Redfish has finished. It sets an annotation with the prefix `pre-boot.hook.beskar7.infrastructure.cluster.x-k8s.io/`, one key per owner, named after the owner. The value is ignored:

```yaml
metadata:
  annotations:
    pre-boot.hook.beskar7.infrastructure.cluster.x-k8s.io/fabric-controller: ""
```

While any such key is on the host, beskar7 starts no boot on it: no cleaning run, no onboarding run, no inspection boot of a claimed host, no power-on of a host found off during its inspection, and no first boot of the installed OS after an inspector of contract `v5.2` or later has powered the host off. A held first boot keeps the host `Deploying` with `InstalledOSBooted=False`, reason `WaitingForBootHook`. Each owner removes its own key. beskar7 never removes one. A host without the annotation boots as before.

- The controller reads the annotations from the API server right before every boot attempt, retries included, and before it mints a run's credentials. A hook added between two refused boots stops the next one.
- A boot that was already sent goes on. Set the hook while no run can start (the host `Ready`, or claimed and provisioned), or in the manifest that creates the host when it has `spec.inspection.policy: OnRegistration`. Otherwise onboarding can boot it first.
- If a hook comes after a run's credentials were minted, beskar7 retires them, so the host cannot fetch the inspector on its own during the hold. The boot after the hold mints new ones. A claimed host gets the same: when its inspection boot fails, or a hook holds it before that boot was sent, beskar7 expires the claim's boot nonce and keeps its token.
- A held cleaning or onboarding run stays `Cleaning` or `Onboarding`, with its run condition (`HostCleaned` or `HardwareInventoried`) `False`, reason `WaitingForBootHook`, and a message that names the owners and when the hold began. `InspectorBooted` is `False` with the same reason. A held cleaning never makes the host `Available`.
- `--cleaning-timeout` and `--onboarding-timeout` do not count the hold. When the last hook goes, the run's boot clock starts again.
- A host with a hook starts no onboarding run. It stays `Available`, its `request` is not used up, and `status.inspection.message` says `Waiting for pre-boot hooks: <owners>`. Once the hooks go, it waits for a slot under [the onboarding cap](#onboarding-cap) like any other host.
- A claimed host shows the hold on its `Beskar7Machine`: `InfrastructureReady=False`, `WaitingForBootHook`. A hook that comes during the inspection does not stop the inspection timeout, which counts from the boot, so a long hold there fails the machine with `InspectionTimedOut`.
- A new claim takes a host without a hook first, and a held host only when no other matching host is free. A host already claimed keeps its claim.
- A hook that nobody removes holds the host forever, as Cluster API's `pre-drain` and `pre-terminate` hooks do.

The annotation is not bound to the host's token with an HMAC, unlike the annotations that drive the host's status ([State management](state-management.md#the-inspectors-and-the-machines-annotations-carry-a-binding)). The owner controllers do not hold that token. It needs no binding, because it can only delay a boot, and anyone who can patch the host can already stop it with `cluster.x-k8s.io/paused`.

## Inspector console

Without a `console=` parameter the kernel usually writes to VGA only, so a serial session shows nothing after iPXE. Name the consoles to use:

```yaml
spec:
  inspector:
    console: ["tty0", "ttyS0,115200n8"]
```

- `/boot` adds one `console=` per entry, in order, at the end of the kernel line. The last one is `/dev/console`.
- It applies to a claim's boot, a cleaning boot and an onboarding boot. If the kernel line gets longer than the kernel keeps, `/boot` leaves the consoles out and the manager logs it ([Keep the callback CA small](ipxe-setup.md#keep-the-callback-ca-small)).
- At most 4 entries. Each is a device such as `tty0`, `ttyS1`, `ttyAMA0` or `hvc0`, optionally with serial options like `,115200n8`. The API server refuses anything else, and `/boot` checks again.
- The field is per host because serial-over-LAN is on `ttyS0` or `ttyS1` depending on the vendor.
- The kernel writes to every listed console. beskar7-inspector v0.7.0 and later do too. Older inspectors write only to `/dev/console`, so list the console you watch last.

Every boot also gets `loglevel=5`. That keeps the kernel's print of its command line, which carries the bootstrap token, off every console. Warnings, such as missing NIC firmware, still show.

## Callback credentials

The inspector authenticates with a bearer token and a boot nonce. They never pass through the `PhysicalHost`. The `Beskar7Machine` controller mints them into a Secret named `<host-name>-bootstrap-token`, owned by the host and garbage-collected with it. The callback server checks only that Secret, and only while the host's `consumerRef` names the machine in its `consumer` key and the Secret is owned by this host.

`status.bootstrap` is for operators and nothing authenticates against it:

- `url` is `<--bootstrap-url-base>/api/v1/bootstrap/<namespace>/<name>`. The controller computes it. A release does not clear it.
- `tokenHash`, `issuedAt`, `expiresAt`, `bootNonceHash` and `bootNonceExpiresAt` mirror the Secret.
- The token's expiry is cut to 5 minutes once the host is `Ready`, or its machine has failed terminally. With an inspector of contract `v5.2` the cut comes when the `/provisioned` report is applied. From then on only `/provisioned` and `/provision-failed` accept it. It is not cut while the host is in a BMC `Error`.
- Once the run is over, the Secret also holds `run-ended-token-hash`.

The Secret's `purpose` key decides which routes the token opens:

| `purpose` | Bound to | Routes |
|---|---|---|
| none, or `provision` | `consumer`, the claiming machine | `/boot`, `/inspection`, `/bootstrap`, `/network-data`, `/provisioned`, `/provision-failed` |
| `clean` | nothing (unclaimed `Cleaning` host) | `/boot`, `/cleaned`, `/clean-failed` |
| `inspect` | `run-id` equal to `status.inspection.runID` (unclaimed `Onboarding` host) | `/boot`, `/inspection` |

Only a claim's token gets a 200 from `/bootstrap`, where the join secret is. A claim's Secret is written without `purpose`.

The old `bootstrap-url`, `bootstrap-token` and `boot-nonce` annotations are retired. The reconciler removes them without reading them.

## Inspection requests

The `Beskar7Machine` controller drives a run with the `infrastructure.cluster.x-k8s.io/inspection-request` annotation. The reconciler applies it, then removes it with its binding:

| Value | Written when | The host goes to |
|---|---|---|
| `inspect` | the machine stored the callback credentials and booted the host into the inspector | `Inspecting`, `InspectionPhase=Booting`. The inspection clock starts. Applied only to an `InUse` host. |
| `inspect-complete` | the machine validated the report | `Deploying`, `HostInspected=True`. The deployment clock starts. |
| `timeout` | the inspection timeout ran out | `Error` (`Inspection timed out`), `InspectionPhase=Timeout`. Kept until release. |

A request counts only with a binding in `infrastructure.cluster.x-k8s.io/inspection-request-binding`. That is an HMAC keyed by the host's bearer token, covering the request, the host and the claim and boot cycle. The reconciler checks it against the live Secret. A hand-written request, an edited one or one from an earlier cycle is removed and ignored. See [State management](state-management.md#the-inspectors-and-the-machines-annotations-carry-a-binding).

### Inspection results

The callback handler never writes the host's status. It stores the validated report in a ConfigMap `<host>-inspection-result`, owned by the host, and sets the `inspection-result-ref` annotation with its own binding. That binding covers the ConfigMap name and the SHA-256 of its `report.json`. The reconciler checks it, writes `status.inspectionReport`, sets `HostInspected=True`, then deletes the ConfigMap and the annotation. A bad binding gets the annotation removed and the ConfigMap left alone. The `provisioned-request` and `provision-failed-request` annotations are bound the same way.

## Conditions

`PhysicalHost` has no `Ready` summary and no `Paused` condition. Its pause check is the `cluster.x-k8s.io/paused` annotation on the host. See [Conditions and the CAPI mirror](api-reference.md#conditions-and-the-capi-mirror).

| Type | Meaning | True reason | Other reasons |
|---|---|---|---|
| `RedfishConnectionReady` | The BMC answers and accepts the credentials. | `RedfishConnected` | `BMCUnreachable` (network level, retried every 15 s, a holding machine waits), `CredentialsNotAuthorized` ([see above](#binding-the-credentials-to-their-bmc), a holding machine waits), `MissingCredentials`, `RedfishConnectionFailed`, `RedfishQueryFailed`, `InsecureCABundleConflict`, `CABundleFetchFailed` |
| `HostAvailable` | Nobody holds the host. Follows the claim only. | `HostAvailable` | `HostClaimed`, `HostCleaning`, `CleaningFailed`, `CleaningTimedOut`, `OnboardingInProgress` |
| `HostInspected` | A report is stored. | `HostInspected` | `HostReleased` |
| `NetworkDataReady` | The `networkDataSecretRef` Secret can be served. Present while the field is set. | `NetworkDataAvailable` | `NetworkDataSecretNotFound`, `NetworkDataNotAuthorized`, `NetworkDataInvalid`, `NetworkDataStale`. While not `True`, no machine claims the host. |
| `HostCleaned` | A released `Metadata` host was wiped. Present from release until the next claim. | `HostCleaned` | `CleaningPending`, `CleaningInProgress`, `CleaningFailed`, `CleaningTimedOut`, `CleaningNotConfigured`, `CleaningSkipped`, `WaitingForBootHook`. See [Disk cleaning](#disk-cleaning-on-release). |
| `InstalledOSBooted` | beskar7 has powered the host on into its installed OS, after an inspector of contract `v5.2` or later powered it off. Set `False` when the `/provisioned` report is applied. The host stays `Deploying` until it turns `True`. Removed on release. Absent for an older inspector, which reboots by itself. | `InstalledOSBooted` | `WaitingForPowerOff` (forced off 5 minutes after the report), `WaitingForBootHook` (see [Holding a boot](#holding-a-boot)), `ClearingBootOverride` (clearing the boot override failed without the BMC refusing it, for example because it did not answer or rejected the credentials; retried), `BootingInstalledOS` (the power-on was sent). |
| `InspectorBooted` | The BMC accepted the boot of the host's last onboarding or cleaning run. `False` with `BootPending` while the boot is refused, and the run ends once its timeout has passed since the condition's `lastTransitionTime`. `False` with `WaitingForBootHook` while a pre-boot hook holds the boot. Removed when a run ends otherwise before its boot, while the BMC does not answer, and on a claim. | `Booted` | `BootPending`, `BootTimedOut`, `WaitingForBootHook`. See [Disk cleaning](#disk-cleaning-on-release) and [Onboarding](#onboarding). |
| `HardwareInventoried` | An onboarding run produced a report. Present only with `spec.inspection`. | `InventoryComplete` | `OnboardingInProgress`, `OnboardingTimedOut`, `OnboardingFailed`, `ReportCleared`, `WaitingForBootHook`. See [Onboarding](#onboarding) and [Holding a boot](#holding-a-boot). |

## Moving hosts with clusterctl

The host CRD carries `clusterctl.cluster.x-k8s.io/move-hierarchy`, so a move takes every host in the namespace with its bootstrap-token Secret and inspection ConfigMap. The BMC credentials Secret is yours. Label it `clusterctl.cluster.x-k8s.io/move=""`, or create it on the target first with its address annotations. See [Installation](installation.md#clusterctl-move).

## Deletion and force release

Deleting a host removes its finalizer and nothing more. The host's controller makes no Redfish call. The consuming `Beskar7Machine` powers the host off and clears the boot override before it clears `consumerRef` ([Beskar7Machine: deletion](beskar7machine.md#deletion)). Deleting a host that is still claimed emits a warning event and does not block.

If the BMC is gone for good, set `infrastructure.cluster.x-k8s.io/force-release: "true"` on the `Beskar7Machine` before you delete it. The release then skips the BMC power-off and boot clear.

## See also

- [API reference](api-reference.md#physicalhost)
- [State management](state-management.md)
- [Architecture](architecture.md)
- [Troubleshooting](troubleshooting.md)
