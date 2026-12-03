# Performance checks of the Strategic View

The Strategic View has targets on a fleet of about a hundred servers: its map in under 300 ms on the server and
interactive in under a second in the browser once its data arrived (5 s when it lays the map out for the first time),
a flow and the Organisations lens in under 200 ms, nothing moving once the map settled, and no browser task of 50 ms or more while panning and
zooming; the page's other requests, the fleet's health issues and summary in under 200 ms and its server list in under
100 ms. These checks build such a fleet and measure it.

They are **not** part of the normal test suite.

## The synthetic fleet

`synthetic.py` writes a fleet of 100 servers where a refresh writes a real one: the servers in the database, their
snapshots, connection tests and sync users' volumes in Redis. Five hubs sync with each other, every other server pushes
to and pulls from its hub, some push across hubs, the hubs push to 30 partners outside the fleet (a third of which they
also pull from), ten sharing groups, sync users of partners and of organisations known only that way, and a few
faults: links failing their test, a server whose `prio` workers are dead, stale and unreachable servers. The same seed
gives the same fleet: 134 nodes and 295 edges on the map.

Each snapshot is a copy of a template with the sections the map reads replaced: by default the anonymised MISP 3.0.0
snapshot of the test fixtures; `--template` takes a snapshot as stored by a refresh (a real one is the worst case:
diagnostics make most of its size).

## On the server, in process

```bash
cd backend
MFC_PERF=1 python -m pytest tests/perf -s
MFC_PERF=1 MFC_PERF_TEMPLATE=/path/to/snapshot.json python -m pytest tests/perf -s   # another template
```

It builds the fleet in the test database (fakeredis) and times the map after a change (once the change notice computed
the findings, the graph built again, as a web process meets it), the map with its graph kept, the map before the notice
ran (the last map, pending), flows from a hub and from a server at the edge, the boundary, the Organisations lens (with
organisation listings written for every server: one name under two UUIDs, copies, a rename), the fleet's health issues,
the health summary and the server list. It fails when a target is missed.

## In the browser

The fleet must be served by an instance of your own (never a production one):

```bash
cd backend
python tests/perf/synthetic.py create --owner you@example.org [--template snapshot.json]   # prints the fleet's ID
python tests/perf/browser_targets.py --url http://localhost:5000 --fleet <ID> --email you@example.org --password ...
python tests/perf/synthetic.py remove --owner you@example.org
```

`synthetic.py` uses the database and Redis the environment configures, as the application does. Every server of the
fleet is on the reserved `synthetic.test` domain, where nothing answers: turn the background refresh off in the
instance's settings while the fleet is there, or its connection tests and refreshes replace the snapshots with errors
(run `create` again to start over). A link test or a refresh asked from the map fails the same way.

`browser_targets.py` needs Playwright (`pip install playwright`) and Chrome or Chromium (`--chrome <path>`, or
`playwright install chromium`). It replaces the fleet's saved layout (the first open lays the map out), opens the map
twice, pans and zooms, opens the Flow and Boundary lenses and traces an unknown event (one job: every synthetic server
fails to answer, which still draws an answer for each). `--shots <dir>` keeps a screenshot of each step, `--size`
sets the window (default `1440x900`). It exits with 1 when a target is missed or the page logs an error.
