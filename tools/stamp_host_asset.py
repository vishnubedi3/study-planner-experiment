#!/usr/bin/env python3
"""Give host.js a content-hashed URL in study-planner.html.

The page loads its host bridge with `import('./host.js')`. That URL never
changes between deployments, so a browser or the GitHub Pages CDN can keep
serving an old host body for the length of its cache lifetime after a deploy.

This rewrites that import to `./host.js?v=<first 12 hex of sha256(host.js)>`,
so the URL changes exactly when the host content changes and never needs a
hand-maintained version number.

Usage:
    python3 tools/stamp_host_asset.py           rewrite the page in place
    python3 tools/stamp_host_asset.py --check   exit 1 if the page is not stamped
"""
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOST = ROOT / 'host.js'
PAGE = ROOT / 'study-planner.html'
IMPORT = re.compile(r"import\('\./host\.js(?:\?v=[0-9a-f]*)?'\)")


def host_version(data: bytes) -> str:
    """The deployment identifier: the first 12 hex digits of the host content hash."""
    return hashlib.sha256(data).hexdigest()[:12]


def stamp(page_text: str, version: str) -> str:
    """Rewrite the host import to carry `version`; exactly one import must exist."""
    out, n = IMPORT.subn("import('./host.js?v=%s')" % version, page_text)
    if n != 1:
        raise SystemExit('study-planner.html: expected exactly one host.js import, found %d' % n)
    return out


def main() -> int:
    if not HOST.is_file():
        raise SystemExit('host.js not found at %s' % HOST)
    version = host_version(HOST.read_bytes())
    text = PAGE.read_text(encoding='utf-8')
    want = stamp(text, version)
    if '--check' in sys.argv:
        if text != want:
            print('study-planner.html is not stamped for host.js?v=%s' % version)
            return 1
        print('host asset URL ok: ./host.js?v=%s' % version)
        return 0
    if text != want:
        PAGE.write_text(want, encoding='utf-8')
        print('stamped ./host.js?v=%s' % version)
    else:
        print('already stamped ./host.js?v=%s' % version)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
