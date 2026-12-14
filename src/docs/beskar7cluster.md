# Beskar7Cluster

`Beskar7Cluster` is the Cluster API infrastructure cluster. It reports the control-plane endpoint and the failure domains, and it tells Cluster API when the infrastructure is ready. It has no hardware of its own.

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: Beskar7Cluster
metadata:
  name: production-cluster
  namespace: default
  labels:
    cluster.x-k8s.io/cluster-name: production-cluster
spec:
  controlPlaneEndpoint:
    host: "10.0.1.10"
    port: 6443
```

It belongs to a CAPI `Cluster` that points at it:

```yaml
apiVersion: cluster.x-k8s.io/v1beta2
kind: Cluster
metadata:
  name: production-cluster
  namespace: default
spec:
  clusterNetwork:
    pods:
      cidrBlocks: ["10.244.0.0/16"]
    services:
      cidrBlocks: ["10.96.0.0/12"]
  infrastructureRef:
    apiGroup: infrastructure.cluster.x-k8s.io
    kind: Beskar7Cluster
    name: production-cluster
  controlPlaneRef:
    apiGroup: controlplane.cluster.x-k8s.io
    kind: KubeadmControlPlane
    name: production-cluster-control-plane
```

Namespaced, category `cluster-api`. `clusterctl move` moves it through its owner reference to the `Cluster` (see [Installation](installation.md#clusterctl-move)). `kubectl get beskar7cluster` shows `Cluster`, `Ready`, `Endpoint` and `Age`. The full field reference is in the [API Reference](api-reference.md#beskar7cluster).

## Fields

| Field | Type | Default | What it does |
|---|---|---|---|
| `spec.controlPlaneEndpoint.host` | string | none | Control-plane IP or DNS name. |
| `spec.controlPlaneEndpoint.port` | int | `6443` when `host` is set | Control-plane port. The defaulting webhook sets it. |
| `spec.setNodeProviderID` | bool | `false` | Let the manager set `Node.spec.providerID` on the workload cluster. See [below](#setting-node-providerids). |

## Control-plane endpoint

beskar7 does not discover an endpoint. It copies one to `status.controlPlaneEndpoint`, in this order:

1. `Cluster.spec.controlPlaneEndpoint`, if host and port are both set. A `ClusterClass` topology or a direct edit produces this.
2. Otherwise this resource's own `spec.controlPlaneEndpoint`, if host and port are both set.
3. Otherwise none. A host without a port does not count.

The controller never writes either `spec`. Once an endpoint is set, it sets `status.ready=true` and `status.initialization.provisioned=true` together. Cluster API needs the second field to generate bootstrap data, so without it machines stall.

With no endpoint anywhere, `ControlPlaneEndpointReady` is `False` with reason `ControlPlaneEndpointNotSet`, and the message says what to set. There is no timer. The controller watches `Cluster`, so setting the endpoint on either object wakes it at once.

## Using it from a ClusterClass

The generated `Beskar7Cluster` comes from a [`Beskar7ClusterTemplate`](beskar7clustertemplate.md), whose `spec` is normally `{}`. So the endpoint has to come from somewhere per cluster. [`examples/clusterclass.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/clusterclass.yaml) uses a required `controlPlaneEndpoint` class variable, patched into the generated `Beskar7Cluster` and set per cluster under `spec.topology.variables`. Or set `Cluster.spec.controlPlaneEndpoint` on the topology `Cluster`. beskar7 prefers that value when both exist.

## Failure domains

The controller lists the `PhysicalHost` objects in the namespace and publishes the distinct values of their `topology.kubernetes.io/zone` label as `status.failureDomains`.

```yaml
metadata:
  labels:
    topology.kubernetes.io/zone: rack-1
```

CAPI spreads machines across these by setting `Machine.spec.failureDomain`. A machine with a failure domain then claims only a host with that zone label (see [Beskar7Machine → Steering the claim](beskar7machine.md#steering-the-claim-hostselector-and-failure-domains)). A machine without one may claim any host. Label every host in a zoned inventory, because an unlabelled host is never a candidate for a machine that has a domain.

## Setting Node providerIDs

`spec.setNodeProviderID: true` lets the manager set an empty `Node.spec.providerID` on the workload cluster, using the cluster's admin kubeconfig (see [Beskar7Machine → ProviderID & Node association](beskar7machine.md#providerid-node-association)). It takes effect only when the manager runs with `--enable-node-provider-id` (Helm: `nodeProviderID.enabled`). Both are off by default.

The controller mirrors the switch onto the owner `Cluster` as the annotation `beskar7.infrastructure.cluster.x-k8s.io/set-node-provider-id: "true"`, and removes it when the switch is off. This is its only write to the `Cluster`. The annotation only wakes Cluster API's ClusterCache, so a change reaches a running manager without a restart. The cache connects only when the `Beskar7Cluster` named by the `Cluster`'s `infrastructureRef` has the switch on. An annotation set by hand connects nothing.

## Conditions

All conditions are standard `metav1.Condition` entries, and a `True` condition also has a reason. `Ready` is a summary of `ControlPlaneEndpointReady`. Cluster API mirrors it into the `Cluster`'s `InfrastructureReady` condition (see [API Reference → Conditions and the CAPI mirror](api-reference.md#conditions-and-the-capi-mirror)).

| Type | Meaning | True reason | False reason |
|---|---|---|---|
| `Ready` | Summary of `ControlPlaneEndpointReady`. | Derived. | Derived. |
| `ControlPlaneEndpointReady` | The endpoint is set. | `ControlPlaneEndpointSet` | `ControlPlaneEndpointNotSet` |
| `Paused` | See [Paused](#paused). | `Paused` | `NotPaused` |

## Paused

Reconciling stops when `Cluster.spec.paused` is true (`clusterctl move` sets it) or the `cluster.x-k8s.io/paused` annotation is on this `Beskar7Cluster`. An annotation on the `Cluster` object is not checked. See [Upgrading](upgrading.md).

## Webhook

`Beskar7Cluster` is the only beskar7 resource with webhooks.

- **Validating:** once `controlPlaneEndpoint` has a host or a port, it requires both. The host must be an IP address or a DNS subdomain, and the port 1 to 65535.
- **Defaulting:** if `host` is set and `port` is `0`, the port becomes `6443`.

The webhook uses `failurePolicy: Fail`, so creating or updating a `Beskar7Cluster` is rejected while the webhook service is unhealthy.

## See also

- [API Reference: Beskar7Cluster](api-reference.md#beskar7cluster)
- [Beskar7ClusterTemplate](beskar7clustertemplate.md)
- [Beskar7Machine](beskar7machine.md)
- [Architecture](architecture.md)
- [Examples](https://github.com/beskar7/beskar7/tree/v0.15.1/examples)
