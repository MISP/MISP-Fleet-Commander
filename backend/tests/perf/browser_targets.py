"""The Strategic View's browser targets on the synthetic fleet (see README.md), against an instance serving it:

- first open, no saved layout: the map is interactive less than 5 s after its data arrived, then nothing moves;
- reopen, from the layout the first open saved: interactive less than 1 s after its data;
- panning and zooming: no browser task of 50 ms or more;
- the Flow lens (the default event, every server), the Boundary lens and a real-event trace (an unknown UUID: the
  synthetic servers can't be asked, which still draws every server's answer) render on it.

It replaces the fleet's saved layout (the first open lays the map out again) and starts one trace job.

    python tests/perf/browser_targets.py --url http://localhost:5000 --fleet <id> --email <owner> --password <...>

Needs Playwright (`pip install playwright`) and Chrome or Chromium (`--chrome <path>`, else Playwright's own browser).
`--shots <dir>` keeps a screenshot of each step. Exits with 1 when a target is missed or the page logs an error."""

import argparse
import base64
import json
import sys
import time
import urllib.request
import uuid

FIRST_OPEN_S = 5.0
REOPEN_S = 1.0
LONG_TASK_MS = 50
SETTLE_WATCH_MS = 2000

# Long tasks and attribute changes on the canvas, recorded from the start of each page
PROBE = """
window.__longTasks = [];
try {
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) window.__longTasks.push({start: entry.startTime, duration: entry.duration});
  }).observe({type: 'longtask', buffered: true});
} catch (e) {}
window.__watchMoves = (ms) => new Promise((resolve) => {
  const svg = document.querySelector('.sv-canvas svg');
  if (!svg) { resolve({count: -1, what: {}}); return; }
  let count = 0;
  const what = {};
  const observer = new MutationObserver((records) => {
    for (const record of records) {
      if (['transform', 'x', 'y', 'cx', 'cy', 'd', 'x1', 'y1', 'x2', 'y2'].includes(record.attributeName)) {
        count++;
        const key = `${record.target.tagName}.${(record.target.getAttribute('class') || '').split(' ')[0]} ${record.attributeName}`;
        what[key] = (what[key] || 0) + 1;
      }
    }
  });
  observer.observe(svg, {subtree: true, attributes: true});
  setTimeout(() => { observer.disconnect(); resolve({count, what}); }, ms);
});
"""


def request(url, token=None, body=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method or ('POST' if data else 'GET'))
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)


def claims(token):
    payload = token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))


