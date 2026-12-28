#!/usr/bin/env python3
# Copyright (c) 2026 beskar7 Contributors
# SPDX-License-Identifier: Apache-2.0
"""Generate the docs diagrams as inline SVG painted with design tokens.

Usage: tools/build-diagrams.py

Writes diagrams/*.svg. Pages include them inline with the snippets extension
(`--8<-- "<name>.svg"`), so the SVG inherits the page's tokens and follows the
light/dark toggle. The look follows the design system's talk-deck diagram:
surface boxes with steel strokes, forge amber only on the one node or wire that
matters, raised bands for zones, DM Mono for anything a machine wrote, and the
plate glyph for host states. Every colour is a class styled in
src/assets/stylesheets/beskar7.css; this file paints nothing itself.

Sizes are in CSS pixels at the docs column width (720), and no text is under
13px there, so it stays at or above the 12px floor at the figure's 640px
minimum width.
"""

from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "diagrams"
W = 720


class Svg:
    def __init__(self, name: str, height: int, label: str):
        self.name, self.h, self.label, self.parts = name, height, label, []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def rect(self, x, y, w, h, cls="node", r=3):
        self.add(f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}"/>')

    def text(self, x, y, s, cls="t-lbl", anchor="start"):
        a = "" if anchor == "start" else f' text-anchor="{anchor}"'
        self.add(f'<text class="{cls}" x="{x}" y="{y}"{a}>{escape(s)}</text>')

    def line(self, x1, y1, x2, y2, cls="wire", head=True, dash=False):
        d = ' stroke-dasharray="4 4"' if dash else ""
        m = f' marker-end="url(#{self.name}-head{"-accent" if "accent" in cls else ""})"' if head else ""
        self.add(f'<path class="{cls}" d="M{x1} {y1} L{x2} {y2}"{d}{m}/>')

    def path(self, d, cls="wire", head=True, dash=False):
        da = ' stroke-dasharray="4 4"' if dash else ""
        m = f' marker-end="url(#{self.name}-head{"-accent" if "accent" in cls else ""})"' if head else ""
        self.add(f'<path class="{cls}" d="{d}"{da}{m}/>')

    def plate(self, x, y, tone):
        """The status plate: a small isometric rhombus, centred on (x, y)."""
        self.add(f'<path class="plate plate--{tone}" d="M{x-8} {y} L{x} {y-5} L{x+8} {y} L{x} {y+5} z"/>')

    def state(self, x, y, tone, name, cls="t-state"):
        self.plate(x + 8, y - 4, tone)
        self.text(x + 22, y, name, cls)

    def write(self) -> None:
        heads = "".join(
            f'<marker id="{self.name}-head{suffix}" viewBox="0 0 10 10" refX="9" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path class="{cls}" d="M0 0 L10 5 L0 10 z"/></marker>'
            for suffix, cls in (("", "head"), ("-accent", "head head--accent"))
        )
        svg = (
            f'<figure class="b7-figure">'
            f'<svg class="b7-dia" viewBox="0 0 {W} {self.h}" width="{W}" height="{self.h}" '
            f'role="img" aria-labelledby="{self.name}-title">'
            f'<title id="{self.name}-title">{escape(self.label)}</title>'
            f"<defs>{heads}</defs>" + "".join(self.parts) + "</svg></figure>\n"
        )
        (OUT / f"{self.name}.svg").write_text(svg)


