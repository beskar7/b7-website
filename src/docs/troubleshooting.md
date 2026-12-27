# Troubleshooting

Find what you see, read why it happens, do the fix. Entries are grouped by the object or place you are looking at. The numbers are stable: other pages link to them.

Start with the conditions. `kubectl describe` on the `PhysicalHost` and the `Beskar7Machine` shows the reason and message for most failures below. Manager logs:

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager
```

Add `--zap-log-level=debug` to the `manager` container's `args` for more detail.

## Manager and webhooks

### Controller crashes: `no matches for kind "Machine" in version "cluster.x-k8s.io/v1beta2"`

The Cluster API CRDs are missing, or older than v1.11. Install or upgrade Cluster API, then restart beskar7 ([Installation](installation.md)):

```bash
clusterctl init
kubectl rollout restart deployment/capb7-controller-manager -n capb7-system
```

### Webhook fails: `connection refused` or `x509` errors

You see `failed calling webhook "validation.beskar7cluster.infrastructure.cluster.x-k8s.io"` or `x509: certificate signed by unknown authority`.

beskar7 has two webhooks, a mutating and a validating one, both for `Beskar7Cluster` only. The serving certificate has not been issued, or cert-manager is not ready. With the Helm chart and `certManager.enabled: false`, the chart makes its own certificate and you do not need cert-manager.

```bash
kubectl get pods -n cert-manager
kubectl get certificate -n capb7-system
kubectl get secret capb7-webhook-server-cert -n capb7-system
kubectl rollout restart deployment/capb7-controller-manager -n capb7-system
```

If the error names `physicalhost`, `beskar7machine` or `beskar7machinetemplate`, see the next entry.

### Stale webhooks block admission

`kubectl apply` fails with `failed calling webhook "mutation.physicalhost..."` (or `beskar7machine`, `beskar7machinetemplate`).

An old install left webhook configurations for kinds that have no webhook any more. They use `failurePolicy: Fail`, so the API server rejects every request. Find and delete them:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations | grep -i -e physicalhost -e beskar7machine
kubectl delete validatingwebhookconfigurations <name>
kubectl delete mutatingwebhookconfigurations <name>
```

### Reconcile errors storm with `the object has been modified`: two full managers share a namespace

You see hundreds of log lines a minute like `Operation cannot be fulfilled on physicalhosts.infrastructure.cluster.x-k8s.io "<host>": the object has been modified`. `PhysicalHost.Status.Bootstrap.URL` flips between two values, or hosts are claimed, released and claimed again.

Two managers run every controller against the same namespaces. The usual cause is a second copy on the boot server, started so that PXE-booting hosts can reach the callback endpoints, but started as a full manager ([iPXE setup](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance)). Leader election does not help: the out-of-cluster copy runs with `--leader-elect=false`.

Restart the second copy with `--controllers=none`. It keeps serving `/boot`, `/api/v1/inspection`, `/api/v1/bootstrap` and `/api/v1/provisioned` and runs no reconciler. Give both instances the same `--bootstrap-url-base`.

## PhysicalHost

### PhysicalHost never reaches Available

`status.state` stays empty or goes to `Error`, and `RedfishConnectionReady` is `False`. Read the reason:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.conditions[?(@.type=="RedfishConnectionReady")]}{"\n"}'
```

| Reason | What it means and what to do |
|---|---|
| `BMCUnreachable` | The controller cannot reach the BMC. It retries every 15 seconds. See [Beskar7Machine reports `WaitingForBMC`](#beskar7machine-reports-waitingforbmc) and the checks below. |
| `CredentialsNotAuthorized` | The credentials Secret does not authorise this address. See [PhysicalHost reports `CredentialsNotAuthorized`](#physicalhost-reports-credentialsnotauthorized). |
| `MissingCredentials` | `credentialsSecretRef` is empty, the Secret does not exist, or it lacks the `username` or `password` key. The Secret must be in the host's namespace. Fix it; the controller watches it and reconnects. |
| `InsecureCABundleConflict`, `CABundleFetchFailed` | See [PhysicalHost in Error](#physicalhost-in-error-insecurecabundleconflict-or-cabundlefetchfailed). |
| `RedfishConnectionFailed`, `RedfishQueryFailed` | The BMC answered, but the connection or the first query failed: rejected certificate or credentials, malformed address, no `ComputerSystem`. The message has the error. Retries back off up to 30 minutes. |

A host that stays in `Error` after you fixed the cause is waiting out that backoff. Edit the `PhysicalHost` or its credentials Secret to retry at once. An unreachable BMC is not backed off: it is retried every 15 seconds.

To test the BMC from inside the cluster (the command prompts for the password; use `-k` only for a self-signed certificate):

```bash
kubectl run -it --rm debug --image=curlimages/curl --restart=Never -- \
  curl -k -u <user> https://<bmc-address>/redfish/v1/
