# Security Configuration

The settings you apply, each with a minimal example. For what each control does, see [Security](index.md).

## BMC TLS

By default the manager verifies the BMC certificate against the system roots:

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHost
metadata:
  name: server-01
  namespace: default
spec:
  redfishConnection:
    address: "https://bmc.example.com"
    credentialsSecretRef: "bmc-credentials"
```

### Custom CA bundle

If the BMC certificate chains to an internal CA, put the CA in a Secret in the host's namespace. The key is `ca.crt`, or `tls.crt` if `ca.crt` is absent.

```bash
kubectl create secret generic bmc-ca-bundle -n default --from-file=ca.crt=./bmc-ca.pem
```

Reference it from the host:

```yaml
spec:
  redfishConnection:
    address: "https://bmc.internal.example.com"
    credentialsSecretRef: "bmc-credentials"
    caBundleSecretRef: bmc-ca-bundle
```

Then name the same CA Secret on the credentials Secret. The CA decides who can answer as the BMC, so whoever writes the credentials Secret picks it, not whoever writes the host. Without this annotation the credentials are not sent (`CredentialsNotAuthorized`).

```bash
kubectl annotate secret bmc-credentials -n default \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret=bmc-ca-bundle
```

Rotating the CA Secret takes effect on the next reconcile (5 minutes by default). If the Secret is missing or both keys are empty, the host reports `RedfishConnectionReady=False (CABundleFetchFailed)`.

### Skipping verification (development only)

```yaml
spec:
  redfishConnection:
    insecureSkipVerify: true
```

The credentials Secret also needs `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"`, as does any `http://` address. Setting `insecureSkipVerify: true` together with `caBundleSecretRef` is refused (`InsecureCABundleConflict`).

## BMC credentials

The Secret needs `username`, `password` and the `bmc-addresses` annotation:

```bash
kubectl create secret generic bmc-credentials -n default \
  --from-literal=username=admin \
  --from-literal=password="$(openssl rand -base64 32)"
kubectl annotate secret bmc-credentials -n default \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses="10.20.0.0/24, *.bmc.example.com"
```

To rotate, update the Secret. The reconciler picks it up. beskar7 sets no password policy.

### Where the credentials may go

Anyone who can patch a `PhysicalHost` chooses its `redfishConnection.address` and can name any Secret in the namespace. To stop them from sending another host's password to an address they control, the Secret says where its credentials may go.

| Annotation (prefix `beskar7.infrastructure.cluster.x-k8s.io/`) | Meaning |
|---|---|
| `bmc-addresses` | Required. The addresses the credentials may be sent to, separated by commas or whitespace. |
| `bmc-insecure-transport: "true"` | Also required for `http://` addresses and `insecureSkipVerify: true`. |
| `bmc-ca-secret` | The CA Secret a host with `caBundleSecretRef` must name. |

`bmc-addresses` takes IP addresses, CIDRs (matched against IP addresses only), hostnames (exact, case-insensitive) and `*.suffix` wildcards. Wildcards match one or more labels under the suffix, never the suffix itself. CIDRs wider than /8 (IPv4) or /32 (IPv6) are rejected, and so are wildcards over a public suffix such as `*.com` or `*.lab`. One malformed entry makes the whole annotation authorise nothing.

