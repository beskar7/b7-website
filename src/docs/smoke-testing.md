# Smoke testing without hardware

`make smoke` takes an installed beskar7 from "pod is running" to "a `Beskar7Machine` claims a `PhysicalHost` and sets `ProviderID`". It uses a fake BMC and a simulated inspector, so it needs no hardware. The rig lives in `hack/smoke/`.

## Layers

`hack/smoke/run.sh` runs seven layers.

| Layer | What it checks |
|---|---|
| 1. Static | The `capb7-controller-manager` Deployment in `capb7-system` rolls out and the four CRDs exist |
| 2. Admission | CRD validation rejects a `PhysicalHost` with a malformed Redfish address (`kubectl apply --dry-run=server`) |
| 3. Reconcile | The controller talks to the fake BMC. The `PhysicalHost` reaches `Ready=true` and `Available` |
| 3b. Onboarding | `spec.inspection` starts an onboarding run, and the `mock-inspector` Job reports. The host is `Available` again with `HardwareInventoried=True`. Part of layer 3 |
| 4. Claim | A `Beskar7Machine` claims the host, which moves out of `Available` to `InUse` or `Inspecting` |
| 5. Inspection callback | A `mock-inspector` Job posts a hardware report. The host reaches `Ready` and `Beskar7Machine.spec.providerID` is set |
| 6. Watch namespaces (opt-in) | With `--watch-namespaces` set, a `PhysicalHost` in an unwatched namespace is left alone. Skips itself otherwise |
| 7. Pool | A `MachineDeployment` with `replicas: 2` over two fake BMCs yields two machines with different hosts and distinct `ProviderID`s |

The real boot (iPXE serves, the inspection image runs, the OS comes up) is out of scope. That needs hardware or [sushy-tools](https://opendev.org/openstack/sushy-tools) with libvirt VMs.

## Run it

You need beskar7 installed in `capb7-system` (see [Installation](installation.md)), cert-manager, Cluster API core, and `kubectl` pointed at the cluster.

```bash
make smoke
```

Useful variants:

```bash
bash hack/smoke/run.sh --keep          # keep the fixtures for inspection
make smoke-teardown                    # clean up a --keep run
bash hack/smoke/run.sh --skip-layer-7  # skip a layer (2 to 5, and 7; layer 1 always runs)
make smoke-watch-namespaces            # also run layer 6 (needs watchNamespaces set)
MOCK_IMAGE=localhost:5000/mock-redfish:dev bash hack/smoke/run.sh
MOCK_INSPECTOR_IMAGE=localhost:5000/mock-inspector:dev bash hack/smoke/run.sh
```

Each wait defaults to `WAIT_TIMEOUT=180s`. A passing run ends with `[PASS]  smoke test PASSED on context <name>`. On failure the runner prints `describe` output and the tail of the controller log.

CI runs the rig on kind in the `E2E Setup Validation` job.

## Files

| File | What it holds |
|---|---|
| `run.sh` | The runner |
| `manifests/00-namespace.yaml` | The `beskar7-smoke` namespace |
| `manifests/10-mock-redfish.yaml` | Deployment and Service for the fake BMC |
| `manifests/20-bmc-secret.yaml` | BMC credentials |
| `manifests/30-physicalhost.yaml` | `PhysicalHost` pointing at the fake BMC |
| `manifests/35-onboarding-inspector-job.yaml` | Layer 3b: Job and RBAC for the inspect-mode simulator |
| `manifests/40-cluster-and-machine.yaml` | `Beskar7Cluster`, `Beskar7Machine` and the Cluster API `Machine` |
| `manifests/50-mock-inspector-job.yaml` | Job and RBAC for the inspector simulator |
| `manifests/60-mock-redfish-b.yaml` | Second fake BMC, for layer 7 |
| `manifests/61-pool.yaml` | Layer 7: two `PhysicalHost`s, a template and a `MachineDeployment` |
| `manifests/62-pool-inspectors.yaml` | Layer 7: one inspector Job per pool host |

## The fakes

`cmd/mock-redfish` wraps the fake in `internal/redfishmock/`. It serves enough Redfish for the controller's full reconcile: power state and reset, boot override and virtual media. It generates a self-signed certificate at startup, listens on `:8443` and accepts `admin` / `password123` by default. `--vendor` picks `Dell`, `HPE`, `Lenovo`, `Supermicro` or `Generic`. Run `--help` for the rest of the flags. The image is `ghcr.io/beskar7/mock-redfish:<tag>`.

`cmd/mock-inspector` reads `status.bootstrap` from the `PhysicalHost`, takes the token from the `<host>-bootstrap-token` Secret and posts a hardware report to the inspection callback. It exits 0 on a 2xx. `--mode=inspect` plays an onboarding run's inspector and also needs `--api-base`. Its flags (`--namespace` and `--host-name` are required) are listed by `--help`. The image is `ghcr.io/beskar7/mock-inspector:<tag>`.

The fixture sets `Machine.spec.bootstrap.dataSecretName` to a placeholder Secret. There is no real control plane, so KubeadmConfig would never generate bootstrap data. The placeholder is never fetched.

## What it does not catch

- Real BMC quirks: a boot override that says it took and didn't, slow Redfish responses, transient 5xx.
- iPXE chain-loading and the inspector image running.
- A real kernel consuming bootstrap data.
- Claim races beyond the two-host pool in layer 7.

## Extending the rig

When you change reconcile behavior, add an assertion to `hack/smoke/run.sh`. For a new CRD or field, add a manifest under `hack/smoke/manifests/` too. If the controller calls a Redfish endpoint the fake doesn't serve, you'll see a 404 in the controller log. Add the endpoint to `internal/redfishmock/server.go`. If the `InspectionReportRequest` shape or the callback URL pattern changes, update `cmd/mock-inspector/` as well.
