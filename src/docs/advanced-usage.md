# Advanced Usage

Features beyond "register a host, claim a host". Provisioning is always the same path: iPXE boot into the inspector, which writes a digest-pinned image and injects a per-host cloud-config. See [Architecture](architecture.md#inspection-workflow) and the [inspector contract](inspector-contract.md).

## Bootstrap data

The Secret that `Machine.spec.bootstrap.dataSecretName` names must hold a Kairos `#cloud-config` under the key `value`. The inspector fetches it from the manager and writes it byte for byte into the image's `COS_OEM` partition. For Ubuntu, Debian and RHEL-like images, the Secret holds normal cloud-init user-data instead: see [Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: node-bootstrap
  namespace: default
stringData:
  value: |
    #cloud-config
    # your Kairos config here
```

[`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k3s-node.yaml) has a full, tested config. If the Secret does not exist, the machine sets `BootstrapDataReady=False` with reason `BootstrapDataUnavailable` and stops retrying.

The host fetches it from `--bootstrap-url-base`. The default is a cluster-internal `.svc` address that PXE-booting hosts cannot reach, so set it to one they can. The manager logs a warning at start-up if it is still internal.

- Helm: set `bootstrap.urlBase`.
- `clusterctl init`: set `BESKAR7_BOOTSTRAP_URL_BASE`.
- kustomize: override the `--bootstrap-url-base` argument.

If you front the manager with a load balancer, the serving certificate must cover its name. See [iPXE Setup](ipxe-setup.md).

## Hardware requirements

Set minimums, and a machine whose inspection report falls short fails with `HardwareRequirementsNotMet`. The failure is terminal: lower the requirement or use other hardware, then recreate the machine.

```yaml
spec:
  hardwareRequirements:
    minCPUCores: 8       # summed across all CPUs
    minMemoryGB: 64      # summed across all DIMMs
    minDiskGB:   500     # summed across all disks
```

From v0.17.0, `pciDevices` asks for PCI devices by vendor, device or class. See [PCI device requirement](beskar7machine.md#pci-device-requirement). For example, a GPU worker with two NVIDIA 3D controllers:

```yaml
spec:
  hardwareRequirements:
    minMemoryGB: 256
    pciDevices:
      - vendorID: "10de"
        classCode: "0302"
        minCount: 2
```

Memory capacities are parsed from `GB`, `GiB`, `MB`, `MiB`, `TB` and `TiB`. Fractions are truncated to whole GB.

## Matching hardware at claim

By default the minimums are checked only after the claim. With `matchAt: Claim`, the machine claims only a host whose stored report already meets them. If none does, it waits with `NoMatchingPhysicalHost`, which is not terminal. An [onboarding run](physicalhost.md#onboarding) gives a host a report before its first claim. See [Matching hardware at claim](beskar7machine.md#matching-hardware-at-claim-hardwarerequirementsmatchat-claim).

```yaml
spec:
  hardwareRequirements:
    minCPUCores: 4
    minMemoryGB: 16
    matchAt: Claim
```

## Failure domains

`Beskar7Cluster` publishes the distinct `topology.kubernetes.io/zone` labels of the `PhysicalHost`s in its namespace as `status.failureDomains`. Hosts without the label are not in any domain.

```yaml
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHost
metadata:
  name: server-01
  labels:
    topology.kubernetes.io/zone: rack-1
spec:
  redfishConnection:
    address: "https://192.168.1.100"
    credentialsSecretRef: "bmc-credentials"
```

## Force-release a stuck host

A normal delete clears the boot override, shuts the host down and clears `consumerRef`. Use force-release only when the BMC is permanently unreachable. It skips the BMC steps and returns the host to `Available` at once, with whatever boot source and power state the BMC has, so clean those up out of band.

```bash
kubectl annotate beskar7machine <name> -n <namespace> \
  infrastructure.cluster.x-k8s.io/force-release=true
kubectl delete beskar7machine <name> -n <namespace>
```

Without the annotation, an unreachable BMC holds the delete for at most 2 minutes once it has accepted the shutdown. See [State management → Force release](state-management.md#force-release).

## See also

- [iPXE Setup](ipxe-setup.md)
- [Security Configuration](security/configuration.md)
- [Beskar7Machine](beskar7machine.md)
- [API Reference](api-reference.md)
