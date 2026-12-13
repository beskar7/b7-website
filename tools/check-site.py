#!/usr/bin/env python3
# Copyright (c) 2026 beskar7 Contributors
# SPDX-License-Identifier: Apache-2.0
"""Check the built site: every internal link and anchor resolves, and no page
loads anything from a third-party host (fonts and styles are self-hosted).

Usage: tools/check-site.py <site-dir>
"""

import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

# Hosts a page may load a resource from. Links (<a href>) may go anywhere.
ALLOWED_RESOURCE_HOSTS: set[str] = set()


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.resources: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "a" and a.get("name"):
            self.ids.add(a["name"])
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag in {"img", "script", "iframe", "source"} and a.get("src"):
            self.resources.append(a["src"])
        if tag == "link" and a.get("href") and a.get("rel") in {"stylesheet", "preload", "icon", "modulepreload"}:
            self.resources.append(a["href"])


def target_file(site: Path, page: Path, path: str) -> Path:
    base = site if path.startswith("/") else page.parent
    t = (base / unquote(path.lstrip("/"))).resolve()
    if t.is_dir():
        t = t / "index.html"
    return t


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: tools/check-site.py <site-dir>", file=sys.stderr)
        return 2
    site = Path(sys.argv[1]).resolve()
    pages = {p.resolve(): None for p in site.rglob("*.html")}
    parsed: dict[Path, Page] = {}
    for p in pages:
        pp = Page()
        pp.feed(p.read_text(errors="replace"))
        parsed[p] = pp

    errors: list[str] = []
    for p, pp in parsed.items():
        rel = p.relative_to(site)
        for url in pp.resources:
            u = urlsplit(url)
            if u.scheme in {"http", "https"} or url.startswith("//"):
                if u.hostname not in ALLOWED_RESOURCE_HOSTS:
                    errors.append(f"{rel}: loads a third-party resource {url}")
        for url in pp.links:
            u = urlsplit(url)
            if u.scheme or url.startswith("//") or url.startswith("mailto:"):
                continue
            if rel.name == "404.html":
                continue  # 404.html links from the site root; it is served at any depth.
            if u.path:
                t = target_file(site, p, u.path)
                if not t.exists():
                    errors.append(f"{rel}: broken link {url}")
                    continue
            else:
                t = p
            if u.fragment and t.suffix == ".html":
                ids = parsed[t].ids if t in parsed else set()
                if unquote(u.fragment) not in ids:
                    errors.append(f"{rel}: missing anchor {url}")

    for e in sorted(set(errors)):
        print(e)
    print(f"checked {len(parsed)} pages: {len(set(errors))} problem(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
