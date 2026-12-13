#!/usr/bin/env python3
# Copyright (c) 2026 beskar7 Contributors
# SPDX-License-Identifier: Apache-2.0
"""Copy the beskar7 design system's built assets into src/assets/design/.

The design system (github.com/beskar7/design) is the one source for colour,
type, logos and the b7- component classes. This script vendors its built files
at the commit pinned in DESIGN_VERSION, so the site never paints a colour or
loads a font of its own.

Usage: tools/sync-design.py <design-checkout>

The only transformation is in tokens.css: the design system switches themes on
[data-theme] and the system setting, while Material for MkDocs switches on
[data-md-color-scheme] (default / slate) and handles the system setting itself
through its palette toggle. The selectors are rewritten to Material's, and the
prefers-color-scheme block is dropped so an explicit toggle always wins.
"""

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "assets" / "design"


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: tools/sync-design.py <design-checkout>", file=sys.stderr)
        return 2
    pkg = Path(sys.argv[1]) / "packages" / "design"
    if not (pkg / "tokens.json").is_file():
        print(f"error: {pkg} is not the @beskar7/design package", file=sys.stderr)
        return 1

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "fonts").mkdir(parents=True)
    (OUT / "logos").mkdir()

    # Drop the source's own comments: they describe its [data-theme] switch.
    tokens = re.sub(r"/\*.*?\*/\n+", "", (pkg / "tokens.css").read_text(), flags=re.S)
    tokens = tokens.replace(':root,\n[data-theme="light"] {', ':root,\n[data-md-color-scheme="default"] {')
    tokens = tokens.replace('[data-theme="dark"] {', '[data-md-color-scheme="slate"] {')
    tokens, n = re.subn(
        r"@media \(prefers-color-scheme: dark\) \{\n  :root:not\(\[data-theme=\"light\"\]\) \{.*?\n  \}\n\}\n\n",
        "",
        tokens,
        flags=re.S,
    )
    if n != 1 or "data-theme" in tokens:
        print("error: tokens.css changed shape; update tools/sync-design.py", file=sys.stderr)
        return 1
    header = (
        "/* Vendored from github.com/beskar7/design by tools/sync-design.py. Do not edit;\n"
        "   theme selectors rewritten for Material for MkDocs ([data-md-color-scheme]). */\n"
    )
    (OUT / "tokens.css").write_text(header + tokens)

    shutil.copy(pkg / "src" / "styles" / "components.css", OUT / "components.css")
    fonts = pkg / "src" / "assets" / "fonts"
    for f in sorted(fonts.iterdir()):
        if f.suffix in {".woff2", ".css", ".txt"}:
            shutil.copy(f, OUT / "fonts" / f.name)
    logos = pkg / "src" / "assets" / "logos"
    for f in sorted(logos.glob("*.svg")):
        shutil.copy(f, OUT / "logos" / f.name)
    shutil.copy(pkg / "LICENSE", OUT / "LICENSE")
    print(f"synced design assets into {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
