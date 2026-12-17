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

## Status

| Field | Meaning |
|---|---|
| `state` | See [Lifecycle](#lifecycle). Empty until the first BMC contact. |
| `ready` | The host answers over Redfish and has a state. |
| `observedPowerState` | Last Redfish power state. |
| `errorMessage` | Set in `Error`, cleared on recovery. |
| `hardwareDetails` | Manufacturer, model, serial and health from Redfish. |
| `addresses` | Addresses from Redfish, as `InternalIP` or `ExternalIP`. |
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
| `Deploying` | `Ready` | The inspector posts `/api/v1/provisioned`. |
| `Deploying` | `Error` | The inspector posts `/api/v1/provision-failed`. |
| `Inspecting` | stays, then `Ready` or `Error` | `/provisioned` or `/provision-failed` arrived before `Deploying`. The host keeps `Inspecting` until it reaches `Deploying`, then takes the outcome. |
| `InUse` or unclaimed | `Error` | BMC unreachable, TLS conflict, missing or unauthorised credentials. |
| `Inspecting`, `Deploying` or `Ready` | stays | Same BMC problems. Only `RedfishConnectionReady` reports them and the run goes on. |
| `Error` | `Available`, or `InUse` if claimed | You fix the spec or the BMC recovers. |
| `Error` after a failed run | stays | A claimed host keeps this error until release. |
| any claimed state | `Available` | The machine is deleted and `cleaning.mode` is `Disabled`. |
| any claimed state | `Cleaning` | The machine is deleted and `cleaning.mode` is `Metadata`. |
| `Available` | `Onboarding` | A new `inspection.request` on an unclaimed host. |
| `Onboarding` | `Available` | The report is applied, the run times out, the BMC refuses the boot, or `spec.inspection` is removed. |
| `Cleaning` | `Available` | The inspector posts `/api/v1/cleaned` and the host is powered off. |
| `Cleaning` | `Error` | `/clean-failed`, or `--cleaning-timeout`. Held until a new `cleaning.request` or `cleaning.mode: Disabled`. |

Details and the full table: [State management](state-management.md).

## Disk cleaning on release

By default a released host goes straight back to `Available` with its disks as they were. That includes the previous OS and the join secret in `/oem/99_beskar7.yaml`. Set `spec.cleaning.mode: Metadata` to wipe first. The setting is on the host, so the machine that held it cannot turn it off.

1. On release the host goes to `Cleaning`. `HostCleaned` is `False` (`CleaningPending`) and `HostAvailable` is `False` (`HostCleaning`). Machine deletion does not wait for the wipe.
2. Once the BMC answers, the controller mints cleaning credentials in `<host>-bootstrap-token` (`purpose: clean`), sets a one-time PXE boot and powers the host on, or restarts it.
3. `/boot` serves the inspector from `--cleaning-image-url` with `beskar7.mode=clean`. It zeroes the first and last 8 MiB of every disk and every partition, then posts `/api/v1/cleaned`. The cleaning token works on `/cleaned` and `/clean-failed` only.
4. The controller clears the boot override, powers the host off, removes the credentials and sets the host `Available` (`HostCleaned=True`).

This is not a secure erase. It removes partition tables, GPT backups and filesystem, RAID and LVM signatures. The data blocks stay on the disk and are recoverable.

A run that reports `/clean-failed`, or says nothing within `--cleaning-timeout` (default `20m`), leaves the host in `Error` (`CleaningFailed` or `CleaningTimedOut`). It never becomes `Available` unwiped. To go on:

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
| The BMC refused the PXE boot or the power-on. | `OnboardingFailed` | `Failed` |
| You removed `spec.inspection` during the run. | condition removed | `Failed` |

The controller never retries. Set a new `request` to try again.

- **Ignored requests.** A new `request` on a host that is claimed, being cleaned, held after a failed wipe, or already in a run never starts one later. The controller copies it to `status.inspection.observedRequest` and emits an `OnboardingRequestIgnored` warning event with the reason.
- **BMC outage.** The host stays `Onboarding` until the BMC answers, because the controller has to force it off first.
- **Wipes.** A cleaning run drops the report (`HardwareInventoried=False`, `ReportCleared`). Set a new `request` after it to get a new one.
- **Paused hosts** start no run.
- **`clusterctl move`** drops `status`, so a host with a `request` runs once more on the target. Clear `request` before the move if you don't want that.

Whoever can edit a `PhysicalHost` picks the inspector, and with it the report. Give that right to operators only.

## Inspector console

Without a `console=` parameter the kernel usually writes to VGA only, so a serial session shows nothing after iPXE. Name the consoles to use:

```yaml
spec:
  inspector:
    console: ["tty0", "ttyS0,115200n8"]
```

- `/boot` adds one `console=` per entry, in order, at the end of the kernel line. The last one is `/dev/console`.
- It applies to a claim's boot, a cleaning boot and an onboarding boot.
- At most 4 entries. Each is a device such as `tty0`, `ttyS1`, `ttyAMA0` or `hvc0`, optionally with serial options like `,115200n8`. The API server refuses anything else, and `/boot` checks again.
- The field is per host because serial-over-LAN is on `ttyS0` or `ttyS1` depending on the vendor.
- The kernel writes to every listed console. beskar7-inspector v0.7.0 and later do too. Older inspectors write only to `/dev/console`, so list the console you watch last.

Every boot also gets `loglevel=5`. That keeps the kernel's print of its command line, which carries the bootstrap token, off every console. Warnings, such as missing NIC firmware, still show.

## Callback credentials

The inspector authenticates with a bearer token and a boot nonce. They never pass through the `PhysicalHost`. The `Beskar7Machine` controller mints them into a Secret named `<host-name>-bootstrap-token`, owned by the host and garbage-collected with it. The callback server checks only that Secret, and only while the host's `consumerRef` names the machine in its `consumer` key and the Secret is owned by this host.

`status.bootstrap` is for operators and nothing authenticates against it:

- `url` is `<--bootstrap-url-base>/api/v1/bootstrap/<namespace>/<name>`. The controller computes it. A release does not clear it.
- `tokenHash`, `issuedAt`, `expiresAt`, `bootNonceHash` and `bootNonceExpiresAt` mirror the Secret.
- The token's expiry is cut to 5 minutes once the host is `Ready`, or its machine has failed terminally. It is not cut while the host is in a BMC `Error`.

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
| `HostCleaned` | A released `Metadata` host was wiped. Present from release until the next claim. | `HostCleaned` | `CleaningPending`, `CleaningInProgress`, `CleaningFailed`, `CleaningTimedOut`, `CleaningNotConfigured`, `CleaningSkipped`. See [Disk cleaning](#disk-cleaning-on-release). |
| `HardwareInventoried` | An onboarding run produced a report. Present only with `spec.inspection`. | `InventoryComplete` | `OnboardingInProgress`, `OnboardingTimedOut`, `OnboardingFailed`, `ReportCleared`. See [Onboarding](#onboarding). |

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
