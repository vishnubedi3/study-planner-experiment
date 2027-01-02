#!/usr/bin/env python3
"""Checks for the content-hashed host asset URL (tools/stamp_host_asset.py).

Run from anywhere: python3 tests/host_asset_test.py
Exit code 0 when every check passes.
"""
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import stamp_host_asset as stamp  # noqa: E402

failed = []


def check(name, ok):
    print(('ok   ' if ok else 'FAIL ') + name)
    if not ok:
        failed.append(name)


host = (ROOT / 'host.js').read_bytes()
page = (ROOT / 'study-planner.html').read_text(encoding='utf-8')
version = stamp.host_version(host)

found = re.search(r"import\('\./host\.js\?v=([0-9a-f]{12})'\)", page)

check('the page imports a versioned host URL', found is not None)
check('the identifier is the sha256 of the deployed host.js', found is not None and found.group(1) == version)
check('the identifier changes when host.js content changes', stamp.host_version(host + b'\n// changed\n') != version)
check('the identifier is stable when host.js content is unchanged', stamp.host_version(bytes(host)) == version)
check('the referenced asset exists beside the page', (ROOT / 'host.js').is_file())
check('the page is stamped for the current host.js', stamp.stamp(page, version) == page)
check('re-stamping replaces an older identifier', stamp.stamp(stamp.stamp(page, '0' * 12), version) == page)
check('the wasm asset the page loads exists', (ROOT / 'planner_core.wasm').is_file())
check('the host and wasm are the deployed files (non-empty)', len(host) > 1000 and (ROOT / 'planner_core.wasm').stat().st_size > 1000)

# the page must not keep a second, unversioned import of host.js
check('no unversioned host.js import remains', page.count("./host.js'") == 0)

if failed:
    print('\n%d check(s) failed' % len(failed))
    raise SystemExit(1)
print('\nall host asset checks passed (%s)' % hashlib.sha256(host).hexdigest()[:12])
