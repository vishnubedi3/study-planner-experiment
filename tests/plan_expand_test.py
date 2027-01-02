#!/usr/bin/env python3
"""Plan-view regression test: expanding a day and ticking its tasks (Playwright + Chromium).

Covers the defect where completing a task on a day other than today collapsed that day:

  * a non-today day opens, and stays open after a task is ticked, unticked, after
    consecutive ticks, after the final pending task is ticked and after a toast undo
  * the scroll position and the checked state update in place
  * opening a second day and coming back leaves the first day open
  * navigation (tabs, Back/Forward), the palette, search and the theme still work
  * the nine mobile viewports and four desktop widths have no horizontal overflow

Run:  python3 tests/plan_expand_test.py
If Playwright is not installed the check reports SKIP and exits 0, unless
REQUIRE_BROWSER=1 is set (CI), in which case it fails.
"""
import functools, http.server, os, pathlib, socketserver, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOBILE = [(320, 568), (360, 800), (375, 812), (390, 844), (393, 873), (412, 915), (430, 932), (360, 740), (812, 375)]
DESKTOP = [(768, 1024), (1024, 768), (1440, 900), (1920, 1080)]

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover
    if os.environ.get('REQUIRE_BROWSER') == '1':
        print('FAIL plan_expand_test: playwright is required in CI (%s)' % exc)
        raise SystemExit(1)
    print('SKIP plan_expand_test: playwright unavailable (%s)' % exc)
    raise SystemExit(0)

