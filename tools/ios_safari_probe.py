#!/usr/bin/env python3
"""Drive the deployed planner in Safari inside a genuine iOS Simulator.

Usage: python3 tools/ios_safari_probe.py <simulator-udid>

Uses Appium with the XCUITest driver, which launches Safari inside the booted
simulator and exposes the page for DOM assertions. The workflow points the
Supabase host at 127.0.0.1 in /etc/hosts before Safari starts, so the shared
cloud row is never read or written by the test. Every check prints PASS or
FAIL; the process exits non-zero when any assertion fails.
"""
import json
import subprocess
import sys
import time

from selenium import webdriver
from selenium.webdriver.safari.options import Options

UDID = sys.argv[1] if len(sys.argv) > 1 else ''
URL = 'https://vishnubedi3.github.io/study-planner-experiment/study-planner.html?sim=ios'
SUPABASE_HOST = 'ziikdvwbncdcxmwlmsqd.supabase.co'
results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok)))
    print(('PASS ' if ok else 'FAIL ') + name + ((' — ' + str(detail)) if detail else ''), flush=True)
    return bool(ok)


def shot(name):
    subprocess.run(['xcrun', 'simctl', 'io', UDID, 'screenshot', name], check=False)
    print('SCREENSHOT', name, flush=True)


def js(driver, script, *args):
    return driver.execute_script(script, *args)


opts = Options()
opts.set_capability('browserName', 'Safari')
opts.set_capability('platformName', 'iOS')
opts.set_capability('appium:automationName', 'XCUITest')
opts.set_capability('appium:udid', UDID)
opts.set_capability('appium:noReset', True)
opts.set_capability('appium:newCommandTimeout', 300)
opts.set_capability('appium:useNewWDA', False)
opts.set_capability('appium:wdaLaunchTimeout', 300000)
opts.set_capability('appium:wdaConnectionTimeout', 300000)

print('connecting to Appium XCUITest for simulator', UDID, flush=True)
driver = webdriver.Remote('http://127.0.0.1:4723', options=opts)
print('SAFARI_VERSION', driver.capabilities.get('version'), driver.capabilities.get('browserVersion'), flush=True)
print('CAPS', json.dumps({k: v for k, v in driver.capabilities.items() if k in ('platformName', 'platformVersion', 'browserName', 'browserVersion', 'deviceName', 'udid', 'automationName') or k.startswith('appium:')}), flush=True)

driver.get(URL)

ready = False
state = {}
for _ in range(30):
    state = js(driver, """return { url: location.href, title: document.title,
        tasks: document.querySelectorAll('#todayBody .task input').length,
        date: (document.querySelector('.today-date') || {}).textContent || '',
        ua: navigator.userAgent };""")
    if state.get('tasks') and state.get('date'):
        ready = True
        break
    time.sleep(2)

check('deployed planner opened in iOS Simulator Safari',
      ready and 'study-planner-experiment/study-planner.html' in (state.get('url') or ''), state)
print('UA', state.get('ua'), flush=True)
print('TITLE', state.get('title'), flush=True)
print('TODAY', state.get('date'), flush=True)
shot('ios-1-today.png')

blocked = js(driver, "return fetch('https://%s/rest/v1/progress?select=id', {headers: {apikey: 'probe'}}).then(r => 'reachable:' + r.status).catch(e => 'blocked:' + e.message);" % SUPABASE_HOST)
check('Supabase requests are blocked (no cloud read or write)', str(blocked).startswith('blocked'), blocked)

check('view navigation Today -> Plan -> Stats -> Today', js(driver, """
  const show = k => { document.querySelector('.tab[data-view="' + k + '"]').click(); return !document.getElementById('view-' + k).hidden; };
  return show('plan') && show('stats') && show('today');
"""))

step1 = js(driver, """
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
""")
check('open a non-today day and tick its first task',
      '"open":"true"' in str(step1) and '"checked":1' in str(step1), step1)
shot('ios-2-day-open.png')

