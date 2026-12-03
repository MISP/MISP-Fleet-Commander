# Live validation of the data-flow engine

The Strategic View predicts where an event goes from the servers' configuration (`application/topology`). This
harness checks those predictions against MISP itself: it wires three MISP instances with sync links, publishes events,
lets them travel, and compares where each one landed (and as what) with what the engine said.

It is **not** part of the normal test suite: it needs its own MISP instances and takes a while.

## The lab

`lab/` holds a compose project of three MISP instances (`lab-a`, `lab-b`, `lab-c`) that only know each other. The
harness creates organisations, sync users, sync links, sharing groups and events in them, and it publishes events to
*all communities*: **never point it at MISP instances that have other sync links**. It refuses an instance whose host
organisation is not the one in `lab/lab.json`, or that has a sync link it did not make.

```bash
cd backend/tests/live/lab
./up.sh                     # First start: the instances boot one after the other, several minutes each
docker compose stop         # When done; `docker compose start` (or ./up.sh) brings it back quickly
```

The instances are reachable from the host at `https://192.168.250.11:8443` (a), `.12` (b) and `.13` (c), with a
self-signed certificate; site admin `admin@lab-a.test` (b, c likewise), password `LabAdmin-Pass-1`. Set `LAB_PREFIX`
if `192.168.250.0/24` is taken on your machine (and update `lab.json`). `LAB_A_TAG` (B, C) picks another image tag,
e.g. a 3.x one for a mixed run.

## Running

```bash
cd backend
MFC_LIVE_LAB=tests/live/lab/lab.json python -m pytest tests/live -v
```

Each scenario (`live_wirings.py`) resets the lab, connects the instances its own way, refreshes the servers in MFC
(the real refresh: snapshot, link tests, sync configuration), asks the engine where each of its events goes, publishes
the events, waits until every instance's workers are idle, then runs the pulls round by round. A test fails when an
event is missing where the engine said it would be, is present where it said it would not, landed as another copy
(distribution, sharing group, published, owner), or arrived after another number of pull rounds. The report of every
event on every instance is printed on failure and written next to the pytest temporary files (its path is printed).

Leftovers stay in the lab on purpose (a failed run can be inspected in MISP): each scenario cleans up what the
previous one configured when it starts, and every run uses new events.

`test_live_sync_links.py` sets sync links up the way the map does (`models/syncLinks.py`, the `sync_link` job): a push
from A to B made for real (sync user, its key, the entry, the link test), then an event published on A that must arrive
on B, and the undo; a pull both ways that brings an event; a failure forced before the entry exists, rolled back; a
wrong URL leaving a failed entry that the undo clears; a link made by the harness removed, its sync user disabled.
Every entry it makes is named with the lab's prefix and every user it makes is deleted at the end.

`test_live_trace.py` checks the real-event trace the same way: it wires the push chain, publishes two events, and
looks each one up on every instance with the trace's own lookup (`models/eventTrace.py`), comparing its answer with
the copy MISP holds (original or synced, distribution, published, creator) and with the engine's prediction. It also
blocklists a new UUID on one instance (the entry is removed afterwards) to check the blocklist answer.