```

If that fails, check the address, the route and firewall from the manager pod to the BMC (port 443 unless the address names another), and that the Redfish service is enabled on the BMC.

### Power operations fail

A host does not power on or off, or a machine never starts its inspection. The log has `Failed to set power state` with the BMC's error:

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager | grep -i 'power state'
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.observedPowerState}{"\n"}'
```

beskar7 sends `On`, `GracefulShutdown`, `ForceOff` and `ForceRestart` through `ComputerSystem.Reset`. Usual causes:

- The BMC user may not change power state or the boot override. Grant it in the BMC.
- The BMC refuses remote power control, for example because of a licence.
- The chassis cannot power on (open chassis, power supplies not connected).

### PhysicalHost in Error: `InsecureCABundleConflict` or `CABundleFetchFailed`

```bash
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.errorMessage}{"\n"}'
```

- `InsecureCABundleConflict`: the spec sets both `insecureSkipVerify: true` and `caBundleSecretRef`. Remove one ([Security configuration](security/configuration.md#bmc-tls)).
- `CABundleFetchFailed`: the CA Secret is missing from the host's namespace, or has neither a `ca.crt` nor a `tls.crt` key. Add the key with the PEM CA:

```bash
kubectl get secret <ca-bundle-secret> -n <namespace> -o jsonpath='{.data}' | jq 'keys'
```

A host that uses `caBundleSecretRef` also needs the credentials Secret to name that CA Secret; see [PhysicalHost reports `CredentialsNotAuthorized`](#physicalhost-reports-credentialsnotauthorized).

### PhysicalHost reports `CredentialsNotAuthorized`

`RedfishConnectionReady=False`, reason `CredentialsNotAuthorized`, message starting `BMC credentials not sent:`. An unclaimed or `InUse` host is in `Error`. An `Inspecting`, `Deploying` or `Ready` host keeps its state. A `Beskar7Machine` holding it shows `InfrastructureReady=False (WaitingForBMC)`. The BMC is never contacted.

The credentials Secret does not authorise sending the password to this host's `spec.redfishConnection.address`. The message says which of these applies:

- The Secret has no `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` annotation, or the annotation does not list the address's host, or one entry is malformed.
- The address is `http://`, or the host sets `insecureSkipVerify: true`, and the Secret lacks `bmc-insecure-transport: "true"`.
- The host sets `caBundleSecretRef` and the Secret's `bmc-ca-secret` annotation is missing or names a different CA Secret.
- The address is not an `http://` or `https://` URL with a host, or it has `user:password@`, a query or a fragment.

First check that the address really is this host's BMC. Someone who can edit `PhysicalHost` objects may have re-pointed it, and this refusal is what kept the password from them:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.spec.redfishConnection.address}{"\n"}'
```

Then annotate the Secret. List the BMC's IP, a CIDR, a name, or a `*.suffix`. Matching is literal. A name is resolved as an absolute DNS name, so an in-cluster Service must be written `<service>.<namespace>.svc.cluster.local`, in the address and in the list.

```bash
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses="10.20.0.0/24"
# only for http:// addresses or insecureSkipVerify: true
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport=true
# only for hosts with caBundleSecretRef: the CA Secret your BMCs chain to
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret=<ca-secret>
```

Name the CA Secret your BMCs really chain to, not whatever the host names. The controller watches the Secret, so the host reconnects within seconds and a waiting machine carries on. Nothing is reprovisioned. See [PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc).

## Beskar7Machine

### Inspection times out

`InfrastructureReady=False`, reason `InspectionTimedOut`, message `Inspection did not complete within 10m0s` (`--inspection-timeout`, default `10m`). The `PhysicalHost` is in `Error` with `status.inspectionPhase: Timeout`.

Read the host's state first:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.state}/{.status.inspectionPhase}/{.status.observedPowerState}{"\n"}'
```

Causes, most likely first:

- **`Error/Timeout/Off`: the host never ran the inspector.** A host re-claimed right after its previous machine was released can read `On` while the old shutdown is still running, so the power-on is skipped and the host then powers itself off. The controller catches this: when an inspection is over two minutes old and the host reads `Off`, it checks over Redfish and powers the host on (log: `Host was powered off while its inspection was pending; powered it back on`). If the BMC cannot be reached for that, the inspection times out.
- **The host cannot boot the inspector.** See [Inspection phase stays `Pending` or `Booting`](#inspection-phase-stays-pending-or-booting).
- **The inspector cannot reach the callback endpoint.** Look for rejected tokens: `kubectl logs ... | grep 'rejected bearer token'`. See [Inspection or bootstrap callback returns 401 Unauthorized](#inspection-or-bootstrap-callback-returns-401-unauthorized).
- **The inspector has no driver for the NIC.** The console shows `run failed: no network interface found`. See [When a driver is missing](hardware-compatibility.md#when-a-driver-is-missing).
- **The kernel command line is too long, so `/boot` answers `404`.** The manager logs `kernel command line too long`. See [Keep the callback CA small](ipxe-setup.md#keep-the-callback-ca-small).

Watch the serial console through the BMC for the boot messages. A failed `Beskar7Machine` is not retried: delete its `Machine` and let the `MachineSet` or control-plane provider create a replacement. For hardware with a slow POST, raise `--inspection-timeout`.

### Hardware requirements not met

`phase: Failed`, `InfrastructureReady=False`, reason `HardwareRequirementsNotMet`, message like `insufficient CPU cores: found 4, required 8`. The message names `CPU cores`, `memory`, `disk space` or `PCI devices`, checked in that order.

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.inspectionReport}' | jq
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.spec.hardwareRequirements}' | jq
```

`minDiskGB` is compared with the total of all inspected disks.

`report lists no PCI devices` means the report cannot answer a `pciDevices` requirement, not that the devices are missing. Check `status.inspectionReport.contractVersion` on the `PhysicalHost`: an inspector below `v5.1` sends no list. If `status.inspectionReport.pciDevicesError` is set, the inspector sent a list that breaks the contract. Otherwise the inspector found no devices or could not read them.

The failure is terminal. Lower the requirements where the machine comes from, or give it a bigger host, then delete the failed `Beskar7Machine` and its `Machine`:

```yaml
spec:
  hardwareRequirements:
    minCPUCores: 4
    minMemoryGB: 8
    minDiskGB: 50
```

To keep a machine off hosts that fall short, set `hardwareRequirements.matchAt: Claim` or a `hostSelector` ([Beskar7Machine](beskar7machine.md#matching-hardware-at-claim-hardwarerequirementsmatchat-claim)).

### A `Generic` machine fails early

Only machines with [`targetImageLayout: Generic`](beskar7machine.md#cloud-images-targetimagelayout-generic) report these. All three are terminal, and nothing was written to the disk.

| `InfrastructureReady` reason | Fix |
|---|---|
| `InspectorContractUnsupported` | The inspector is older than contract `v5`. Put `vmlinuz` and `initrd.img` from inspector `v0.8.0` or later at `inspectionImageURL`. |
| `InvalidMachineHostname` | The `Machine`'s name has dots, uppercase letters or more than 63 characters. Shorten the cluster or `MachineDeployment` name. |
| `BootstrapFormatUnsupported` | The bootstrap Secret's `format` is not `cloud-config`. Set `format: cloud-config` in the bootstrap template. |

Then delete the failed `Machine`, or let its `MachineHealthCheck` replace it.

If the machine reaches `Provisioned` but the host never shows up on the network, its image may lack a driver for the NIC or disk controller. See [Picking an image](beskar7machine.md#picking-an-image).

### Machine never becomes Ready

The `Beskar7Machine` stays in `Pending`, `Inspecting` or `Provisioning`. Work down this list:

```bash
# 1. Was a PhysicalHost claimed?
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.spec.consumerRef}{"\n"}'
# 2. Did inspection complete? (expect Complete)
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.inspectionPhase}{"\n"}'
# 3. Phase and reason
kubectl describe beskar7machine <name> -n <ns>
```

- `PhysicalHostAssociated=False` with `NoMatchingPhysicalHost` or `WaitingForPhysicalHost`: no free host fits. Check the host selector, labels and the failure domain.
- `Provisioning` means the host is `Deploying` and the inspector is writing the image. It ends in `DeploymentTimedOut` after `--deployment-timeout` (default `20m`) or `DeploymentFailed` when the inspector reports a failure. All reasons: [Beskar7Machine → Terminal failures](beskar7machine.md#terminal-failures).
- `InfrastructureReady=False` with `WaitingForBootHook`: the host carries a `pre-boot.hook.beskar7.infrastructure.cluster.x-k8s.io/` annotation. Its owner has to remove it ([PhysicalHost → Holding a boot](physicalhost.md#holding-a-boot)).
- The host is `Deploying` with `InstalledOSBooted=False`: the image is written, and beskar7 waits to power the host on into it. The reason says what for ([State management → Stuck in `Deploying`](state-management.md#stuck-in-deploying)). This has no timeout.

### Beskar7Machine reports `WaitingForBMC`

`InfrastructureReady=False` with reason `WaitingForBMC`. The `PhysicalHost` is in `Error` with `RedfishConnectionReady=False`, reason `BMCUnreachable`, message like `BMC unreachable (connection refused); retrying every 15s`. (If the host's reason is `CredentialsNotAuthorized`, see [PhysicalHost reports `CredentialsNotAuthorized`](#physicalhost-reports-credentialsnotauthorized).)

The controller cannot reach the BMC: connection refused or reset, no route, DNS failure, timeout, or a 502/503/504 from a BMC that is still starting. This is not terminal. The host retries every 15 seconds and the machine carries on at the first attempt that connects. A host already `Inspecting`, `Deploying` or `Ready` keeps its state through an outage.

Two causes are easy to miss:

- **Short in-cluster names fail DNS.** A BMC hostname is resolved as an absolute name, so `mock-redfish.my-ns.svc` must be `mock-redfish.my-ns.svc.cluster.local`, in the host's address and in the Secret's `bmc-addresses`.
- **BMCs behind a proxy.** The manager never uses `HTTP_PROXY` or `HTTPS_PROXY` for BMC connections. Set `--bmc-proxy` (Helm: `bmcProxy`); see [Reaching BMCs through a proxy](security/configuration.md#reaching-bmcs-through-a-proxy).

Nothing to delete. If the outage does not clear, check the path from the manager pod to the BMC (see [PhysicalHost never reaches Available](#physicalhost-never-reaches-available)). A `MachineHealthCheck` cannot tell this reason from a terminal failure, so its timeouts decide. With the recommended `nodeStartupTimeoutSeconds` of 45 minutes ([`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/machinehealthcheck.yaml)) a longer outage gets the machine replaced, which costs the host nothing because this reason only appears before inspection starts. See [Beskar7Machine → A BMC outage is not a terminal failure](beskar7machine.md#a-bmc-outage-is-not-a-terminal-failure). If the BMC is gone for good, delete the machine with the `force-release` annotation ([State Management → Force release](state-management.md#force-release)).

### Beskar7Machine reports `WaitingForTargetImageDigest`

A `Beskar7Machine` that sets `spec.targetImageDigestURL` has `InfrastructureReady=False`, reason `WaitingForTargetImageDigest`. It claims no host. The message names the checksum server and one reason, for example `Cannot resolve spec.targetImageDigestURL, retrying: sums.example.com: HTTP 404`.

The controller could not turn the checksum file into the image's digest. It retries after 30 seconds, then 1, 2, 4 and every 5 minutes. This is not terminal. The message says what to fix:

| Message | What to check |
|---|---|
| `HTTP 404` (or another code) | The URL. Only a `200` is accepted. |
| `no entry for "<name>"` | The file has no line for `<name>`, the last path segment of `spec.targetImageURL`. It must match exactly: `images/<name>` and `<name>.sig` do not. A file with one bare 64-hex digest needs no name. |
| `conflicting entries for "<name>"` | Two lines for `<name>` with different digests. |
| `the entry for "<name>" is not a SHA-256 digest` | The line has something other than 64 hex characters (a SHA-512 sum, a typo). |
| `checksum file too large (limit 64 KiB)` | The URL is not a checksum file. |
| `TLS certificate not trusted` / `is for a different host` / `is expired or not valid` | The certificate does not verify against the manager's system roots. You cannot add a CA for this fetch. Serve the file from a server whose certificate chains to a root the manager image trusts. |
| `not an HTTPS server` | The URL says `https://` but the server answers in clear text. |
| `redirect to another host refused` / `more than 3 redirects` | Redirects are followed only within the same scheme, host and port. Use the final URL. |
| `timed out after 10s`, `cannot connect`, `cannot resolve the host name` | The path from the manager pod to the server. With `networkPolicy.enabled` (off by default) egress is open only on TCP 443, 6443, 8443, 80 and 8000. See [Security configuration → NetworkPolicy](security/configuration.md#networkpolicy). The manager's `HTTPS_PROXY` and `NO_PROXY` apply. |
| `targetImageDigestURL must not contain credentials`, `is not an https URL` | The URL has `user:password@` or is not `https://`. |

The message never repeats what the server sent, so look from outside:

```bash
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.spec.targetImageURL}{"\n"}{.spec.targetImageDigestURL}{"\n"}'
curl -sS "<targetImageDigestURL>"
```

Changing `spec.targetImageDigestURL` retries at once. A fixed file is picked up within 5 minutes; restarting the manager retries at once. Each failure is counted in `beskar7_controller_target_image_digest_resolutions_total` ([Metrics](metrics.md#target-image-digest-metrics)). A machine that already holds a host keeps the digest it pinned when you change the URL and logs `keeping the pinned digest`. To use the new URL, delete the machine. See [Beskar7Machine → Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl).

### Deleting a Beskar7Machine takes up to two minutes

A deleting `Beskar7Machine` stays `Terminating` for up to two minutes. Its `PhysicalHost` still names it in `spec.consumerRef`, state `Ready`. The machine has the annotation `infrastructure.cluster.x-k8s.io/release-power-off-requested-at`.

Nothing is wrong. The controller asked the BMC for a graceful shutdown and waits for the host to read `Off` before it releases the claim. It reads the power state every 5 seconds ([Beskar7Machine → Deletion](beskar7machine.md#deletion)).

| What happens | Result |
|---|---|
| The host reads `Off` | Released at once. |
| Still on 90 seconds after the request | `ForcePowerOff` is sent once (log: `Released host did not act on the graceful shutdown; forcing it off`) and the host is released. |
| The BMC is unreachable or refuses `ForcePowerOff` | Retried every 5 seconds. After 30 more seconds the host is released anyway (log: `Could not confirm the released host is off in time; releasing it anyway`). It may still be on: power it off out-of-band. |

If the BMC is gone for good, skip the wait with the [force-release annotation](state-management.md#force-release). A machine deleted while `Inspecting`, `Deploying` or in `Error` is forced off and released at once.

## Boot and iPXE

### Inspection phase stays `Pending` or `Booting`

`status.inspectionPhase` on the `PhysicalHost` never reaches `Complete`.

```bash
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.inspectionPhase}{"\n"}'
```

Check, in order:

1. **Does the host ask for the boot script?** A `/boot` request that reached the manager logs `boot GET: served iPXE script`. If you never see it, the host is not reaching your DHCP server, your boot service or `/api/v1/boot/<namespace>/<host>/<nonce>`. See [iPXE setup](ipxe-setup.md).
2. **Is network boot enabled in the firmware?** beskar7 sets a one-time PXE override over Redfish, but the host's firmware must have network boot enabled on the provisioning NIC.
3. **Can the host fetch the inspection image?** The iPXE script boots `<spec.inspectionImageURL>/vmlinuz` with `<spec.inspectionImageURL>/initrd.img`. Both must be reachable from the provisioning network:

   ```bash
   curl -I "<inspectionImageURL>/vmlinuz"
   curl -I "<inspectionImageURL>/initrd.img"
   ```

4. **Does the host get an address?** Check DHCP, DNS for any hostnames in the URLs, and firewalls. The serial console through the BMC shows the boot errors. A DHCP capture on the boot server helps: `sudo tcpdump -i eth0 port 67 or port 68 or port 69`.

## Callbacks

### Inspection or bootstrap callback returns 401 Unauthorized

The inspector logs `401` from `https://<manager>:8082/api/v1/inspection/<ns>/<host>`, or the host fails to fetch bootstrap data.

The inspection, bootstrap, network-data, provisioned and provision-failed routes check a per-host bearer token. (`/boot` uses its boot nonce instead and `/healthz` is open.) The `401` is opaque. The manager logs the reason at Info, never the token:

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager -f | grep "rejected bearer token"
```

The line has `namespace`, `host`, `remote` and a `reason`:

| `reason` | Cause and fix |
|---|---|
| `no bootstrap token issued for host ...` | The `Beskar7Machine` controller has not minted a token yet. Wait, or `kubectl describe beskar7machine <name>`. |
| `bootstrap token expired for host ...` | More than 60 minutes since the token was minted, or more than 5 minutes after the host became `Ready` or its machine failed terminally. Delete the Secret `<host>-bootstrap-token`; the next reconcile mints a new one, and the host must re-PXE to pick it up. A machine in `Failed` is never re-driven, so deleting the Secret does not revive it. Read its `InfrastructureReady` reason, then delete it or let its `MachineHealthCheck` replace it. |
| `the run of host ... is over` | The host is `Ready`, or its `Beskar7Machine` has failed terminally, and an inspector still asked for `/bootstrap` or `/network-data` or sent its inspection report. The token is only kept for retries of `/provisioned` and `/provision-failed`. Nothing to do for a `Ready` host. For a failed machine, read its `InfrastructureReady` condition and delete the `Machine` so it is replaced. If it failed with `InspectionTimedOut` on a slow server, raise `--inspection-timeout`. |
| `bootstrap token mismatch for host ...` | Stale iPXE command line. Compare the token in the kernel cmdline with `kubectl get secret <host>-bootstrap-token -o jsonpath='{.data.plaintext-token}' \| base64 -d` and re-PXE if they differ. |
| `bootstrap-token Secret is not owned by its PhysicalHost: ...` | The Secret was made by hand, or left over from a deleted host of the same name. The machine shows `InfrastructureReady=False (BootstrapCredentialsConflict)`. Delete the Secret. |
| `bootstrap-token Secret ... is not bound to the host's current consumer` | The token was minted for another `Beskar7Machine`, or before v0.9.0 and never bound ([Upgrading](upgrading.md#1-start-from-v09x-not-straight-from-v08x)). A new claim mints fresh credentials; re-PXE the host. A `Ready` host needs nothing. A run caught mid-flight ends in `InspectionTimedOut` or `DeploymentTimedOut`. See [Security troubleshooting](security/troubleshooting.md). |

If rejections look random, check NTP on the management cluster nodes. The manager checks expiry against its own clock.

A callback the manager answered with `202` but the host ignored is logged by the `PhysicalHost` controller: `Ignoring an annotation that is not bound to the host's credentials; removing it`, with the annotation key. The annotation had no valid binding. Typical causes are a callback from an earlier boot cycle or claim, and a controller and a callback-only instance running different versions. Run all instances at the same version and upgrade only while no host is `Inspecting` or `Deploying`. The inspector got its `202` and does not resend, so the machine times out as if the callback never arrived.

## Cluster and Node

### CAPI Machine stuck at `Provisioned`, never reaches `Running` (Node not associated)

The `Beskar7Machine` is `Provisioned`, `ProviderID` is set, and the node shows up in the workload cluster. But the CAPI `Machine` stays at `Provisioned`.

```bash
kubectl get machine <machine-name> -o jsonpath='{.spec.providerID}'
# b7://<namespace>/<host-name>
kubectl --kubeconfig <workload.kubeconfig> get node <node> -o jsonpath='{.spec.providerID}'
# a mismatch looks like k3s://<hostname>
```

CAPI marks a `Machine` `Running` only when its `spec.providerID` equals a Node's. beskar7 sets `b7://<namespace>/<host-name>` (the `PhysicalHost` name). A kubelet left to its defaults registers something else, such as `k3s://<hostname>`.

First read the `NodeProviderIDReady` condition on the `Beskar7Machine`. With `spec.setNodeProviderID: true` on the `Beskar7Cluster`, the controller sets an empty Node `providerID` itself:

```bash
kubectl get beskar7machine <name> -o jsonpath='{.status.conditions[?(@.type=="NodeProviderIDReady")]}'
```

- No condition: the cluster has not opted in, or the manager runs without `--enable-node-provider-id` (Helm: `nodeProviderID.enabled`). Turn both on, or use a bootstrap or image route below.
- `NodeNotFound`: no Node is named after the `Machine`. It has not joined yet, or the distro names Nodes after the hostname (k3s, and k0s on Kairos). Use an image route below.
- `NodeProviderIDMismatch`: the Node registered another value (the message names it). It cannot be changed in place. Fix the bootstrap or image and re-provision.
- `WorkloadClusterUnreachable`: the controller has no client for the workload cluster. Check the `<cluster>-kubeconfig` Secret and that the control plane endpoint is reachable from the management cluster.

To make the kubelet register the right value, set it in the per-machine bootstrap config. For k3s, in the `#cloud-config`:

```yaml
k3s:
  enabled: true
  args:
    - "--kubelet-arg=provider-id=b7://<namespace>/<host-name>"
```

For kubeadm (`KubeadmConfig` or `KubeadmConfigTemplate`; use `joinConfiguration` for joining nodes):

```yaml
initConfiguration:
  nodeRegistration:
    kubeletExtraArgs:
      provider-id: "b7://<namespace>/<host-name>"
```

For k0s there is no working kubelet-flag route (the Kairos k0s provider drops `--kubelet-extra-args`). Use the image stage [`examples/kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-providerid-stage.yaml), which patches the Node after it registers. Contract: [Beskar7Machine → ProviderID and Node association](beskar7machine.md#providerid-node-association).

**Pools and multi-replica control planes.** A shared template cannot hold a per-host value. The inspector writes the right one to `/oem/beskar7/provider-id` on each host (mode `0600`, no trailing newline), and a stage in the target image reads it: [`examples/kairos-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-providerid-stage.yaml). This needs inspector contract v4.2 or later; check with `cat /oem/beskar7/provider-id` on the host. Two things fail silently:

1. The stage belongs in the image, in yip format (a top-level `name:` and `stages:`). In the bootstrap Secret as `#cloud-config`, Kairos ignores the `stages:` block.
2. It must run before k3s first starts. `Node.spec.providerID` is immutable. A node that joined with the default value must be re-provisioned.

**The ProviderID matches and no Node appears.** The OS booted but the distro never started, or it cannot reach the control plane. beskar7 cannot see this, because the workload kubeconfig is not available to an infrastructure provider ([Inspector contract §13](inspector-contract.md)). Use a `MachineHealthCheck` with `nodeStartupTimeoutSeconds: 2700`. Shorter values replace machines that are still being provisioned, because CAPI counts from the Machine's creation until `InfrastructureReady` is `True`. See [`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/machinehealthcheck.yaml) and [Beskar7Machine → Remediating with a `MachineHealthCheck`](beskar7machine.md#remediating-with-a-machinehealthcheck).

Remediation deletes the Machine, and the host is re-provisioned with a whole-disk overwrite. Set `spec.remediation.triggerIf` (`unhealthyLessThanOrEqualTo` or `unhealthyInRange`) so a fleet-wide fault, such as a bad image digest, cannot put the whole pool into a reprovision loop. A terminal `Beskar7Machine` failure reaches the `Machine` as `InfrastructureReady=False`, but a `MachineHealthCheck` never sees the reason. A slow run, a wait for a host and [`WaitingForBMC`](#beskar7machine-reports-waitingforbmc) look the same. Only the timeouts tell them apart, so `nodeStartupTimeoutSeconds` and the `timeoutSeconds` of an `InfrastructureReady` entry in `unhealthyMachineConditions` must outlast a whole provisioning run.

**The host never left the inspector (inspector `v0.8.0` and older).** The `Beskar7Machine` is `Provisioned` and its host `Ready`, but no Node appears and the console still shows the inspector. After `beskar7: bootstrap: data received` it ends with `beskar7: boot: run failed: exhausted retries; last error: ...` and has no `beskar7: callback: provisioned callback accepted` line. Inspector `v0.6.0` and older print the same messages with a `beskar7-inspector:` prefix. Such an inspector reboots into the new OS only after the controller acknowledges `POST /api/v1/provisioned` ([contract §9.1 step 6](inspector-contract.md#91-required-steps)), and retries for about 2.5 minutes. The controller received the call, which is why the host is `Ready`, but the answer never got back. The disk is complete and nothing boots it. A `MachineHealthCheck` replaces the machine on its own. To keep it, power-cycle the host through its BMC while it is `Ready`. If it network-boots again, clear the one-time boot override first. Do not do this on a host still `Deploying`. With inspector `v0.9.0` or later the controller recovers by itself: the host stays `Deploying`, is forced off 5 minutes after the report, and is powered on into the installed OS.

### k0s control plane never forms: joins hang, or a joiner became its own cluster

A `KairosControlPlane` with `distribution: k0s` stays at one ready replica. On the init node `k0s etcd member-list` shows a second member, etcd logs `ReadIndex response took too long`, and every later joiner retries its join forever. Or a joiner is `Ready` but `k0s kubectl get nodes` on it lists only itself, and its CA differs from the init node's.

The image has no start gate. The whole-disk image installs itself from the recovery partition on its first boot, and Kairos applies the CAPI cloud-config on that same boot. A joiner becomes a voting etcd member from the installer and is then rebooted, which leaves a two-member etcd with a dead voter that never regains quorum. Separately, the Kairos k0s provider starts k0s a few seconds before it writes k0s's arguments, and a bare `k0s controller` initialises a cluster of its own. This does not happen on k3s.

Bake [`examples/kairos-k0s-start-gate.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-start-gate.yaml) into the image as `/oem/05_beskar7_k0s_gate.yaml` ([Building a target image → k0s: the start gate](building-images.md#k0s-the-start-gate)). Use a released cluster-api-provider-kairos, which writes `/etc/k0s/.capi-args-ready`. Then delete the affected Machines. There is no in-place fix: a node that created its own CA will not join, and a dead etcd voter must first be removed on the init node with `k0s etcd leave --peer-address <addr>`.

To verify a provisioned host: `/etc/k0s/.capi-args-ready` exists, and `systemctl show k0scontroller -p ConditionResult -p NRestarts` prints `yes` and `0`.

### k0s worker goes `NotReady` after a reboot and never rejoins: `another k0s process is still running`

A k0s worker that joined normally is `NotReady` after its first reboot. On the host, `k0sworker` restarts every few seconds with `failed to initialize runtime config: another k0s process is still running`. `systemctl is-active k0scontroller` prints `active` on a worker, and `/run/k0s/` holds `etcd.pid` and `kube-apiserver.pid`. Control-plane nodes are fine.

The image was built with [`examples/kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k0s-providerid-stage.yaml) from beskar7 v0.4.4 through v0.7.0. Its `beskar7-k0s-providerid.service` had `Wants=k0scontroller.service`. Kairos ships both k0s units on every node and only disables the unused one, and `Wants=` starts it anyway. On a worker that brings up a stand-alone `k0s controller`, which takes the runtime lock before `k0sworker` can. The [start gate](#k0s-control-plane-never-forms-joins-hang-or-a-joiner-became-its-own-cluster) skips it on the first boot but not later ones.

Rebuild the image with the current stage (it uses `After=` and never pulls the units in) and re-provision. To revive a running worker until its next reboot, run `sudo systemctl stop k0scontroller`. To fix a node in place, replace `/oem/10_beskar7_providerid.yaml` and also delete the `Wants=` line from `/etc/systemd/system/beskar7-k0s-providerid.service`. `/etc/systemd` persists across reboots, so fixing `/oem` alone costs one more failed boot.

To verify after a reboot: `systemctl show k0scontroller -p WantedBy` is empty, `k0sworker` is `active`, and `/run/k0s/etcd.pid` does not exist.

## Expected log sequence

The manager logs JSON. The lines below show the `msg` field in the order a healthy run produces them (`jq -r .msg`). Lines marked callback come from the instance serving the callbacks.

```text
Claiming available PhysicalHost
PhysicalHost claimed, triggering inspection
Successfully set boot source to PXE
Powered on system for inspection          (or: Restarted the host, which was already on, to boot the inspector)
Inspection boot triggered successfully
Received inspection report                (callback)
Inspection report accepted; signalled reconciler via annotation
Hardware validation passed
Applying inspection-request annotation: transitioning to Deploying
Provisioned callback accepted; signalled reconciler via annotation   (callback)
Applying provisioned annotation: transitioning to Ready
```

Failure lines: `BMC unreachable (connection refused)`, `Failed to set power state`, `Inspection timed out (terminal)`. The reason is in the conditions; the log adds context.

## FAQ

**A `PhysicalHost` stays in `Error` for minutes after I fixed its BMC settings.** Failures that need a change (wrong address, credentials, certificate) back off up to 30 minutes. Edit the `PhysicalHost` or its credentials Secret to retry at once.

**Can I raise the inspection timeout?** Yes. Set `--inspection-timeout` (default `10m`) for slow POST, and `--deployment-timeout` (default `20m`) for the image write. The chart has no value for either; add them to the Deployment's `args` ([Resource planning → Performance tuning](resource-planning.md#performance-tuning)).

**How do I run inspection again or reset a host?** Delete the `Beskar7Machine` that claimed it. The host is released and returns to `Available`, or goes through `Cleaning` first when `spec.cleaning.mode` is `Metadata`.

## Getting help

Collect logs and status (no Secrets) and open an issue at [github.com/beskar7/beskar7/issues](https://github.com/beskar7/beskar7/issues):

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager > controller-logs.txt
kubectl get physicalhost -A -o yaml > physicalhosts.yaml
kubectl get beskar7machine -A -o yaml > beskar7machines.yaml
kubectl get events -A > events.txt
```

Say which beskar7 and Kubernetes versions you run, what the BMC is (vendor and firmware), what you tried, and what happened instead. Questions go to [issues](https://github.com/beskar7/beskar7/issues).
