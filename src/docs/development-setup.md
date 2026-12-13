# Development Setup

> **Audience:** Developers

This page covers building beskar7 from source and deploying it into a development cluster. For installing a released version, see [Installation](installation.md).

## Prerequisites

- Go 1.27 (matches `go.mod` and the CI toolchain in `.github/workflows/ci.yml`)
- Docker with `buildx` (`make docker-build` builds `linux/amd64`):
  ```bash
  docker buildx create --use
  ```
- Access to a container registry your cluster can pull from (ghcr.io, Docker Hub, a local registry, etc.)
- A running Kubernetes cluster with `kubectl` configured (kind, minikube, or remote)
- [kustomize](https://kubectl.docs.kubernetes.io/installation/kustomize/) on your `PATH`. `make install`, `make deploy`, `make release-manifests` and `make clusterctl-override` call it. `make install-controller-gen` installs controller-gen.

## Clone and install tools

```bash
git clone https://github.com/beskar7/beskar7.git
cd beskar7
make install-controller-gen
```

`make install-controller-gen` runs `go install` for controller-gen into `$(go env GOPATH)/bin`. The Makefile does not install kustomize.

## Build and push the manager image

```bash
make docker-build docker-push IMG=my-registry/my-repo:dev
```

The default `IMG` value in the Makefile is `ghcr.io/beskar7/manager:v0.15.1`. Override it to push to your own registry.

## Regenerate CRDs and RBAC

Run this after any change to `api/v1beta2/` or any `+kubebuilder:` marker:

```bash
make manifests
```

This regenerates `config/crd/bases/*.yaml`, `config/rbac/role.yaml`, and `api/v1beta2/zz_generated.deepcopy.go`. Also run `make sync-chart-crds` to keep `charts/beskar7/crds/` in sync.

## Run tests

```bash
make test
```

`make test` runs `go test ./... -coverprofile cover.out`; CI adds `-race`. The controller suites use envtest, so set `KUBEBUILDER_ASSETS` first (see [CI/CD and Testing](ci-cd-and-testing.md#envtest-and-the-cluster-api-crds)). The integration suite also runs on envtest, behind the `integration` build tag:

```bash
go test -v -tags=integration ./test/integration/... -timeout=30m
```

## Install CRDs into the cluster

```bash
make install
```

This runs `make manifests`, then builds `config/crd` with kustomize and applies it.

## Deploy the controller

```bash
make deploy IMG=my-registry/my-repo:dev
```

This runs `make manifests`, points `config/manager` at `IMG` with `kustomize edit set image` (it edits `config/manager/kustomization.yaml` in your tree), and applies `config/default`: CRDs, RBAC, the Deployment, the callback Service and the webhook configuration. Ensure cert-manager is installed first (see [Installation](installation.md#prerequisites)).

To exercise the clusterctl install path against the current tree, publish it as a clusterctl local repository and let `clusterctl init` install it:

```bash
make clusterctl-override VERSION=v0.15.1       # writes ~/.cluster-api/overrides/infrastructure-beskar7/v0.15.1/
clusterctl init --infrastructure beskar7:v0.15.1 # needs the provider in ~/.cluster-api/clusterctl.yaml, see Installation
```

`VERSION` must be a semantic version; it names the repository directory and the image tag in the components, so point clusterctl at the image you built (`images:` overrides in its config) or push it under that tag.

## Verify

```bash
kubectl get pods -n capb7-system
```

## See also

- [CI/CD and Testing](ci-cd-and-testing.md) — unit/integration/lint pipeline and release workflow.
- [Architecture](architecture.md) — controller design and reconcile flow.
