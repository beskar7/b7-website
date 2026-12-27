# iPXE setup

This page sets up the boot network beskar7 needs. The [inspector contract](inspector-contract.md) is the authority for every wire-protocol detail.

## What the boot network provides

When a `Beskar7Machine` claims a `PhysicalHost`, the controller mints a one-time boot nonce and a bearer token, then tells the BMC to PXE-boot the host. You supply three things:

1. **DHCP** that sends hosts to your boot server.
2. **A boot server** (HTTPS) that serves the inspector's `vmlinuz` and `initrd.img`, and runs a small **boot service** that turns a MAC address into a `/boot` URL for the controller.
3. **An image server** for the whole-disk raw image named in `Beskar7Machine.spec.targetImageURL`.

The controller renders the real per-host boot script itself. You never write `beskar7.*` kernel parameters.

--8<-- "boot-sequence.svg"

## How a host boots

1. **The controller mints credentials.** It stores a bearer token (60 minutes) and a boot nonce (about 10 minutes) in the Secret `<hostName>-bootstrap-token`, keys `plaintext-token` and `plaintext-boot-nonce`. It then powers the host on over Redfish with PXE as the boot source. Do not create this Secret yourself. The controller refuses to use one it did not create, and the `Beskar7Machine` reports `BootstrapCredentialsConflict` until you delete it.
2. **Your boot service chains to the controller.** DHCP points iPXE at your boot service. It reads the host's current nonce from that Secret and returns a script that chains to the controller:

    ```text
    https://<beskar7.api>/api/v1/boot/<namespace>/<hostName>/<nonce>?mac=${net0/mac}
    ```

3. **The controller returns the full boot script.** `GET /api/v1/boot/{namespace}/{hostName}/{nonce}` needs no bearer token, because the nonce is the authorization. It consumes the nonce and returns:

    ```ipxe
    #!ipxe
    kernel {InspectionImageURL}/vmlinuz beskar7.api={api} beskar7.namespace={ns} beskar7.host={host} beskar7.token={token} beskar7.target={target} beskar7.target-digest={digest} beskar7.provider-id={providerID} beskar7.ca={base64CA} [beskar7.disk={disk}] [beskar7.ip={ip}] [BOOTIF={01-mac}] loglevel=5 [console={c} ...]
    initrd {InspectionImageURL}/initrd.img
    boot
    ```

