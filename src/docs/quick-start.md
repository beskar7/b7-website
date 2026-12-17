# Quick start

This page takes one host from enrolment to a provisioned node. It assumes beskar7 is [installed](installation.md) and your [boot network](ipxe-setup.md) works. To understand the resources first, read [Concepts](introduction.md).

## 1. Enrol the host

Create a Secret with the BMC credentials and a `PhysicalHost` that points at the BMC. The Secret's `bmc-addresses` annotation must list the BMC address, or the controller will not send it the credentials. See [PhysicalHost](physicalhost.md#binding-the-credentials-to-their-bmc).

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: bmc-credentials
  namespace: default
  annotations:
    beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "192.168.1.100"
    beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"   # needed with insecureSkipVerify
type: Opaque
stringData:
  username: "<bmc-username>"
  password: "<bmc-password>"
---
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHost
metadata:
  name: server-01
  namespace: default
spec:
  redfishConnection:
    address: "https://192.168.1.100"
    credentialsSecretRef: "bmc-credentials"
    insecureSkipVerify: true   # lab only; use caBundleSecretRef for a real BMC
```

## 2. Wait for `Available`

```bash
kubectl get physicalhost server-01 -w
```

If it never gets there, `kubectl describe physicalhost server-01` shows the reason in the `RedfishConnectionReady` condition.

## 3. Provision a node

[`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-k3s-node.yaml) is the whole single-node flow: a namespace, the Secrets, a `PhysicalHost`, a `Beskar7Cluster`, a `Cluster`, a `Machine` and a `Beskar7Machine`. You need the [inspector](https://github.com/beskar7/beskar7-inspector) on your boot server and a Kairos k3s image with its `sha256` digest (see [Building a target image](building-images.md)). The file creates its own credentials Secret and `PhysicalHost`. To reuse the ones from step 1, delete them from the file and use the same namespace.

Download it and replace every `<...>` placeholder:

```bash
curl -LO https://raw.githubusercontent.com/beskar7/beskar7/v0.16.0/examples/kairos-k3s-node.yaml
kubectl apply -f kairos-k3s-node.yaml
```

## 4. Watch it run

```bash
kubectl -n <namespace> get physicalhost -w   # Available, InUse, Inspecting, Deploying, Ready
kubectl -n <namespace> get machine -w        # Provisioning, then Provisioned
```

The `Machine` ends with a `providerID` of `b7://<namespace>/<host>`.

If something stalls:

```bash
kubectl -n <namespace> describe physicalhost <host>
kubectl -n <namespace> describe beskar7machine <machine>
kubectl logs -n capb7-system -l control-plane=controller-manager
```

## Next steps

- [State management](state-management.md): host states and recovery.
- [Cluster templates](cluster-templates.md): a whole cluster with one command.
- [Troubleshooting](troubleshooting.md): common failures.
- [Examples](https://github.com/beskar7/beskar7/tree/v0.16.0/examples): host selection, host pools, `ClusterClass`.
