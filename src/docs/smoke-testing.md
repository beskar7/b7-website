# Smoke testing without hardware

> **Audience:** Developers

beskar7 is a Cluster API infrastructure provider for bare-metal hosts. Most of what it does — power-cycling BMCs, driving iPXE boot, consuming inspection callbacks — requires hardware. That makes "did my install work?" surprisingly hard to answer in a lab or CI environment with no physical servers.

This page describes the layered smoke-test rig in `hack/smoke/` and the `make smoke` target it ships with. The goal is to take a freshly installed operator from "pod is running" through "Beskar7Machine claims a PhysicalHost and sets ProviderID" without involving real hardware.

## What "smoke test" means here

For a CAPI infrastructure provider, smoke testing splits into layers. `hack/smoke/run.sh` runs seven; all of them run against a fake BMC and a simulated inspector, with no hardware.

| Layer | What it validates | Hardware needed |
|---|---|---|
| 1. Static | The `capb7-controller-manager` Deployment in `capb7-system` rolls out and the four CRDs (`physicalhosts`, `beskar7machines`, `beskar7clusters`, `beskar7machinetemplates`) exist | No |
| 2. Admission | CRD schema validation rejects a `PhysicalHost` with a malformed Redfish address (`kubectl apply --dry-run=server`) | No |
| 3. Reconcile mechanics | Controller talks to a Redfish endpoint, updates Status, surfaces errors | No — fake BMC |
| 4. CAPI claim | `Beskar7Machine` claims a `PhysicalHost` and the host state machine progresses (Available → InUse/Inspecting) | No — fake BMC |
| 5. Inspection callback | A `mock-inspector` Job POSTs a hardware report to the controller's inspection callback; PhysicalHost reaches `Ready` and `Beskar7Machine.Spec.ProviderID` is set | No — in-cluster Job |
| 6. Watch-namespace isolation (opt-in) | With `--watch-namespaces` set, a `PhysicalHost` in an unwatched namespace is left untouched. Skips itself when the manager watches all namespaces | No |
| 7. Templated pool | A `MachineDeployment` with `replicas: 2` over two fake BMCs yields two `Beskar7Machine`s that claim different hosts and get distinct `ProviderID`s | No — two fake BMCs |

Beyond layer 5 there's a separate "real boot" tier — iPXE actually serves, the inspection image actually runs, the OS actually comes up — which requires either hardware or [sushy-tools](https://opendev.org/openstack/sushy-tools) + libvirt VMs. That is out of scope for `make smoke`.

## Components

Everything lives under `hack/smoke/`:

| File | What it holds |
|---|---|
| `manifests/00-namespace.yaml` | The `beskar7-smoke` namespace |
| `manifests/10-mock-redfish.yaml` | Deployment and Service for the fake BMC |
| `manifests/20-bmc-secret.yaml` | Credentials the operator uses to talk to it |
| `manifests/30-physicalhost.yaml` | `PhysicalHost` pointing at the fake BMC |
| `manifests/40-cluster-and-machine.yaml` | `Beskar7Cluster`, `Beskar7Machine` and the Cluster API `Machine` |
| `manifests/50-mock-inspector-job.yaml` | Job and RBAC for the inspector simulator |
| `manifests/60-mock-redfish-b.yaml` | Second fake BMC, for the layer-7 pool |
| `manifests/61-pool.yaml` | Layer 7: two `PhysicalHost`s, a template and a `MachineDeployment` |
| `manifests/62-pool-inspectors.yaml` | Layer 7: one inspector Job per pool host |
| `run.sh` | The layered runner |

### The fake BMC

`cmd/mock-redfish` is a small Go binary that wraps the multi-vendor Redfish fake in `internal/redfishmock/`. It speaks enough of the Redfish API for `gofish` to drive it through the operator's full reconcile loop:

- Service root, Systems collection, single System, Managers, VirtualMedia
- Power state read + reset (`#ComputerSystem.Reset`)
- Boot source override (PXE / CD / virtual media)
- BIOS attribute read

It generates a self-signed certificate in memory at startup (use `--tls-cert` / `--tls-key` to supply one, add names with `--cert-san`, or disable TLS with `--tls=false`), listens on `:8443` by default (`--listen-addr`), and supports Basic auth (`admin` / `password123` by default; `--username`, `--password`, `--disable-auth`). `--vendor` selects `Dell`, `HPE`, `Lenovo`, `Supermicro` or `Generic` (default). The image is published as `ghcr.io/beskar7/mock-redfish:<tag>` alongside the controller, on the same git-tag push.

### The mock inspector