4. **The inspector runs as PID 1.** It probes the hardware and POSTs a report to `/api/v1/inspection`. Then it fetches the bootstrap data from `/api/v1/bootstrap`, streams the image to the target disk and checks its SHA-256, injects the cloud-config into `COS_OEM`, POSTs `/api/v1/provisioned`. An inspector at contract v5.2 (inspector v0.9.0) then sets the next boot to the installed OS and powers the host off, and the controller powers it on into that OS. An older inspector reboots the host itself. The controller sets `spec.providerID` and `Ready` only after that. See [inspector contract §9](inspector-contract.md#9-inspector-required-behavior-client-contract).

Where the script's values come from:

- `{InspectionImageURL}` is `spec.inspectionImageURL`, the base URL of your `vmlinuz` and `initrd.img`.
- `beskar7.disk` comes from `spec.targetDisk` and `beskar7.ip` from `spec.staticIP`. Both are left out when unset.
- One `console=` is added for each entry of `PhysicalHost.spec.inspector.console` ([Inspector console](physicalhost.md#inspector-console)).
- `BOOTIF` comes from the `?mac=` query parameter. Single-NIC hosts work without it. See [Multi-NIC hosts](#multi-nic-hosts-bootif).

The nonce is single use. After the first fetch, the controller serves the same script again only to the same client address, and only for 2 minutes, so the host's own retry works. Any other fetch gets `404`. Every provisioning attempt gets a new nonce, so your boot service must read it fresh on each boot request. A static iPXE file cannot hold it.

`/boot` returns an opaque `404` when the inspection image URL, target image URL or digest is missing or malformed, or when the kernel command line would exceed 2047 bytes, the most the inspector's kernel keeps. `/boot` first drops the `console=` parameters, and logs `kernel command line too long` if that is not enough. See [Keep the callback CA small](#keep-the-callback-ca-small).

!!! warning
    A MAC address authenticates nothing. Anyone on the provisioning network who can reach your boot service and `:8082` while a host boots can fetch that host's `/boot` script first and take its token. Treat the provisioning network as trusted, and keep tenant workloads off it.

## The callback address

`beskar7.api` is the controller's callback server (`:8082`). Hosts must reach it while they PXE-boot, so a cluster-internal name will not work. The inspector resolves names only through the DNS servers your DHCP offers (option 6), so use an IP address unless you offer working DNS ([inspector contract §8.2](inspector-contract.md#82-network-bring-up-the-inspector-configures-its-own-networking)).

Set `bootstrap.urlBase` in the chart (`--bootstrap-url-base`) to that address, and make sure the serving certificate covers it (`callback.externalNames` or `callback.externalIPs`). The default `https://capb7-controller-manager.capb7-system.svc:8082` is cluster-internal, and the manager logs a warning at startup when it sees a `.svc` name. To expose the Service:

- **LoadBalancer:** `callback.service.type: LoadBalancer`.
- **NodePort:** use a worker IP or a keepalived VIP in `--bootstrap-url-base`.
- **Ingress:** use TLS passthrough on `:8082`. The controller speaks TLS itself, so passthrough is simpler than re-encrypting.

With separate management and provisioning networks, `--bootstrap-url-base` must be an address on the provisioning network. The `/boot` chain URL and `beskar7.api` must be the same address.

### Management cluster off the provisioning network: a callback-only instance

If the management cluster has no interface on the provisioning network, nothing it exposes is reachable during PXE boot. Run a second copy of the manager on a machine that is on that network, such as the boot server, with `--controllers=none`. It serves the callback endpoints and health probes and registers no reconciler and no webhook. The in-cluster manager does all the reconciling. A deployment starts only after the in-cluster manager has checked the inspection report, so while that manager is down, `/bootstrap` answers `404` on the callback-only instance and the inspector waits.

```bash
manager \
  --controllers=none \
  --kubeconfig=/etc/beskar7/kubeconfig \
  --watch-namespaces=b7e2e \
  --bootstrap-url-base=https://192.0.2.10:8082 \
  --inspection-cert-dir=/etc/beskar7/serving-certs \
  --metrics-bind-address=0
```

The instance needs:

- **Its own identity, with only the callback permissions.** Do not reuse the manager's ServiceAccount, which can change Secrets. `config/rbac/callback-only` is not in the default install. It ships a ServiceAccount `capb7-callback` in `capb7-system` and a namespaced Role that grants exactly what the handlers use. The instance `get`s Secrets live by name and never lists or watches them. From a checkout at the [release tag](https://github.com/beskar7/beskar7/tree/v0.17.0/config/rbac/callback-only), apply the ServiceAccount once and the Role in every namespace that `--watch-namespaces` lists:

    ```bash
    kubectl apply -k config/rbac/callback-only
    kubectl apply -n b7e2e -k config/rbac/callback-only/watched-namespace
    ```

    `--watch-namespaces` is required with this RBAC. Without it the cache lists cluster-wide, the Role does not allow that, and the instance never becomes ready. `--namespace=<ns>` is the single-namespace form and excludes `--watch-namespaces`. Even so, the identity can read any Secret in those namespaces whose name it knows, and patch any `PhysicalHost`. Guard its kubeconfig like a cluster credential. An instance older than live Secret reads needs `list` and `watch` on Secrets: upgrade it before you apply this Role ([Upgrading](upgrading.md#2-a-callback-only-instance-reads-secrets-live-upgrade-it-before-its-role)).

- **A kubeconfig for that ServiceAccount.** Tokens from `kubectl create token` expire. Write the token to a file, set `users[].user.tokenFile` to it, and refresh the file before expiry. client-go re-reads it, so no restart is needed.

    ```bash
    kubectl -n capb7-system create token capb7-callback --duration=24h > /etc/beskar7/token
    ```

- **`tls.crt`, `tls.key` and `ca.crt` in `--inspection-cert-dir`**, with a SAN covering the `--bootstrap-url-base` address. If you add the address to `callback.externalIPs` or `callback.externalNames`, the chart's serving-cert Secret covers it and can be copied out as is. After a renewal, copy all three files together (write a new directory and repoint a symlink), so no host gets a CA that does not match the certificate.
- **The same `--bootstrap-url-base` on both instances.** Set `bootstrap.urlBase` in the chart to the callback-only instance's address.

Leader election is off in this mode. `--leader-elect=true` or `--enable-webhook=true` with `--controllers=none` is rejected at startup.

Do not run the second copy with every controller. Two full managers race for host claims, and with different `--bootstrap-url-base` values each keeps rewriting `PhysicalHost.status.bootstrap.url`. The symptom is a storm of `the object has been modified` errors ([Troubleshooting §14](troubleshooting.md#reconcile-errors-storm-with-the-object-has-been-modified-two-full-managers-share-a-namespace)).

### Preserve the client address, or the rate limiter will bite

`/boot` is rate-limited per source address (1 request per second, burst 5). A proxy or SNAT in front of the callback Service can hide the real client, so all your hosts share one bucket. A fleet powering on together then boots a few hosts per second while the rest retry. It slows down rather than fails. The same address is the one a consumed nonce is bound to, so hiding it also lets any host behind that address re-fetch another host's consumed nonce within the 2-minute window.

Two fixes:

1. **Preserve the source IP.** For a LoadBalancer or NodePort Service, set `callback.service.externalTrafficPolicy: Local`. Kubernetes defaults to `Cluster`, which SNATs clients to a node address. With `Local`, only nodes running the controller pod accept traffic, so the load balancer must health-check accordingly.
2. **Declare your proxies.** If you cannot use `Local`, list the hops in `callback.trustedProxies` as CIDRs or bare IPs (rendered into `--trusted-proxies`). The handler then reads the client from `X-Forwarded-For`, taking the right-most entry that is not a trusted proxy.

    ```yaml
    callback:
      trustedProxies:
        - 10.0.0.0/8
    ```

`X-Forwarded-For` is ignored by default. `/boot` has no bearer gate, so trusting a client-set header would let one caller mint unlimited buckets. List only hops you control.

### HTTPS on the boot path

| Hop | Protocol | Why |
|---|---|---|
| Chain URL to `/api/v1/boot/.../{nonce}` | HTTPS required | The nonce is in the URL. |
| `vmlinuz` and `initrd.img` | HTTPS required | Plain HTTP allows an OS-image MITM. |
| Target image (`beskar7.target`) | HTTP or HTTPS | Integrity comes from `beskar7.target-digest`, not TLS ([contract §8.1](inspector-contract.md#81-target-image-integrity-digest-pinning-not-tls)). |
| Callbacks (`/inspection`, `/bootstrap`, `/network-data`, `/provisioned`, `/provision-failed`) | HTTPS required | `/bootstrap` returns the cluster join secret. |

The inspector verifies the callback certificate against the CA passed in `beskar7.ca`, not the OS trust store. The boot server's certificate is separate.

iPXE fetches both the boot service and the controller's `/boot` over HTTPS. It trusts only publicly trusted CAs unless it is built with `TRUST=` ([ipxe.org/crypto](https://ipxe.org/crypto)). With a private CA, build iPXE with the CAs of both certificates. With the Helm chart's default self-signed issuer, the controller's certificate is its own CA and changes when cert-manager renews it, so rebuild iPXE after each renewal, or use an issuer with a long-lived CA.

### Keep the callback CA small

`/boot` passes the callback CA to the inspector on the kernel command line, and the kernel keeps only 2047 bytes of it. When the line is longer, `/boot` leaves out the `console=` parameters of `spec.inspector.console`. If it still does not fit, `/boot` answers `404`, the host never starts the inspector, and the machine fails with `InspectionTimedOut`. The manager logs `kernel command line too long`.

The other parameters take about 400 to 600 bytes, depending on your URLs, names and disk pin. Check what the CA takes:

```bash
kubectl get secret <callback-cert-secret> -n capb7-system -o jsonpath='{.data.ca\.crt}' | wc -c
```

| Callback CA (one certificate, short name) | Bytes |
|---|---|
| ECDSA P-256 | about 800 |
| RSA 2048 | about 1500 |
| RSA 4096 | about 2450, never fits |
| Release manifests (clusterctl, kustomize), default certificate | about 1560, fits for Kairos images with short names and URLs, not for most cloud images |
| Helm chart, default certificate from cert-manager | about 1490, fits for most cloud images too, but not with a long `by-id` disk pin |
| Helm chart, `certManager.enabled: false` | about 1560, as with the release manifests |

An install that was first made with `v0.16.1` or older may still have the old, larger default certificate. See [Upgrading](upgrading.md#v0161-v0170-contract-v52-first-boot-started-by-beskar7).

The default certificate from cert-manager serves the webhook and the callbacks and is its own CA, so it carries all its names. Issue the callback certificate from a CA of your own instead, with a short name and an ECDSA P-256 key. If iPXE fetches `/boot` itself over HTTPS, an ECDSA certificate needs iPXE 2.0 or later. With an older iPXE, use an RSA 2048 CA.

## Worked example: dnsmasq and nginx

One server runs DHCP, the HTTPS boot server and the boot service. Replace `192.168.1.x`, `boot-server.example.com` and `192.0.2.10:8082` with your own values. The certificate at `/etc/ssl/boot-server/` must cover `boot-server.example.com`.

### DHCP

```bash
sudo apt install -y dnsmasq nginx
sudo tee /etc/dnsmasq.conf <<'EOF'
interface=eth0
dhcp-range=192.168.1.100,192.168.1.200,12h
dhcp-option=option:router,192.168.1.1
dhcp-option=option:dns-server,8.8.8.8

enable-tftp
tftp-root=/var/lib/tftpboot

# Stage 1: UEFI firmware PXE loads iPXE over TFTP.
dhcp-match=set:efi-x86_64,option:client-arch,7
dhcp-userclass=set:ipxe,iPXE
dhcp-boot=tag:efi-x86_64,tag:!ipxe,ipxe.efi
# Stage 2: iPXE asks the boot service. This must be HTTPS.
dhcp-boot=tag:ipxe,https://boot-server.example.com:8443/ipxe/chain
log-dhcp
EOF
sudo mkdir -p /var/lib/tftpboot
sudo curl -fsSLo /var/lib/tftpboot/ipxe.efi https://boot.ipxe.org/x86_64-efi/ipxe.efi
sudo systemctl restart dnsmasq
```

Firmware PXE can't fetch HTTPS, so the host first loads iPXE over TFTP, and iPXE then fetches the boot service over HTTPS. That hop must be HTTPS because the script it returns contains the nonce. iPXE trusts only public CAs by default: give the boot server a publicly trusted certificate, or [build iPXE](https://ipxe.org/crypto) with `TRUST=` set to your CA. Skip stage 1 if your NICs already run iPXE.

### HTTPS server

```bash
sudo mkdir -p /var/www/boot/{inspector,images}
sudo tee /etc/nginx/sites-available/beskar7 <<'EOF'
server {
    listen 443 ssl http2;
    server_name boot-server.example.com;
    ssl_certificate     /etc/ssl/boot-server/tls.crt;
    ssl_certificate_key /etc/ssl/boot-server/tls.key;
    root /var/www/boot;

    location /inspector/ {
        default_type application/octet-stream;
        add_header Cache-Control "no-cache";
    }

    location /images/ {
        client_max_body_size 50G;
        send_timeout 600s;
    }

    # The boot service (examples/boot-service) listens on its own port, 8443 here,
    # and serves the first-stage chainload over HTTPS itself.
}
EOF
sudo ln -s /etc/nginx/sites-available/beskar7 /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

The target image may be served over plain HTTP, since the digest protects it. Add a second server block for it:

```nginx
server {
    listen 192.168.1.10:8080;
    root /var/www/boot/images;
    client_max_body_size 50G;
    send_timeout 600s;
}
```

### Boot service

For each request the boot service takes the MAC, looks up the host, reads the nonce fresh from the Secret and returns a chain script. No general-purpose boot server reads the nonce from beskar7's Secret, so this service is specific to beskar7.

[`examples/boot-service`](https://github.com/beskar7/beskar7/tree/v0.17.0/examples/boot-service) is a small, optional Go service that does these steps. You can run it as it is, adapt it, or write your own. It:

- reads a file that maps MAC addresses to hosts, which you maintain;
- reads each nonce fresh with `get` on the named Secrets only (its `rbac.yaml` lists them), and caches nothing;
- serves HTTPS only, on `:8443` by default, and never logs a nonce or a token.

It takes these flags: `--hosts`, `--tls-cert`, `--tls-key`, `--listen`, `--self-url` (its own address as iPXE reaches it), `--controller-url` (the callback address, an IP literal) and `--kubeconfig`. Its README covers building, the RBAC, iPXE certificate trust and troubleshooting.

!!! warning
    Kubernetes RBAC grants a whole Secret, so the boot service can read each listed host's bearer token as well as its nonce. Treat it, and the credentials it runs with, as holders of every listed host's provisioning credentials. The example has not been run against real hardware or a live network boot, and it has no high availability.

iPXE expands `${net0/mac}` inside scripts but not in the DHCP filename, so the first request arrives without a MAC and the service sends iPXE straight back with it.

### Inspector files

Each [beskar7-inspector release](https://github.com/beskar7/beskar7-inspector/releases) publishes `vmlinuz`, `initrd.img`, `sha256sums.txt` and a cosign bundle. Controller `v0.17.0` speaks contract `v5.2`. Use inspector `v0.9.0`. An inspector at contract `v5` still works, but sends no PCI devices and lacks the power-off handoff (`v5.1` adds the PCI report, `v5.2` the handoff). Any `v4.x` inspector still works for Kairos images, but not for [cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

```bash
REL=https://github.com/beskar7/beskar7-inspector/releases/download/v0.9.0
curl -fsSLO $REL/vmlinuz
curl -fsSLO $REL/initrd.img
curl -fsSLO $REL/sha256sums.txt
sha256sum -c sha256sums.txt --ignore-missing
sudo cp vmlinuz initrd.img /var/www/boot/inspector/
```

These files boot your hardware, so also verify the cosign signature before you serve them ([beskar7-inspector README](https://github.com/beskar7/beskar7-inspector#install-operators)). For an air-gapped mirror, the image `ghcr.io/beskar7/beskar7-inspector` holds the same files at `/vmlinuz` and `/initrd.img`.

Then point the machine at them. The controller appends `/vmlinuz` and `/initrd.img`:

```yaml
spec:
  inspectionImageURL: https://boot-server.example.com/inspector
```

### Target image

Put a whole-disk raw image (not a tar.gz, ISO or qcow2) under `/var/www/boot/images/` and pin it. To build a Kairos one, see [Building a target image](building-images.md). For Ubuntu and other cloud images, see [Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

```bash
sha256sum /var/www/boot/images/kairos-v3.x.y.raw
```

```yaml
spec:
  targetImageURL: http://192.168.1.10:8080/kairos-v3.x.y.raw
  targetImageDigest: sha256:<64 lowercase hex characters>
```

`targetImageDigest` must be the SHA-256 of the exact bytes at `targetImageURL`, in the form `sha256:` plus 64 lowercase hex characters (`^sha256:[a-f0-9]{64}$`). The inspector aborts on any mismatch. Point the URL at a pinned artifact, never a mutable path. Alternatively set `targetImageDigestURL` ([Beskar7Machine](beskar7machine.md#naming-the-digest-by-url-targetimagedigesturl)).

## Ports and firewall

The manager listens on:

- `:8082`, the callback server over HTTPS (`--inspection-port`). Routes: `GET /api/v1/boot/{ns}/{host}/{nonce}` (nonce-gated), bearer-gated `POST /api/v1/inspection/{ns}/{host}`, `GET /api/v1/bootstrap/{ns}/{host}`, `GET /api/v1/network-data/{ns}/{host}`, `POST /api/v1/provisioned/{ns}/{host}` and `POST /api/v1/provision-failed/{ns}/{host}`, plus `POST /api/v1/cleaned/{ns}/{host}` and `/api/v1/clean-failed/{ns}/{host}` (cleaning token only), and an open `/healthz`.
- `:8443`, Prometheus metrics (HTTPS, authenticated; see [Security](security/index.md)).
- `:9443`, the `Beskar7Cluster` webhook, when `--enable-webhook=true`.

The provisioning subnet must reach the manager on `:8082`. The chart's NetworkPolicy is off by default (`networkPolicy.enabled: false`). When on, it allows `:8082` from any source, because bare-metal IPs cannot be listed and the token and nonce are the access control.

On the boot server, open 67 and 68/udp (DHCP), 443/tcp, the boot service port (8443/tcp for the reference service) and your image port. Open 69/udp only if you use TFTP. If the boot service reads Secrets directly, it also needs the Kubernetes API (6443/tcp).

## Test it

```bash
# Kernel and initrd over HTTPS
curl -fI https://boot-server.example.com/inspector/vmlinuz
curl -fI https://boot-server.example.com/inspector/initrd.img

# The boot service: expect a #!ipxe script with a chain line
curl -sf "https://boot-server.example.com:8443/ipxe/chain?mac=52:54:00:aa:bb:cc"

# The controller. This consumes the nonce.
NONCE=$(kubectl -n default get secret worker-01-bootstrap-token \
  -o jsonpath='{.data.plaintext-boot-nonce}' | base64 -d)
curl -fk "https://192.0.2.10:8082/api/v1/boot/default/worker-01/${NONCE}"
```

The last command should print a script with `beskar7.*` parameters on the `kernel` line. It consumes the nonce, so that host needs a fresh provision cycle afterwards.

A full boot on a serial console goes: DHCP, first-stage script, chain to `/boot`, kernel and initrd over HTTPS, then the inspector's POST to `/inspection` (202).

## Troubleshooting

**`/boot` returns 404.** Every failure looks the same (`not found`). Check in this order:

1. A `Beskar7Machine` has claimed the host. The nonce is accepted only while `spec.consumerRef` names the machine that minted it.
2. The nonce is the current one in `<hostName>-bootstrap-token`.
3. The nonce has not expired or been consumed. A consumed nonce is re-served only to the same address within 2 minutes, so a later retry or a `curl` from your workstation gets `404`. Delete and recreate the `Beskar7Machine` for a fresh one.
4. `inspectionImageURL`, `targetImageURL` and the digest are set and well formed, and the kernel command line fits in 2047 bytes. The manager log says `kernel command line too long` otherwise. See [Keep the callback CA small](#keep-the-callback-ca-small).

A `429` means the client address is rate-limited.

**The server will not PXE boot.** Check that PXE is enabled and first in the boot order, that the host is on the DHCP server's segment, and the serial or BMC console.

**The inspector will not boot.** Download `vmlinuz` and `initrd.img` over HTTPS by hand. Check `spec.inspectionImageURL` and that `/boot` is reachable from the provisioning network. The inspector has no shell and no debug mode. After a failure it prints the error and stops. If a serial console shows nothing after iPXE, set `PhysicalHost.spec.inspector.console`.

**The inspector aborts after writing the image.** The digest did not match. Recompute it with `sha256sum`, check the `sha256:<hex>` format, and confirm the artifact at the URL has not changed. Then recreate the `Beskar7Machine`.

For more, see [Troubleshooting](troubleshooting.md).

## Multi-NIC hosts (BOOTIF)

On a host with several NICs, the inspector needs to know which one booted. Pass `?mac=${net0/mac}` on the chain URL, and `/boot` renders `BOOTIF=01-<mac-with-dashes>`. A malformed MAC (it must be six colon-separated hex octets) is silently left out. Without `BOOTIF`, the inspector runs DHCP on every link and uses the one that wins, preferring a lease with a default gateway.

## Checklist

- [ ] DHCP sends clients to an HTTPS chain URL.
- [ ] The boot server has a valid certificate, and serves `vmlinuz` and `initrd.img` over HTTPS.
- [ ] The boot service maps every enrolled MAC to its `PhysicalHost` and reads the nonce fresh each time.
- [ ] `spec.inspectionImageURL` is the HTTPS base URL of the boot server.
- [ ] `spec.targetImageURL` is a pinned artifact, and `spec.targetImageDigest` is set.
- [ ] `--bootstrap-url-base` is reachable from hosts, and the serving certificate covers it.
- [ ] The firewall allows the provisioning subnet to reach the controller on `:8082`.
- [ ] `callback.service.externalTrafficPolicy` or `callback.trustedProxies` preserves client addresses.

Next, create your [`PhysicalHost`](physicalhost.md) resources and follow the [quick start](quick-start.md).
