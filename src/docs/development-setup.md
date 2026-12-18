# Development Setup

Build beskar7 from source and deploy it into a development cluster. To install a release, see [Installation](installation.md).

## Prerequisites

- Go 1.27 (`go.mod`).
- Docker with `buildx`. `make docker-build` builds `linux/amd64`.
- A registry your cluster can pull from.
- A Kubernetes cluster (kind, minikube or remote) and `kubectl`.
- [kustomize](https://kubectl.docs.kubernetes.io/installation/kustomize/) on your `PATH`. The Makefile does not install it.

## Clone

```bash
git clone https://github.com/beskar7/beskar7.git
cd beskar7
make install-controller-gen
```

## Make targets

| Target | What it does |
|---|---|
| `make build` | Builds the manager into `bin/manager` |
| `make manifests` | Regenerates CRDs, RBAC and deepcopy. Run it after any change to `api/v1beta2/` or a `+kubebuilder:` marker |
| `make sync-chart-crds` | Copies the CRDs into `charts/beskar7/crds/` |
| `make test` | Runs `go test ./... -coverprofile cover.out` |
| `make lint` | Runs the pinned golangci-lint |
| `make docker-build docker-push IMG=...` | Builds and pushes the manager image. `IMG` defaults to `ghcr.io/beskar7/manager:v0.16.0` |
| `make install` | Applies the CRDs to the cluster |
| `make deploy IMG=...` | Applies CRDs, RBAC, the Deployment, the callback Service and the webhook configuration |
| `make clusterctl-override VERSION=...` | Writes a clusterctl local repository from the current tree |

The controller suites use envtest, so set `KUBEBUILDER_ASSETS` before `make test` (see [envtest and the Cluster API CRDs](ci-cd-and-testing.md#envtest-and-the-cluster-api-crds)). The integration suite is behind a build tag:

```bash
go test -v -tags=integration ./test/integration/... -timeout=30m
```

## Run it in a cluster

Install cert-manager first (see [Installation](installation.md#prerequisites)). Then:

```bash
make docker-build docker-push IMG=my-registry/my-repo:dev
make deploy IMG=my-registry/my-repo:dev
kubectl get pods -n capb7-system
```

`make deploy` edits `config/manager/kustomization.yaml` in your tree to set the image.

To try the clusterctl install path, build a local repository and install from it:

```bash
make clusterctl-override VERSION=v0.16.99-dev
clusterctl init --infrastructure beskar7:v0.16.99-dev
```

This needs the provider listed in `~/.cluster-api/clusterctl.yaml` (see [Installation](installation.md)). Use a version no release uses: clusterctl reads the override before GitHub, so a released version would replace that release on the machine. The components reference the image under that tag, so add an `images:` entry for `infrastructure-beskar7` that points at the image you built.

## See also

- [CI/CD and Testing](ci-cd-and-testing.md)
- [Architecture](architecture.md)