`cmd/mock-inspector` is the layer-5 and layer-7 simulator: a small Go binary that reads `PhysicalHost.Status.Bootstrap.{URL,TokenHash}` (the hash is the controller's mirror of the token Secret), fetches the plaintext token from the per-host `<host>-bootstrap-token` Secret, derives the inspection callback URL (path-swap `/api/v1/bootstrap/` → `/api/v1/inspection/`), and POSTs a hardware-details payload matching `controllers.InspectionReportRequest`. Exits 0 on 2xx, non-zero with a diagnostic on any other status.

Flags:
- `--namespace`, `--host-name` (required): which PhysicalHost to inspect
- `--wait-for-bootstrap` (default 3m): how long to poll for the Bootstrap status fields
- `--insecure-skip-verify` (default true): the chart's serving certificate covers `capb7-webhook-service` plus any `callback.externalNames` / `callback.externalIPs`, not the `capb7-controller-manager` Service the bootstrap URL points at
- `--ca-bundle-file`: alternative to `--insecure-skip-verify`, PEM CA(s) to trust; the two are mutually exclusive
- `--connect-timeout` (default 30s): total HTTP budget for the inspection POST
- `--expect-network-data` (default false): fail unless the host serves network data
- `--mode` (`provision` by default, or `clean`): whether to simulate an inspect-and-provision boot or the disk-wipe report of a `Cleaning` host
- `--kubeconfig`: empty uses the in-cluster service account

The image is published as `ghcr.io/beskar7/mock-inspector:<tag>` alongside the controller. Smoke runs it as a one-shot `batch/v1` Job (`hack/smoke/manifests/50-mock-inspector-job.yaml`) with a namespaced Role that only allows reading the PhysicalHost and its bootstrap-token Secret.

The plaintext token is never logged. Only the first 12 chars of the hex hashes appear in diagnostics.

### The runner

`hack/smoke/run.sh` is a Bash script (no dependencies beyond `kubectl`) that:

1. Verifies the `capb7-controller-manager` Deployment in `capb7-system` has rolled out and the 4 CRDs are installed (`OPERATOR_NS` and `OPERATOR_DEPLOY` override the names)
2. Submits a CR with a malformed Redfish address via `kubectl --dry-run=server` and asserts CRD validation rejects it
3. Applies the mock, waits for its rollout **and** for the Service to answer a Redfish request, then applies the `PhysicalHost` and waits for `Status.Ready=true` **and** `Status.State=Available`
4. Applies `Beskar7Cluster` + `Beskar7Machine` + CAPI `Machine` (with a pre-baked bootstrap data Secret — see below). Verifies (a) the controller sets `consumerRef` on the `PhysicalHost` and (b) the host state machine progresses out of `Available` (to `InUse` or `Inspecting`).
5. Applies the `mock-inspector` Job (image auto-derived from the installed controller's tag, or overridden via `MOCK_INSPECTOR_IMAGE`). The binary handles the Bootstrap-status polling, token read, hash cross-check, URL derivation, and POST. The runner then waits for `Job condition=Complete`, then for `PhysicalHost.Status.State=Ready` and `Beskar7Machine.Spec.ProviderID=b7://<ns>/<host>`.
6. Only with `--with-isolation` (or `SMOKE_NS_ISOLATION=1`): reads `--watch-namespaces` from the Deployment's args and checks that a `PhysicalHost` in the unwatched `beskar7-smoke-unwatched` namespace gets no finalizer and no state. With no `--watch-namespaces`, it warns and skips.
7. Applies a second fake BMC, a `PhysicalHost` pair, a `Beskar7MachineTemplate` and a `MachineDeployment` with two replicas, runs one inspector Job per host, and asserts that both machines carry distinct `ProviderID`s that each name the host that machine claimed.

Failures print the relevant `describe` output and the tail of the controller log to make root-causing fast.

### Why the pre-baked bootstrap data Secret?

In production, CAPI's KubeadmConfig provider generates the bootstrap data Secret only after the cluster's control plane is initialised (a node has actually come up and registered with the API server). Smoke runs against a fake BMC have no real control plane — there's nothing to initialise — so KubeadmConfig would loop forever on `Waiting for Cluster status.ControlPlaneInitialized to be true`.

The smoke fixture short-circuits this by creating a placeholder Secret named `smoke-machine-01-bootstrap-data` and pointing `Machine.Spec.Bootstrap.DataSecretName` at it directly. CAPI's Machine controller skips KubeadmConfig generation entirely when `DataSecretName` is preset and flips `bootstrapReady=true` immediately, unblocking the Beskar7Machine controller's `ensureBootstrapDataReady` check. The Secret's `value` contents are never actually consumed (the inspector simulator POSTs hardware data; it never fetches the bootstrap payload).

By default the runner tears down everything in the `beskar7-smoke` namespace on exit. Pass `--keep` to leave fixtures in place for inspection, or `--teardown` to clean up a previous run without re-running.

## Running it

Prerequisites on the target cluster:

- beskar7 controller installed in `capb7-system` as `capb7-controller-manager` (see [Installation](installation.md))
- cert-manager installed (the chart's default serving certificate uses it)
- Cluster API core installed (the fixtures create CAPI `Cluster`, `Machine` and `MachineDeployment` objects)
- `kubectl` on your `PATH`, pointed at the cluster

Then:

```bash
make smoke
```

Or directly:

```bash
bash hack/smoke/run.sh
```

Useful flags:

```bash
# Skip teardown so you can inspect state
bash hack/smoke/run.sh --keep

# Tear down a previous --keep run
make smoke-teardown

# Use a custom mock image (e.g. a locally-built one)
MOCK_IMAGE=localhost:5000/mock-redfish:dev bash hack/smoke/run.sh

# Skip a layer (--skip-layer-2 .. --skip-layer-5 and --skip-layer-7; layer 1 always runs)
bash hack/smoke/run.sh --skip-layer-7

# Also run layer 6 (needs the manager installed with watchNamespaces)
make smoke-watch-namespaces

# Use a custom mock inspector image
MOCK_INSPECTOR_IMAGE=localhost:5000/mock-inspector:dev bash hack/smoke/run.sh
```

A successful run looks like:

```
[INFO]  kubectl context: my-cluster
[INFO]  [layer 1] verifying operator install
[PASS]  [layer 1] operator running, 4 CRDs present
[INFO]  [layer 2] verifying webhook admission
[PASS]  [layer 2] CRD validation rejects malformed addresses
[INFO]  [layer 3] applying mock BMC + PhysicalHost
[PASS]  [layer 3] PhysicalHost Ready=true, state=Available
[INFO]  [layer 4] applying Beskar7Cluster + Beskar7Machine + CAPI Machine
[PASS]  [layer 4a] PhysicalHost claimed by Beskar7Machine=smoke-machine-01
[PASS]  [layer 4b] PhysicalHost progressed to state=InUse (claim drove state machine)
[INFO]  [layer 5] running mock-inspector Job to POST hardware report
[PASS]  [layer 5a] mock-inspector Job completed (inspector POST accepted)
[PASS]  [layer 5b] PhysicalHost reached state=Ready
[PASS]  [layer 5c] Beskar7Machine ProviderID=b7://beskar7-smoke/smoke-host-01
[INFO]  [layer 7] templated multi-replica pool: distinct per-host ProviderIDs
[PASS]  [layer 7] MachineSet cloned 2 Beskar7Machines from one template
[PASS]  [layer 7] both hosts completed inspection
[PASS]  [layer 7] 2 distinct ProviderIDs across the pool
[PASS]  smoke test PASSED on context my-cluster
```

Runtime depends on the cluster. The waits are dominated by the first reconcile of `smoke-host-01`, the claim on `smoke-machine-01`, the inspection-callback round trip and the layer-7 pool; each wait defaults to `WAIT_TIMEOUT=180s`.

## What this catches

A chart regression such as a pod `securityContext` missing `fsGroup` and `runAsGroup`, which makes the controller crashloop on `permission denied` when it reads its TLS cert, is caught at layer 1: the Deployment never rolls out. CI runs the rig on kind in the `E2E Setup Validation` job.

Layer 7 catches a regression where a shared `Beskar7MachineTemplate`
hands every replica the *same* `ProviderID`. It drives a real `MachineDeployment`
(`replicas: 2`) over two mock BMCs and asserts the two cloned `Beskar7Machine`s claim
different hosts, receive **distinct** `ProviderID`s, and that each one names *its own*
claimed host rather than merely being a well-formed `b7://` value. This is the property
a single hand-authored Machine cannot demonstrate, and it is what blocks
`MachineDeployment` pools and multi-replica control planes when it breaks.

Layer 3 catches RBAC misconfiguration (controller can't read the BMC `Secret`), CRD-vs-controller drift (controller doesn't know about a field the CRD requires), and TLS / connection regressions (controller can't talk to the BMC at all). Layer 4 catches finalizer leaks, owner-ref mistakes, and claim-path regressions. Layer 5 catches CAPI conformance regressions (the v1beta2 status contract on `Beskar7Cluster`/`Beskar7Machine`), bootstrap token mint/store path regressions, and the controller's re-acquire-after-claim path.

## What this does not catch

- Real BMC quirks (boot source override that *says* it took but didn't, vendor-specific BIOS shenanigans, slow Redfish responses, transient 5xx mid-reconcile)
- iPXE chain-loading and inspector image actually running
- Bootstrap data secret consumption by a real kernel (the smoke fixture pre-bakes a placeholder; the contents are never fetched)
- TLS material rotation under load
- Multi-host claim races beyond the two-host pool in layer 7

For those, you need either real hardware or a libvirt+sushy-tools rig. The smoke runner is a ~2-minute pre-flight, not a full conformance suite.

## Extending the rig

If you add a feature that touches one of the existing reconcile layers, add a matching assertion in `hack/smoke/run.sh`. If you add a new CRD or a new field with non-trivial controller behavior, add a manifest under `hack/smoke/manifests/` and an assertion.

The mock server is in `internal/redfishmock/`. If the controller starts calling a Redfish endpoint the mock doesn't yet serve, you'll see the smoke run fail with a 404 in the controller log — extend `server.go` with the new endpoint rather than working around the gap in the runner.

The inspector simulator is in `cmd/mock-inspector/`. If the controller changes the `InspectionReportRequest` shape (or the bootstrap-token Secret layout, or the bootstrap-callback URL pattern), update the binary AND the comment in `controllers/inspection_handler.go` that flags the cross-file dependency. Unit tests at `cmd/mock-inspector/main_test.go` cover the URL derivation, payload assembly, and hash cross-check helpers.
