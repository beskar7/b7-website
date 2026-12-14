# RBAC Hardening

What the manager needs, and how to narrow it from cluster-wide to named namespaces. The roles are generated from kubebuilder markers: `config/rbac/role.yaml` for kustomize, `charts/beskar7/templates/rbac.yaml` for Helm.

## Two topologies

| Topology | When | What you get |
|---|---|---|
| Cluster-wide (default) | `watchNamespaces` empty | One `ClusterRole` and `ClusterRoleBinding`. |
| Namespace-scoped | `watchNamespaces` set | A `Role` and `RoleBinding` for leader election in the operator's namespace, plus a `Role` and `RoleBinding` in each watched namespace. Nothing cluster-scoped for the manager. |

Use the namespace-scoped topology when the manager runs next to other teams' workloads. It removes cluster-wide read and write on Secrets and ConfigMaps from the manager's ServiceAccount. In a single-tenant cluster the default is fine.

## The cluster-wide role

`capb7-manager-role`:

```yaml
rules:
- apiGroups: [""]
  resources: ["configmaps", "secrets"]
  verbs: ["create", "delete", "get", "list", "patch", "update", "watch"]
- apiGroups: ["", "events.k8s.io"]
  resources: ["events"]
  verbs: ["create", "patch"]
- apiGroups: ["cluster.x-k8s.io"]
  resources: ["clusters"]
  verbs: ["get", "list", "patch", "watch"]
- apiGroups: ["cluster.x-k8s.io"]
  resources: ["clusters/status", "machines", "machines/status"]
  verbs: ["get", "list", "watch"]
- apiGroups: ["coordination.k8s.io"]
  resources: ["leases"]
  verbs: ["create", "delete", "get", "list", "patch", "update", "watch"]
- apiGroups: ["infrastructure.cluster.x-k8s.io"]
  resources: ["beskar7clusters", "beskar7machines", "physicalhosts"]
  verbs: ["create", "delete", "get", "list", "patch", "update", "watch"]
- apiGroups: ["infrastructure.cluster.x-k8s.io"]
  resources: ["beskar7clusters/finalizers", "beskar7machines/finalizers", "physicalhosts/finalizers"]
  verbs: ["update"]
- apiGroups: ["infrastructure.cluster.x-k8s.io"]
  resources: ["beskar7clusters/status", "beskar7machines/status", "physicalhosts/status"]
  verbs: ["get", "patch", "update"]
- apiGroups: ["infrastructure.cluster.x-k8s.io"]
  resources: ["beskar7machinetemplates"]
  verbs: ["get", "list", "watch"]
```

The chart's role is the same apart from name templating.

Why each rule is there:

| Rule | Reason |
|---|---|
| Secrets | `get` for BMC credentials, bootstrap data and CA bundles, always by name. `create`, `update`, `patch`, `delete` for the per-host `<host>-bootstrap-token` Secret. `list` and `watch` because the `PhysicalHost` reconciler watches Secrets to see credential rotation. |
| ConfigMaps | The inspection handler stores each report in a per-host ConfigMap. The cached client needs `list` and `watch`. |
| `clusters` `patch` | Only for the `set-node-provider-id` annotation the `Beskar7Cluster` controller mirrors from `spec.setNodeProviderID`. |
| `machines`, `clusters/status` | Read-only, to find a machine's owner and the control-plane endpoint. |
| `leases` | Leader election. |
| `beskar7machinetemplates` | Read-only. There is no template controller. |

Not granted: wildcards, `impersonate`, write access to `cluster.x-k8s.io` beyond that one patch, and anything on nodes, pods, services or RBAC objects.

With `hostPools.enabled`, the chart adds one more ClusterRole that reads `PhysicalHostPool`s and namespaces cluster-wide. It stays when the manager's own roles are namespaced. The metrics ClusterRoles (`capb7-metrics-auth-role`, `capb7-metrics-reader`) also stay cluster-scoped. They grant nothing on beskar7 objects.

## Namespace-scoped topology

Set the same list in `--watch-namespaces`, or the cache tries to watch namespaces it has no access to and the manager fails at startup. For one namespace, `--namespace=<ns>` is equivalent. The two flags are mutually exclusive.

=== "Helm"

    ```yaml
    watchNamespaces:
      - default
      - tenant-a
      - tenant-b
    ```

    The chart renders the roles and adds `--watch-namespaces=default,tenant-a,tenant-b` to the Deployment. `helm upgrade` is enough.

