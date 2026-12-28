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
| PXE boot | `Boot.BootSourceOverrideTarget = Pxe`, `BootSourceOverrideEnabled = Once`, and `BootSourceOverrideMode = UEFI` when the BMC reports a mode. If the BMC refuses the mode, beskar7 sends the override again without it, and the host boots in the mode the BMC has stored. |
| Clear the override | `BootSourceOverrideEnabled = Disabled` and `BootSourceOverrideTarget = None`, both sent |
| System information | `Manufacturer`, `Model`, `SerialNumber`, `Status` |

The BMC user needs the privileges to read the system, change its power state and set the boot override.

**Host.** x86_64 only: the inspector is an `x86_64` binary, so `aarch64` hosts are not supported. The host must network-boot with iPXE, and network boot must be enabled in its firmware on the provisioning NIC. beskar7 sets the one-time PXE override, and sets its mode to `UEFI` when the BMC reports a mode, whatever mode the BMC has stored. Legacy BIOS boot is not supported. Your DHCP and iPXE setup decides the rest, and the [iPXE setup guide](ipxe-setup.md) covers x86_64 UEFI. The inspection report records the boot mode it saw (`UEFI` or `Legacy`).

**Network.** The manager reaches each BMC. The host can reach DHCP, your boot server and image server, and the manager's callback endpoint (HTTPS, port 8082 by default). See [iPXE setup](ipxe-setup.md).

## What has been validated

beskar7 has no code that branches on the BMC vendor, so any BMC that implements the operations above to spec should work. The table below lists only hardware where a full run passed.

### Tested hardware

beskar7 was tested on the hardware below.

| Server | BMC (firmware) | BIOS | NIC |
|---|---|---|---|
| Gigabyte MC13-LE1-000, AMD Ryzen 5 7600X | AMI MegaRAC SP-X (`13.06.16`) | UEFI, AMI Aptio (`R14`) | Intel X710 10GBASE-T (`i40e`) |
| Supermicro SYS-6029TP-H-EI012, 2x Intel Xeon Gold 6150 | Supermicro BMC (`01.74.14`, Redfish `1.8.0`) | UEFI, Supermicro BIOS (`4.3`) | Intel 10 GbE (`i40e`) |

### Emulated BMCs

Besides the hardware above, the Redfish side is tested against:

- A fake BMC (`internal/redfishmock`, served by `cmd/mock-redfish`) with Dell, HPE, Lenovo, Supermicro and generic service roots. `make smoke` drives claim, power and release against it. It accepts a boot-override `PATCH` but does not store it.
- The DMTF reference mockup `public-rackmount1`, walked by the real client to catch parsing regressions.
- sushy-tools, a libvirt-backed Redfish emulator, in the maintainers' VM lab, for the end-to-end loop: claim, PXE, inspect, write the image, callback, `Ready` node. If a libvirt domain names its firmware with a manual `<loader>` instead of `firmware='efi'`, the first PXE boot that sets the UEFI mode resets the VM's NVRAM: sushy-tools rebuilds the loader and points the VM at a new NVRAM file made from its template. sushy-tools 2.2.0 also refuses a clear of the override that sends `Disabled` and `None` together, with HTTP 500. beskar7 logs the refusal and carries on with the override still set.

Emulators follow the spec, so they cannot show the quirks real firmware has. To add your hardware to the table, [open an issue](https://github.com/beskar7/beskar7/issues) with the vendor, BMC model, firmware revision, and what worked or did not. Include the output of `curl -k -u "<user>" https://<bmc-address>/redfish/v1/ | jq`, the manager logs and the `PhysicalHost` conditions.

To check a BMC from a machine on the BMC network (each command prompts for the password; `-k` only for a self-signed certificate):

```bash
curl -k -u "<user>" "https://<bmc-address>/redfish/v1/Systems" | jq
curl -k -u "<user>" "https://<bmc-address><system-odata-id>" | \
  jq '{PowerState, Boot}, .Boot."BootSourceOverrideTarget@Redfish.AllowableValues"'
```

The allowable targets must include `Pxe`. A `PhysicalHost` that reaches `Available` proves the controller can connect to the BMC and read its system. Some BMCs ship with Redfish disabled; enable it in the BMC settings.

## Host hardware: NICs and storage

After the BMC points the host at the network, everything runs inside the [inspector](https://github.com/beskar7/beskar7-inspector). It brings up a NIC to call the controller back, reports the hardware, and writes the image to a disk. It can only use hardware it ships drivers for.

Use inspector `v0.3.4` or later on physical servers. Earlier releases shipped only `virtio`, `e1000` and `e1000e` NIC drivers and no `nvme` or `sd_mod`, so most physical servers found no NIC and no disks. Your boot server serves its own copy of `vmlinuz` and `initrd.img`, so an old copy keeps booting until you replace it. Take the new pair from the [inspector releases](https://github.com/beskar7/beskar7-inspector/releases) or from `ghcr.io/beskar7/beskar7-inspector:contract-v<N>`. The tag names the contract your controller speaks (`v5.2` for beskar7 `v0.17.0`; see [Upgrading](upgrading.md#matching-the-inspector-to-the-controller)).

### Supported drivers

The inspector ships a fixed set of storage and network drivers, and the firmware they need. The inspector's [hardware page](https://github.com/beskar7/beskar7-inspector/blob/main/docs/hardware.md) lists them by family and driver name.

The inspector has been boot-tested on QEMU's emulated hardware, and on the physical hardware above with `i40e` and NVMe ([Tested hardware](#tested-hardware)). The other drivers have not been tested on physical hardware.

To check a host before you enroll it, boot any Linux live image and run `lspci -k`. The `Kernel driver in use` line under the NIC and the storage controller should name a driver from that list.

### When a driver is missing

Watch the host's console (the BMC's virtual console or serial-over-LAN). The inspector logs every step there.

| Missing driver | Console | What beskar7 shows |
|---|---|---|
| NIC | `beskar7: boot: run failed: no network interface found` | No inspection report arrives. The machine fails with `InspectionTimedOut` after `--inspection-timeout` (default 10 minutes). |
| Storage controller | `beskar7: boot: run failed: no eligible target disk found` | The report arrives but the disk is missing from `status.inspectionReport.disks`. The machine fails at once with `DeploymentFailed`, and the host's `status.errorMessage` reads `inspector reported deploy failure: no eligible target disk`. Inspectors before `v0.3.4` report nothing, so the machine fails with `DeploymentTimedOut` after `--deployment-timeout` (default 20 minutes). |

On a host with several NICs, a missing driver for the NIC it PXE-booted from can show as `BOOTIF MAC <mac> matched no interface`. When the boot script passes `BOOTIF`, the inspector uses only that NIC.

Please [open an issue in beskar7/beskar7](https://github.com/beskar7/beskar7/issues) with the output of `lspci -nn` and `lspci -k`.

For other failures a BMC or host can cause, see [Troubleshooting](troubleshooting.md#physicalhost-never-reaches-available).
