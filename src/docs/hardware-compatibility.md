# Hardware Compatibility

> **Audience:** Operators

This document describes beskar7's hardware compatibility and requirements.

## Overview

A host has to be compatible in two places:

- **Its BMC**, which the controller drives over Redfish. See
  [BMC requirements](#bmc-requirements) and [Vendor compatibility](#vendor-compatibility).
- **Its NIC and storage controller**, which the inspector (the initramfs the
  host network-boots into) needs a driver for. Without one it cannot call back,
  or cannot find a disk to write. See [Host hardware](#host-hardware-nics-and-storage).

beskar7 has no vendor-specific code paths. It uses a small part of the standard Redfish
`ComputerSystem` resource:

- **Power control:** `ComputerSystem.Reset` with `On`, `GracefulShutdown`, `ForceOff` and
  `ForceRestart`, and the `PowerState` property.
- **One-time PXE boot:** `Boot.BootSourceOverrideTarget = Pxe` with
  `BootSourceOverrideEnabled = Once`, cleared with `Disabled` and `None`.
- **System information:** `Manufacturer`, `Model`, `SerialNumber` and `Status`.
- **Network addresses:** the system's `EthernetInterfaces`, with `NetworkInterfaces` as a fallback.

When a BMC exposes more than one system, beskar7 uses the first one. Whether a given BMC
implements these operations correctly is a firmware question; see
[Vendor compatibility](#vendor-compatibility) for what has been tested.

## Requirements

### BMC requirements

Your server's BMC must provide:

1. **The Redfish API**, with a `ComputerSystem` that supports the operations listed above.
2. **Network access** from the manager pod to the address in `spec.redfishConnection.address`
   (HTTPS on port 443 unless the address names another port).
3. **A credentials Secret** that authorises that address; see
   [Security Configuration](security/configuration.md#where-the-credentials-may-go).

### Network requirements

1. **BMC network:** the manager can reach each BMC.
2. **Provisioning network:** the host can PXE-boot, reach your boot server, and reach the manager's
   callback endpoint (HTTPS, port 8082 by default).
3. **Optional:** separate networks for management, provisioning and production.

See the [iPXE Setup Guide](ipxe-setup.md) for network architecture examples.

### Host requirements

1. **Provisioning NIC:** must use a driver the inspector ships, and be able to PXE-boot.
2. **Target disk controller:** must use a driver the inspector ships.
3. **Architecture:** the inspector is an `x86_64` binary.

See [Host hardware](#host-hardware-nics-and-storage) for the driver list.

## Vendor compatibility

beskar7 contains no code that branches on the BMC vendor, so any BMC that implements the
operations above to spec is expected to work. That expectation is a design property, not a test
result. **No physical vendor BMC has been validated**, and the repository lists no vendor or model as
tested. Pilot on a small number of hosts before you commit a fleet.

### What has actually been validated

beskar7's Redfish surface is tested against three things, none of which is a physical vendor BMC:

- **A stateful fake** (`internal/redfishmock`) that emulates Dell, HPE, Lenovo, Supermicro and
  generic service roots, used for claim, power, boot-override and release state-machine tests.
- **The DMTF reference mockup** (`public-rackmount1`, vendored under
  `internal/redfish/testdata/corpus/`), walked by the real gofish client to catch parsing and
  link-navigation regressions.
- **sushy-tools** (a libvirt-backed Redfish emulator), used for the end-to-end provisioning loop:
  claim, PXE, inspect, whole-disk write, callback, `Ready` node.

Emulators follow the spec, which is why they cannot show the firmware quirks real BMCs have.

### Reported from real hardware

One field report exists against a physical BMC. It was a failure, not a validation.

**AMI MegaRAC SP-X** (Redfish `1.15.1`, schema bundle `2022.1`) returns
`ComputerSystem.OperatingSystem` as a link object (`{"@odata.id": "…"}`), which is how Redfish
models that property. Every release up to and including `v0.7.0` used a Redfish client that typed it
as a plain string, so every read through `Systems()` failed with
`json: cannot unmarshal object into Go struct field .OperatingSystem of type string`, and the
`PhysicalHost` went to `Error` before inspection could start. Release `v0.8.0` fixed it
([#218](https://github.com/beskar7/beskar7/issues/218)) by moving to a client that treats the property
as a link, and a regression test now covers it. Any BMC that returns the property as the spec
describes would have hit it.

### One-time boot override

beskar7 sets `BootSourceOverrideEnabled=Once` for the provisioning boot. When the host is provisioned and when its machine is released, it
clears the override (`Disabled` with target `None`). Spec-strict Redfish implementations, sushy-tools
among them, reject a clear that sends only `Disabled`, so beskar7 sends both fields.

### Reporting real-hardware results

Validation reports are the fastest way to add a real result here. [Open an
issue](https://github.com/beskar7/beskar7/issues) with the vendor, BMC model, firmware revision,
and what did or did not work.

## Host hardware: NICs and storage

The BMC only powers the host and points it at the network. Everything after
that runs inside the
[inspector](https://github.com/beskar7/beskar7-inspector): it brings up a
NIC to call the controller back, reports the hardware, and writes the OS image to
a disk. It can only use the hardware it ships drivers for.

**Use inspector `v0.3.4` or later on physical servers.** Releases before
`v0.3.3` shipped only the `virtio`, `e1000` and `e1000e` NIC drivers and neither
`nvme` nor `sd_mod`. On most physical servers they found no NIC at all, and SATA,
SAS, RAID and NVMe disks stayed invisible
([beskar7-inspector#54](https://github.com/beskar7/beskar7-inspector/issues/54)).
`v0.3.4` also reports a missing target disk to the controller at once, instead of
leaving the machine to time out (see [When a driver is missing](#when-a-driver-is-missing)).
Your boot server serves its own copy of `vmlinuz` and `initrd.img`, so an
older copy keeps booting until you replace it. Take the new pair from the
[inspector releases](https://github.com/beskar7/beskar7-inspector/releases)
or from the image `ghcr.io/beskar7/beskar7-inspector:contract-v<N>`, whose tag names the contract
your controller speaks (`v4.6` for beskar7 `v0.15.1`; see
[Upgrading](upgrading.md#matching-the-inspector-to-the-controller)).

### Supported drivers

As of inspector `v0.3.4` (the set is unchanged since `v0.3.3`). The authoritative list is the inspector's
[`modules.list`](https://github.com/beskar7/beskar7-inspector/blob/main/modules.list).

| Kind | Families | Drivers |
|---|---|---|
| Storage | SATA (AHCI; legacy Intel PIIX/ICH) | `ahci`, `ata_piix` |
| | NVMe | `nvme` |
| | SAS HBAs and RAID: Broadcom/LSI MegaRAID (Dell PERC and others), SAS2/SAS3 HBAs, SAS4 Tri-Mode; Microchip SmartPQI (HPE Smart Array Gen10+); HPE Smart Array before Gen10; Adaptec | `megaraid_sas`, `mpt3sas`, `mpi3mr`, `smartpqi`, `hpsa`, `aacraid` |
| | Virtual: virtio, VMware PVSCSI | `virtio_blk`, `virtio_scsi`, `vmw_pvscsi` |
| Network | Intel 1/2.5/10/25/40/100GbE | `e1000`, `e1000e`, `igb`, `igc`, `ixgbe`, `i40e`, `ice` |
| | Broadcom NetXtreme, NetXtreme II, NetXtreme-C/E | `tg3`, `bnx2`, `bnx2x`, `bnxt_en` |
| | NVIDIA/Mellanox ConnectX-3 and ConnectX-4+ | `mlx4_en`, `mlx5_core` |
| | Realtek | `r8169` |
| | Marvell/QLogic FastLinQ, Emulex OneConnect, Marvell/Aquantia AQtion, AMD/Solarflare, Chelsio T4–T6, Cisco UCS VIC | `qede`, `be2net`, `atlantic`, `sfc`, `cxgb4`, `enic` |
| | Virtual: virtio, VMware vmxnet3 | `virtio_net`, `vmxnet3` |

SATA, SAS and RAID volumes all appear through `sd_mod`, which ships too. Drivers
that need device firmware (Broadcom, QLogic, and some Realtek, Chelsio and Intel
parts) get it from the image. The firmware's licence texts ship with it, at
`/lib/firmware/LICENSES/` in `initrd.img`.

To check a host before you enroll it, boot any Linux live image on it and run
`lspci -k`. The `Kernel driver in use` line under its NIC and its storage
controller should name a driver from the table.

### What has been validated

The same caveat as for BMCs applies: the inspector has been boot-tested only on
QEMU's emulated hardware — NVMe, AHCI, PIIX, PVSCSI and MegaRAID controllers, and
igb, e1000e, e1000, vmxnet3 and virtio NICs. The other drivers are the kernel's
upstream drivers and **have not been validated on physical hardware**, and nor
has firmware loading on a real card. Pilot on a few hosts first.

### When a driver is missing

Watch the host's console (the BMC's virtual console or serial-over-LAN). The
inspector logs every step there, and the two failures look like this:

| Missing driver | Host console | What beskar7 shows |
|---|---|---|
| NIC | `beskar7-inspector: run failed: no network interface found` | No inspection report arrives. The Machine fails with `InspectionTimedOut` after `--inspection-timeout` (10 minutes by default). |
| Storage controller | `beskar7-inspector: run failed: no eligible target disk found` | The inspection report arrives, but the disk is missing from `status.inspectionReport.disks` on the `PhysicalHost`. The Machine fails at once with `DeploymentFailed`, and the host's `status.errorMessage` reads `inspector reported deploy failure: no eligible target disk`. An inspector older than `v0.3.4` reports nothing, so the Machine fails with `DeploymentTimedOut` after `--deployment-timeout` (20 minutes by default). |

On a host with several NICs, a missing driver for the NIC it PXE-booted from
can instead show as `BOOTIF MAC <mac> matched no interface`. When the boot
script passes the host's MAC (`BOOTIF`), the inspector uses only that NIC, even
if another one came up.

Please
[open an inspector issue](https://github.com/beskar7/beskar7-inspector/issues)
with the output of `lspci -nn` and `lspci -k` from the host.

## Compatibility testing

### Quick test

Check basic Redfish connectivity from a machine on the BMC network. Each command prompts for the BMC password:

```bash
BMC_ADDRESS="192.168.1.100"
BMC_USER="<user>"

# Service root
curl -k -u "${BMC_USER}" "https://${BMC_ADDRESS}/redfish/v1/" | jq

# Systems collection: beskar7 uses the first member
curl -k -u "${BMC_USER}" "https://${BMC_ADDRESS}/redfish/v1/Systems" | jq
```

Then read the first system's `PowerState` and its boot override targets. Take the system's `@odata.id` from the collection above:

```bash
curl -k -u "${BMC_USER}" "https://${BMC_ADDRESS}<system-odata-id>" | \
  jq '{PowerState, Boot}'
```

`-k` skips certificate verification; use it only for a BMC with a self-signed certificate.

### Full test

Create a test PhysicalHost. Save this as `test-physicalhost.yaml`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: test-bmc-creds
  namespace: default
  annotations:
    # The only BMC addresses these credentials may be sent to.
    beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "192.168.1.100"
    # Required because the host below sets insecureSkipVerify: true.
    beskar7.infrastructure.cluster.x-k8s.io/bmc-insecure-transport: "true"
stringData:
  username: "<bmc-user>"
  password: "<bmc-password>"
---
apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
kind: PhysicalHost
metadata:
  name: test-server
  namespace: default
spec:
  redfishConnection:
    address: "https://192.168.1.100"
    credentialsSecretRef: "test-bmc-creds"
    insecureSkipVerify: true  # Only for testing
```

Apply it and watch the host:

```bash
kubectl apply -f test-physicalhost.yaml
kubectl get physicalhost test-server -w
```

The host reaches `Available` when the controller has connected to the BMC and read its system:

```console
NAME          STATE       READY   INSPECTED   AGE
test-server   Available   true                30s
```

If it becomes `Available`, the BMC side works. Whether the inspector can drive the host's NIC and disks shows at its first inspection; see [Host hardware](#host-hardware-nics-and-storage).

## Known limitations

### Redfish must be enabled

Some BMCs ship with the Redfish service disabled. Enable it in the BMC's settings; the menu path depends on the vendor and firmware.

### PXE boot must be enabled

beskar7 sets a one-time PXE boot override over Redfish, and the host's firmware must have network boot enabled for the override to work. In the firmware setup, enable network (PXE) boot on the provisioning NIC.

### Firewall considerations

- **BMC:** allow the BMC's Redfish port (443 unless the address names another) from the manager pod's network.
- **Provisioning network:** DHCP for PXE, HTTP or HTTPS to the boot server and the image server, and HTTPS to the callback endpoint (port 8082 by default).

## Troubleshooting

[Troubleshooting](troubleshooting.md) covers the failures a BMC or host can cause:

- [PhysicalHost never reaches Available](troubleshooting.md#4-physicalhost-never-reaches-available)
- [Power operations fail](troubleshooting.md#8-power-operations-fail)
- [Inspection phase stays Pending or Booting](troubleshooting.md#5-inspection-phase-stays-pending-or-booting)
- [A host that is missing a driver](#when-a-driver-is-missing)

To check that the BMC supports a PXE boot override, read the allowable targets of the first system; the list must include `Pxe`:

```bash
curl -k -u "<user>" "https://<bmc-address><system-odata-id>" | \
  jq '.Boot."BootSourceOverrideTarget@Redfish.AllowableValues"'
```

## Reporting issues

If your hardware does not work with beskar7, [open an issue](https://github.com/beskar7/beskar7/issues) with:

1. **Hardware:** vendor and model, BMC type and firmware version, BIOS version.
2. **Redfish service root:** the output of `curl -k -u "<user>" https://<bmc-address>/redfish/v1/ | jq` (it contains no credentials).
3. **Error details:** the manager logs, the `PhysicalHost` status and conditions, and the error messages.
4. **What does not work:** enrollment, power management or the boot override.

## Redfish operations beskar7 uses

| Feature | What beskar7 does |
|---|---|
| Power on | `ComputerSystem.Reset` with `On` |
| Graceful power off | `ComputerSystem.Reset` with `GracefulShutdown` (at release) |
| Forced power off | `ComputerSystem.Reset` with `ForceOff` (a host that ignored the shutdown, or a host released mid-run) |
| Restart | `ComputerSystem.Reset` with `ForceRestart` (a host that is already on at claim) |
| Power state | the system's `PowerState` |
| PXE boot | `Boot.BootSourceOverrideTarget = Pxe`, `BootSourceOverrideEnabled = Once` |
| Clear the boot override | `BootSourceOverrideEnabled = Disabled`, `BootSourceOverrideTarget = None` |
| System information | the system's `Manufacturer`, `Model`, `SerialNumber`, `Status` |
| Network addresses | the system's `EthernetInterfaces`; `NetworkInterfaces` if none yield an address |

## FAQ

**Q: Do I need vendor-specific configuration?**
A: No. beskar7 has no vendor-specific branches. A vendor's BMC may still need Redfish enabled, a user with power and boot-override privileges, and annotations on the credentials Secret.

**Q: Do I need to update BMC firmware?**
A: beskar7 does not require it. A firmware that implements the Redfish operations above correctly works; one that does not is a firmware problem.

**Q: What if my BMC does not support Redfish?**
A: beskar7 does not work with it.

**Q: Can I use IPMI instead of Redfish?**
A: No. beskar7 uses Redfish only.

**Q: Does beskar7 support Legacy BIOS boot?**
A: The inspection report records the boot mode it detected (`UEFI` or `Legacy`), but beskar7 does not select it: your DHCP and iPXE setup decides. The DHCP example in the [iPXE Setup Guide](ipxe-setup.md) covers x86_64 UEFI.

**Q: What about ARM servers?**
A: The inspector is an `x86_64` binary, so `aarch64` hosts are not supported.

## Production checklist

Before deploying to production:

- [ ] Redfish enabled on every BMC
- [ ] BMC user can read the system, change its power state and set the boot override
- [ ] BMC reachable from the manager pod, and listed in the credentials Secret's `bmc-addresses` annotation
- [ ] Network boot enabled in the firmware, first in the boot order
- [ ] Firewall rules configured
- [ ] Each host's provisioning NIC and disk controller use a driver the inspector ships (see [Host hardware](#host-hardware-nics-and-storage))
- [ ] A test `PhysicalHost` reaches `Available`
- [ ] A test machine provisions: power on, PXE boot, inspection, image write

## Next steps

After verifying hardware compatibility:

1. Set up the boot infrastructure: [iPXE Setup Guide](ipxe-setup.md).
2. Deploy the inspector image (`v0.3.4` or later for physical servers): [beskar7-inspector](https://github.com/beskar7/beskar7-inspector).
3. Register hosts: see the [examples](https://github.com/beskar7/beskar7/tree/v0.15.1/examples).
4. Start provisioning: [Quick Start](quick-start.md).
