# Troubleshooting beskar7

> **Audience:** Operators

This guide helps you diagnose and resolve common beskar7 issues.

## A Machine fails with `InspectionTimedOut` and the host is powered off

Read the host's state, inspection phase and power state:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.state}/{.status.inspectionPhase}/{.status.observedPowerState}{"\n"}'
```

`Error/Timeout/Off` means the host never ran the inspector. The Beskar7Machine controller sets the
one-time PXE boot override and powers the host on at claim. A host that is re-claimed right after its
previous consumer was released can read `On` while that consumer's shutdown is still in flight, so the
power-on is skipped and the host then powers itself off.

The controller catches this. Once an inspection is more than two minutes old and the host's
`status.observedPowerState` is `Off`, it reads the power state over Redfish again and, if the host is
off, powers it on (log line `Host was powered off while its inspection was pending; powered it back on`).
If the BMC cannot be reached for that, the inspection runs into `--inspection-timeout` and the Machine
fails with `InspectionTimedOut`. A failed Beskar7Machine is not retried: delete the `Machine` and let its
`MachineSet` or control-plane provider create a replacement.

## Quick Diagnosis

```bash
# Check controller is running
kubectl get pods -n capb7-system

# Check controller logs
kubectl logs -n capb7-system deployment/capb7-controller-manager -f

# Check PhysicalHost status
kubectl get physicalhost

# Check Beskar7Machine status
kubectl get beskar7machine

# Describe resources for details
kubectl describe physicalhost <name>
kubectl describe beskar7machine <name>
```

## Common Issues

### 1. Controller crashes: `no matches for kind "Machine" in version "cluster.x-k8s.io/v1beta2"`

**Symptom:** the manager cannot start its controllers and logs:

```text
no matches for kind "Machine" in version "cluster.x-k8s.io/v1beta2"
```

**Cause:** the Cluster API CRDs are not installed, or are older than v1.11, which does not serve `cluster.x-k8s.io/v1beta2`. The controller reads that API ([Installation](installation.md)).

**Solution:** install or upgrade Cluster API, then restart beskar7:

```bash
clusterctl init
kubectl rollout restart deployment/capb7-controller-manager -n capb7-system
```

### 2. Webhook fails: `connection refused` or `x509` errors

**Symptom:**

```text
failed calling webhook "validation.beskar7cluster.infrastructure.cluster.x-k8s.io"
x509: certificate signed by unknown authority
```

beskar7 registers two webhooks, both for `Beskar7Cluster` only: a mutating one (`defaulting.beskar7cluster.infrastructure.cluster.x-k8s.io`) and a validating one (`validation.beskar7cluster.infrastructure.cluster.x-k8s.io`). The handler is `api/v1beta2/webhooks/beskar7cluster_webhook.go`. If your error names `physicalhost`, `beskar7machine` or `beskar7machinetemplate`, it comes from a stale webhook configuration; see [3](#3-stale-webhooks-block-admission).

**Cause:** cert-manager is not installed or not ready, or the webhook serving certificate was not issued. With the Helm chart and `certManager.enabled: false`, the chart creates a self-signed certificate itself and cert-manager is not needed.

**Solution:**

```bash
# Check that cert-manager is running
kubectl get pods -n cert-manager

# Check that the Certificate is Ready and the Secret exists
kubectl get certificate -n capb7-system
kubectl get secret capb7-webhook-server-cert -n capb7-system

# Restart beskar7 once the Certificate is Ready
kubectl rollout restart deployment/capb7-controller-manager -n capb7-system

# List the beskar7 webhook configurations
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations | grep capb7
```

### 3. Stale webhooks block admission

**Symptom:** `kubectl apply` of a beskar7 resource returns `failed calling webhook "mutation.physicalhost..."` or a similar name for `physicalhost`, `beskar7machine` or `beskar7machinetemplate`.

**Cause:** beskar7 serves webhooks for `Beskar7Cluster` only. Webhook configurations for the other kinds are left over from a v0.3 install. The webhook configurations use `failurePolicy: Fail`, so the API server rejects the request when it calls a path the manager no longer serves.

**Diagnosis:**

```bash
kubectl get validatingwebhookconfigurations | grep -i physicalhost
kubectl get mutatingwebhookconfigurations | grep -i physicalhost
```

**Solution:** delete each orphaned configuration that references `physicalhost`, `beskar7machine` or `beskar7machinetemplate` paths:

```bash
kubectl delete validatingwebhookconfigurations <name>
kubectl delete mutatingwebhookconfigurations <name>
```

### 4. PhysicalHost never reaches Available

**Symptom:** the host's `status.state` stays empty or goes to `Error`, and `RedfishConnectionReady` is `False`. Read the reason and message:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.conditions[?(@.type=="RedfishConnectionReady")]}{"\n"}'
```