class Check:
    def __init__(self):
        self.results = []

    def target(self, label, value, limit, unit='s'):
        ok = value < limit
        self.results.append(ok)
        print(f"{'ok  ' if ok else 'MISS'} {label}: {value:.2f} {unit} (target < {limit} {unit})")

    def note(self, label, value):
        print(f'     {label}: {value}')

    def expect(self, label, ok):
        self.results.append(bool(ok))
        print(f"{'ok  ' if ok else 'MISS'} {label}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--url', required=True, help='Where the instance is served, e.g. http://localhost:5000')
    parser.add_argument('--fleet', type=int, required=True, help='The synthetic fleet')
    parser.add_argument('--email')
    parser.add_argument('--password')
    parser.add_argument('--token', help='An access token, instead of --email and --password')
    parser.add_argument('--chrome', help='Chrome or Chromium to drive (default: Playwright\'s own)')
    parser.add_argument('--size', default='1440x900')
    parser.add_argument('--shots', help='A folder for a screenshot of each step')
    args = parser.parse_args(argv)
    base = args.url.rstrip('/')
    token = args.token or request(f'{base}/login', body={'email': args.email, 'password': args.password})['access_token']
    width, height = (int(part) for part in args.size.split('x'))
    request(f'{base}/fleets/{args.fleet}/layout', token, {'positions': {}, 'replace': True}, method='PUT')

    from playwright.sync_api import sync_playwright
    check = Check()
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chrome, headless=True) if args.chrome else \
            playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': width, 'height': height})
        context.add_init_script(
            f"localStorage.setItem('access_token', {json.dumps(token)});"
            f"localStorage.setItem('decoded_access_token', {json.dumps(json.dumps(claims(token)))});"
            "localStorage.setItem('access_token_type', 'Bearer');" + PROBE)
        page = context.new_page()
        page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
        page.on('pageerror', lambda error: errors.append(str(error)))
        # The map's data: its topology and its saved layout, fetched together
        marks = {}
        dataPaths = (f'/fleets/{args.fleet}/topology', f'/fleets/{args.fleet}/layout')
        page.on('response', lambda response: marks.__setitem__(response.url.rsplit('/', 1)[-1], time.perf_counter())
                if response.request.method == 'GET' and response.url.endswith(dataPaths) else None)
        layoutPuts = []
        page.on('request', lambda req: layoutPuts.append(req.post_data_json)
                if req.method == 'PUT' and req.url.endswith(f'/fleets/{args.fleet}/layout') else None)

        def shot(name):
            if args.shots:
                page.wait_for_timeout(400)
                page.screenshot(path=f'{args.shots}/{name}.png')

        def opened(reload=False):
            marks.clear()
            if reload:
                page.reload()
            else:
                page.goto(f'{base}/#/strategicView/{args.fleet}')
            page.wait_for_selector('.sv-zoom', timeout=60000)
            after = time.perf_counter() - max(marks['topology'], marks['layout'])
            requests = page.evaluate("""() => performance.getEntriesByType('resource')
                .filter((entry) => /\\/fleets\\/\\d+\\/(topology|layout)$/.test(entry.name))
                .map((entry) => `${entry.name.split('/').pop()} ${Math.round(entry.responseEnd - entry.startTime)} ms`)""")
            check.note('its data requests', ', '.join(requests))
            return after

        check.target('first open, map interactive after its data', opened(), FIRST_OPEN_S)
        page.wait_for_timeout(1000)
        saved = [put for put in layoutPuts if put and put.get('replace')]
        check.expect('first open saved the layout it computed', saved and len(saved[-1]['positions']) > 100)
        moves = page.evaluate(f'window.__watchMoves({SETTLE_WATCH_MS})')
        check.expect(f"nothing moves once settled ({moves['count']} position changes in {SETTLE_WATCH_MS} ms)",
                     moves['count'] == 0)
        if moves['count']:
            check.note('what moved', sorted(moves['what'].items(), key=lambda item: -item[1])[:6])
        shot('01-first-open')

        check.target('reopen from the saved layout, map interactive after its data', opened(reload=True), REOPEN_S)
        shot('02-reopen')

        # A node dragged on the reopened map (nothing simulated there) is redrawn where it is dropped, and saved there
        page.wait_for_timeout(800)
        hub = page.locator('g.pvt-node').filter(has=page.locator('text', has_text='-hub')).first
        grab = hub.bounding_box()
        before = hub.get_attribute('transform')
        layoutPuts.clear()
        page.mouse.move(grab['x'] + grab['width'] / 2, grab['y'] + grab['height'] / 2)
        page.mouse.down()
        page.mouse.move(grab['x'] + grab['width'] / 2 + 60, grab['y'] + grab['height'] / 2 + 40, steps=8)
        page.mouse.up()
        page.wait_for_timeout(1200)
        after = hub.get_attribute('transform')
        moved = [put for put in layoutPuts if put and not put.get('replace')]
        savedAt = next(iter(moved[-1]['positions'].values()), None) if moved else None
        drawnAt = [float(part) for part in after.replace('translate(', '').rstrip(')').split(',')] if after else None
        check.expect(f'a dragged node is redrawn and saved where it is dropped ({before} → {after}, saved {savedAt})',
                     after != before and savedAt is not None and drawnAt is not None
                     and abs(savedAt['x'] - drawnAt[0]) < 1 and abs(savedAt['y'] - drawnAt[1]) < 1)

        box = page.locator('.sv-canvas').bounding_box()
        cx, cy = box['x'] + box['width'] * 0.4, box['y'] + box['height'] * 0.5
        page.wait_for_timeout(500)
        since = page.evaluate('performance.now()')
        page.mouse.move(cx, cy)
        for step in range(12):
            page.mouse.wheel(0, -240 if step < 6 else 240)
            page.wait_for_timeout(60)
        for dx, dy in ((220, 0), (0, 160), (-260, -60), (40, -100)):
            page.mouse.move(cx, cy)
            page.mouse.down()
            page.mouse.move(cx + dx, cy + dy, steps=12)
            page.mouse.up()
            page.wait_for_timeout(80)
        page.wait_for_timeout(300)
        tasks = page.evaluate(f'window.__longTasks.filter((task) => task.start >= {since})')
        longest = max((task['duration'] for task in tasks), default=0)
        check.target(f'longest browser task while panning and zooming ({len(tasks)} over 50 ms)', longest,
                     LONG_TASK_MS, 'ms')

        def timedLens(label, open_lens, ready_selector):
            start = time.perf_counter()
            open_lens()
            page.wait_for_selector(ready_selector, timeout=60000)
            check.note(label, f'{time.perf_counter() - start:.2f} s')

        page.locator('.sv-lens', has_text='Flow').click()
        timedLens('Flow lens, result drawn', lambda: None, '.flow-result[aria-busy="false"] .headline')
        shot('03-flow')
        page.locator('.sv-lens', has_text='Boundary').click()
        timedLens('Boundary lens, summary drawn', lambda: None, '.boundary-summary[aria-busy="false"]')
        shot('04-boundary')

        page.locator('.sv-lens', has_text='Flow').click()
        page.locator('.sv-flow-kind', has_text='Real event').click()
        page.fill('#trace-uuid', str(uuid.uuid4()))
        page.locator('.trace-form button[type="submit"]').click()
        timedLens('Real-event trace, every server answered', lambda: None, '.trace-result[aria-busy="false"]')
        check.expect('the trace drew its result', page.locator('.trace-result').count() == 1)
        shot('05-trace')
        browser.close()

    check.expect(f'no error logged by the page ({len(errors)})', not errors)
    for error in errors[:10]:
        print('     ', error[:300])
    sys.exit(0 if all(check.results) else 1)


if __name__ == '__main__':
    main()