=== "kustomize"

    Kustomize has no loop, so the watch `Role` is a template you copy once per namespace.

    1. Copy [`config/rbac/namespace-scoped/watch-role.template.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/config/rbac/namespace-scoped/watch-role.template.yaml) to `watch-role.<namespace>.yaml`. Set both `namespace:` fields. Add the file to `resources:` in `config/rbac/namespace-scoped/kustomization.yaml`.
    2. Check where everything landed. Each watch `Role` and `RoleBinding` must be in its own namespace, the leader-election pair in `capb7-system`, and every subject the `capb7-manager` ServiceAccount in `capb7-system`.

        ```bash
        kustomize build config/rbac/namespace-scoped
        ```

    3. Install through an overlay of your own. Put it outside `config/overlays/`, for example `deploy/namespace-scoped/kustomization.yaml`. It deletes the cluster-wide `ClusterRole` and `ClusterRoleBinding` from `config/default` and adds the flag:

        ```yaml
        resources:
        - ../../config/default
        - ../../config/rbac/namespace-scoped
        patches:
        - target:
            group: rbac.authorization.k8s.io
            kind: ClusterRole
            name: capb7-manager-role
          patch: |-
            $patch: delete
            apiVersion: rbac.authorization.k8s.io/v1
            kind: ClusterRole
            metadata:
              name: capb7-manager-role
        - target:
            group: rbac.authorization.k8s.io
            kind: ClusterRoleBinding
            name: capb7-manager-rolebinding
          patch: |-
            $patch: delete
            apiVersion: rbac.authorization.k8s.io/v1
            kind: ClusterRoleBinding
            metadata:
              name: capb7-manager-rolebinding
        - target:
            kind: Deployment
            name: capb7-controller-manager
          patch: |-
            - op: add
              path: /spec/template/spec/containers/0/args/-
              value: --watch-namespaces=default,tenant-a,tenant-b
        ```

        ```bash
        kustomize build deploy/namespace-scoped | kubectl apply -f -
        ```

    Do not set `namespace:` in this overlay or in the namespace-scoped `kustomization.yaml`. It would move every watch `Role` into one namespace. See `config/rbac/namespace-scoped/README.md` in the repository.

### Migrating from cluster-wide

1. Apply the namespace-scoped RBAC next to the existing ClusterRole. The ServiceAccount is bound by both, so nothing is lost.
2. Set `--watch-namespaces=<csv>` on the Deployment. beskar7 objects outside those namespaces stop being reconciled.
3. Check reconciles still work in the watched namespaces. The manager logs `Scoping informers to namespaces`.
4. Delete `capb7-manager-role` and `capb7-manager-rolebinding`.

No restart is needed between steps 2 and 4.

## Verification

Cluster-wide topology:

```bash
kubectl get clusterrole -l app.kubernetes.io/name=beskar7 -o yaml          # Helm
kubectl get clusterrole capb7-manager-role -o yaml                         # kustomize
kubectl get clusterrolebinding capb7-manager-rolebinding -o yaml           # kustomize
```

Namespace-scoped topology. Only the metrics ClusterRoles (and the host pool one, if enabled) should show up:

```bash
kubectl get clusterrole -l app.kubernetes.io/name=beskar7
kubectl -n capb7-system get role,rolebinding
for ns in default tenant-a tenant-b; do kubectl -n "$ns" get role,rolebinding; done
```

Check that no role bound to the manager's ServiceAccount has a wildcard or `impersonate`. The command should print nothing:

```bash
kubectl get clusterrole,role,clusterrolebinding,rolebinding -A -o json | jq -r '
  .items as $all
  | [$all[] | select(.kind | endswith("Binding"))
            | select(any(.subjects[]?; .kind == "ServiceAccount" and .name == "capb7-manager"))
            | {kind: .roleRef.kind, name: .roleRef.name, ns: (.metadata.namespace // "")}] as $bound
  | $all[] | select(.kind == "Role" or .kind == "ClusterRole")
  | . as $r | select(any($bound[]; .kind == $r.kind and .name == $r.metadata.name and .ns == ($r.metadata.namespace // "")))
  | select(any(.rules[]?; any(.apiGroups[]?, .resources[]?, .verbs[]?; . == "*" or . == "impersonate")))
  | "\(.kind) \(.metadata.namespace // "-")/\(.metadata.name)"'
```

Test what the ServiceAccount can do:

```bash
kubectl auth can-i list secrets -n tenant-a \
  --as=system:serviceaccount:capb7-system:capb7-manager        # yes
kubectl auth can-i list secrets -n some-other-namespace \
  --as=system:serviceaccount:capb7-system:capb7-manager        # no, in the namespace-scoped topology
```

## Changing the rules

There is no value or flag to widen the role. Edit `charts/beskar7/templates/rbac.yaml` or `config/rbac/role.yaml` (or `config/rbac/namespace-scoped/*.yaml`) and re-apply. Do not add `*` rules.

## See also

- [Security](index.md)
- [Configuration](configuration.md)
- [Security troubleshooting](troubleshooting.md)
- [Helm chart README](https://github.com/beskar7/beskar7/blob/v0.15.1/charts/beskar7/README.md)
