# State management

The states a `PhysicalHost` moves through, what triggers each move, and how to recover when one gets stuck. The constants are in `api/v1beta2/physicalhost_types.go`.

## States

| State | Meaning |
|---|---|
| `""` (none) | A new host, until its first successful BMC contact. It then goes to `Available`, or to `Error` if the contact fails. With `spec.cleaning.mode: Metadata` an unclaimed host goes to `Cleaning` instead, also after `clusterctl move`. |
| `Available` | BMC reachable, no `spec.consumerRef`. A `Beskar7Machine` can claim it. |
| `InUse` | A `Beskar7Machine` has claimed the host. |
| `Inspecting` | The inspector is booting or running on the host. |
| `Deploying` | Inspection passed. The inspector is writing the OS image. |
| `Ready` | The inspector's provisioned callback arrived. `providerID`, `status.ready` and `status.initialization.provisioned` are set on the machine. |
| `Cleaning` | A released host with `spec.cleaning.mode: Metadata` is wiping its disks. Never claimable. See [PhysicalHost → Disk cleaning on release](physicalhost.md#disk-cleaning-on-release). |
| `Error` | See `status.errorMessage`. An unreachable BMC clears by itself. A failed provisioning run (inspection timeout, `/provision-failed`) does not: a claimed host keeps it until it is released. |
| `Onboarding` | An unclaimed host is in an onboarding run, which reports its hardware before any claim. Never claimable. See [PhysicalHost → Onboarding](physicalhost.md#onboarding). |
| `Unknown`, `Enrolling` | Defined in the API. The controller never sets them in v0.16.0. |

## State diagram

--8<-- "host-states.svg"

The diagram leaves out `Onboarding`, which an `Available` host enters and leaves without a claim.

- **Release** happens when the `Beskar7Machine` is deleted and `spec.consumerRef` is cleared. The host is `Available` again, or goes through `Cleaning` first with `spec.cleaning.mode: Metadata`.
- **A failed run** puts a claimed host in `Error`. It keeps that `Error`, through any later BMC failure, until it is released.
- **An unreachable BMC** moves an unclaimed or `InUse` host to `Error`. A claimed host that is `Inspecting`, `Deploying` or `Ready` keeps its state, because the inspector and the installed OS do not need the BMC.

## Transitions

| From | To | Trigger |
|---|---|---|
| (none) | `Available` | First successful Redfish contact, no `consumerRef`. |
| (none) | `Cleaning` | No `consumerRef` and `spec.cleaning.mode: Metadata`. |
| `Available` | `InUse` | A `Beskar7Machine` writes `spec.consumerRef`. |
| `InUse` | `Inspecting` | The machine writes `inspection-request: inspect`. Only a host that is `InUse` acts on it. |
| `Inspecting` | `Deploying` | The inspection report is stored and the machine accepts it (`inspection-request: inspect-complete`). |
| `Inspecting` | `Error` | No report within `--inspection-timeout` (default 10m). The host records `Inspection timed out`. |
| `Deploying` | `Ready` | The inspector posts `/provisioned`. A `/provision-failed` waiting on the same host wins. |
| `Deploying` | `Error` | The inspector posts `/provision-failed`. The sanitized reason goes into `status.errorMessage`. |
| `Inspecting` | then `Deploying` and `Ready` or `Error` | A `/provisioned` or `/provision-failed` that arrives early is kept and applied once the host is `Deploying`. It is dropped if the host goes anywhere else (hardware rejected, host released). |
| `Deploying` | unchanged | `--deployment-timeout` (default 20m) passes. Only the machine fails (`DeploymentTimedOut`). The host is not touched. |
| any, unclaimed or `InUse` | `Error` | Missing or unauthorised credentials, TLS-config conflict, failed Redfish call, or unreachable BMC. |
| `Inspecting`, `Deploying`, `Ready` (claimed) | unchanged | The same BMC faults. `RedfishConnectionReady=False` reports them. Provisioning goes on. |
| `Error` (BMC cause) | `Available`, or `InUse` if claimed | The cause clears: BMC reachable, Secret fixed, TLS config fixed. |
| `Error` (failed run) | unchanged | Any BMC failure or recovery. Only `RedfishConnectionReady` changes. |
| any claimed state | `Available` | The `Beskar7Machine` is deleted and `consumerRef` is cleared. |
| any claimed state | `Cleaning` | The same release, with `spec.cleaning.mode: Metadata`. |
| `Cleaning` | `Available` | The inspector's `/cleaned` report. |
| `Cleaning` | `Error` (held) | `/clean-failed`, or no report within `--cleaning-timeout`. The host never becomes `Available` by itself. |
| `Error` (held after cleaning) | `Cleaning` | A new, non-empty `spec.cleaning.request`. |
| `Cleaning`, `Error` (held) | `Available` | `spec.cleaning.mode: Disabled` (`HostCleaned=False`, reason `CleaningSkipped`). |

| `Available` | `Onboarding` | A new, non-empty `spec.inspection.request` on an unclaimed host whose BMC answers. |
| `Onboarding` | `Available` | The report is applied and the host is forced off. Also without a report: `--onboarding-timeout`, a BMC that refuses the boot, or `spec.inspection` removed. |
| `Onboarding` | unchanged | Any BMC fault. The host leaves only once the BMC has forced it off. |
| `Onboarding` | `InUse` | Someone set `spec.consumerRef` by hand. The run ends with no power action. |

## Atomic claim

Two machines can race for one `Available` host. The claim is a patch with an optimistic lock, so exactly one wins:

1. The reconciler lists `Available` hosts and picks the first with no `consumerRef`.
2. It patches the host with the host's current `resourceVersion`.
3. The loser gets `409 Conflict`, requeues and picks another host, or finds none.

There is no "claim in flight" state. The patch is the claim.

## Annotations the PhysicalHost controller acts on

The `Beskar7Machine` controller and the callback handlers never write host status. They leave annotations, and the `PhysicalHost` controller applies them. None of them needs the BMC, so they are applied on every pass. The two inspector reports are applied before the BMC is tried.

| Annotation (`infrastructure.cluster.x-k8s.io/…`) | Written by | Effect |
|---|---|---|
| `inspection-request` | `Beskar7Machine` controller | Values `inspect`, `inspect-complete`, `timeout`. Drives `status.state` and `status.inspectionPhase`. |
| `inspection-result-ref` | Inspection handler | Names the ConfigMap with the report. The controller stores it as `inspectionReport` and deletes the ConfigMap. |
| `provisioned-request` | `/provisioned` handler | Moves the host to `Ready`. Cleared one pass later. |
| `provision-failed-request` | `/provision-failed` handler | Moves the host to `Error` with the inspector's reason. |

The old `bootstrap-token`, `boot-nonce` and `bootstrap-url` annotations are removed on sight and never read. The callback credentials live only in the `<host>-bootstrap-token` Secret. The controller computes `status.bootstrap.url` from `--bootstrap-url-base`.

### The inspector's and the machine's annotations carry a binding

Anyone who can patch a `PhysicalHost` could write these annotations by hand and push a host to `Ready`, inject a report, fail a run or record a timeout. So each of the four travels with a sibling `<annotation>-binding`, written in the same patch. The binding is an HMAC-SHA256 keyed by the host's bearer token. It covers the annotation's key and value, the host, the claim and boot cycle the token was minted for, and, for `inspection-result-ref`, the SHA-256 of the stored `report.json`.

The controller recomputes the binding from the `<host>-bootstrap-token` Secret, read from the API server and not the cache. It acts only if the binding matches. An annotation with no binding, a wrong one, one for another value, one from an earlier boot cycle or claim, or an `inspection-result-ref` whose ConfigMap changed afterwards is removed and does nothing else. The log names the host and the annotation key, never the token or the binding.

Two consequences for upgrades:

- The controller and any callback-only instance must run the same version. An annotation written by an older release has no binding and is removed. The machine writes `inspect` and `inspect-complete` again, signed. A `timeout` is not rewritten.
- Upgrade with no host `Inspecting` or `Deploying`. See [Upgrading](upgrading.md).

A hand-set `inspect-complete` is ignored. A signed one takes a host to `Deploying` and no further. `Ready` takes a bound `provisioned-request`.

## Recovery

### Never reaches `Available`

The first BMC contact fails. `state` stays `""` or goes to `Error`.

```bash
kubectl describe physicalhost <name>
```

Read the reason on `RedfishConnectionReady`. Fix the credentials Secret, its annotations or the BMC address. The next reconcile moves the host to `Available`. How fast depends on the reason:

| Reason | Retry |
|---|---|
| `BMCUnreachable` | Every 15 seconds. Nothing to fix. It clears when the BMC answers. A machine holding the host waits (see [Beskar7Machine → A BMC outage is not a terminal failure](beskar7machine.md#a-bmc-outage-is-not-a-terminal-failure)). |
| `CredentialsNotAuthorized`, `InsecureCABundleConflict` | Every 5 minutes. Only an edit clears them. See [PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc). |
| `MissingCredentials`, `CABundleFetchFailed`, `RedfishConnectionFailed`, `RedfishQueryFailed` | Exponential backoff from 5s, capped at 30 minutes. |

Editing the `PhysicalHost` or its credentials Secret wakes the controller at once.

### Stuck in `Inspecting`

The host booted but the inspector never posted a report.

```bash
kubectl get physicalhost <name> -o jsonpath='{.status.inspectionPhase}'
kubectl get physicalhost <name> -o jsonpath='{.status.inspectionTimestamp}'
```

If the timestamp is older than 10 minutes, the machine fails with `InspectionTimedOut` and the host goes to `Error`. Fix the iPXE, image or network problem, then delete and recreate the `Beskar7Machine`. That releases the host.

### Stuck in `Deploying`

The inspector is writing the image, or has failed without reporting.

```bash
kubectl get physicalhost <name> -o jsonpath='{.status.deployingTimestamp}'
```

After `--deployment-timeout` the machine fails with `DeploymentTimedOut`. Common causes:

- The image download is slow or stalled. Check the route from the host to `spec.targetImageURL`.
- The inspector's TLS check of the callback endpoint failed. Check that `beskar7.api` is reachable from the host and that the CA and server certificates are distinct (section 8 of the [Inspector contract](inspector-contract.md)).
- The inspector stopped after the disk write (digest mismatch, `COS_OEM` mount failure). Read the host's serial console or BMC event log.

Delete and recreate the `Beskar7Machine`. A fresh run starts with a new nonce and token.

### Stuck in `Onboarding`

A run ends within `--onboarding-timeout` (default 10m) of its boot, but only once the BMC answers. Check `RedfishConnectionReady`, then:

```bash
kubectl get physicalhost <name> -o jsonpath='{.status.inspection}'
```

A paused host waits until it is unpaused. Removing `spec.inspection` ends the run.

### Stuck in `Error`

`status.errorMessage` says why.

| Message | What to do |
|---|---|
| `redfishConnection.insecureSkipVerify=true is mutually exclusive with caBundleSecretRef` | Edit the spec and pick one. |
| `failed to retrieve credentials: …` | The Secret is missing, unreadable, or lacks `username` or `password`. Create or fix it. |
| `BMC credentials not sent: …` | The Secret does not authorise this address. Add it to the `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` annotation, and set `bmc-insecure-transport: "true"` for `http://` or `insecureSkipVerify`. See [Troubleshooting → 17](troubleshooting.md#physicalhost-reports-credentialsnotauthorized). |
| `BMC unreachable (…); retrying every 15s` | Nothing to fix on the object. Check the network path from the manager to the BMC if it does not clear. The machine waits and is not failed. |
| `inspector reported deploy failure: …` | The inspector's reason follows the colon. The machine fails with `DeploymentFailed`. The host keeps the `Error` until the machine is deleted. |
| `Inspection timed out` | See [Stuck in `Inspecting`](#stuck-in-inspecting). |

### Force release

If the BMC is permanently unreachable, skip the Redfish power-off and boot-clear when you delete the machine:

```bash
kubectl annotate beskar7machine <name> \
  infrastructure.cluster.x-k8s.io/force-release=true
kubectl delete beskar7machine <name>
```

The controller skips the Redfish cleanup, clears `consumerRef` and removes the finalizer. The host returns to `Available`. It keeps whatever boot source and power state the BMC has, so clean those up out of band. See [Beskar7Machine → Deletion](beskar7machine.md#deletion).

### Last-resort finalizer removal

Only after the paths above have failed. This leaves Redfish state untouched.

```bash
kubectl patch physicalhost <name> --type=merge -p '{"metadata":{"finalizers":[]}}'
```

## Observability

`kubectl describe physicalhost <name>` lists the conditions:

- `RedfishConnectionReady`: BMC connectivity. `True` with `RedfishConnected`. `False (BMCUnreachable)` is the one `False` that clears by itself.
- `HostAvailable`: `True` when no consumer holds the host, `False (HostClaimed)` while `spec.consumerRef` is set.
- `HardwareInventoried`: an onboarding run produced a report. Present only with `spec.inspection`.
- `HostInspected`: the inspection report is stored. `False (HostReleased)` after a release.

All reasons are in [PhysicalHost → Conditions](physicalhost.md#conditions). Events:

```bash
kubectl get events --field-selector involvedObject.kind=PhysicalHost
```

The state gauge is `beskar7_controller_physicalhost_states_total{state=...}`. See [Metrics](metrics.md).

## See also

- [PhysicalHost](physicalhost.md)
- [Beskar7Machine](beskar7machine.md)
- [Architecture](architecture.md)
- [Troubleshooting](troubleshooting.md)
