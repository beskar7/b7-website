# CI/CD Pipeline and Testing Without Hardware

How beskar7 is built, tested and released with GitHub Actions, and how to run the same checks locally.

## CI jobs

`ci.yml` runs on every push and pull request to `main` and `develop`.

| Job | What it runs | When |
|---|---|---|
| `Lint and Code Quality` | golangci-lint v2.14.0, `go mod tidy` and format checks | Always |
| `Security Scanning` | OSV-Scanner, diffed against the base branch. Fails only on a vulnerability the PR introduces | Pull requests |
| `Security Scanning (full)` | Full OSV-Scanner scan for the Security tab. Does not block | Pushes |
| `Unit Tests` | `go test -race` over every package except `test/integration`, on envtest | Always |
| `Integration Tests` | `go test -tags=integration ./test/integration/...` on envtest | Always |
| `Container Build and Test` | Builds the manager image for `linux/amd64` | Always |
| `Image Scan (manager)`, `(mock-redfish)`, `(mock-inspector)` | OSV-Scanner over each image | Always |
| `Generate and Validate Manifests` | `make manifests`, fails if the tree changes. Builds the kustomize overlays and release manifests | Always |
| `E2E Setup Validation` | kind cluster, Helm install, `hack/smoke/run.sh` (see [Smoke testing](smoke-testing.md)) | Always |
| `E2E clusterctl install` | kind cluster, install through `clusterctl init`. Renders and applies the [cluster templates](cluster-templates.md), without booting hosts | Always |
| `Performance Benchmarks` | `go test -bench`. The repository defines no benchmarks, so it produces nothing | Pull requests |
| `CI Success` | Aggregates the required jobs. Must pass before merge | Always |

Other workflows:

| Workflow | When | What it does |
|---|---|---|
| `release.yml` | Push of a `v*` tag | Runs the release gate (below), builds and pushes the `manager`, `mock-redfish` and `mock-inspector` images, signs them with keyless cosign, scans them, attaches the SBOM, scan report, release manifests, cluster templates, `metadata.yaml` and `checksums.txt`, signs `checksums.txt` (`checksums.txt.cosign.bundle`), then creates the GitHub release as a draft and publishes it once every artifact is attached |
| `helm-publish.yml` | Push of a `v*` tag, or manually with a `version` input on a release tag | Packages `charts/beskar7` and publishes it to the chart repository on GitHub Pages. A manual run publishes only when it runs on a tag and the `version` input equals that tag |
| `osv-scanner-scheduled.yml` | Mondays 12:12 UTC | Full dependency scan of the default branch. Fails when an advisory affects the tree |

Dependabot (`.github/dependabot.yml`) proposes weekly patch and minor updates for Go modules, base images and actions. Majors, and minors of `k8s.io/*`, `cluster-api` and `controller-runtime`, stay a human decision.

## Run the checks locally

Go 1.27 is required.

```bash
make install-controller-gen   # controller-gen, used by make manifests
make manifests                # regenerate CRDs, RBAC and deepcopy; commit the result
make sync-chart-crds          # keep charts/beskar7/crds/ identical to config/crd/bases/
make test                     # go test ./... -coverprofile cover.out
make lint                     # installs and runs the pinned golangci-lint
```

`make test` does not pass `-race`. CI does, so run `go test -race ./...` to match it. Run the slower suites separately:

```bash
go test -v -tags=integration ./test/integration/... -timeout=30m
make smoke
```

Scan for vulnerabilities:

```bash
go install github.com/google/osv-scanner/v2/cmd/osv-scanner@latest
osv-scanner scan source -r .
osv-scanner scan image ghcr.io/beskar7/manager:v0.17.0
```

## Test suites

| Path | What it covers |
|---|---|
| `controllers/`, `internal/`, `api/`, `cmd/` | Unit and envtest specs for reconcilers, handlers, the Redfish client and webhooks |
| `test/integration/` | Cluster API integration tests, behind the `integration` build tag |
| `test/contract/` | CRD labels, print columns, `metadata.yaml`, golden boot command lines and reports, webhook paths |
| `test/rbac/` | RBAC drift guards and the namespace-scoped, callback-only, host-pool and NetworkPolicy manifests |
| `test/examples/` | Checks that the files under `examples/` decode against the CRDs |
| `hack/smoke/` | Layered smoke test against a fake BMC |

### envtest and the Cluster API CRDs

The controller and integration suites run against envtest with beskar7's CRDs and the real Cluster API CRDs (`Cluster`, `Machine`, `ClusterClass`) in `config/test-external-crds/`. After a cluster-api bump, run `make test-external-crds` and commit the result. The suites decode those objects with the module's Go types, so the two must match.

Set `KUBEBUILDER_ASSETS` before running the suites. CI does it like this:

```bash
go install sigs.k8s.io/controller-runtime/tools/setup-envtest@release-0.20
export KUBEBUILDER_ASSETS=$(setup-envtest use 1.31.x -p path)
```

### Mock Redfish server

`internal/redfishmock` is a stateful Redfish fake that also backs `cmd/mock-redfish`. It emulates five vendors, set by `redfishmock.VendorType`: `VendorDell`, `VendorHPE`, `VendorLenovo`, `VendorSupermicro` and `VendorGeneric`.

```go
srv := redfishmock.NewMockRedfishServerWithHTTPTest(redfishmock.VendorDell)
defer srv.Close()

srv.SetFailureMode(redfishmock.FailureConfig{PowerFailures: true})
// Point a Redfish client or a PhysicalHost at srv's URL, then assert.
```

`FailureConfig` has seven switches: `NetworkErrors`, `AuthFailures`, `SlowResponses` (5 seconds per request), `PartialFailures`, `VendorQuirks`, `PowerFailures` and `MediaFailures`. `GetRequestLog()` returns the requests the server received. For tests that need no HTTP server, use the interface double in `internal/redfish/mock_client.go`.

## Release

`hack/release-gate.sh` decides whether a tag may publish. It accepts only `vX.Y.Z` and `vX.Y.Z-rc.N` (or `-alpha.N`, `-beta.N`), and the commit must be on `main` or on the tag's own `release-X.Y` branch. It moves `latest`, the major tag and the minor tag only for the newest stable release in each, and a prerelease stays a draft until its artifacts are attached.

1. Pick the version, `vX.Y.Z`, or `vX.Y.Z-rc.N` for a prerelease. Before 1.0, bump the minor for operator-visible behavior changes and the patch for the rest. A new minor needs a `releaseSeries` entry in `metadata.yaml`.
2. Push the tag:

   ```bash
   git tag v0.17.0
   git push origin v0.17.0
   ```

3. `release.yml` and `helm-publish.yml` run on the tag. If the gate refuses the tag, nothing is built: fix the cause and push a new tag.

## Troubleshooting CI

- **`Generate and Validate Manifests` fails with a diff.** You changed `api/` or a `+kubebuilder:` marker without committing the output of `make manifests`.
- **`TestChartCRDsMatchGeneratedCRDs` fails.** Run `make sync-chart-crds` and commit.
- **Envtest cannot find `etcd` or `kube-apiserver`.** Set `KUBEBUILDER_ASSETS` as shown above.
- **Lint errors.** `golangci-lint run --fix` fixes what it can. Add `//nolint:<linter>` only with a one-line reason.
- **Test timeouts.** Raise `-timeout`.