def overview() -> None:
    """Where beskar7 runs and who talks to whom."""
    s = Svg(
        "overview",
        424,
        "beskar7 architecture: the manager in the management cluster drives each host's BMC over "
        "Redfish; the host boots from the provisioning network and calls back to the manager over HTTPS.",
    )
    s.rect(0, 0, 330, 424, "zone", 6)
    s.text(16, 26, "MANAGEMENT CLUSTER", "t-zone")
    s.rect(390, 0, 330, 100, "zone", 6)
    s.text(406, 26, "BMC NETWORK", "t-zone")
    s.rect(390, 316, 330, 108, "zone", 6)
    s.text(406, 342, "PROVISIONING NETWORK", "t-zone")

    s.rect(16, 44, 298, 256, "node node--accent")
    s.text(32, 70, "beskar7 manager")
    s.text(32, 90, "capb7-controller-manager", "t-mono")
    rows = [
        ("PhysicalHost controller", "BMC, power, host state"),
        ("Beskar7Machine controller", "claim, inspect, provision"),
        ("Beskar7Cluster controller", "endpoint, failure domains"),
        ("callback server :8082", "boot script, reports, bootstrap"),
    ]
    for i, (a, b) in enumerate(rows):
        y = 104 + i * 48
        s.rect(32, y, 266, 40, "inner")
        s.text(44, y + 18, a, "t-row")
        s.text(44, y + 33, b, "t-sub-sm")

    s.rect(16, 346, 298, 62)
    s.text(32, 372, "Cluster API core")
    s.text(32, 394, "Cluster · Machine · control plane", "t-sub")
    s.line(165, 344, 165, 304)
    s.text(175, 328, "infra objects to reconcile", "t-wire")

    s.rect(406, 40, 298, 44)
    s.text(422, 67, "BMC")
    s.text(688, 67, "one per host", "t-sub", "end")

    s.rect(406, 212, 298, 80, "node node--deep")
    s.text(422, 238, "Bare-metal host", "t-lbl-deep")
    s.text(422, 258, "beskar7-inspector, then your OS", "t-sub-deep")
    s.state(422, 280, "progress", "Inspecting", "t-state-deep")

    boxes = [("DHCP, iPXE", "network boot"), ("Boot server", "inspector"), ("Image server", "OS image")]
    for i, (a, b) in enumerate(boxes):
        x = 406 + i * 102
        s.rect(x, 356, 94, 52)
        s.text(x + 9, 378, a, "t-row")
        s.text(x + 9, 396, b, "t-sub-sm")

    s.line(314, 62, 404, 62)
    s.text(359, 54, "Redfish", "t-wire", "middle")
    s.line(555, 84, 555, 210, dash=True)
    s.text(565, 150, "power, one-time PXE boot", "t-wire")
    s.line(660, 292, 660, 354)
    s.text(652, 312, "PXE, iPXE, HTTP", "t-wire", "end")
    s.line(404, 268, 316, 268, "wire wire--accent")
    s.text(359, 260, "HTTPS", "t-wire", "middle")
    s.text(359, 286, "callbacks", "t-wire", "middle")
    s.write()