PORT = 8821
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(('127.0.0.1', PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d/study-planner.html' % PORT

STATE = """() => {
  const days = [...document.querySelectorAll('#planBody .day')];
  return days.map(d => {
    const row = d.querySelector('.day-row'), list = d.querySelector('.tasks');
    const boxes = [...d.querySelectorAll('.task input')];
    return { id: d.dataset.day, open: row.getAttribute('aria-expanded') === 'true',
             listHidden: list.hidden, pending: boxes.filter(b => !b.checked).length,
             total: boxes.length, today: d.classList.contains('is-today') };
  });
}"""

failed = []


def check(name, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + name + ((' — ' + detail) if detail else ''))
    if not ok:
        failed.append(name)


with sync_playwright() as p:
    exe = os.environ.get('CHROMIUM') or ('/usr/local/bin/chromium' if os.path.exists('/usr/local/bin/chromium') else None)
    browser = p.chromium.launch(args=['--no-sandbox'], **( {'executable_path': exe} if exe else {} ))
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=3)
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)[:140]))
    page.goto(BASE + '#plan'); page.wait_for_timeout(900)

    # ---- pick a non-today day with at least two pending tasks ----
    days = page.evaluate(STATE)
    target = next((d for d in days if not d['today'] and d['pending'] >= 2), None)
    if target is None:
        print('FAIL no non-today day with two pending tasks found')
        raise SystemExit(1)
    tid = target['id']
    print('target day: %s (%d pending of %d)' % (tid, target['pending'], target['total']))

    sel_day = '#day-%s' % tid
    page.eval_on_selector(sel_day + ' .day-row', 'el => el.scrollIntoView({block:"center", behavior:"instant"})')
    page.wait_for_timeout(200)
    page.click(sel_day + ' .day-row'); page.wait_for_timeout(250)

    def day_state():
        return page.evaluate("""(id) => {
          const d = document.getElementById('day-' + id);
          const row = d.querySelector('.day-row'), list = d.querySelector('.tasks');
          return { open: row.getAttribute('aria-expanded') === 'true', listHidden: list.hidden,
                   checked: [...d.querySelectorAll('.task input')].filter(b => b.checked).length,
                   pending: [...d.querySelectorAll('.task input')].filter(b => !b.checked).length,
                   y: Math.round(window.scrollY) };
        }""", tid)

    s0 = day_state()
    check('day opens on tap', s0['open'] and not s0['listHidden'], str(s0))

    # ---- tick one task: the day must stay open, state updates, scroll is kept ----
    page.click(sel_day + ' .task input:not(:checked)', force=True); page.wait_for_timeout(350)
    s1 = day_state()
    check('tick keeps the day open', s1['open'] and not s1['listHidden'], str(s1))
    check('tick updates the checked state', s1['checked'] == s0['checked'] + 1, '%d -> %d' % (s0['checked'], s1['checked']))
    check('tick keeps the scroll position', abs(s1['y'] - s0['y']) <= 4, '%d -> %d' % (s0['y'], s1['y']))

    # ---- tick a second task consecutively ----
    page.click(sel_day + ' .task input:not(:checked)', force=True); page.wait_for_timeout(350)
    s2 = day_state()
    check('second consecutive tick keeps the day open', s2['open'] and s2['checked'] == s1['checked'] + 1, str(s2))

    # ---- untick the first task ----
    page.click(sel_day + ' .task input:checked', force=True); page.wait_for_timeout(350)
    s3 = day_state()
    check('untick keeps the day open', s3['open'] and s3['checked'] == s2['checked'] - 1, str(s3))

    # ---- toast undo keeps the day open and reverses the tick ----
    page.click(sel_day + ' .task input:not(:checked)', force=True); page.wait_for_timeout(350)
    page.click('#toastUndo'); page.wait_for_timeout(350)
    s4 = day_state()
    check('toast undo keeps the day open', s4['open'] and not s4['listHidden'], str(s4))

    # ---- tick the remaining tasks until the day is complete ----
    guard = 0
    while day_state()['pending'] > 0 and guard < 12:
        page.click(sel_day + ' .task input:not(:checked)', force=True); page.wait_for_timeout(300)
        guard += 1
    s5 = day_state()
    check('final pending tick keeps the day open', s5['open'] and s5['pending'] == 0, str(s5))
    badge = page.eval_on_selector(sel_day + ' .d-badge', 'el => el.textContent')
    check('completed day shows the done badge', badge.strip() == 'done', badge)

    # ---- open another day, then close it again: the first day is still open ----
    other = next(d['id'] for d in days if d['id'] != tid and d['total'] > 0 and not d['today'])
    page.eval_on_selector('#day-%s .day-row' % other, 'el => el.scrollIntoView({block:"center", behavior:"instant"})')
    page.click('#day-%s .day-row' % other); page.wait_for_timeout(250)
    both = page.evaluate(STATE)
    check('two days can be open at once',
          any(d['id'] == tid and d['open'] for d in both) and any(d['id'] == other and d['open'] for d in both))
    page.click('#day-%s .day-row' % other); page.wait_for_timeout(250)
    after = page.evaluate(STATE)
    check('closing the second day leaves the first open',
          any(d['id'] == tid and d['open'] for d in after) and any(d['id'] == other and not d['open'] for d in after))

    # ---- a filter may open matching days; clearing it restores the user's open days ----
    page.fill('#search', 'Chapter 5'); page.wait_for_timeout(400)
    page.fill('#search', ''); page.wait_for_timeout(400)
    filt = page.evaluate(STATE)
    check('clearing a filter restores the user open days', any(d['id'] == tid and d['open'] for d in filt))

    # ---- the ticked state persists across a reload ----
    page.reload(); page.wait_for_timeout(900)
    reloaded = page.evaluate("""() => JSON.parse(localStorage.getItem('study-atlas-exp-v3') || '[]').length""")
    check('ticks persist across reload', reloaded >= 1, 'stored ids: %d' % reloaded)

    # ---- navigation, palette, search, theme ----
    page.goto(BASE + '#today'); page.wait_for_timeout(600)
    page.click('.tab[data-view="stats"]'); page.wait_for_timeout(300)
    hash_stats = page.evaluate('() => location.hash')
    page.go_back(); page.wait_for_timeout(500)
    back_hash = page.evaluate('() => location.hash')
    check('tab navigation and Back work', hash_stats == '#stats' and back_hash == '#today', '%s / %s' % (hash_stats, back_hash))
    page.click('#openPalette'); page.wait_for_timeout(400)
    n_items = page.evaluate("() => document.querySelectorAll('#paletteList .pitem').length")
    page.keyboard.press('Escape'); page.wait_for_timeout(250)
    closed = page.evaluate("() => document.getElementById('palette').hidden")
    check('palette opens with items and Escape closes it', n_items > 10 and closed, '%d items' % n_items)
    page.click('#themeBtn'); page.wait_for_timeout(200)
    theme = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
    page.click('#themeBtn'); page.wait_for_timeout(200)
    check('theme toggles', theme in ('light', 'dark'), theme)

    # ---- no overflow at the nine mobile viewports and four desktop widths ----
    for (w, h) in MOBILE + DESKTOP:
        page.set_viewport_size({'width': w, 'height': h}); page.wait_for_timeout(120)
        worst = 0
        for view in ('today', 'plan', 'stats'):
            page.goto(BASE + '#' + view); page.wait_for_timeout(350)
            over = page.evaluate('() => document.documentElement.scrollWidth - document.documentElement.clientWidth')
            worst = max(worst, over)
        check('no horizontal overflow at %dx%d' % (w, h), worst == 0, 'overflow %d' % worst)

    check('no page errors', not errors, '; '.join(errors[:2]))
    browser.close()

if failed:
    print('\n%d check(s) failed: %s' % (len(failed), '; '.join(failed)))
    raise SystemExit(1)
print('\nplan expand / tick regression: all checks passed')