| Reason | Meaning and next step |
|---|---|
| `BMCUnreachable` | The controller cannot reach the BMC at the network level. It retries every 15 seconds. See [A](#a-bmc-not-reachable) and [15](#15-beskar7machine-reports-waitingforbmc). |
| `CredentialsNotAuthorized` | The credentials Secret does not authorise this address. No Redfish request is made. See [17](#17-physicalhost-reports-credentialsnotauthorized). |
| `MissingCredentials` | `credentialsSecretRef` is empty, the Secret does not exist, or it has no `username` or `password` key. See [B](#b-invalid-credentials). |
| `InsecureCABundleConflict`, `CABundleFetchFailed` | See [11](#11-physicalhost-in-error-insecurecabundleconflict-or-cabundlefetchfailed). |
| `RedfishConnectionFailed`, `RedfishQueryFailed` | The BMC answered but the connection or the first query failed (rejected certificate or credentials, malformed address, no `ComputerSystem`). The message carries the error. Retries back off exponentially, up to 30 minutes. |

#### A. BMC not reachable

Test from a pod in the cluster. The address and port are the ones in `spec.redfishConnection.address`; use `-k` only for a BMC with a self-signed certificate. The command prompts for the password:

```bash
kubectl run -it --rm debug --image=curlimages/curl --restart=Never -- \
  curl -k -u <user> https://<bmc-address>/redfish/v1/
```

- Verify the address in `spec.redfishConnection.address`.
- Check connectivity from the manager pod's network to the BMC, and that the firewall allows the BMC's port (443 unless the address names another).
- A BMC hostname is resolved as an absolute DNS name; see [15](#15-beskar7machine-reports-waitingforbmc).

#### B. Invalid credentials

The Secret named by `spec.redfishConnection.credentialsSecretRef` must be in the host's namespace and hold the keys `username` and `password`:

```bash
kubectl get secret <secret-name> -n <ns> -o jsonpath='{.data}' | jq 'keys'
```

- Correct the credentials in the Secret. The controller watches it and reconnects.
- Verify the BMC user is allowed to read the system and to change its power state and boot override.

#### C. Redfish API disabled

Some BMCs ship with the Redfish service disabled. Enable it in the BMC's settings; the menu path depends on the vendor and firmware.

### 5. Inspection phase stays `Pending` or `Booting`

**Symptom:** `status.inspectionPhase` on the `PhysicalHost` never reaches `Complete`.

**Check:**

```bash
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.inspectionPhase}{"\n"}'
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.status.phase}{"\n"}'
```

**Common causes:**

#### A. Boot infrastructure not configured

The host must reach your DHCP server, your boot service, and the manager's `/api/v1/boot/<namespace>/<host>/<nonce>` endpoint. See the [iPXE Setup Guide](ipxe-setup.md). Check the boot service logs. A `/boot` request that reached the manager and was served logs `boot GET: served iPXE script`.

#### B. PXE boot not enabled

- Enter the server's firmware setup.
- Enable network boot (PXE) on the provisioning NIC.
- Save and reboot.

beskar7 sets a one-time PXE boot override over Redfish; the host's firmware must have network boot enabled for it to take effect.

#### C. Inspection image not accessible

The controller renders an iPXE script that boots `<spec.inspectionImageURL>/vmlinuz` with `<spec.inspectionImageURL>/initrd.img`. Both files must be reachable from the provisioning network:

```bash
curl -I "<inspectionImageURL>/vmlinuz"
curl -I "<inspectionImageURL>/initrd.img"
```

Check the HTTP server logs, and that the host can reach the server from the provisioning network.

#### D. Network configuration

- Check that the host gets an address from DHCP.
- Check DNS resolution if the URLs use hostnames.
- Check firewall rules.
- Watch the host's serial console through the BMC for boot errors.

### 6. Inspection times out

**Symptom:** the `Beskar7Machine` fails with `InfrastructureReady=False`, reason `InspectionTimedOut`, message `Inspection did not complete within 10m0s` (the value of `--inspection-timeout`, default `10m`). The `PhysicalHost` goes to `Error` with `status.inspectionPhase: Timeout` and `status.errorMessage: Inspection timed out`.

**Causes:**

- The inspection image does not boot.
- The inspector cannot reach the manager's callback endpoint.
- The inspector has no driver for the host's NIC: the console shows `run failed: no network interface found`. See [When a driver is missing](hardware-compatibility.md#when-a-driver-is-missing).
- The host is powered off; see [the first entry](#a-machine-fails-with-inspectiontimedout-and-the-host-is-powered-off).

**Debug:**

```bash
# Watch the serial console through the BMC for kernel messages, network configuration and inspector errors.

# Callback activity and rejected tokens in the manager log
kubectl logs -n capb7-system deployment/capb7-controller-manager | grep -i 'inspection\|rejected bearer token'
```

**Solution:**

- Fix the boot or network fault from the serial console output.
- A failed Beskar7Machine is not retried. Delete the `Machine` and let its owner create a replacement, which claims a host and inspects again.
- For hardware with a slow POST, raise the manager's `--inspection-timeout`.

### 7. Hardware requirements not met

**Symptom:** the `Beskar7Machine` has `phase: Failed` and `InfrastructureReady=False`, reason `HardwareRequirementsNotMet`, with a message such as `insufficient CPU cores: found 4, required 8`. The message names `CPU cores`, `memory` or `disk space`, in that order of checking.

**Check:**

```bash
# What the host reported
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.inspectionReport}' | jq

# What the machine requires
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.spec.hardwareRequirements}' | jq
```

`minDiskGB` is compared with the total of all inspected disks, not with any single disk.

**Solution:** the failure is terminal and the controller does not re-evaluate the machine. Either lower the requirements where the machine comes from, or give it a host that meets them, then delete the failed `Beskar7Machine` and its owner `Machine`. The requirements are fields of `spec.hardwareRequirements`:

```yaml
spec:
  hardwareRequirements:
    minCPUCores: 4
    minMemoryGB: 8
    minDiskGB: 50
```

To keep a machine off hosts that fall short, set `hardwareRequirements.matchAt: Claim` or a `hostSelector`; see [Beskar7Machine](beskar7machine.md#matching-hardware-at-claim-hardwarerequirementsmatchat-claim).

### 8. Power operations fail

**Symptom:** a host does not power on or off, or a Machine does not start its inspection.

**Check:**

```bash
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.observedPowerState}{"\n"}'
kubectl logs -n capb7-system deployment/capb7-controller-manager | grep -i 'power state'
```

beskar7 asks the BMC for `On` (power on), `GracefulShutdown` (release), `ForceOff` (a host that ignored the shutdown) and `ForceRestart` (a host that is already on at claim), through `ComputerSystem.Reset`. The log line `Failed to set power state` carries the BMC's error.

**Common causes:**

- The BMC user lacks the privilege to change power state or the boot override. Grant it in the BMC.
- The BMC refuses remote power control, for example through a licence restriction. Check the BMC's own documentation.
- A hardware condition keeps the chassis from powering on (open chassis, power supplies not connected).

### 9. Machine never becomes Ready

**Symptom:** the `Beskar7Machine` stays in `Pending`, `Inspecting` or `Provisioning`. The controller writes five phase strings: `Pending`, `Inspecting`, `Provisioning`, `Provisioned` and `Failed`.

**Check:**

```bash
# 1. The PhysicalHost was claimed
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.spec.consumerRef}{"\n"}'

# 2. Inspection completed (expect Complete)
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.status.inspectionPhase}{"\n"}'

# 3. The machine's phase and the reason it is not ready
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.status.phase}{"\n"}'
kubectl describe beskar7machine <name> -n <ns>
kubectl describe physicalhost <host> -n <ns>
```

`Provisioning` means the host is `Deploying`: the inspector is writing the image. It ends with `DeploymentTimedOut` after `--deployment-timeout` (default `20m`) or `DeploymentFailed` when the inspector reports a failure. The reasons are listed under [Beskar7Machine → Terminal failures](beskar7machine.md#terminal-failures). A machine that is not claiming a host shows `PhysicalHostAssociated=False` with `NoMatchingPhysicalHost` or `WaitingForPhysicalHost`.

### 10. Inspection or bootstrap callback returns 401 Unauthorized

**Symptom:** the inspector logs `401` from `https://<manager>:8082/api/v1/inspection/<ns>/<host>`, or the host fails to fetch bootstrap data.

The inspection, bootstrap, network-data, provisioned and provision-failed routes authenticate every request with a per-host bearer token. (`/boot` is gated by its boot nonce instead, and `/healthz` is open.) The response to a rejected token is an opaque `401`; the manager logs each rejection at default verbosity as `auth: rejected bearer token`, with `namespace`, `host`, `remote` and a `reason` field, never the token itself.

**Diagnosis:**
```bash
# Tail the manager log for rejected tokens (Info level).
kubectl logs -n capb7-system deployment/capb7-controller-manager -f | grep "rejected bearer token"
```

**Common causes:**

| `reason` | Cause | Fix |
|---|---|---|
| `no bootstrap token issued for host ...` | The Beskar7Machine controller has not minted a token yet. | Wait, or check `kubectl describe beskar7machine <name>` for the current phase. |
| `bootstrap token expired for host ...` | More than 60 minutes elapsed since the token was minted (`auth.TokenLifetime`), or more than 5 minutes since the host became `Ready` (`auth.TokenReadyGrace`), or more than 5 minutes since its `Beskar7Machine` failed terminally (the same grace): nothing should call back after that. | Delete the per-host Secret `<host>-bootstrap-token`; the controller mints a fresh one on its next reconcile. The booted host must re-PXE to pick up the new token. A machine that has failed (`kubectl get beskar7machine <name> -o jsonpath='{.status.phase}'` prints `Failed`) is never re-driven, so deleting the Secret does not revive it: read its `InfrastructureReady` reason for why the run ended, then delete the machine or let its `MachineHealthCheck` replace it; the next claim of the host mints fresh credentials. |
| `bootstrap token mismatch for host ...` | Plaintext on the wire does not hash to the token in the `<host>-bootstrap-token` Secret. | Stale iPXE cmdline. Compare the token in the kernel cmdline against `kubectl get secret <host>-bootstrap-token -o jsonpath='{.data.plaintext-token}' \| base64 -d`; re-PXE if they diverge. The Secret is the only credential checked; `status.bootstrap.tokenHash` only mirrors it. |
| `bootstrap-token Secret is not owned by its PhysicalHost: ...` | A Secret under the host's `<host>-bootstrap-token` name was not created by the controller for this host object: someone created it by hand, or a deleted host of the same name left it. The machine shows `InfrastructureReady=False (BootstrapCredentialsConflict)`. | Delete that Secret; the next reconcile creates the host's own and mints fresh credentials. |
| `bootstrap-token Secret ... is not bound to the host's current consumer` | The token was minted for a different `Beskar7Machine` than the one the host is claimed by now, or by a release before `v0.9.0` and never bound to a machine: a host that was already `Ready` at the upgrade, or one that was `Inspecting` or `Deploying` when you upgraded straight from `v0.8.x` to `v0.10.0` (see [Upgrading](upgrading.md#1-start-from-v09x-not-straight-from-v08x)). | A new claim mints fresh credentials; re-PXE the host to pick them up. A `Ready` host needs nothing: no callback follows `Ready`. A run caught mid-flight ends in `InspectionTimedOut` or `DeploymentTimedOut`; let its `MachineHealthCheck` replace the machine, or delete it. See [Security troubleshooting](security/troubleshooting.md). |

The manager checks expiry against its own clock, so a manager clock that is wrong by the token's lifetime (60 minutes) also produces `expired` results; verify NTP on the management cluster nodes.

A callback the manager answered with `202` but the host never acted on, or a request the `Beskar7Machine` wrote that the host did not apply, is logged by the PhysicalHost controller, at Info, as `Ignoring an annotation that is not bound to the host's credentials; removing it`, with the host and the annotation key (`inspection-result-ref`, `provisioned-request`, `provision-failed-request` or `inspection-request`). Nothing else is logged: never the token, the binding or the value. The annotation had no binding, or a binding that does not match the host's `<host>-bootstrap-token` Secret: someone wrote it by hand; the boot nonce or the claiming machine changed between the callback and the reconcile (a callback from an earlier boot cycle or claim); the inspection report's ConfigMap was edited after the handler stored it; or the controller and a callback-only instance run different versions, so the callback wrote an annotation with no binding. Run the controller and every callback-only instance at the same version and, when upgrading, wait until no host is `Inspecting` or `Deploying`. The inspector got its `202` and does not send the report again, so the machine times out (`InspectionTimedOut`, `DeploymentTimedOut`) as it would for a callback that never arrived. An `inspection-request` the host removed is not lost the same way: the `Beskar7Machine` writes `inspect` and `inspect-complete` again, signed, in its next pass, for as long as the host has not moved on.

### 11. PhysicalHost in Error: `InsecureCABundleConflict` or `CABundleFetchFailed`

**Symptom:** the `PhysicalHost` is in `Error` and its `RedfishConnectionReady` condition is `False` with reason `InsecureCABundleConflict` or `CABundleFetchFailed`. Read the message:

```bash
kubectl get physicalhost <name> -n <ns> -o jsonpath='{.status.errorMessage}{"\n"}'
```

**`InsecureCABundleConflict`:** the message is `redfishConnection.insecureSkipVerify=true is mutually exclusive with caBundleSecretRef; choose one`. The spec sets both `insecureSkipVerify: true` and `caBundleSecretRef`. Remove one. See [Security Configuration](security/configuration.md#bmc-tls).

**`CABundleFetchFailed`:** the message is `CA bundle secret "<name>" not found in namespace "<ns>"` or `CA bundle secret "<name>" has no usable "ca.crt" or "tls.crt" data key`. The Secret must be in the host's namespace and hold the PEM CA in the key `ca.crt` (preferred) or `tls.crt`:

```bash
kubectl get secret <ca-bundle-secret> -n <namespace> -o jsonpath='{.data}' | jq 'keys'
```

Add the key and re-apply. A host that uses `caBundleSecretRef` also needs the credentials Secret to name that CA Secret; see [17](#17-physicalhost-reports-credentialsnotauthorized).

## Debugging Tools

### Enable Verbose Logging

```bash
kubectl edit deployment capb7-controller-manager -n capb7-system
```

Add the flag to the `manager` container's `args`:

```yaml
spec:
  template:
    spec:
      containers:
      - name: manager
        args:
        - --leader-elect
        - --zap-log-level=debug  # debug, info, error, or an integer for finer levels
```

### Watch Events

```bash
# Watch all events
kubectl get events -A -w

# Watch specific resource events
kubectl get events --field-selector involvedObject.name=<resource-name> -w
```

### Serial Console

Open the host's virtual console or serial-over-LAN session in its BMC. The inspector logs every step there. Watch the boot to debug:
- PXE boot failures
- Kernel panics
- Inspection script errors

### Network Capture

Capture network traffic to debug DHCP/PXE:
```bash
# On boot server
sudo tcpdump -i eth0 port 67 or port 68 or port 69 -w boot-debug.pcap

# Analyze with Wireshark
wireshark boot-debug.pcap
```

## Controller Logs Reference

The manager logs JSON, one object per line; the lines below show only the `msg` field, in the order a
healthy run produces them. Filter with `jq -r .msg`, or `grep` for the text. The `callback-server`
lines come from the instance serving the inspector's callbacks (the in-cluster manager, or a
callback-only instance on the provisioning network).

### Normal startup

```
starting manager
Starting EventSource            (one per watched kind and controller)
Starting Controller             (beskar7machine, physicalhost, beskar7cluster, beskar7machine-nodeproviderid)
Starting workers
```

### A host enrolls

```
Host available, transitioning to Available
```

### A machine provisions a host

```
Claiming available PhysicalHost
PhysicalHost claimed, triggering inspection
Successfully set boot source to PXE
Powered on system for inspection          (or: Restarted the host, which was already on, to boot the inspector)
Inspection boot triggered successfully
Received inspection report                 (callback server)
Inspection report accepted; signalled reconciler via annotation
Hardware validation passed
Applying inspection-request annotation: transitioning to Deploying
Provisioned callback accepted; signalled reconciler via annotation   (callback server)
Applying provisioned annotation: transitioning to Ready
```

### Failures

The reason a host or machine failed is in its conditions (`kubectl describe`); the log adds context.

```
# BMC unreachable: RedfishConnectionReady=False, reason BMCUnreachable; retried every 15 s
BMC unreachable (connection refused)

# Power operation rejected by the BMC
Failed to set power state

# Inspection timeout: the Beskar7Machine fails with InspectionTimedOut,
# message "Inspection did not complete within 10m0s"
Inspection timed out (terminal)
```

## Health Checks

### Controller Health

```bash
# Check controller is running
kubectl get deployment -n capb7-system capb7-controller-manager
# Should show: READY 1/1

# Check controller logs for errors
kubectl logs -n capb7-system deployment/capb7-controller-manager --tail=100 | grep -i error

# Check webhook is healthy
kubectl get endpoints -n capb7-system capb7-webhook-service
```

### PhysicalHost Health

```bash
# List all hosts
kubectl get physicalhost -o wide

# Check for hosts in error state
kubectl get physicalhost -o json | jq '.items[] | select(.status.state=="Error")'

# Check Redfish connectivity
kubectl get physicalhost -o json | jq '.items[] | select(.status.conditions[]? | select(.type=="RedfishConnectionReady" and .status=="False"))'
```

### Beskar7Machine Health

```bash
# List all machines
kubectl get beskar7machine -o wide

# Check for machines not ready
kubectl get beskar7machine -o json | jq '.items[] | select(.status.ready==false)'

# Check phases
kubectl get beskar7machine -o custom-columns=NAME:.metadata.name,PHASE:.status.phase
```

## Performance Issues

### Slow Reconciliation

**Symptom:** Resources take long time to update.

Each controller runs **one reconcile worker by default** (`--max-concurrent-reconciles=1`,
matching controller-runtime). With a single worker, reconciles are serialised — and
because every Redfish call carries a 30s timeout, **one unreachable BMC can occupy the
only worker and stall reconciles for healthy hosts**. That head-of-line blocking, not
raw throughput, is usually what "slow reconciliation" turns out to be.

Check whether a few unreachable BMCs are consuming the worker:

```bash
kubectl get physicalhosts -A -o custom-columns=\
NAME:.metadata.name,STATE:.status.state,ERROR:.status.errorMessage | grep -iv '<none>'
```

If so, raise concurrency so healthy hosts are not queued behind failing ones. Add the flag to the manager's `args` (the chart has no value for it; see [Deployment Best Practices → Performance tuning](deployment-best-practices.md#performance-tuning)):

```yaml
- --max-concurrent-reconciles=4
```

This is safe with respect to BMC load: controller-runtime never reconciles the same
object concurrently, so distinct workers always act on distinct `PhysicalHost`s — and
therefore distinct BMCs. Size it to your fleet; there is no benefit to setting it far
above the number of hosts you expect to reconcile in parallel.

### High CPU or memory usage

**Symptom:** the controller pod is throttled or `OOMKilled`.

```bash
kubectl top pod -n capb7-system
kubectl describe pod -n capb7-system -l control-plane=controller-manager | grep -A5 'Last State'
```

Raise the container's resources through `controllerManager.resources` in the Helm values, or edit the Deployment. The shipped defaults and the size overlays are listed in [Resource Planning](resource-planning.md).

### 12. CAPI Machine stuck at `Provisioned`, never reaches `Running` (Node not associated)

**Symptom:** beskar7 finishes provisioning — `Beskar7Machine.status.phase` is `Provisioned`, `ProviderID` is set, and the workload node even shows up in the workload cluster's `kubectl get nodes` — but the **CAPI `Machine`** (not the `Beskar7Machine`) never advances from `Provisioned` to `Running`.

```bash
# The CAPI Machine, not the Beskar7Machine:
kubectl get machine <machine-name> -o jsonpath='{.status.phase}'   # shows: Provisioned (not Running)
kubectl get machine <machine-name> -o jsonpath='{.spec.providerID}' # b7://<namespace>/<host-name>

# On the WORKLOAD cluster — what ProviderID did the node self-register?
kubectl --kubeconfig <workload.kubeconfig> get node <node> -o jsonpath='{.spec.providerID}'
# If this is e.g. "k3s://<hostname>" instead of "b7://<namespace>/<host-name>", that is the bug.
```

**First, read the `Beskar7Machine`'s `NodeProviderIDReady` condition** (#297). With `spec.setNodeProviderID: true` on the `Beskar7Cluster` the controller sets an empty Node `providerID` itself, and the reason says why it could not. No condition at all means the cluster has not opted in, or the manager runs without `--enable-node-provider-id` (Helm: `nodeProviderID.enabled`): turn both on, or use an image-side route below.

```bash
kubectl get beskar7machine <name> -o jsonpath='{.status.conditions[?(@.type=="NodeProviderIDReady")]}'
```

- `NodeNotFound`: no Node in the workload cluster is named after the `Machine`. Either it has not joined yet, or the distro names Nodes after the hostname (k3s, k0s on Kairos): use an image-side route below.
- `NodeProviderIDMismatch`: the Node registered a different providerID (the message names it). It cannot be changed in place; fix the bootstrap or image as below and re-provision.
- `WorkloadClusterUnreachable`: the controller has no client for the workload cluster. Check the `<cluster>-kubeconfig` Secret and that the control plane endpoint is reachable from the management cluster.

**Cause:** CAPI marks a `Machine` `Running` only after it matches the Machine's `spec.providerID` to a Node's `spec.providerID` (they must be **equal**). beskar7 stamps `b7://<namespace>/<host-name>` on the Machine, but the node's kubelet, left to its defaults, self-registers a different value (k3s uses `k3s://<hostname>`). The mismatch means CAPI never associates the Node, so the Machine never reaches `Running` — even though the node itself is healthy and `Ready`.

**Solution:** Tell the node's kubelet to register with the exact ProviderID beskar7 assigns — `b7://<namespace>/<host-name>` (the `<host-name>` is the **PhysicalHost** name) — via the per-machine bootstrap config. For k3s, add to the `k3s.args` in the bootstrap `#cloud-config`:

```yaml
k3s:
  enabled: true
  args:
    - "--kubelet-arg=provider-id=b7://<namespace>/<host-name>"
```

For kubeadm (CAPI `KubeadmConfig`/`KubeadmConfigTemplate`), set it under `nodeRegistration`:

```yaml
initConfiguration:    # (use joinConfiguration for worker/secondary nodes)
  nodeRegistration:
    kubeletExtraArgs:
      provider-id: "b7://<namespace>/<host-name>"
```

For k0s there is no working kubelet-flag route — the Kairos k0s provider drops `--kubelet-extra-args` — so use the image-side stage [`examples/kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/kairos-k0s-providerid-stage.yaml), which patches the Node right after it registers. For a plain kubelet, set `--provider-id` to the same value by your distro's mechanism. See [Beskar7Machine → ProviderID and Node association](beskar7machine.md#providerid-node-association) for the full contract.

> **Scaled deployments (`MachineDeployment` pools, multi-replica control planes).** A shared
> template cannot hard-code a per-host ProviderID, so since **contract v4.2** the inspector writes
> the correct value for each host to **`/oem/beskar7/provider-id`** (mode `0600`, root-owned, no
> trailing newline) during provisioning. A small stage in the **target image** reads that file, so
> one image and one template serve every replica — see
> [`examples/kairos-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/kairos-providerid-stage.yaml), verified
> end to end on Kairos v4.1.2 + k3s v1.34.8 (`Node.spec.providerID = b7://<ns>/<host>`).
>
> Two requirements are easy to get wrong, and both fail **silently**:
>
> 1. **The stage belongs in the image, in yip format — not in the bootstrap Secret as
>    `#cloud-config`.** A file beginning with `#cloud-config` has its top-level keys honored
>    (`hostname`, `users`, `k3s`) but its `stages:` block **ignored**; Kairos processes it as
>    `'<file>.0'` with `commands: 0` and logs nothing that looks like an error. A yip config
>    (top-level `name:` plus `stages:`) executes normally.
> 2. **It must run before k3s first starts.** `Node.spec.providerID` is immutable once a node
>    registers. A node that joins without the flag keeps the distro default (`k3s://<hostname>`)
>    and **cannot be corrected in place** — it has to be re-provisioned. Baking the stage into the
>    image guarantees the ordering; adding it after the fact does not.
>
> Requires a controller **and** inspector both at v4.2 or later — a v4.1 inspector ignores the new
> cmdline parameter and never writes the file, so the stage is a no-op and the Machine stays at
> `Provisioned`. Check with `cat /oem/beskar7/provider-id` on the host; when the stage has run it
> also leaves `/oem/.beskar7-providerid-applied`.

### If no Node appears because the host never left the inspector

**Symptom:** the `Beskar7Machine` is `Provisioned` and its `PhysicalHost` is `Ready`, but no Node ever
registers, and the host's console (serial or BMC KVM) still shows the inspector. After
`beskar7-inspector: bootstrap data received, provisioning` it ends with
`beskar7-inspector: run failed: exhausted retries; last error: …` (or `callback returned HTTP …`),
and there is no `provisioned-complete callback accepted` line.

**Cause:** the inspector reboots into the deployed OS only once the controller has acknowledged
`POST /api/v1/provisioned` ([contract §9.1 step 6](inspector-contract.md#91-required-steps)), and it
retries that call for about 2.5 minutes. Here the call reached the controller — that is why the host is
`Ready` — but no response got back within those retries, because of a network partition or a callback
server that went away right after it took the report. The inspector stopped without rebooting. The disk
is complete, join config included, and nothing boots it.

**Solution:** a `MachineHealthCheck` replaces the machine by itself: `nodeStartupTimeoutSeconds` counts
from when the machine went `Provisioned` (45 minutes with the recommended value), and the replacement
re-provisions the host. To keep the deployment instead, power-cycle the host through its BMC. It boots
the deployed OS from the disk and the node joins as it would have; if the host network-boots instead,
clear its one-time boot override on the BMC and power-cycle it again. Do this only while the
`PhysicalHost` is `Ready`: on a host still `Deploying` the controller never recorded the call, and the
node that boots would have no provisioned `Machine` behind it.

### If the ProviderID matches and the Node still never appears

A mismatch is the common cause, but if `Node.spec.providerID` is correct and the Machine still
never reaches `Running`, the Node is not registering at all — the OS booted but the distro never
started, or it cannot reach the control plane.

beskar7 cannot detect this: observing the workload Node requires the workload kubeconfig, which an
infrastructure provider does not hold (see [Inspector contract §13](inspector-contract.md)). CAPI models it with
`MachineHealthCheck.spec.checks.nodeStartupTimeoutSeconds` — **recommended `2700` (45m)** — which
remediates a machine that never produced a Node. That clock covers provisioning as well as the
join: until the Machine's `InfrastructureReady` turns `True`, CAPI counts from the Machine's creation
(or the control plane's initialisation), so a value shorter than a whole provisioning run replaces
machines that are still being inspected or deployed. See
[`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/machinehealthcheck.yaml),
[Beskar7Machine → Remediating with a `MachineHealthCheck`](beskar7machine.md#remediating-with-a-machinehealthcheck),
and [Upgrading](upgrading.md) if you have an older `cluster.x-k8s.io/v1beta1`-shaped
`MachineHealthCheck` to convert.

Note that remediation is **destructive**: CAPI deletes the Machine and beskar7 re-provisions the
host with a whole-disk overwrite. Keep `spec.remediation.triggerIf` (`unhealthyLessThanOrEqualTo` /
`unhealthyInRange`) set so a fleet-wide fault (a bad image digest, an unreachable boot server)
cannot put the whole pool into a reprovision loop.

A `Beskar7Machine` that beskar7 itself marks terminally failed (see
[Beskar7Machine → Terminal failures](beskar7machine.md#terminal-failures)) surfaces as
`InfrastructureReady=False` on the owning `Machine`, and one that failed while provisioning never
produces a Node either, so `nodeStartupTimeoutSeconds` remediates it. A `MachineHealthCheck` never sees
the reason, though: a machine that is still being inspected or deployed, or waiting for a host or for
its BMC ([`WaitingForBMC`](#15-beskar7machine-reports-waitingforbmc)), reads exactly the same. Only
the timeouts separate a failure from a slow run, which is why both — `nodeStartupTimeoutSeconds` and
the `timeoutSeconds` of an `unhealthyMachineConditions` entry on `InfrastructureReady` — have to
outlast a whole provisioning run.

### 13. k0s control plane never forms: joins hang, or a joiner became its own cluster

**Symptoms:** a `KairosControlPlane` with `distribution: k0s` stays at one ready replica. On the
init node `k0s etcd member-list` shows a second member, and etcd logs `ReadIndex response took too
long`; every later joiner's `k0scontroller` retries its join forever. In the other form, a joiner
is `Ready` but `k0s kubectl get nodes` run on it lists only itself, and its CA differs from the init
node's.

**Cause:** the image has no start gate. beskar7's whole-disk image installs itself from the
recovery partition on its first boot, and Kairos applies the CAPI cloud-config on that boot too, so
a joiner registers as a voting etcd member from the installer and is then rebooted by it — a
two-member etcd with one dead voter never regains quorum. Separately, the Kairos k0s provider
starts k0s a few seconds before it writes k0s's arguments; a bare `k0s controller` initialises a
cluster of its own and k0s never attempts a join once a CA exists. Neither is reachable on k3s.

**Solution:** bake [`examples/kairos-k0s-start-gate.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/kairos-k0s-start-gate.yaml)
into the image as `/oem/05_beskar7_k0s_gate.yaml` ([Building a target image → k0s: the start
gate](building-images.md#k0s-the-start-gate)) and run a cluster-api-provider-kairos that writes
`/etc/k0s/.capi-args-ready` (commit `3698d55` on `fix/generic-infrastructure-provider`). Then
re-provision: delete the affected Machines (or let a `MachineHealthCheck` remediate). There is no
in-place fix — a node that has initialised its own CA will not join, and a dead etcd voter has to
be removed from the init node with `k0s etcd leave --peer-address <addr>` before it will accept
new members.

**Verify on a provisioned host:** `/etc/k0s/.capi-args-ready` exists; `systemctl show k0scontroller
-p ConditionResult -p NRestarts` prints `yes` and `0`; and the install boot's journal — the machine-id
directory under `/var/log/journal/` that is not the current one — has no k0s output:
`sudo journalctl -D /var/log/journal/<other-id> -o cat | grep -c 'k0s\['` is `0`. Before the gate,
that journal is where the premature join showed up.

### 14. Reconcile errors storm with `the object has been modified`: two full managers share a namespace

**Symptom:** the manager logs hundreds of lines a minute like
`Operation cannot be fulfilled on physicalhosts.infrastructure.cluster.x-k8s.io "<host>": the object has been modified; please apply your changes to the latest version and try again`,
`PhysicalHost.Status.Bootstrap.URL` flips between two values, or a host is claimed by a
Beskar7Machine, released and claimed again by another.

**Cause:** two manager instances are running every controller against the same namespaces. The usual
way to get there is a second copy started on the boot server so that PXE-booting hosts can reach the
callback endpoints ([iPXE setup → callback-only instance](ipxe-setup.md#management-cluster-off-the-provisioning-network-a-callback-only-instance)),
but started as a full manager. Two Beskar7Machine controllers then race for hosts, and if their
`--bootstrap-url-base` values differ each rewrites `PhysicalHost.Status.Bootstrap.URL` to its own
value, forever. Leader election does not protect against this: the
out-of-cluster copy runs with `--leader-elect=false` because it has no in-cluster namespace to hold
the lease in.

**Solution:** restart the second copy with `--controllers=none`. It keeps serving `/boot`,
`/api/v1/inspection`, `/api/v1/bootstrap` and `/api/v1/provisioned` and registers no reconciler, so
the conflicts stop as soon as it comes back. Give both instances the same `--bootstrap-url-base`: the
in-cluster controller writes that value into `PhysicalHost.Status.Bootstrap.URL` and the callback-only
instance renders it into the iPXE cmdline.

### 15. Beskar7Machine reports `WaitingForBMC`

**Symptom:** the `Beskar7Machine` has `InfrastructureReady=False` with reason `WaitingForBMC`, and its
`PhysicalHost` is in `Error` with `RedfishConnectionReady=False`, reason `BMCUnreachable`, message
`BMC unreachable (connection refused); retrying every 15s` or similar. (If the host's reason is
`CredentialsNotAuthorized` instead, see
[17](#17-physicalhost-reports-credentialsnotauthorized).)

**Cause:** the controller cannot reach the host's BMC at the network level — a refused or reset
connection, no route, a DNS failure, a timeout, or a 502/503/504 from a BMC that is still starting.
A DNS failure that persists can be a short in-cluster name: a BMC hostname is resolved as an
absolute name, without the cluster search path, so `mock-redfish.my-ns.svc` must be
written `mock-redfish.my-ns.svc.cluster.local`, in the host's address and in the credentials Secret's
`bmc-addresses`. Another cause: BMCs that are reachable only through a
proxy in the manager's environment (`HTTP_PROXY`/`HTTPS_PROXY`) are contacted directly, because the
environment's proxy is never used for BMC connections. Set `--bmc-proxy` (Helm:
`bmcProxy`); see [Reaching BMCs through a proxy](security/configuration.md#reaching-bmcs-through-a-proxy).
This is not a terminal failure: `status.phase` is not `Failed`, the host retries every 15 seconds, and
the machine carries on by itself on the first attempt that connects. A host that was already
`Inspecting`, `Deploying` or `Ready` keeps that state through the outage (only its condition changes)
and goes on with its provisioning, so a machine whose host got that far never shows this reason.

**Solution:** nothing to delete. If the outage does not clear, check the path from the controller pod to
the BMC (the checks under [PhysicalHost never reaches Available](#4-physicalhost-never-reaches-available) → BMC
Not Reachable apply). A `MachineHealthCheck` cannot tell this reason from a terminal one, so its
timeouts decide whether it waits. The recommended ones
([`examples/machinehealthcheck.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/machinehealthcheck.yaml)) wait as long as the machine
can still finish provisioning within `nodeStartupTimeoutSeconds` (45 minutes, counted from the Machine's
creation or the control plane's initialisation); a longer outage gets the machine replaced, which costs
the host nothing, because this reason only appears before inspection starts. See
[Beskar7Machine → A BMC outage is not a terminal failure](beskar7machine.md#a-bmc-outage-is-not-a-terminal-failure).
If the BMC is gone for good, delete the machine with the `force-release` annotation
([State Management → Force release](state-management.md#force-release)).

### 16. k0s worker goes `NotReady` after a reboot and never rejoins: `another k0s process is still running`

**Symptom:** a k0s worker that joined normally at provisioning is `NotReady` after its first reboot
and stays that way. On the host, `k0sworker` restarts every few seconds and its journal repeats
`failed to initialize runtime config: another k0s process is still running`, while
`systemctl is-active k0scontroller` prints `active` on what is a worker, and `/run/k0s/` holds a
controller's `etcd.pid` and `kube-apiserver.pid`. Control-plane nodes come back normally.

**Cause:** the image was built with [`examples/kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.15.1/examples/kairos-k0s-providerid-stage.yaml)
from beskar7 v0.4.4 through v0.7.0 — every release that shipped it — whose
`beskar7-k0s-providerid.service` carried `Wants=k0scontroller.service`. The Kairos k0s image ships
both k0s unit files on every node and only *disables* the one a node does not run, and `Wants=`
starts a disabled unit. On a worker that brings up a stand-alone `k0s controller`, which takes k0s's
runtime lock before `k0sworker` can. On the first boot the [start gate](#13-k0s-control-plane-never-forms-joins-hang-or-a-joiner-became-its-own-cluster)
skips it, because `/etc/k0s/.capi-args-ready` is not written yet — by milliseconds. Kairos keeps
`/etc/k0s` across reboots, so from the second boot on the marker is already there and the controller
starts.

**Solution:** rebuild the image with the current stage, which orders after the k0s units with
`After=` and never pulls them in, and re-provision. To bring a running worker back without
re-imaging, stop the stray controller — `sudo systemctl stop k0scontroller` — and `k0sworker`'s own
restart takes the lock and rejoins within seconds. That lasts until the next reboot. To fix a node in
place, replace `/oem/10_beskar7_providerid.yaml` **and** delete the `Wants=` line from
`/etc/systemd/system/beskar7-k0s-providerid.service`: `/etc/systemd` persists too, and the next boot
starts the unit it finds there before the stage rewrites it, so fixing `/oem` alone costs one more
failed boot.

**Verify on the host after a reboot:** `systemctl show k0scontroller -p WantedBy` is empty,
`journalctl -b -u k0scontroller` has no lines at all, `k0sworker` is `active`, and
`/run/k0s/etcd.pid` does not exist.

### 17. PhysicalHost reports `CredentialsNotAuthorized`

**Symptom:** the `PhysicalHost` has `RedfishConnectionReady=False` with reason
`CredentialsNotAuthorized`, and a message starting `BMC credentials not sent:`. An unclaimed or
`InUse` host is in `Error`; an `Inspecting`, `Deploying` or `Ready` host keeps its state. A
`Beskar7Machine` holding it reports `InfrastructureReady=False (WaitingForBMC)`. The BMC is never
contacted. Typical right after upgrading from a release before v0.9.0 (or before v0.10.0, for a host that sets `caBundleSecretRef`), or
after hand-creating the credentials Secret on the target of a `clusterctl move`.

**Cause:** the Secret `spec.redfishConnection.credentialsSecretRef` names does not authorise sending
its credentials to this host's `spec.redfishConnection.address`. The message says
which of these it is:

- The Secret has no `beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses` annotation (every Secret
  written before v0.9.0).
- The annotation does not list the address's host, or one of its entries is malformed (then it
  authorises nothing; the message gives the entry's position).
- The address is `http://`, or the host sets `insecureSkipVerify: true`, and the Secret lacks
  `beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"`.
- The host sets `caBundleSecretRef`, and the Secret's
  `beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret` annotation is missing or names a different
  CA Secret. The message names the host's `caBundleSecretRef`, never what the
  annotation holds.
- The address is not an `http://`/`https://` URL with a host, or it carries `user:password@`, a
  query (`?`) or a fragment (`#`).

**Solution:** first check that the address is really this host's BMC — someone able to edit
`PhysicalHost` objects may have re-pointed it, and this refusal is what kept the password from them:

```bash
kubectl get physicalhost <host> -n <ns> -o jsonpath='{.spec.redfishConnection.address}{"\n"}'
```

If it is, annotate the Secret (list the BMC's IP, a CIDR, its hostname, or a `*.suffix` covering it;
matching is literal; prefer IP addresses or fully-qualified names — a listed name is resolved as an
absolute DNS name, without the cluster search path, so an in-cluster Service must be written
`<service>.<namespace>.svc.cluster.local` in both the address and the list):

```bash
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses="10.20.0.0/24"
# only for http:// addresses or insecureSkipVerify: true
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport=true
# only for hosts with caBundleSecretRef: the CA Secret their BMCs present
kubectl annotate secret <credentials-secret> -n <ns> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret=<ca-secret>
```

Check a host's `caBundleSecretRef` the same way you checked its address: someone able to edit the host
may have pointed it at a CA whose key they hold. Name the CA Secret your BMCs really chain to, not the
one the host names.

The controller watches the Secret, so the host reconnects within seconds and a waiting machine
carries on; nothing is reprovisioned and no machine needs deleting. If the address is not a BMC you
recognise, fix the `PhysicalHost` instead and find out who changed it. See
[PhysicalHost → Binding the credentials to their BMC](physicalhost.md#binding-the-credentials-to-their-bmc).

### 18. Beskar7Machine reports `WaitingForTargetImageDigest`

**Symptom:** a `Beskar7Machine` that sets `spec.targetImageDigestURL` has `InfrastructureReady=False` with
reason `WaitingForTargetImageDigest` (and so `Ready=False`), claims no `PhysicalHost`, and its message names
the checksum server's host and one reason, for example
`Cannot resolve spec.targetImageDigestURL, retrying: sums.example.com: HTTP 404`.

**Cause:** the controller could not turn the checksum file into the image's digest, and tries again after 30
seconds, then 1, 2, 4 and every 5 minutes. This is not a terminal failure, and nothing is held for it: no
host is claimed until the digest resolves. The reason says which:

| Message | What to check |
|---|---|
| `HTTP 404` (or another code) | The URL. Only a `200` is accepted. |
| `no entry for "<name>"` | The file has no line for `<name>`, the last path segment of `spec.targetImageURL`. The name must match exactly: a line for `images/<name>` does not, and neither does `<name>.sig`. A file of one bare 64-hex digest needs no name. |
| `conflicting entries for "<name>"` | Two lines for `<name>` with different digests. |
| `the entry for "<name>" is not a SHA-256 digest` | The line for `<name>` has something other than 64 hex characters (a SHA-512 sum, a truncated or mistyped digest). |
| `checksum file too large (limit 64 KiB)` | The URL is not a checksum file, or it lists far too much. |
| `TLS certificate not trusted` / `is for a different host` / `is expired or not valid` | The server's certificate does not verify against the manager's system roots, for that host name. There is no way to add a CA for this fetch: put the checksum file on a server whose certificate chains to a root the manager image trusts. |
| `not an HTTPS server` | The URL says `https://` and the server answers in clear text. |
| `redirect to another host refused` / `more than 3 redirects` | The server sends the controller somewhere else. Redirects are followed only within the same scheme, host and port; use the final URL. |
| `timed out after 10s`, `cannot connect`, `cannot resolve the host name` | The path from the manager pod to the server. With the chart's NetworkPolicy on (`networkPolicy.enabled`, off by default), egress is open on TCP 443, 6443, 8443, 80 and 8000 only; a checksum server on another port needs a policy of your own ([Security Configuration → NetworkPolicy](security/configuration.md#networkpolicy)). The manager's `HTTPS_PROXY` and `NO_PROXY` apply. |
| `targetImageDigestURL must not contain credentials`, `is not an https URL` | The URL carries `user:password@` or is not `https://`. |

Each failed attempt is also counted by kind in `beskar7_controller_target_image_digest_resolutions_total`, so an
alert can fire without anyone reading the message ([Metrics → Target Image Digest Metrics](metrics.md#target-image-digest-metrics)).

The message never repeats what the server sent, so a surprising answer has to be looked at from outside:

```bash
kubectl get beskar7machine <name> -n <ns> -o jsonpath='{.spec.targetImageURL}{"\n"}{.spec.targetImageDigestURL}{"\n"}'
curl -sS "<targetImageDigestURL>"
```

**Solution:** fix the file or the URL. Changing `spec.targetImageDigestURL` retries at once. Fixing the file is
picked up at the next attempt, up to 5 minutes later; restarting the manager retries at once. Nothing needs to be
deleted. A `MachineHealthCheck` sees this like any other time before the machine is `Ready`, so its
`nodeStartupTimeoutSeconds` decides how long it waits. See
[Beskar7Machine → Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl).

A machine that already holds a host keeps the digest it pinned when you change the URL, and logs
`keeping the pinned digest`; to use the new URL, delete the machine and let its owner replace it.

### 19. Deleting a Beskar7Machine takes up to two minutes

**Symptom:** a `Beskar7Machine` that is being deleted (and with it the `Machine` that owns it) stays in `Terminating` for tens of seconds, up to two minutes, and its `PhysicalHost` still names it as `spec.consumerRef`, in state `Ready`. The `Beskar7Machine` carries the annotation `infrastructure.cluster.x-k8s.io/release-power-off-requested-at`.

**Cause:** nothing is wrong. The controller asked the host's BMC for a graceful shutdown and is waiting for the host to read `Off` before it releases the claim, so that the next machine to claim the host cannot race a power-off still in flight, and a host that ignored the request does not stay on with its kubelet running. See [Beskar7Machine → Deletion](beskar7machine.md#deletion). The controller reads the power state every 5 seconds and:

| What happens | Result |
|---|---|
| The host reads `Off` | The host is released at once. This is the usual case; the wait is as long as the OS takes to shut down. |
| The host is still on 90 seconds after the request | `ForcePowerOff` is sent once (log: `Released host did not act on the graceful shutdown; forcing it off`) and the host is released. |
| The BMC cannot be reached, or refuses `ForcePowerOff` | Retried every 5 seconds. 30 seconds after the 90 the host is released anyway (log: `Could not confirm the released host is off in time; releasing it anyway`). The host may still be on: power it off out-of-band. |

**Solution:** none is needed. If the BMC is permanently unreachable, skip the wait with the [force-release annotation](state-management.md#force-release) before deleting the machine. A machine that was deleted while `Inspecting`, `Deploying` or in `Error` is forced off and released at once and never waits.

## Getting Help

If you can't resolve your issue:

### 1. Gather Information

```bash
# Controller logs
kubectl logs -n capb7-system deployment/capb7-controller-manager > controller-logs.txt

# Resource dumps (status and conditions only; do not include Secrets)
kubectl get physicalhost -A -o yaml > physicalhosts.yaml
kubectl get beskar7machine -A -o yaml > beskar7machines.yaml

# Events
kubectl get events -A > events.txt

# Redfish test (prompts for the BMC password)
curl -k -u <user> https://<bmc-address>/redfish/v1/ > redfish-test.json
```

### 2. Open an Issue

https://github.com/beskar7/beskar7/issues

Include:
- beskar7 version
- Kubernetes version
- Hardware details (vendor, BMC version)
- What you were trying to do
- What happened instead
- Logs and resource dumps
- Steps to reproduce

### 3. Community Support

- GitHub Discussions: https://github.com/beskar7/beskar7/discussions
- Search the existing issues for similar problems: https://github.com/beskar7/beskar7/issues

## Best Practices

### Avoid Common Mistakes

1. **Install Cluster API first.** The controller needs the `cluster.x-k8s.io/v1beta2` API.
2. **Provide a serving certificate.** Install cert-manager, or set `certManager.enabled: false` in the chart to use its self-signed certificate.
3. **Don't use production hardware for testing** - Test with dedicated hardware first
4. **Don't ignore inspection reports** - They show real hardware capabilities
5. **Don't set unrealistic hardware requirements** - Match to your actual hardware

### Test Incrementally

1. Deploy controller
2. Register ONE PhysicalHost
3. Verify it becomes Available
4. Create ONE Beskar7Machine
5. Monitor inspection process
6. Verify provisioning completes
7. THEN scale up

### Monitor Actively

```bash
# Watch everything
watch kubectl get physicalhost,beskar7machine -o wide

# Follow logs continuously
kubectl logs -n capb7-system deployment/capb7-controller-manager -f
```

## FAQ

**Q: Why does my PhysicalHost stay in `Error` for minutes after I fixed its BMC settings?**
A: A Redfish failure that needs something to change — a wrong address, wrong credentials, a rejected certificate — backs off exponentially, up to 30 minutes between attempts, so the host keeps the error for a while after you fix it. Edit the `PhysicalHost` or its credentials Secret to wake the controller at once. A BMC that is merely unreachable is different: it is retried every 15 seconds and enrols on the first attempt that connects.

**Q: Inspection keeps timing out, can I increase the timeout?**
A: Yes. Raise the manager's `--inspection-timeout` flag (default `10m`) for hardware with a slow POST. `--deployment-timeout` (default `20m`) covers the image-write phase separately. The Helm chart has no value for either flag; add it to the Deployment's `args` (see [Deployment Best Practices → Performance tuning](deployment-best-practices.md#performance-tuning)).

**Q: Can I manually trigger inspection again?**
A: Delete and recreate the Beskar7Machine to trigger new inspection.

**Q: How do I reset a PhysicalHost?**
A: Delete the Beskar7Machine that claimed it. The host is released and returns to `Available`, or goes through `Cleaning` first when its `spec.cleaning.mode` is `Metadata`.

**Q: Controller logs are too verbose, how do I reduce them?**
A: Remove the `--zap-log-level` override, or set it back to `info`.

---

**Still stuck?** Open an issue: https://github.com/beskar7/beskar7/issues
