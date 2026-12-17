# Beskar7ClusterTemplate

`Beskar7ClusterTemplate` lets a [`ClusterClass`](https://cluster-api.sigs.k8s.io/tasks/experimental-features/cluster-class/) use beskar7. The class points `spec.infrastructure.templateRef` at one, and Cluster API's topology controller creates one `Beskar7Cluster` per `Cluster` from it. No controller or webhook acts on it.

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: Beskar7ClusterTemplate
metadata:
  name: beskar7-cluster-template
  namespace: default
spec:
  template:
    metadata:
      labels:
        example.com/tier: production
    spec: {}
```

Namespaced, short name `b7ct`, category `cluster-api`. `clusterctl move` finds it.

## Fields

| Field | Type | Default | What it does |
|---|---|---|---|
| `spec.template.spec` | `Beskar7ClusterSpec` | required | Copied into each generated `Beskar7Cluster`. Usually `{}`. |
| `spec.template.metadata` | labels, annotations | none | Propagated onto each generated `Beskar7Cluster`. Other metadata is ignored. |

`Beskar7ClusterSpec` has two fields:

- `setNodeProviderID` is a per-class choice, so you can template it (see [Beskar7Cluster → Setting Node providerIDs](beskar7cluster.md#setting-node-providerids)).
- `controlPlaneEndpoint` should not be templated. Every cluster needs its own, and beskar7 does not discover one (see [Beskar7Cluster → Control-plane endpoint](beskar7cluster.md#control-plane-endpoint)). A templated value would give every cluster in the class the same one. Supply it per cluster instead: patch a `controlPlaneEndpoint` `ClusterClass` variable into the generated `Beskar7Cluster`, as [`examples/clusterclass.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/clusterclass.yaml) does, or set `Cluster.spec.controlPlaneEndpoint` on the topology `Cluster`.

So `spec: {}` or `spec: {setNodeProviderID: true}` is the normal content.

## Using it from a ClusterClass

Each release ships two ready ClusterClasses, for Kairos on k0s and k3s. See [Cluster templates → ClusterClass](cluster-templates.md#clusterclass). To write your own, read on.

[`examples/clusterclass.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/clusterclass.yaml) is a complete `ClusterClass` with the topology `Cluster` that uses it. The class references the template:

```yaml
apiVersion: cluster.x-k8s.io/v1beta2
kind: ClusterClass
spec:
  infrastructure:
    templateRef:
      apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
      kind: Beskar7ClusterTemplate
      name: beskar7-cluster-template
```

Each `Cluster` names the class:

```yaml
apiVersion: cluster.x-k8s.io/v1beta2
kind: Cluster
spec:
  topology:
    classRef:
      name: beskar7-cluster-class
    version: v1.34.8+k0s
```

## Versioning

You can edit a template in place. With an empty `spec` that changes nothing for existing clusters. If the spec ever carries real fields, version the template by name and point the class at the new one, as for [Beskar7MachineTemplate](beskar7machinetemplate.md#versioning).

## See also

- [Beskar7Cluster](beskar7cluster.md)
- [Beskar7MachineTemplate](beskar7machinetemplate.md), which a `ClusterClass` also needs for its `MachineDeployment` classes
- [Examples](https://github.com/beskar7/beskar7/tree/v0.16.0/examples)
