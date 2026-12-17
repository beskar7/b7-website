# Beskar7MachineTemplate

`Beskar7MachineTemplate` holds a `Beskar7Machine` spec. A `KubeadmControlPlane` or `MachineDeployment` references it, and Cluster API clones the spec onto each new `Beskar7Machine`. No controller or webhook acts on it.

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: Beskar7MachineTemplate
metadata:
  name: production-workers
  namespace: default
spec:
  template:
    spec:
      inspectionImageURL: "https://boot-server.local/inspector"
      targetImageURL:     "http://boot-server.local/images/kairos-alpine-v2.8.1.raw"
      targetImageDigest:  "sha256:<64-hex-digest-of-the-image>"
      hardwareRequirements:
        minCPUCores: 4
        minMemoryGB: 8
        minDiskGB:   50
      hostSelector:
        matchLabels:
          node-role: worker
```

Namespaced, short name `b7mt`, category `cluster-api`. `clusterctl move` moves it through the owner reference that CAPI sets when a `KubeadmControlPlane` or `MachineSet` references it (see [Installation](installation.md#clusterctl-move)).

## Fields

| Field | Type | Default | What it does |
|---|---|---|---|
| `spec.template.spec` | `Beskar7MachineSpec` | required | Same fields as [`Beskar7Machine.spec`](beskar7machine.md#fields). |
| `spec.template.metadata` | labels, annotations | none | Becomes the machine's own labels and annotations. CAPI merges its own labels on top. Nothing else survives the clone. |

The spec carries the same CRD rule as a machine: set exactly one of `targetImageDigest` and `targetImageDigestURL`. An `http://` digest URL is refused. A bad template is rejected when you create it, not when its first machine is created.

Unlike on a `Beskar7Machine`, `poolRef` and `targetImageLayout` may change on a template. Machines roll only when the template is rotated (see [PhysicalHostPool](physicalhostpool.md#the-pieces)).

A template with `targetImageDigestURL` pins nothing. Each machine reads the file itself when it is created. Point it at a versioned file that never changes, or machines of one `MachineDeployment` can get different images (see [Beskar7Machine → Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl)). With `targetImageDigest`, the template fixes the digest for all of them.

Use `hostSelector` to keep a control plane and a worker pool from claiming the same hosts (see [Beskar7Machine → Steering the claim](beskar7machine.md#steering-the-claim-hostselector-and-failure-domains)).

## Using it from CAPI

A `KubeadmControlPlane` names it under `machineTemplate.spec.infrastructureRef`:

```yaml
apiVersion: controlplane.cluster.x-k8s.io/v1beta2
kind: KubeadmControlPlane
metadata:
  name: production-control-plane
  namespace: default
spec:
  replicas: 3
  version: v1.31.0
  machineTemplate:
    spec:
      infrastructureRef:
        apiGroup: infrastructure.cluster.x-k8s.io
        kind: Beskar7MachineTemplate
        name: production-control-plane
  kubeadmConfigSpec: {}   # your init and join config
```

A `MachineDeployment` names it under `spec.template.spec.infrastructureRef`:

```yaml
apiVersion: cluster.x-k8s.io/v1beta2
kind: MachineDeployment
metadata:
  name: production-workers
  namespace: default
spec:
  clusterName: production-cluster
  replicas: 3
  selector:
    matchLabels:
      cluster.x-k8s.io/cluster-name: production-cluster
      cluster.x-k8s.io/deployment-name: production-workers
  template:
    metadata:
      labels:
        cluster.x-k8s.io/cluster-name: production-cluster
        cluster.x-k8s.io/deployment-name: production-workers
    spec:
      clusterName: production-cluster
      version: v1.31.0
      bootstrap:
        configRef:
          apiGroup: bootstrap.cluster.x-k8s.io
          kind: KubeadmConfigTemplate
          name: production-workers
      infrastructureRef:
        apiGroup: infrastructure.cluster.x-k8s.io
        kind: Beskar7MachineTemplate
        name: production-workers
```

## Versioning

Nothing stops you from editing `template.spec` in place. Existing machines keep their old spec, and only new replicas use the edit. To roll machines cleanly, create a new template with a new name (`worker-template-v1`, `worker-template-v2`) and point the `MachineDeployment` or `KubeadmControlPlane` at it.

## See also

- [Beskar7Machine](beskar7machine.md)
- [API Reference: Beskar7Machine](api-reference.md#beskar7machine)
- [Examples](https://github.com/beskar7/beskar7/tree/v0.16.0/examples)
