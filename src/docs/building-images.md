# Building a target image

This page is about Kairos images. Ubuntu, Debian and RHEL-like cloud images work too, without these steps: see [Beskar7Machine → Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

beskar7 does not build images. It writes a whole-disk image to the host and injects the per-host cloud-config into the image's `COS_OEM` partition. This page shows how to build one with the Kairos tooling, and the step the tooling skips: adding beskar7's stages to `COS_OEM`.

These steps ran as written on 2026-09-08 with the tool digests shown. They produced the images behind the k3s and k0s runs cited in [Beskar7Machine → ProviderID & Node association](beskar7machine.md#providerid-node-association).

## What the image needs

- **A raw disk image.** Not qcow2, not an ISO. It must have the Kairos partition labels `COS_GRUB`, `COS_OEM` and `COS_RECOVERY`. After the write, the inspector looks for `COS_OEM` on the target disk ([inspector contract §9.1](inspector-contract.md#91-required-steps), step 5.3).
- **It installs itself.** A Kairos raw image holds only the recovery system. The first boot runs from `COS_RECOVERY`, lays out the state partitions, installs the active system and reboots. beskar7 relies on this.
- **The cloud-config applies on every boot, including that install boot.** The inspector's `/oem/99_beskar7.yaml` runs in the recovery system before the active one exists. That is harmless for k3s. For k0s it is not: see [k0s: the start gate](#k0s-the-start-gate).

## Build the raw image

Both paths give the same layout: 64 MiB `COS_GRUB`, 64 MiB `COS_OEM`, and `COS_RECOVERY` for the rest.

### With AuroraBoot

Use this when you start from a published Kairos container image. It needs Docker.

```bash
mkdir -p build
cat > build/cloud-config.yaml <<'CC'
#cloud-config
# Applied on every boot of every host built from this image, so keep it host-independent.
# The per-host cluster config arrives separately as /oem/99_beskar7.yaml.
users:
  kairos:
    groups: [admin]
    ssh_authorized_keys:
      - ssh-ed25519 AAAA... you@example
CC
docker run --rm --privileged -v "$PWD/build:/output" \
  quay.io/kairos/auroraboot@sha256:784509bb3d01c2995cf427ca2ea7ab8292860477fecf462388b86745ed02da5c \
  --set "disable_http_server=true" --set "disable_netboot=true" \
  --set "container_image=docker://quay.io/kairos/hadron:v0.4.0-standard-amd64-generic-v4.1.2-k0s-v1.34.8-k0s.0" \
  --set "state_dir=/output" --set "disk.raw=true" \
  --cloud-config /output/cloud-config.yaml
```

That digest is AuroraBoot v0.27.0. The image lands in `build/`, named after the container image (2.0 GiB for this one). Use the k3s tag of the container image to build a k3s image.

Always pass `--cloud-config`. Without it AuroraBoot writes a default `/oem/90_custom.yaml` with a `kairos` user whose password is `kairos`, on every host you provision.

### With osbuilder

Use this when you start from a Kairos ISO. Extract its rootfs (`unsquashfs -d rootfs rootfs.squashfs`), then:

```bash
cat > cloud-config.yaml <<'CC'
#cloud-config
install:
  auto: true
  device: "auto"
  reboot: true
CC
sudo docker run --rm --privileged -v "$PWD:/output" \
  --entrypoint /raw-images.sh \
  quay.io/kairos/osbuilder-tools@sha256:f418d67762a82dda11b2b4382b78e5b554965ded8411eb208dab37765b34eb37 \
  /output/rootfs /output/kairos.raw /output/cloud-config.yaml
```

The third argument is required. Without it the build writes no `01_reset.yaml` or `90_custom.yaml`, and the image sticks at `cos-recovery login:`. This path built the image behind [`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-k3s-node.yaml).

## Add the beskar7 stages to `COS_OEM`

The stages are yip configs and must be separate files in `/oem`. A `#cloud-config` file's `stages:` block is silently ignored, so they cannot go in `--cloud-config`.

| Stage | Path in `COS_OEM` | Distro | What it does |
|---|---|---|---|
| [`kairos-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-providerid-stage.yaml) | `/oem/10_beskar7_providerid.yaml` | k3s | Turns `/oem/beskar7/provider-id` into the kubelet `--provider-id`. |
| [`kairos-k0s-providerid-stage.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-k0s-providerid-stage.yaml) | `/oem/10_beskar7_providerid.yaml` | k0s | Patches `Node.spec.providerID` from the same file once the node registers. |
| [`kairos-k0s-start-gate.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-k0s-start-gate.yaml) | `/oem/05_beskar7_k0s_gate.yaml` | k0s | **Required for k0s.** Stops k0s starting on the install boot or before its arguments exist. |

An image is k3s or k0s, so it carries one `10_beskar7_providerid.yaml`. The `05_` and `10_` prefixes run the stages before the inspector's `99_beskar7.yaml`.

Run this from a checkout of the [beskar7 repository](https://github.com/beskar7/beskar7) so the `examples/` paths resolve:

```bash
IMG=build/kairos.raw
LOOP=$(sudo losetup -f --show -P "$IMG")
sudo blkid -o value -s LABEL "${LOOP}p2"       # must print: COS_OEM
sudo mkdir -p /mnt/oem && sudo mount "${LOOP}p2" /mnt/oem

sudo cp examples/kairos-k0s-start-gate.yaml       /mnt/oem/05_beskar7_k0s_gate.yaml    # k0s only
sudo cp examples/kairos-k0s-providerid-stage.yaml /mnt/oem/10_beskar7_providerid.yaml  # or the k3s stage
sudo chmod 0644 /mnt/oem/05_beskar7_k0s_gate.yaml /mnt/oem/10_beskar7_providerid.yaml
ls -l /mnt/oem      # 01_reset.yaml  05_beskar7_k0s_gate.yaml  10_beskar7_providerid.yaml  90_custom.yaml  grubenv

sudo umount /mnt/oem && sudo losetup -d "$LOOP"
```

If loop partitions are unavailable, `qemu-nbd --connect=/dev/nbdN --format=raw "$IMG"` and `/dev/nbdNp2` work the same way.

## Publish and pin

Serve the image over HTTP on the network the inspector boots on. That is usually the isolated provisioning network, not the LAN. Then compute the digest:

```bash
sha256sum build/kairos.raw
```

```yaml
spec:
  targetImageURL: "http://<boot-server>/kairos.raw"
  targetImageDigest: "sha256:<the sum above>"
```

Rebuilding changes the digest. A `Beskar7MachineTemplate` that still carries the old one fails the write with a digest mismatch, by design. To resolve the digest from a checksum file instead, see [Naming the digest by URL](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl).

## k0s: the start gate

A k0s control plane does not form without [`kairos-k0s-start-gate.yaml`](https://github.com/beskar7/beskar7/blob/v0.16.0/examples/kairos-k0s-start-gate.yaml) in the image. Two things go wrong without it:

1. **The install boot joins the cluster.** The recovery system applies the cloud-config and starts `k0scontroller` with the join token. A joining control-plane node becomes a voting etcd member about 20 s before its own kernel exists, then the installer reboots it. Two members with one dead voter lose quorum for good: the init node logs `ReadIndex response took too long` and every later join hangs. k3s survives because it joins as a learner.
2. **The first start races the arguments.** The Kairos k0s provider starts k0s, then writes its arguments a few seconds later. The arguments won three boots out of five. A bare `k0s controller` initialises a cluster of its own, and k0s never joins once a CA exists. A lost race means re-provisioning the host.

The gate adds three `ConditionPathExists=` lines to `k0scontroller.service` and `k0sworker.service` at the `initramfs` stage. k0s then never starts in a recovery or live boot, and never before `/etc/k0s/.capi-args-ready` exists. **cluster-api-provider-kairos** writes that marker as the last of its `write_files`. A gated image with a provider that does not write the marker never starts k0s.

With the gate in place, the validating run showed one k0s start per node on the active boot, no restarts, one join attempt, and a `KairosControlPlane` at 3/3 with `EtcdHealthy=True`.

## Check a provisioned host

```bash
sudo cat /oem/beskar7/provider-id          # b7://<namespace>/<host>
ls /oem                                    # your stages next to 99_beskar7.yaml
ls /etc/k0s/.capi-args-ready               # k0s: written by the bootstrap provider
systemctl show k0scontroller -p ConditionResult -p NRestarts -p ExecMainStartTimestamp
                                           # k0s: ConditionResult=yes, NRestarts=0, one start time
```

The install boot's journal survives under a second machine-id in `/var/log/journal/`, the one that is not `/etc/machine-id`. With the gate it holds no k0s output:

```bash
sudo journalctl -D /var/log/journal/<other-id> -o cat | grep -c 'k0s\['   # 0
```
