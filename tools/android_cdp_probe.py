#!/usr/bin/env python3
"""Drive the deployed planner inside the Android emulator's Chrome over CDP.

Runs on the GitHub Actions runner after `adb forward tcp:9222
localabstract:chrome_devtools_remote`. Chrome starts on about:blank; the probe
blocks every Supabase request through CDP before it navigates to the planner,
so the shared cloud row is never read or written by the test. Every check
prints PASS or FAIL and the process exits non-zero when any assertion fails.
"""
import json
import sys
import time
import urllib.request

import websocket

URL_MARK = 'study-planner-experiment/study-planner.html'
PLANNER_URL = 'https://vishnubedi3.github.io/study-planner-experiment/study-planner.html?sim=android'
SUPABASE_HOST = 'ziikdvwbncdcxmwlmsqd.supabase.co'
results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' — ' + str(detail)) if detail else ''), flush=True)
    return bool(ok)


def targets():
    return json.load(urllib.request.urlopen('http://127.0.0.1:9222/json', timeout=20))


def connect():
    for _ in range(12):
        try:
            pages = [t for t in targets() if t.get('type') == 'page']
            if pages:
                return pages[0]
        except Exception as exc:
            print('waiting for chrome devtools: %s' % exc, flush=True)
        time.sleep(5)
    raise SystemExit('FAIL no Chrome page target on the emulator')


page = connect()
print('CHROME_TARGET', page.get('title'), page.get('url'), flush=True)
# Chrome rejects a DevTools websocket that carries an Origin header
ws = websocket.create_connection(page['webSocketDebuggerUrl'], timeout=60, suppress_origin=True)
counter = 0


def cmd(method, params=None):
    global counter
    counter += 1
    ws.send(json.dumps({"id": counter, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get('id') == counter:
            return msg.get('result', {})


def ev(expr):
    res = cmd('Runtime.evaluate', {"expression": expr, "returnByValue": True, "awaitPromise": True})
    if res.get('exceptionDetails'):
        return 'EXCEPTION: ' + json.dumps(res['exceptionDetails'])[:200]
    return res.get('result', {}).get('value')


# isolation first: block the shared Supabase backend before any planner code runs
cmd('Network.enable')
cmd('Network.setBlockedURLs', {"urls": ['*supabase.co*', '*supabase.in*']})
print('NETWORK_BLOCKING enabled for *supabase.co*', flush=True)
cmd('Page.enable')
cmd('Page.navigate', {"url": PLANNER_URL})
print('NAVIGATED', PLANNER_URL, flush=True)

ready = False
state = {}
for _ in range(40):
    state = ev("""JSON.stringify({ url: location.href, title: document.title,
        tasks: document.querySelectorAll('#todayBody .task input').length,
        date: (document.querySelector('.today-date') || {}).textContent || '' })""")
    try:
        st = json.loads(state)
    except Exception:
        st = {}
    if st.get('tasks') and st.get('date'):
        ready = True
        break
    time.sleep(4)

check('deployed planner opened in the emulator browser', URL_MARK in str(state) and ready, state)
print('UA', ev('navigator.userAgent'), flush=True)
print('TITLE', ev('document.title'), flush=True)
print('TODAY', ev("document.querySelector('.today-date') && document.querySelector('.today-date').textContent"), flush=True)

blocked = ev("""fetch('https://%s/rest/v1/progress?select=id', { headers: { apikey: 'probe' } })
  .then(r => 'reachable:' + r.status).catch(e => 'blocked:' + e.message)""" % SUPABASE_HOST)
check('Supabase requests are blocked (no cloud read or write)', str(blocked).startswith('blocked'), blocked)

check('view navigation Today -> Plan -> Stats -> Today', ev("""(() => {
  const show = k => { document.querySelector('.tab[data-view="' + k + '"]').click(); return !document.getElementById('view-' + k).hidden; };
  return show('plan') && show('stats') && show('today');
})()"""))

step1 = ev("""(() => {
  document.querySelector('.tab[data-view="plan"]').click();
  const days = [...document.querySelectorAll('#planBody .day')];
  const d = days.find(x => !x.classList.contains('is-today') && x.querySelectorAll('.task input:not(:checked)').length >= 2);
  if (!d) return 'no-day';
  d.querySelector('.day-row').click();
  window.__simDay = d.dataset.day;
  d.querySelector('.task input:not(:checked)').click();
  return JSON.stringify({ day: d.dataset.day,
    open: d.querySelector('.day-row').getAttribute('aria-expanded'),
    checked: d.querySelectorAll('.task input:checked').length });
})()""")
check('open a non-today day and tick its first task', '"open":"true"' in str(step1) and '"checked":1' in str(step1), step1)

step2 = ev("""(() => {
  const d = document.getElementById('day-' + window.__simDay);
  d.querySelector('.task input:not(:checked)').click();
  return JSON.stringify({ open: d.querySelector('.day-row').getAttribute('aria-expanded'),
    checked: d.querySelectorAll('.task input:checked').length });
})()""")
check('second consecutive tick keeps the day open', '"open":"true"' in str(step2) and '"checked":2' in str(step2), step2)

step3 = ev("""(() => {
  const btn = document.getElementById('toastUndo');
  if (btn) btn.click();
  const d = document.getElementById('day-' + window.__simDay);
  return JSON.stringify({ open: d.querySelector('.day-row').getAttribute('aria-expanded'),
    checked: d.querySelectorAll('.task input:checked').length, toast: !!btn });
})()""")
check('toast undo reverses the tick and keeps the day open', '"open":"true"' in str(step3) and '"checked":1' in str(step3), step3)

search = ev("""(() => {
  const s = document.getElementById('search');
  s.value = 'chapter';
  s.dispatchEvent(new Event('input', { bubbles: true }));
  const n = [...document.querySelectorAll('#planBody .task input')].filter(i => !i.closest('.tli').hidden).length;
  s.value = '';
  s.dispatchEvent(new Event('input', { bubbles: true }));
  return n;
})()""")
check('search filters the plan list', isinstance(search, int) and search > 0, 'visible rows: %s' % search)

before = ev("JSON.parse(localStorage.getItem('study-atlas-exp-v3') || '[]').length")
cmd('Page.reload')
time.sleep(6)
after_state = None
for _ in range(15):
    after_state = ev("""JSON.stringify({ ids: JSON.parse(localStorage.getItem('study-atlas-exp-v3') || '[]').length,
        tasks: document.querySelectorAll('#todayBody .task input').length })""")
    if '"tasks":' in str(after_state) and '"tasks":0' not in str(after_state):
        break
    time.sleep(4)
check('state persists after a reload in the emulator', '"ids":' in str(after_state) and before is not None and
      json.loads(after_state)['ids'] == before, 'before=%s after=%s' % (before, after_state))

failed = [n for n, ok in results if not ok]
print('\n%d checks, %d failed%s' % (len(results), len(failed), (': ' + '; '.join(failed)) if failed else ''))
sys.exit(1 if failed else 0)
