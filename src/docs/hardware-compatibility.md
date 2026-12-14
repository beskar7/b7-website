# Hardware compatibility

A host has to work in two places. Its BMC, which the controller drives over Redfish. And its NIC and storage controller, which the inspector needs a driver for.

## What is required

**BMC.** Redfish, with a `ComputerSystem` that supports the operations below. beskar7 does not use IPMI. If a BMC exposes several systems, beskar7 uses the first. The manager pod must reach the address in `spec.redfishConnection.address` (HTTPS on 443 unless the address names a port), and a credentials Secret must authorise that address ([Security configuration](security/configuration.md#where-the-credentials-may-go)).

| Use | Redfish |
|---|---|
| Power on | `ComputerSystem.Reset` with `On` |
| Graceful power off (release) | `Reset` with `GracefulShutdown` |
| Forced power off | `Reset` with `ForceOff` (a host that ignored the shutdown, or one released mid-run) |
| Restart | `Reset` with `ForceRestart` (a host already on at claim) |
| Power state | `PowerState` |
| PXE boot | `Boot.BootSourceOverrideTarget = Pxe`, `BootSourceOverrideEnabled = Once` |
| Clear the override | `BootSourceOverrideEnabled = Disabled` and `BootSourceOverrideTarget = None`, both sent |
| System information | `Manufacturer`, `Model`, `SerialNumber`, `Status` |
| Network addresses | `EthernetInterfaces`, or `NetworkInterfaces` if none yields an address |

The BMC user needs the privileges to read the system, change its power state and set the boot override.

**Host.** x86_64 only: the inspector is an `x86_64` binary, so `aarch64` hosts are not supported. The host must network-boot with iPXE, and network boot must be enabled in its firmware on the provisioning NIC. beskar7 sets the one-time PXE override but does not choose the boot mode. Your DHCP and iPXE setup does, and the [iPXE setup guide](ipxe-setup.md) covers x86_64 UEFI. The inspection report records the boot mode it saw (`UEFI` or `Legacy`).

**Network.** The manager reaches each BMC. The host can reach DHCP, your boot server and image server, and the manager's callback endpoint (HTTPS, port 8082 by default). See [iPXE setup](ipxe-setup.md).

## What has been validated

beskar7 has no code that branches on the BMC vendor, so any BMC that implements the operations above to spec should work. The table lists only hardware where a full run passed: claim, PXE boot, inspection, whole-disk write, node `Ready`, and release (wipe and power off).

| Server | BMC (firmware) | Boot (BIOS) | Boot NIC | Disk | beskar7 | Inspector |
|---|---|---|---|---|---|---|
| Gigabyte MC13-LE1-000, AMD Ryzen 5 7600X | AMI MegaRAC SP-X (`13.06.16`) | UEFI, AMI Aptio (`R14`), one-time PXE override | Intel X710 10GBASE-T (`i40e`) | NVMe | `v0.15.1` | `v0.7.0` |

Redfish virtual media was not tested on this hardware.

Besides that hardware, the Redfish side is tested against:

- A stateful fake (`internal/redfishmock`) that emulates Dell, HPE, Lenovo, Supermicro and generic service roots. It drives the claim, power, boot-override and release tests.
- The DMTF reference mockup `public-rackmount1`, walked by the real client to catch parsing regressions.
- sushy-tools, a libvirt-backed Redfish emulator, for the end-to-end loop: claim, PXE, inspect, write the image, callback, `Ready` node.

Emulators follow the spec, so they cannot show the quirks real firmware has. Try a few hosts before you commit a fleet. If you do, [open an issue](https://github.com/beskar7/beskar7/issues) with the vendor, BMC model, firmware revision, and what worked or did not. Include the output of `curl -k -u "<user>" https://<bmc-address>/redfish/v1/ | jq`, the manager logs and the `PhysicalHost` conditions.

To check a BMC from a machine on the BMC network (each command prompts for the password; `-k` only for a self-signed certificate):

```bash
curl -k -u "<user>" "https://<bmc-address>/redfish/v1/Systems" | jq
curl -k -u "<user>" "https://<bmc-address><system-odata-id>" | \
  jq '{PowerState, Boot}, .Boot."BootSourceOverrideTarget@Redfish.AllowableValues"'
```

The allowable targets must include `Pxe`. A `PhysicalHost` that reaches `Available` proves the controller can connect to the BMC and read its system. Some BMCs ship with Redfish disabled; enable it in the BMC settings.

## Host hardware: NICs and storage

After the BMC points the host at the network, everything runs inside the [inspector](https://github.com/beskar7/beskar7-inspector). It brings up a NIC to call the controller back, reports the hardware, and writes the image to a disk. It can only use hardware it ships drivers for.

Use inspector `v0.3.4` or later on physical servers. Earlier releases shipped only `virtio`, `e1000` and `e1000e` NIC drivers and no `nvme` or `sd_mod`, so most physical servers found no NIC and no disks. Your boot server serves its own copy of `vmlinuz` and `initrd.img`, so an old copy keeps booting until you replace it. Take the new pair from the [inspector releases](https://github.com/beskar7/beskar7-inspector/releases) or from `ghcr.io/beskar7/beskar7-inspector:contract-v<N>`. The tag names the contract your controller speaks (`v4.6` for beskar7 `v0.15.1`; see [Upgrading](upgrading.md#matching-the-inspector-to-the-controller)).

### Supported drivers

The authoritative list is the inspector's [`modules.list`](https://github.com/beskar7/beskar7-inspector/blob/main/modules.list). As of `v0.3.4`:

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
| | Marvell/QLogic FastLinQ, Emulex OneConnect, Marvell/Aquantia AQtion, AMD/Solarflare, Chelsio T4-T6, Cisco UCS VIC | `qede`, `be2net`, `atlantic`, `sfc`, `cxgb4`, `enic` |
| | Virtual: virtio, VMware vmxnet3 | `virtio_net`, `vmxnet3` |

SATA, SAS and RAID volumes all appear through `sd_mod`, which ships too. Drivers that need device firmware get it from the image.

The inspector has been boot-tested on QEMU's emulated hardware: NVMe, AHCI, PIIX, PVSCSI and MegaRAID controllers, and igb, e1000e, e1000, vmxnet3 and virtio NICs. On physical hardware, only `i40e` (Intel X710) and NVMe have run, on the host in [What has been validated](#what-has-been-validated). The other drivers are the kernel's upstream drivers and have not been validated on physical hardware, and neither has firmware loading on a real card.

To check a host before you enroll it, boot any Linux live image and run `lspci -k`. The `Kernel driver in use` line under the NIC and the storage controller should name a driver from the table.

### When a driver is missing

Watch the host's console (the BMC's virtual console or serial-over-LAN). The inspector logs every step there.

| Missing driver | Console | What beskar7 shows |
|---|---|---|
| NIC | `beskar7-inspector: run failed: no network interface found` | No inspection report arrives. The machine fails with `InspectionTimedOut` after `--inspection-timeout` (default 10 minutes). |
| Storage controller | `beskar7-inspector: run failed: no eligible target disk found` | The report arrives but the disk is missing from `status.inspectionReport.disks`. The machine fails at once with `DeploymentFailed`, and the host's `status.errorMessage` reads `inspector reported deploy failure: no eligible target disk`. Inspectors before `v0.3.4` report nothing, so the machine fails with `DeploymentTimedOut` after `--deployment-timeout` (default 20 minutes). |

On a host with several NICs, a missing driver for the NIC it PXE-booted from can show as `BOOTIF MAC <mac> matched no interface`. When the boot script passes `BOOTIF`, the inspector uses only that NIC.

Please [open an inspector issue](https://github.com/beskar7/beskar7-inspector/issues) with the output of `lspci -nn` and `lspci -k`.

For other failures a BMC or host can cause, see [Troubleshooting](troubleshooting.md#physicalhost-never-reaches-available).