def boot_sequence() -> None:
    """One provisioning run, from claim to Ready (inspector v0.9.0, contract v5.2)."""
    lanes = {"c": 180, "b": 318, "s": 456, "h": 640}
    heads = {
        "c": ("Controller", "manager"),
        "b": ("BMC", "Redfish"),
        "s": ("Boot servers", "DHCP, HTTP"),
        "h": ("Host", "inspector"),
    }
    steps = [
        ("note", "c", "claim an Available host", ("claimed", "InUse")),
        ("note", "c", "mint token and boot nonce", ("progress", "Inspecting")),
        ("msg", "c", "b", "one-time PXE boot, power on", False, None),
        ("msg", "h", "s", "DHCP, iPXE, chainload by MAC", False, None),
        ("msg", "h", "c", "GET /api/v1/boot/{ns}/{host}/{nonce}", False, None),
        ("msg", "c", "h", "iPXE script: kernel, initrd, cmdline", True, None),
        ("msg", "h", "s", "GET vmlinuz, initrd.img", False, None),
        ("msg", "h", "c", "POST /api/v1/inspection → 202", False, None),
        ("note", "c", "check hardwareRequirements", ("progress", "Deploying")),
        ("msg", "h", "c", "GET /api/v1/bootstrap → user-data", False, None),
        ("msg", "h", "s", "GET image, verify sha256", False, None),
        ("note", "h", "write disk, inject data", None),
        ("msg", "h", "c", "POST /api/v1/provisioned", False, None),
        ("note", "h", "set BootNext, power off", None),
        ("msg", "c", "b", "clear override, power on", False, ("ready", "Ready")),
        ("note", "h", "boot the installed OS", None),
    ]
    top, row = 92, 40
    h = top + len(steps) * row + 16
    s = Svg(
        "boot-sequence",
        h,
        "One provisioning run: the controller claims a host and PXE-boots it over Redfish; the host "
        "fetches its boot script from the controller, boots the inspector, posts its hardware report, "
        "fetches bootstrap data, writes and verifies the image and reports provisioned, then powers off; "
        "the controller powers the host on into the installed OS and the host becomes Ready.",
    )
    s.text(0, 20, "HOST STATE", "t-zone")
    for k, (a, b) in heads.items():
        x = lanes[k]
        s.rect(x - 62, 0, 124, 50, "node node--deep" if k == "h" else "node")
        s.text(x, 22, a, "t-lbl-deep" if k == "h" else "t-lbl", "middle")
        s.text(x, 40, b, "t-sub-deep" if k == "h" else "t-sub-sm", "middle")
        s.line(x, 50, x, h - 8, "lifeline", head=False)
    for i, st in enumerate(steps):
        y = top + i * row
        if st[0] == "note":
            _, k, label, state = st
            x = lanes[k]
            wpx = 8 * len(label) + 20
            x0 = min(max(x - wpx / 2, lanes["b"] - 40 if k == "h" else 112), W - wpx)
            if k == "h":
                x0 = W - wpx
            s.rect(round(x0), y - 13, round(wpx), 24, "pill", 3)
            s.text(round(x0 + wpx / 2), y + 4, label, "t-pill", "middle")
        else:
            _, a, b, label, ret, state = st
            x1, x2 = lanes[a], lanes[b]
            dirn = 1 if x2 > x1 else -1
            accent = state is not None and state[0] == "ready"
            cls = "wire wire--accent" if accent else "wire"
            s.line(x1, y + 6, x2 - dirn * 3, y + 6, cls, dash=ret)
            mono = label.startswith(("GET /", "POST /"))
            lx = (x1 + x2) / 2
            s.text(round(lx), y - 2, label, "t-wire-mono" if mono else "t-wire", "middle")
        if state:
            s.state(0, y + 6, *state)
    s.write()


def host_states() -> None:
    """The PhysicalHost state machine, as the controller drives it."""
    s = Svg(
        "host-states",
        222,
        "PhysicalHost states: a new host becomes Available once its BMC answers. A claim makes it InUse; "
        "it boots the inspector (Inspecting), writes its image (Deploying) and reports provisioned; the controller then powers it on into the installed OS (Ready). "
        "An inspection timeout or a failed deployment puts it in Error. Releasing a host makes it Available "
        "again, through Cleaning when it wipes on release.",
    )
    bw, bh = 116, 56
    col = [0, 201, 403, 604]
    row = [16, 150]
    nodes = {
        "none": (col[0], row[0], "unknown", "<none>", "new host"),
        "avail": (col[1], row[0], "idle", "Available", "ready to claim"),
        "inuse": (col[2], row[0], "claimed", "InUse", "claimed"),
        "insp": (col[3], row[0], "progress", "Inspecting", "hardware report"),
        "clean": (col[0], row[1], "progress", "Cleaning", "wiping disks"),
        "ready": (col[1], row[1], "ready", "Ready", "OS booted"),
        "dep": (col[2], row[1], "progress", "Deploying", "writing image"),
        "err": (col[3], row[1], "error", "Error", "run failed"),
    }
    for k, (x, y, tone, name, sub) in nodes.items():
        s.rect(x, y, bw, bh, "node node--accent" if k == "ready" else "node")
        s.plate(x + 20, y + 22, tone)
        s.text(x + 32, y + 27, name, "t-state-lg")
        s.text(x + 14, y + 46, sub, "t-sub-sm")
    mid0, mid1 = row[0] + bh / 2, row[1] + bh / 2
    top1, bot0 = row[1], row[0] + bh
    r = [c + bw for c in col]

    def gap(i):
        return round((r[i] + col[i + 1]) / 2)

    s.line(r[0], mid0, col[1] - 2, mid0)
    s.text(gap(0), mid0 - 8, "BMC answers", "t-wire", "middle")
    s.line(r[1], mid0, col[2] - 2, mid0)
    s.text(gap(1), mid0 - 8, "claim", "t-wire", "middle")
    s.line(r[2], mid0, col[3] - 2, mid0)
    s.text(gap(2), mid0 - 8, "PXE boot", "t-wire", "middle")
    # Inspecting: on to Deploying, or Error on a timeout.
    xi, xd = col[3] + 30, col[2] + bw / 2
    s.path(f"M{xi} {bot0} L{xi} 108 L{xd} 108 L{xd} {top1 - 2}")
    s.text(round((xi + xd) / 2), 100, "report accepted", "t-wire", "middle")
    xe = col[3] + 86
    s.line(xe, bot0, xe, top1 - 2)
    s.text(xe - 8, 134, "timed out", "t-wire", "end")
    # Deploying: Ready once the controller has powered the host on into its OS, Error on a failed run.
    s.line(r[2], mid1, col[3] - 2, mid1)
    s.text(gap(2), mid1 - 8, "failed", "t-wire", "middle")
    s.line(col[2], mid1, r[1] + 2, mid1, "wire wire--accent")
    s.text(gap(1), mid1 - 8, "OS started", "t-wire", "middle")
    # Release: back to Available, or through Cleaning when the host wipes on release.
    xr = col[1] + bw / 2
    s.line(xr, top1, xr, bot0 + 2, dash=True)
    s.text(xr + 8, 134, "release", "t-wire")
    s.line(col[1], mid1, r[0] + 2, mid1, dash=True)
    s.text(gap(0), mid1 - 8, "wipe", "t-wire", "middle")
    xc, xa = col[0] + bw / 2, col[1] + 24
    s.path(f"M{xc} {top1} L{xc} 108 L{xa} 108 L{xa} {bot0 + 2}")
    s.text(xc + 8, 100, "wiped", "t-wire")
    s.write()


