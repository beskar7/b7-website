# CI/CD Pipeline and Testing Without Hardware

> **Audience:** Developers

This page describes how beskar7 is built, tested and released with GitHub Actions, and how to test controller changes without a real BMC.

## CI/CD pipeline overview

The pipeline is four workflows under `.github/workflows/`.

### CI workflow (`ci.yml`)

Runs on every push and pull request to `main` and `develop`.

| Job | What it does |
|---|---|
| `Lint and Code Quality` | `golangci-lint` v2.14.0 with `--timeout=5m`, on Go 1.27 |
| `Security Scanning` | Pull requests only. OSV-Scanner diffed against the base branch; fails only on a vulnerability the pull request introduces |
| `Security Scanning (full)` | Pushes only. Full OSV-Scanner scan that feeds the Security tab and does not block |
| `Unit Tests` | `go test -v -race -coverprofile=coverage.out -covermode=atomic` over every package except `test/integration`, with envtest (`setup-envtest use 1.31.x`); uploads coverage to Codecov |
| `Integration Tests` | `go test -v -tags=integration ./test/integration/... -timeout=30m` with envtest |
| `Container Build and Test` | Builds the manager image for `linux/amd64` |
| `Image Scan (manager)`, `Image Scan (mock-redfish)`, `Image Scan (mock-inspector)` | OSV-Scanner over each image the repository publishes |
| `Generate and Validate Manifests` | Runs `make manifests` and fails if it changes the tree; builds the kustomize overlays; runs `kubeval` over the CRDs (non-blocking); generates the release manifests |
| `E2E Setup Validation` | Creates a kind cluster, installs the chart and runs `hack/smoke/run.sh` (see [Smoke testing](smoke-testing.md)) |
| `E2E clusterctl install` | Creates a kind cluster and installs beskar7 through `clusterctl init` |
| `Performance Benchmarks` | Runs `go test -bench=. -benchmem -run=^$ ./...` and uploads the output as the `benchmark-results` artifact. The repository defines no `Benchmark` functions, so the artifact holds no results |
| `CI Success` | Aggregates the required jobs |

### Release workflow (`release.yml`)

Runs on a push of a tag matching `v*`.

- Builds and pushes three images for `linux/amd64`: `ghcr.io/beskar7/manager`, `ghcr.io/beskar7/mock-redfish` and `ghcr.io/beskar7/mock-inspector`.
- Signs each image with keyless cosign. The manager image also carries a signed SPDX SBOM attestation, and the SBOM is attached to the release as `sbom.spdx.json`.
- Scans each pushed image with OSV-Scanner (`Security Scan (<image>)`) and attaches `osv-scanner-report.txt` to the release.
- Generates the release manifests (`infrastructure-components.yaml` for clusterctl, `beskar7-manifests-<version>.yaml` for kubectl), `metadata.yaml` and `checksums.txt`.
- Creates the GitHub release.

### Helm publish workflow (`helm-publish.yml`)

Runs on a push of a `v*` tag, or manually with a `version` input. Packages `charts/beskar7` and publishes it to the chart repository on GitHub Pages.

### Scheduled scan (`osv-scanner-scheduled.yml`)

A full dependency scan of the default branch every Monday at 12:12 UTC. The run fails when an advisory affects the tree.

## Testing without hardware

### Mock Redfish server

`internal/redfishmock` is a stateful Redfish fake. Controller tests and the standalone `cmd/mock-redfish` binary use it. It emulates five vendors, selected by `redfishmock.VendorType`:

| Vendor constant | Manufacturer | Model | Vendor BIOS attributes it seeds |
|---|---|---|---|
| `VendorDell` | `Dell Inc.` | `PowerEdge R750` | `KernelArgs`, `BootMode`, `SecureBoot` |
| `VendorHPE` | `HPE` | `ProLiant DL380 Gen10` | `BootOrderPolicy`, `UefiOptimizedBoot`, `SecureBootStatus` |
| `VendorLenovo` | `Lenovo` | `ThinkSystem SR650` | `SystemBootSequence`, `SecureBootEnable` |
| `VendorSupermicro` | `Supermicro` | `X12DPi-NT6` | `BootFeature`, `QuietBoot` |
| `VendorGeneric` | `Generic Manufacturer` | `Generic Server` | none |

Use it from a test:

```go
srv := redfishmock.NewMockRedfishServerWithHTTPTest(redfishmock.VendorDell)
defer srv.Close()

srv.SetFailureMode(redfishmock.FailureConfig{PowerFailures: true})
// Point a Redfish client or a PhysicalHost at the server's URL, then assert.
```

`FailureConfig` has seven switches: `NetworkErrors`, `AuthFailures`, `SlowResponses` (a 5-second delay per request), `PartialFailures`, `VendorQuirks`, `PowerFailures` and `MediaFailures`. `GetRequestLog()` returns the requests the server received.

For unit tests that do not need an HTTP server, use the interface double in `internal/redfish/mock_client.go`.

### envtest and the Cluster API CRDs

The controller and integration suites run against envtest with beskar7's CRDs from `config/crd/bases/` and the real Cluster API CRDs (`Cluster`, `Machine`) copied from the `sigs.k8s.io/cluster-api` module into `config/test-external-crds/` by `make test-external-crds`. Re-run that target and commit the result whenever the cluster-api dependency is bumped: the suites decode those objects with the module's Go types, so the two must match.

Set `KUBEBUILDER_ASSETS` before running the suites locally. CI does it with:

```bash
go install sigs.k8s.io/controller-runtime/tools/setup-envtest@release-0.20
export KUBEBUILDER_ASSETS=$(setup-envtest use 1.31.x -p path)
```

### Test suites

| Path | What it covers |
|---|---|
| `controllers/`, `internal/`, `api/`, `cmd/` | Unit and envtest specs for the reconcilers, handlers, Redfish client and webhooks |
| `test/integration/` | Cluster API integration tests, behind the `integration` build tag |
| `test/contract/` | Contract tests: CRD labels, print columns, `metadata.yaml`, golden boot command lines and reports, webhook paths |
| `test/rbac/` | RBAC drift guards and the namespace-scoped, callback-only, host-pool and NetworkPolicy manifests |
| `test/examples/` | Checks that the files under `examples/` decode against the CRDs |
| `hack/smoke/` | Layered smoke test against a fake BMC; see [Smoke testing](smoke-testing.md) |

## Code quality and security

### Linting

`.golangci.yml` is a golangci-lint v2 configuration using the `standard` linter set (`errcheck`, `govet`, `ineffassign`, `staticcheck`, `unused`) plus `goheader`. `make lint` installs the pinned v2.14.0 binary and runs it with `--timeout=5m`:

```bash
make lint
```

### Security scanning

Vulnerability scanning uses [OSV-Scanner](https://google.github.io/osv-scanner/) against the [OSV](https://osv.dev) database:

- **Pull requests**: the dependency scan is diffed against the base branch, so a pull request fails only when it introduces a vulnerability (`Security Scanning` job). The container images built for the pull request are scanned as well and reported to the Security tab without blocking.
- **Pushes to `main`** and the **weekly schedule**: full dependency scans feed the Security tab; the weekly run fails when an advisory affects the tree.
- **Releases**: the published images are scanned and `osv-scanner-report.txt` is attached to the GitHub release, with a section per image.

Dependency and base-image updates are proposed weekly by Dependabot (`.github/dependabot.yml`). It is scoped to the updates that are safe to take routinely, so anything that changes a contract stays a human decision:

| Entry | Proposes | Left to a person |
|---|---|---|
| `gomod` | patch and minor updates, Kubernetes and Cluster API grouped because they must move together | all majors; and minors of `k8s.io/*`, `cluster-api` and `controller-runtime`, which are pre-1.0 so a minor is the breaking bump |
| `docker` | digest refreshes for the pinned `golang` and `distroless` images in all three Dockerfiles | the Go minor version, which has to move with `go`/`toolchain` in `go.mod` and CI's `go-version` |
| `github-actions` | minor and patch updates to the actions, all of which are pinned by commit SHA | majors, since several of these actions carry the release assets and images |

Run the same scans locally:

```bash
go install github.com/google/osv-scanner/v2/cmd/osv-scanner@latest
osv-scanner scan source -r .
osv-scanner scan image ghcr.io/beskar7/manager:v0.15.1
```

## Development workflow

### Local checks

Run these before you push. Go 1.27 is required (`go.mod`).

```bash
make install-controller-gen   # controller-gen, used by make manifests
make manifests                # regenerate CRDs, RBAC and deepcopy; commit the result
make sync-chart-crds          # keep charts/beskar7/crds/ identical to config/crd/bases/
make test                     # go test ./... -coverprofile cover.out
make lint                     # golangci-lint v2.14.0
```

Run the integration suite and the smoke test separately:

```bash
go test -v -tags=integration ./test/integration/... -timeout=30m
make smoke
```

`make test` does not pass `-race`; CI does. Run `go test -race ./...` to match it.

Build the manager image locally:

```bash
make docker-build IMG=ghcr.io/beskar7/manager:dev
```

### Pull request workflow

1. Create a branch and make your change.
2. Run the local checks above.
3. Push the branch. CI runs the jobs in the table above; `CI Success` must pass before merge.

### Release process

1. Pick the version. Before 1.0, bump the minor for a release that changes operator-visible behaviour and the patch for the rest. A new minor also needs its `releaseSeries` entry in `metadata.yaml`. Use the form `vX.Y.Z` or `vX.Y.Z-pre`.
2. Push the tag:

   ```bash
   git tag v0.15.1
   git push origin v0.15.1
   ```

3. `release.yml` and `helm-publish.yml` run on the tag, as described above.

## Configuration files

- `.github/workflows/ci.yml`: main CI pipeline
- `.github/workflows/release.yml`: release automation
- `.github/workflows/helm-publish.yml`: chart publishing
- `.github/workflows/osv-scanner-scheduled.yml`: weekly scan
- `.github/dependabot.yml`: dependency and base-image updates
- `.golangci.yml`: lint rules
- `Dockerfile`, `Dockerfile.mock-redfish`, `Dockerfile.mock-inspector`: image builds

## Troubleshooting CI

- **Test timeouts**: raise the timeout, for example `go test -timeout=30m ./test/integration/...`.
- **Coverage**: `go test -coverprofile=coverage.out ./...` then `go tool cover -html=coverage.out`.
- **Lint errors**: `golangci-lint run --fix` fixes what it can. Add a `//nolint:<linter>` comment only with a one-line reason.
- **`Generate and Validate Manifests` fails with a diff**: you changed `api/` or a `+kubebuilder:` marker without committing the output of `make manifests`.
- **`TestChartCRDsMatchGeneratedCRDs` fails**: `charts/beskar7/crds/` differs from `config/crd/bases/`. Run `make sync-chart-crds` and commit.
- **Envtest cannot find `etcd` or `kube-apiserver`**: set `KUBEBUILDER_ASSETS` as shown above.
