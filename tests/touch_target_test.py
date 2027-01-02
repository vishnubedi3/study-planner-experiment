#!/usr/bin/env python3
"""Rendered touch-target check for the top-bar controls (needs Playwright + Chromium).

Measures the actual bounding rectangles of #themeBtn, #openPalette and every
.tab at the nine mobile viewports, and fails when any target is under 44 x 44
CSS pixels, when two targets overlap, or when a viewport overflows horizontally.

Run:  python3 tests/touch_target_test.py
If Playwright is not installed the check reports SKIP and exits 0.
"""
import functools, http.server, json, os, pathlib, socketserver, sys, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEWPORTS = [(320, 568), (360, 800), (375, 812), (390, 844), (393, 873), (412, 915), (430, 932), (360, 740), (812, 375)]
MIN = 44

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover
    print('SKIP touch_target_test: playwright unavailable (%s)' % exc)
    raise SystemExit(0)

PORT = 8811
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(('127.0.0.1', PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/study-planner.html' % PORT

MEASURE = """() => {
  const r = e => { const b = e.getBoundingClientRect(); return [b.width, b.height]; };
  const tb = document.getElementById('themeBtn'), op = document.getElementById('openPalette');
  const tabs = [...document.querySelectorAll('.tab')];
  const rects = [tb, op, ...tabs].filter(Boolean).map(e => e.getBoundingClientRect());
  let overlap = false;
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const A = rects[i], B = rects[j];
    if (A.left < B.right - 1 && B.left < A.right - 1 && A.top < B.bottom - 1 && B.top < A.bottom - 1) overlap = true;
  }
  return { over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
           theme: r(tb), palette: r(op), tabs: tabs.map(t => r(t)), overlap };
}"""

failed = []
with sync_playwright() as p:
    exe = os.environ.get('CHROMIUM') or ('/usr/local/bin/chromium' if os.path.exists('/usr/local/bin/chromium') else None)
    browser = p.chromium.launch(args=['--no-sandbox'], **( {'executable_path': exe} if exe else {} ))
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=3)
    page = ctx.new_page()
    page.goto(BASE + '#today'); page.wait_for_timeout(800)
    for (w, h) in VIEWPORTS:
        page.set_viewport_size({'width': w, 'height': h}); page.wait_for_timeout(150)
        m = page.evaluate(MEASURE)
        sizes = [m['theme'], m['palette']] + m['tabs']
        small = [s for s in sizes if s[0] < MIN - 0.5 or s[1] < MIN - 0.5]
        ok = not small and not m['overlap'] and m['over'] == 0
        print(('ok   ' if ok else 'FAIL ') + '%dx%d theme=%dx%d palette=%dx%d tabs=%s overflow=%d overlap=%s'
              % (w, h, m['theme'][0], m['theme'][1], m['palette'][0], m['palette'][1],
                 ','.join('%dx%d' % (t[0], t[1]) for t in m['tabs']), m['over'], m['overlap']))
        if not ok:
            failed.append('%dx%d' % (w, h))
    browser.close()

if failed:
    print('\n%d viewport(s) failed: %s' % (len(failed), ', '.join(failed)))
    raise SystemExit(1)
print('\nall touch targets are at least %d x %d CSS px at %d viewports' % (MIN, MIN, len(VIEWPORTS)))