def contract_phases() -> None:
    """The controller-inspector contract, phase by phase."""
    phases = [
        ("CONTROLLER", "Claim and arm", "mint bearer token and boot nonce; one-time PXE boot", ("progress", "Inspecting")),
        ("BOOT INFRA", "Chainload by MAC", "GET {api}/api/v1/boot/{ns}/{host}/{nonce}", None),
        ("CONTROLLER", "Render the boot script", "consume the nonce; beskar7.api, .token, .target …", None),
        ("INSPECTOR", "Phase 1: inspect", "POST {api}/api/v1/inspection/{ns}/{host} → 202", None),
        ("CONTROLLER", "Accept the report", "hardwareRequirements met: inspection-complete", ("progress", "Deploying")),
        ("INSPECTOR", "Phase 2: provision", "GET /bootstrap, /network-data; verify, write, inject", None),
        ("INSPECTOR", "Report and power off", "POST {api}/api/v1/provisioned/{ns}/{host} → 202; BootNext, power off", None),
        ("CONTROLLER", "Start the installed OS", "wait for power-off and boot hooks; clear override; power on", ("ready", "Ready")),
    ]
    ch, gp = 60, 18
    h = len(phases) * (ch + gp) - gp
    s = Svg(
        "contract-phases",
        h,
        "The provisioning contract in eight phases: the controller claims and arms the host; the boot "
        "infrastructure chainloads the per-host boot script; the controller renders the kernel command line; "
        "the inspector posts its report; the controller accepts it; the inspector fetches bootstrap data, "
        "verifies and writes the image; it reports provisioned and powers the host off; and the controller "
        "powers it on into the installed OS.",
    )
    for i, (who, title, line, state) in enumerate(phases):
        y = i * (ch + gp)
        deep = who == "INSPECTOR"
        last = i == len(phases) - 1
        s.rect(0, y, W, ch, "node node--accent" if last else "node")
        s.rect(1, y + 1, 128, ch - 2, "node--deep-flat" if deep else "inner", 2)
        s.text(16, y + 26, f"{i + 1:02d}", "t-num-deep" if deep else "t-num")
        s.text(16, y + 45, who, "t-zone-deep" if deep else "t-zone")
        s.text(146, y + 25, title, "t-row")
        s.text(146, y + 45, line, "t-mono")
        if state:
            s.state(W - 130, y + 36, *state)
        if not last:
            s.line(64, y + ch, 64, y + ch + gp - 2)
    s.write()


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    overview()
    boot_sequence()
    host_states()
    contract_phases()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
