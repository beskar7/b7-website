# Security

What beskar7 v0.17.0 protects and how. The table gives each control in one line. The sections below it cover the four that need a decision from you.

Setup is in [Configuration](configuration.md), roles in [RBAC hardening](rbac-hardening.md), failures in [Troubleshooting](troubleshooting.md).

## What the controls cover

- Someone who can patch `PhysicalHost` objects but cannot read Secrets.
- A host on the provisioning network calling the manager's callback port.
- Tenants who must not read each other's BMC credentials or bootstrap data.
- Users who can create `Beskar7Machine` objects and so choose a `targetImageDigestURL`.

Out of scope: kernel exploits in the inspection image, BMC firmware bugs, attacks on where you host your iPXE image, and data left on a released host's disks, which `Metadata` cleaning does not remove ([SECURITY.md](https://github.com/beskar7/beskar7/blob/v0.17.0/SECURITY.md#known-limitations-by-design-not-vulnerabilities)).

## Controls

| Control | What it does |
|---|---|
| BMC TLS | Verifies the BMC certificate against the system roots or a `caBundleSecretRef` CA. `insecureSkipVerify: true` together with `caBundleSecretRef` is refused (`InsecureCABundleConflict`). The credentials Secret must name the CA Secret in its `bmc-ca-secret` annotation. |
| BMC credentials | The credentials Secret lists the addresses it may be sent to in `bmc-addresses`. Anything else gets nothing (`CredentialsNotAuthorized`). The client refuses redirects and links to another scheme, host or port. Neither passwords nor their presence are logged. |
| Callback bearer tokens | Seven routes on `:8082` need the host's per-host token. `/boot` uses a boot nonce and a rate limit. `/healthz` is open. Every failure is an opaque `401`. |
| Signed annotations | Annotations written by callbacks and controllers carry an HMAC keyed by the host's token. |
| Body cap | Inspection reports over 1 MiB get `413`. |
| RBAC scope | Cluster-wide by default. `watchNamespaces` switches to a `Role` per namespace. See [RBAC hardening](rbac-hardening.md). |
| Pod security | Non-root (65532), read-only root filesystem, no privilege escalation, all capabilities dropped, `RuntimeDefault` seccomp. |
| NetworkPolicy | Optional, off by default. See [NetworkPolicy](configuration.md#networkpolicy). |
| Container image | Multi-stage, `CGO_ENABLED=0`, distroless `nonroot` base, pinned by digest. |
| Metrics | `/metrics` on `:8443` over HTTPS. The kube-apiserver authenticates each scrape, and the caller needs `capb7-metrics-reader`. `--secure-metrics=false` turns this off for development. |
| `targetImageDigestURL` | Opt-in. Moves the image trust anchor to a checksum file. [Details](#image-digest-from-a-checksum-url-targetimagedigesturl). |
| HTTP/1.1 only | The callback, webhook and metrics servers never speak HTTP/2. [Details](#http11-only-on-the-callback-webhook-and-metrics-servers). |
| Node `providerID` | Opt-in. The only feature that connects the manager to workload clusters. [Details](#setting-nodespecproviderid-on-workload-clusters). |

### Callback tokens

The token is 32 random bytes, kept in the host's `<host>-bootstrap-token` Secret. The manager accepts it only while the host is claimed, the token was minted for the claiming `Beskar7Machine`, and its expiry has not passed. The lifetime is 60 minutes, plus any `--inspection-timeout` beyond the 10-minute default. It drops to 5 minutes once the host is `Ready` or its machine has failed, so the inspector can still retry `/provisioned` and `/provision-failed`. A cut token opens only those two routes: the inspection report, `/bootstrap` and `/network-data` refuse it, so a finished run can no longer read the bootstrap data. The two cleaning reports use a separate 30-minute token from the same Secret.

`PhysicalHost.status.bootstrap` only mirrors the Secret. It is never checked, so patching a host cannot mint a credential.

### Annotations written by callbacks and controllers are bound to the per-host token

Callbacks do not write `PhysicalHost.status`. They leave annotations on the host, and the `PhysicalHost` reconciler turns those into state:

- `inspection-result-ref`, `provisioned-request` and `provision-failed-request`, left by the callbacks.
- `inspection-request`, left by the `Beskar7Machine` controller.

Anyone who can patch a `PhysicalHost` could write the same annotations. They could push a host to `Ready`, inject a hardware report or fail a run, with no inspector involved.

So each annotation has a sibling `<annotation>-binding`: an HMAC-SHA256 keyed by the host's token. It covers the annotation's key and value, the host's namespace, name and UID, the claiming machine's UID, the current boot nonce and, for a report, the hash of the stored `report.json`. The reconciler recomputes it from the Secret, read live from the API server. A missing, wrong or stale binding means the annotation is removed and ignored.

To forge one you need the host's token Secret, which is the same access that reads its bootstrap data. Token expiry is not checked at this point, because the writer held a valid token when it wrote.

The controllers and any callback-only instance must run the same version. A callback written by an older version has no binding, so upgrade while no host is `Inspecting` or `Deploying`.

### Image digest from a checksum URL (`targetImageDigestURL`)

`spec.targetImageDigest` is the only integrity check on the OS image, which may be served over plain HTTP. `spec.targetImageDigestURL` reads the digest from a `sha256sum`-style file instead. Read the trade-offs before you use it.

- **The trust anchor moves.** With a pasted digest it is the manifest you reviewed. With a URL it is whatever the file says when the manager reads it. Whoever can write that file, or intercept the connection to it, chooses the image.
- **Use a versioned file that never changes.** The file is read once per machine. If it changes, machines of one `MachineDeployment` get different images.
- **The digest is pinned.** The manager resolves it before claiming a host and stores it in `status.targetImageDigest`. Later changes to the file or URL do not move it.
- **The fetch has limits.** HTTPS only, verified against the system roots, TLS 1.2 or later, no credentials in the URL, a `200` answer, 10 seconds, at most 64 KiB, at most 3 redirects to the same scheme, host and port. The environment proxy (`HTTPS_PROXY`) applies. Failures retry after 30 seconds, then 1, 2, 4 and every 5 minutes.
- **Nothing the server sends is shown.** Conditions and logs name the URL's host and a fixed reason such as `HTTP 404`. They never include a body, header or digest text.
- **It does not block private addresses.** The checksum server is usually on the provisioning network. Anyone who can create a `Beskar7Machine` can make the manager open an HTTPS connection to any address it can reach, and can see from the condition whether it worked. They never see a body. If that matters, narrow the manager's egress ([NetworkPolicy](configuration.md#networkpolicy)).

### HTTP/1.1 only on the callback, webhook and metrics servers

The callback (`:8082`), webhook (`:9443`) and metrics (`:8443`) servers advertise only `http/1.1` in TLS ALPN. There is no flag to enable HTTP/2. The callback port is reachable from the provisioning network, and the protocol is negotiated before the bearer check, so an HTTP/2 bug there would need no credential.

The inspector, iPXE, the kube-apiserver and Prometheus all work over HTTP/1.1. A client that offers only `h2` is refused at the handshake.

### Setting `Node.spec.providerID` on workload clusters

This is the only feature that makes the manager connect to a workload cluster. It needs two switches, both off by default:

1. You: the manager flag `--enable-node-provider-id` (Helm: `nodeProviderID.enabled`). Without it the manager never reads a `<cluster>-kubeconfig` Secret.
2. The tenant: `Beskar7Cluster.spec.setNodeProviderID: true`.

If you turn it on, anyone who can create a `Cluster`, a `Beskar7Cluster` and a `<cluster>-kubeconfig` Secret in a watched namespace chooses a server the manager connects to. That server is reached from the manager's network position, which sees the BMC networks. client-go reads a response whole, so a hostile server can push the manager into an out-of-memory restart (the chart's limit is 128Mi).

Limits in code:

- The kubeconfig comes only from the `Cluster`'s own namespace.
- Kubeconfigs with exec or auth-provider plugins or file-based credentials are refused.
- The manager reads only the Node named after the `Machine` and sets only an empty `spec.providerID`, with an optimistic lock.
- Values from the workload cluster are cut to 256 bytes and quoted before they reach a condition or log.

With the chart's NetworkPolicy, egress to TCP 443 and 6443 is already open. For other API server ports, list them in `nodeProviderID.apiServerPorts`.

## What is not enforced

- No password-strength policy and no automatic credential rotation. Rotate the Secret yourself. The reconciler picks up the change.
- A host can be re-pointed to another BMC that its Secret's `bmc-addresses` lists. The credentials still go only to listed addresses, but the host then drives the wrong machine. There is no `PhysicalHost` webhook, so limit who can patch `PhysicalHost` objects.
- With [`targetImageLayout: Generic`](../beskar7machine.md#cloud-images-targetimagelayout-generic), the join secret is in `user-data` on a config drive with no file permissions. Root on the installed OS, or anyone with the disk, can read it. It stays after the first boot. A `Metadata` wipe on release zeroes the whole drive.
- Whoever can edit a `PhysicalHost` picks the inspector of its [onboarding run](../physicalhost.md#onboarding), and so the report that `hardwareRequirements.matchAt: Claim` trusts. Limit that right to operators.
- Nothing checks that a `targetImageDigestURL` file stays unchanged or was published by the image's publisher.
- No CIS, NIST, SOC 2 or ISO 27001 audit has been done, and the chart ships no scanning job.

## See also

- [Configuration](configuration.md)
- [RBAC hardening](rbac-hardening.md)
- [Security troubleshooting](troubleshooting.md)
