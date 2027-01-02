#!/usr/bin/env python3
"""Rendered touch-target check for the planner's small controls (needs Playwright + Chromium).

Measures the actual bounding rectangles at nine mobile viewports of
  * #themeBtn, #openPalette and every .tab  - each must be at least 44 x 44 CSS px
  * the Today shortcut buttons (#todayBody .btn) - each must be at least 44 px high
and fails when a target is undersized or invisible, when two targets overlap, or
when a viewport overflows horizontally.  Task rows are reported for information
and must stay at their existing height.

Run:  python3 tests/touch_target_test.py
If Playwright is not installed the check reports SKIP and exits 0, unless
REQUIRE_BROWSER=1 is set (CI), in which case it fails.
"""
import functools, http.server, os, pathlib, socketserver, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEWPORTS = [(320, 568), (360, 800), (375, 812), (390, 844), (393, 873), (412, 915), (430, 932), (360, 740), (812, 375)]
MIN = 44
TASK_ROW_MIN_HEIGHT = 44

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover
    if os.environ.get('REQUIRE_BROWSER') == '1':
        print('FAIL touch_target_test: playwright is required in CI (%s)' % exc)
        raise SystemExit(1)
    print('SKIP touch_target_test: playwright unavailable (%s)' % exc)
    raise SystemExit(0)

PORT = 8811
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(('127.0.0.1', PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/study-planner.html' % PORT

MEASURE_BAR = """() => {
  const size = e => { const b = e.getBoundingClientRect(); return [b.width, b.height]; };
  const tb = document.getElementById('themeBtn'), op = document.getElementById('openPalette');
  const tabs = [...document.querySelectorAll('.tab')];
  const rects = [tb, op, ...tabs].filter(Boolean).map(e => e.getBoundingClientRect());
  let overlap = false;
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const A = rects[i], B = rects[j];
    if (A.left < B.right - 1 && B.left < A.right - 1 && A.top < B.bottom - 1 && B.top < A.bottom - 1) overlap = true;
  }
  const row = document.querySelector('#todayBody label.task');
  return { over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
           theme: size(tb), palette: size(op), tabs: tabs.map(size),
           visible: [tb, op, ...tabs].every(e => e.getClientRects().length > 0 && e.getBoundingClientRect().width > 0),
           overlap, taskRow: row ? size(row) : null };
}"""

# The shortcut buttons sit at the foot of the Today view, so they are measured
# after scrolling to the bottom: at the top of the page they can legitimately sit
# under the fixed bottom tab bar until the user scrolls.
MEASURE_SHORTCUTS = """() => {
  window.scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' });
  const size = e => { const b = e.getBoundingClientRect(); return [b.width, b.height]; };
  const btns = [...document.querySelectorAll('#todayBody button.btn')];
  const bar = document.querySelector('.tabbar') || document.querySelector('nav.tabs') || document.querySelector('.tabs');
  const barTop = bar ? bar.getBoundingClientRect().top : window.innerHeight;
  const rects = btns.map(e => e.getBoundingClientRect());
  let overlap = false;
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const A = rects[i], B = rects[j];
    if (A.left < B.right - 1 && B.left < A.right - 1 && A.top < B.bottom - 1 && B.top < A.bottom - 1) overlap = true;
  }
  const covered = rects.filter(r => r.bottom > barTop + 1).length;
  return { btns: btns.map(size), overlap, covered,
           visible: btns.every(e => e.getClientRects().length > 0 && e.getBoundingClientRect().width > 0) };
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
        page.evaluate("() => window.scrollTo({ top: 0, behavior: 'instant' })")
        page.wait_for_timeout(100)
        m = page.evaluate(MEASURE_BAR)
        bar = [m['theme'], m['palette']] + m['tabs']
        small_bar = [s for s in bar if s[0] < MIN - 0.5 or s[1] < MIN - 0.5]
        page.evaluate("() => window.scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' })")
        page.wait_for_timeout(150)
        sc = page.evaluate(MEASURE_SHORTCUTS)
        small_btn = [b for b in sc['btns'] if b[1] < MIN - 0.5 or b[0] <= 0]
        row_ok = m['taskRow'] is None or m['taskRow'][1] >= TASK_ROW_MIN_HEIGHT
        ok = (not small_bar and not small_btn and not m['overlap'] and not sc['overlap']
              and sc['covered'] == 0 and m['over'] == 0 and m['visible'] and sc['visible']
              and row_ok and len(sc['btns']) == 3)
        print(('ok   ' if ok else 'FAIL ')
              + '%dx%d theme=%dx%d palette=%dx%d tabs=%s shortcuts=%s row=%s overflow=%d overlap=%s covered=%d'
              % (w, h, m['theme'][0], m['theme'][1], m['palette'][0], m['palette'][1],
                 ','.join('%dx%d' % (t[0], t[1]) for t in m['tabs']),
                 ','.join('%dx%d' % (b[0], b[1]) for b in sc['btns']),
                 ('%dx%d' % (m['taskRow'][0], m['taskRow'][1])) if m['taskRow'] else 'none',
                 m['over'], (m['overlap'] or sc['overlap']), sc['covered']))
        if not ok:
            failed.append('%dx%d' % (w, h))
    browser.close()

if failed:
    print('\n%d viewport(s) failed: %s' % (len(failed), ', '.join(failed)))
    raise SystemExit(1)
print('\nall touch targets pass at %d viewports (bar controls >= %dx%d, shortcut buttons >= %d px high)'
      % (len(VIEWPORTS), MIN, MIN, MIN))