Both controllers check this before they build a Redfish client. If the Secret does not authorise the address, nothing is sent and the host reports `RedfishConnectionReady=False (CredentialsNotAuthorized)`. The message names the annotation and the host to add. See [PhysicalHost → Binding the credentials to their BMC](../physicalhost.md#binding-the-credentials-to-their-bmc) for the matching rules.

Rules of thumb:

- List only the addresses your BMCs really have. Copying every host's current address in would also authorise a host someone has already re-pointed.
- Prefer IP addresses and CIDRs. Otherwise use fully-qualified names under a domain you control. Never wildcard a service that maps names to arbitrary IPs, such as nip.io.
- Limit who can patch `PhysicalHost` objects. `spec.inspection.imageURL` picks the inspector an unclaimed host boots, and that inspector writes the hardware report. Claimants use `Beskar7Machine` and need no write access to hosts.

**Name resolution.** The manager resolves a BMC hostname as an absolute DNS name, without the pod's search path. `bmc1.lab` is looked up as `bmc1.lab.`, never as `bmc1.lab.<namespace>.svc.cluster.local`. An in-cluster BMC, such as an emulator behind a Service, must therefore be fully qualified in both `address` and `bmc-addresses`:

```yaml
address: "https://mock-redfish.my-namespace.svc.cluster.local"
```

A short in-cluster name fails its lookup with `BMCUnreachable`.

**Origin pinning.** Credentials go only to the scheme, host and port of `address`. The client refuses a redirect or a response link to anything else, including `https://` to `http://` on the same host. The call then fails with `RedfishConnectionFailed` or `RedfishQueryFailed` and a message naming the refused origin. The address may not carry userinfo, a query or a fragment.

### Reaching BMCs through a proxy

The manager connects to BMCs directly and ignores `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` for them. If it can reach BMCs only through a proxy, set `--bmc-proxy`:

```bash
helm upgrade beskar7 beskar7/beskar7 -n capb7-system --reset-then-reuse-values \
  --set bmcProxy=http://proxy.example.com:3128
```

For a manifest install, add `--bmc-proxy=http://proxy.example.com:3128` to the manager's `args`.

The value is `http://[user:password@]host[:port]` or the same with `https://`. When set, every BMC connection uses it, with no `NO_PROXY` exceptions. A bad value is a startup error. A callback-only instance (`--controllers=none`) rejects the flag.

What changes:

- The checks on `bmc-addresses` and on the BMC's origin still apply.
- The proxy resolves the BMC's name, so the absolute-name rule above does not apply. Use IP addresses where you can. A proxy that cannot see your cluster DNS cannot reach an in-cluster BMC.
- `https://` BMCs are tunnelled with `CONNECT`. TLS and the credentials run end to end.
- Credentials for an `http://` BMC cross the proxy in clear. Do not use a proxy you do not trust for those.
- An `https://` proxy is verified against the system roots only. `insecureSkipVerify` and `caBundleSecretRef` do not apply to it.
- `user:password@` is visible to anyone who can read the manager's Deployment. The manager logs only the proxy's scheme and host. Prefer a proxy that admits the manager by network address.

## Callback bearer tokens

Nothing to configure. The `Beskar7Machine` controller mints a token per host, stores it in `<host>-bootstrap-token`, and `/boot` puts it on the kernel command line as `beskar7.token=<plaintext>`. See [iPXE setup](../ipxe-setup.md). The token's lifetime and checks are in [Security](index.md#callback-tokens).

The plaintext is never logged.

## Manager flags

Flags that affect security (`cmd/manager/main.go`):

| Flag | Default | Purpose |
|---|---|---|
| `--metrics-bind-address` | `:8443` | Metrics endpoint. |
| `--secure-metrics` | `true` | Require a TokenReview-validated bearer and the `capb7-metrics-reader` role. Set `false` only for local development. |
| `--bootstrap-url-base` | `https://capb7-controller-manager.capb7-system.svc:8082` | Base URL written to `PhysicalHost.status.bootstrap.url`. Set it when hosts reach the callback server through another address (Helm: `bootstrap.urlBase`). |
| `--inspection-port` | `8082` | Callback HTTPS port. |
| `--inspection-cert-dir` | `/tmp/k8s-webhook-server/serving-certs` | Directory with `tls.crt` and `tls.key` for the callback endpoint. |
| `--enable-webhook` | `false` | Run the `Beskar7Cluster` webhook. The chart sets it while `webhook.enabled` is true (the default). |
| `--watch-namespaces` / `--namespace` | empty (all) | Limit the cache to these namespaces. Pair with per-namespace RBAC ([RBAC hardening](rbac-hardening.md)). The two flags are mutually exclusive. |
| `--trusted-proxies` | empty | CIDRs or IPs whose `X-Forwarded-For` the `/boot` rate limiter believes (Helm: `callback.trustedProxies`). |
| `--controllers` | `all` | `none` runs a callback-only instance: no reconcilers, no webhook, no leader election. |
| `--bmc-proxy` | empty (direct) | The proxy every BMC connection uses. See [above](#reaching-bmcs-through-a-proxy). |
| `--enable-node-provider-id` | `false` | Let the manager set `Node.spec.providerID` on opted-in workload clusters. Read [Setting `Node.spec.providerID`](index.md#setting-nodespecproviderid-on-workload-clusters) first. |
| `--enable-host-pools` | `false` | Let a `Beskar7Machine` with `spec.poolRef` claim a host in another namespace. Needs the host pool ClusterRole (Helm: `hostPools.enabled`). See [PhysicalHostPool](../physicalhostpool.md). |
| `--onboarding-timeout` | `10m` | How long an [onboarding run](../physicalhost.md#onboarding) may take before the host is forced off (Helm: `onboarding.timeout`). |
| `--webhook-port` | `9443` | Webhook port. |
| `--webhook-cert-dir` | `/tmp/k8s-webhook-server/serving-certs` | Webhook certificate directory. |

## NetworkPolicy

The policy is off by default. Turn it on:

=== "Helm"

    ```yaml
    networkPolicy:
      enabled: true
    ```

=== "kustomize"

    ```yaml
    resources:
    - ../../config/default
    components:
    - ../../config/network-policy
    ```

=== "clusterctl"

    ```bash
    kubectl apply -f https://raw.githubusercontent.com/beskar7/beskar7/<tag>/config/network-policy/manager_network_policy.yaml
    ```

    Use the tag you installed. With `--target-namespace <ns>`, pipe the file through `sed 's/namespace: capb7-system/namespace: <ns>/'`. clusterctl does not manage this file, so re-apply it from the new tag on each upgrade.

The policy allows ingress from any source on `:8443` (metrics, still gated by `capb7-metrics-reader`), `:9443`, `:8081` and `:8082`. Booting hosts can't be allow-listed by address, so the token and boot nonce are the access control on `:8082`.

Egress is open to DNS, the API server (TCP 443 and 6443) and TCP 80, 8000 and 8443 anywhere. The manager needs that because BMCs are at arbitrary IPs. It also covers a checksum server for `targetImageDigestURL` on port 443. With `nodeProviderID.enabled`, the chart adds the ports in `nodeProviderID.apiServerPorts` (default none).

Policies add up. A second policy next to the built-in one can only open more. To narrow egress to your BMC subnet, turn the built-in policy off and apply a full policy of your own. [`examples/security/production.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/security/production.yaml) has one. Its egress:

```yaml
egress:
  - ports:                      # DNS
      - {protocol: UDP, port: 53}
      - {protocol: TCP, port: 53}
  - to:                         # API server endpoints only
      - ipBlock: {cidr: 192.0.2.10/32}
    ports:
      - {protocol: TCP, port: 443}
      - {protocol: TCP, port: 6443}
  - to:                         # BMC subnet only
      - ipBlock: {cidr: 10.100.0.0/16}
    ports:
      - {protocol: TCP, port: 443}
      - {protocol: TCP, port: 5000}
```

- Use an `ipBlock` for the API server rule. Redfish also runs on 443, so an open 443 rule would reach any BMC.
- Use the API server's endpoint addresses, one `/32` each: `kubectl get endpointslice -n default -l kubernetes.io/service-name=kubernetes`. Some CNIs (Cilium, Calico) check egress after the Service IP is rewritten.
- Keep the ingress rules for `:9443`, `:8443`, `:8081` and `:8082`. A policy that lists `Ingress` and omits a port blocks it.
- Add egress rules for anything outside the BMC subnet: a `--bmc-proxy`, a checksum server, workload API servers (with `--enable-node-provider-id`), or Redfish on port 5000 (some Supermicro boards).

## Pod security

The Deployment sets `runAsNonRoot`, UID and GID 65532, `fsGroup: 65532`, `readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`, drops all capabilities and uses `RuntimeDefault` seccomp. In the chart these are the `podSecurityContext` and `securityContext` values. Keep `fsGroup` and `runAsGroup` set, or the manager can't read its serving certificate. With kustomize, patch the Deployment.

## Auditing

beskar7 ships no scanning or compliance job. Use the kube-apiserver audit log, an image scanner (OSV-Scanner, Trivy, Grype) on the manager image, and a Pod Security Admission profile (`baseline` or `restricted`) on `capb7-system`.

## See also

- [Security](index.md)
- [RBAC hardening](rbac-hardening.md)
- [Security troubleshooting](troubleshooting.md)
