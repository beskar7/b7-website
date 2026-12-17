# PhysicalHostPool

A `PhysicalHostPool` lets a `Beskar7Machine` claim a `PhysicalHost` in another namespace. Hosts and their BMC Secrets stay in an admin namespace, and clusters elsewhere only name the pool. Without a pool, a machine claims hosts in its own namespace. Cluster-scoped, short name `php`.

Field types are in the [generated reference](reference/crd-reference.md#physicalhostpool). A full example is [`examples/physicalhost-pool.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/physicalhost-pool.yaml).

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHostPool
metadata:
  name: team-a-gpu
spec:
  hostNamespaces: [beskar7-hosts]
  namespaceSelector:
    matchLabels:
      tenant: team-a
```

```console
$ kubectl get php
NAME         MEMBERS   AVAILABLE   CLAIMED   AGE
team-a-gpu   2         1           1         3d
```

| Field | Meaning |
|---|---|
| `spec.hostNamespaces` | Required. 1 to 32 namespaces that hosts may be members from. |
| `spec.namespaceSelector` | Required. Selects the namespaces whose machines may claim. `{}` selects all. |
| `status.members` | Hosts with the pool label in `hostNamespaces`. |
| `status.available` | Members a new claim could take now. A host in two pools counts in both. |
| `status.claimed` | Hosts claimed through this pool. |
| `status.conditions` | `ClaimsValid`: `True` (`PoolClaimValid`) or `False` (`PoolGrantRevoked`, naming the hosts). |

The pool name is part of the host label key, so it is at most 63 characters.

## Turning it on

Pools are off by default. Start the manager with `--enable-host-pools`. Pools and namespaces are cluster-scoped, so you also need one ClusterRole, installed only when pools are on:

| Install | How |
|---|---|
| kustomize | Add the component [`config/host-pools`](https://github.com/beskar7/beskar7/tree/v0.16.0/config/host-pools) to your overlay. |
| Helm | `hostPools.enabled: true` |

```yaml
# kustomize install overlay
resources:
- ../../config/default
components:
- ../../config/host-pools
```

Without the flag, the manager does not watch pools. A machine with `poolRef` waits with `PoolNotAvailable`, and a claim in another namespace is never valid. A callback-only instance (`--controllers=none`) rejects the flag. Pool hosts must reach the callback server of a manager that runs the controllers.

### Namespace-scoped install

The manager sees only the namespaces it watches. For a pool it must watch both sides:

- every namespace in `hostNamespaces`
- every namespace whose machines claim through the pool

List them all in `--watch-namespaces` (Helm: `watchNamespaces`) and give each a watch Role. The chart does this. With kustomize, copy `watch-role.template.yaml` per namespace ([README](https://github.com/beskar7/beskar7/blob/v0.16.0/config/rbac/namespace-scoped/README.md)). If a host namespace is not watched, claims fail with `PhysicalHostAssociationFailed` naming it, and the pool's status is not updated.

## What a pool does not protect

A pool shares hardware between namespaces that trust each other. It is not a tenant boundary.

- The wipe on release (`cleaning.mode: Metadata`) leaves the data blocks, so a later claim can read an earlier tenant's disks.
- The claiming namespace chooses what boots and gets in-band access to the BMC. Firmware or BMC changes can survive a release.

Keep write access to every namespace in `hostNamespaces` admin-only. Whoever can create hosts and Secrets there controls the host side of every claim.

## The pieces

| Piece | Where | Written by |
|---|---|---|
| The pool | `PhysicalHostPool` | admin |
| A host is in pool `<name>` | label `pool.beskar7.infrastructure.cluster.x-k8s.io/<name>` on the `PhysicalHost`, any value | admin |
| A machine wants pool `<name>` | `Beskar7Machine.spec.poolRef` | cluster owner, usually through the template |
| The pool a claim went through | `PhysicalHost.spec.consumerPool` | controller, with `consumerRef` |

A host can carry several pool labels. A machine names one pool. `poolRef` cannot be added, changed or removed on a machine. A `Beskar7MachineTemplate` can change it, but its machines roll only when the template is rotated. An in-place edit reaches only new machines.

## Rules

**Membership.** A host is a member when it has the pool label and its namespace is in `hostNamespaces`. The label alone does nothing.

**Claim.** For a machine with `poolRef`:

- The pool must exist, not be deleting, and its `namespaceSelector` must match the machine's namespace. Otherwise `PhysicalHostAssociated=False` with `PoolNotAvailable`. The controller retries every minute and on any pool or namespace label change.
- Only `Available`, unclaimed members with `HostCleaned=True` are claimed, since the last claim may have come from another namespace. A member with `cleaning.mode: Metadata` that was never wiped is wiped once first. The machine's wait message says how many hosts were skipped.
- `hostSelector` and the failure domain still apply. Failure domains come from hosts in the cluster's own namespace. Pools add none.
- `hardwareRequirements.matchAt: Claim` matches a pool member only after an [onboarding run](physicalhost.md#onboarding). The claimant chooses a claim's inspector, so the wipe on release drops its report. Request a new run after each wipe, or steer pool claims with `hostSelector`.
- There is no fallback to the machine's own namespace or to other pools.
- Once a machine has a `providerID`, it never claims a second host. If its host is gone, it waits with `WaitingForPhysicalHost`.

**Claim validity.** A `consumerRef` in another namespace is valid only while all of these hold:

- The host is a member of the pool in `consumerPool`.
- That pool grants the consumer's namespace.
- The named machine proves the claim: its `poolRef` is `consumerPool`, and either its UID matches the claim or its `providerID` names this host.

The host side is written by whoever writes the host namespace, so the machine side is what stops a forged claim from reaching a machine's bootstrap data. The machine's UID is not secret, but a host-namespace writer learns it only through a claim that is already valid. The host's callback credentials are bound to the machine's namespace, name and UID.

The check runs on every request. An invalid claim is treated as no claim, so the host gets no bootstrap data. Changes apply once the informer cache catches up, usually within a second. Nothing blocks the pool label or `consumerPool` at admission, so this live check is the protection.

**Revoked grant.** If you remove the host's pool label, or change the pool or the namespace's labels so the pool no longer grants it, the claim becomes invalid. Nothing is released or powered off, and the node keeps running. Nothing new starts: the machine does not boot the host again, and the callback server refuses its bootstrap, network data and status callbacks. You see:

- `PoolClaimValid=False` (`PoolGrantRevoked`) on the machine. It is not part of `Ready`.
- `ClaimsValid=False` (`PoolGrantRevoked`) on the pool, naming the hosts.

Restore the grant, or delete the machine to release the host. A claim that was idle carries on where it stopped. A run in progress does not. The inspector retries a few times and stops, the run ends with its inspection or deployment timeout, and the machine fails. Delete it to get a new one.

A machine in another namespace never shows the host's `status.errorMessage`, because BMC errors can name the address or credentials Secret. It shows a generic message. The detail stays on the `PhysicalHost`.

**Hardware mismatch.** If the report does not meet `hardwareRequirements`, the machine fails terminally. A pool host is also released, forced off and wiped, so a wrong guess does not hold shared capacity.

**Release.** Deleting the machine clears `consumerRef` and `consumerPool` together. The host is cleaned and `Available` again. The machine finds its host even if its pool changed, its grant was revoked or pools were turned off. Release proves the claim the same way (UID or `providerID`).

**Deleting a pool** waits on a finalizer until no host in `hostNamespaces` is claimed through it. A `consumerPool` without a `consumerRef` does not count. A deleting pool takes no new claims, and existing claims stay valid. The pool honours `cluster.x-k8s.io/paused`.

A claim stores the pool name, not its UID. If you remove the finalizer by hand and create a pool with the same name, claims naming it become valid again, provided the host is a member, the new pool grants the namespace and the machine proves the claim.

## Who may claim: lock down namespace labels

`namespaceSelector` matches namespace labels. If a cluster owner can label their own namespace, they can match any pool's selector and claim its hosts. Keep that right from cluster owners:

- Do not grant `update` or `patch` on `namespaces` to them.
- Or use a policy engine that controls namespace labels, and select on labels only it may set.
- `kubernetes.io/metadata.name` is set by the API server and cannot change, so `matchExpressions` on it is a safe way to name exact namespaces.

beskar7 knows namespaces, not tenants. Any tenancy on top is up to your platform.

## clusterctl move

`clusterctl move` moves one namespace at a time. Moving the hosts' namespace takes every host with its bootstrap-token Secret and inspection ConfigMap. Moving a tenant namespace takes its `Cluster`, `Beskar7Cluster` and machines, not the pool hosts. The cluster-scoped `PhysicalHostPool` is never moved.

A moved machine's host keeps its `consumerRef`, which names the old UID. On the target, the machine has a new UID, but its `spec.providerID` (`b7://<host namespace>/<host>`) still names the host, and the machine adopts the claim by that. The source machine is deleted for the move, so its host is neither powered off nor released. Until the host arrives, the machine waits with `WaitingForPhysicalHost` and never claims a second host. The claim stays valid on the target only if the pool exists there and grants the tenant namespace. Otherwise it is a revoked grant.

Steps, in this order:

1. On the target, start the manager with `--enable-host-pools` and create the tenant namespaces with the labels the pools select. `clusterctl move` creates a missing namespace without labels, and then no pool grants it.
2. On the target, create the pools. Export them with `kubectl get php <name> -o yaml`, without `status`, `uid` and `resourceVersion`.
3. Label the BMC credentials Secrets with `clusterctl.cluster.x-k8s.io/move=""`, or create them on the target first ([PhysicalHost](physicalhost.md#moving-hosts-with-clusterctl)).
4. On the source, make sure every pool machine has a `providerID`. Wait for the ones still provisioning, or delete them. A machine moved without one cannot prove its claim, and it claims a second host. This lists the machines that have none:

   ```bash
   kubectl get beskar7machines -A -o jsonpath='{range .items[?(@.spec.poolRef)]}{.metadata.namespace}/{.metadata.name}{"\t"}{.spec.providerID}{"\n"}{end}' | awk -F'\t' '$2 == ""'
   ```

5. Pause every `Cluster` that holds a claim on any host in the host namespace (`spec.paused: true`). Then run the check in step 4 again. If a pool machine appeared, unpause its `Cluster` and go back to step 4.
6. `clusterctl move -n <host namespace>`. It takes every host in the namespace, not just pool members.
7. `clusterctl move -n <tenant namespace>` for every namespace with a claim on a moved host. A host can be on only one management cluster, so every tenant that claims from it moves with it.
8. Check that every `Cluster` you paused runs on the target, and unpause any that does not.

After step 8, every moved machine finds its host by `providerID`, and `PoolClaimValid` and `ClaimsValid` are `True`. The source pools have no claims left and can be deleted.

If you move only a tenant namespace, its machines wait with `WaitingForPhysicalHost` on the target. On the source, the hosts stay claimed by machines that no longer exist, so they are not `Available` and the pool cannot be deleted. Move the host namespace too, or move the tenant back.