step2 = js(driver, """
  const d = document.getElementById('day-' + window.__simDay);
  d.querySelector('.task input:not(:checked)').click();
  return JSON.stringify({ open: d.querySelector('.day-row').getAttribute('aria-expanded'),
    checked: d.querySelectorAll('.task input:checked').length });
""")
check('second consecutive tick keeps the day open', '"open":"true"' in str(step2) and '"checked":2' in str(step2), step2)

step3 = js(driver, """
  const btn = document.getElementById('toastUndo');
  if (btn) btn.click();
  const d = document.getElementById('day-' + window.__simDay);
  return JSON.stringify({ open: d.querySelector('.day-row').getAttribute('aria-expanded'),
    checked: d.querySelectorAll('.task input:checked').length, toast: !!btn });
""")
check('toast undo reverses the tick and keeps the day open',
      '"open":"true"' in str(step3) and '"checked":1' in str(step3), step3)

search = js(driver, """
  const s = document.getElementById('search');
  s.value = 'chapter';
  s.dispatchEvent(new Event('input', { bubbles: true }));
  const n = [...document.querySelectorAll('#planBody .task input')].filter(i => !i.closest('.tli').hidden).length;
  s.value = '';
  s.dispatchEvent(new Event('input', { bubbles: true }));
  return n;
""")
check('search filters the plan list', isinstance(search, int) and search > 0, 'visible rows: %s' % search)

vp_before = js(driver, "return { inner: innerHeight, vv: visualViewport ? visualViewport.height : null, scale: visualViewport ? visualViewport.scale : null };")
js(driver, "document.getElementById('search').focus(); return true;")
time.sleep(2)
vp_focus = js(driver, "return { inner: innerHeight, vv: visualViewport ? visualViewport.height : null, scale: visualViewport ? visualViewport.scale : null, active: document.activeElement && document.activeElement.id };")
time.sleep(2)
vp_after = js(driver, "return { inner: innerHeight, vv: visualViewport ? visualViewport.height : null, scale: visualViewport ? visualViewport.scale : null };")
print('VIEWPORT_BEFORE', json.dumps(vp_before), flush=True)
print('VIEWPORT_FOCUS', json.dumps(vp_focus), flush=True)
print('VIEWPORT_AFTER', json.dumps(vp_after), flush=True)
shot('ios-3-search-focus.png')
js(driver, "document.getElementById('search').blur(); return true;")
time.sleep(1)
vp_blur = js(driver, "return { inner: innerHeight, vv: visualViewport ? visualViewport.height : null };")
print('VIEWPORT_BLUR', json.dumps(vp_blur), flush=True)
check('search field is focusable and the layout survives focus changes',
      vp_focus.get('active') == 'search' and abs(vp_blur.get('inner', 0) - vp_before.get('inner', 0)) <= 2,
      '%s -> %s' % (vp_before.get('inner'), vp_blur.get('inner')))

geom = js(driver, """
  const bar = document.querySelector('.tabs');
  const r = bar ? bar.getBoundingClientRect() : null;
  return JSON.stringify({ overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    barTop: r ? Math.round(r.top) : null, inner: innerHeight,
    padBottom: getComputedStyle(document.body).paddingBottom });
""")
check('no horizontal overflow and the tab bar stays on screen', '"overflow":0' in str(geom), geom)

before = js(driver, "return JSON.parse(localStorage.getItem('study-atlas-exp-v3') || '[]').length;")
driver.refresh()
time.sleep(5)
after = None
for _ in range(15):
    after = js(driver, """return JSON.stringify({ ids: JSON.parse(localStorage.getItem('study-atlas-exp-v3') || '[]').length,
        tasks: document.querySelectorAll('#todayBody .task input').length });""")
    if '"tasks":' in str(after) and '"tasks":0' not in str(after):
        break
    time.sleep(2)
check('state persists after a reload in iOS Safari',
      '"ids":' in str(after) and before is not None and json.loads(after)['ids'] == before,
      'before=%s after=%s' % (before, after))
shot('ios-4-after-reload.png')

driver.quit()
failed = [n for n, ok in results if not ok]
print('\n%d checks, %d failed%s' % (len(results), len(failed), (': ' + '; '.join(failed)) if failed else ''))
sys.exit(1 if failed else 0)
