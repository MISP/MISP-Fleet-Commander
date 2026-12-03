"""The Strategic View's server-side targets on the synthetic fleet (see README.md): a fleet's map in under 300 ms, a
flow in under 200 ms; the page's other requests: the fleet's health issues and summary in under 200 ms, its server
list in under 100 ms. Times are the median of a few runs, printed with `-s`.

The map is timed as a viewer meets it: after a change, once the notice has computed the findings (the map reloads
when told, `TOPOLOGY_CHANGED`), with the graph built again (the notice runs in a worker, whose graph the web process
does not share); and again with the graph kept; and before the notice ran (the map as last served, pending). A map
opened when no notice is on its way computes the findings itself: that time is printed, not held to a target."""

import os
import statistics
import time
import uuid

import pytest

import synthetic

TOPOLOGY_MS = 300
FLOW_MS = 200
HEALTH_MS = 200
SERVER_LIST_MS = 100
RUNS = 5


@pytest.fixture(autouse=True)
def _latest_release(app, monkeypatch):
    from application.health import versions
    monkeypatch.setattr(versions, 'latest_release', lambda *args, **kwargs: 'v2.5.20')


@pytest.fixture()
def fleet(db, make_user):
    user = make_user(f'perf-{uuid.uuid4().hex[:8]}@test.local')
    template = os.environ.get('MFC_PERF_TEMPLATE')
    text = open(template).read() if template else synthetic.DEFAULT_TEMPLATE.read_text()
    planned = synthetic.plan(int(os.environ.get('MFC_PERF_SERVERS', '100')))
    fleet = synthetic.write(db, user, planned, text)
    yield user, fleet, planned
    synthetic.remove(db, user)


def median_ms(fn, runs=RUNS, before=None):
    times = []
    for _ in range(runs):
        if before is not None:
            before()
        start = time.perf_counter()
        fn()
        times.append(1000 * (time.perf_counter() - start))
    return statistics.median(times), times


def test_topology_and_flow_targets(client, auth_headers, fleet):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleet, planned = fleet
    headers = auth_headers(user)
    path = f'/fleets/{fleet.id}/topology'

    def get():
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        return response.get_json()

    data = get()
    managed = [node for node in data['nodes'] if node['kind'] == 'managed']
    print(f"\n{len(data['nodes'])} nodes ({len(managed)} managed), {len(data['edges'])} edges, "
          f"{len(data['findings']['cutoffs'])} cut-offs, {len(data['findings']['sg_gaps'])} sharing group gaps")
    assert len(managed) == len(planned)

    def changedThenNotice():
        topologyModel.changed(user.id, fleet.id)
        topologyModel.refreshFleets(user)
        topologyModel.forgetGraphs(user.id)

    afterNotice, runs = median_ms(get, before=changedThenNotice)
    print(f'topology after a change (findings ready, graph rebuilt): {afterNotice:.0f} ms {[round(t) for t in runs]}')
    warm, runs = median_ms(get)
    print(f'topology, graph kept: {warm:.0f} ms {[round(t) for t in runs]}')

    def changedNoticeOnItsWay():
        topologyModel.changed(user.id, fleet.id)
        assert redisModel.topologyNoticePending([fleet.id])
    beforeNotice, runs = median_ms(get, before=changedNoticeOnItsWay)
    assert get().get('pending') is True
    print(f'topology before the notice (the last map, pending): {beforeNotice:.0f} ms {[round(t) for t in runs]}')

    def changedNoNotice():
        topologyModel.changed(user.id, fleet.id)
        redisModel.clearTopologyNotice(fleet.id)
    computed, runs = median_ms(get, runs=3, before=changedNoNotice)
    print(f'topology after a change no notice will follow (findings computed by the map): {computed:.0f} ms '
          f'{[round(t) for t in runs]}')

    hub = next(node for node in managed if node['label'].endswith('-hub'))
    spoke = next(node for node in managed if not node['label'].endswith('-hub'))

    def flow(source, distribution):
        def call():
            response = client.post(f'/fleets/{fleet.id}/flow', headers=headers,
                                   json={'source': source['server_id'], 'distribution': distribution})
            assert response.status_code == 200, response.get_json()
        return call

    flows = {}
    for label, source, distribution in (('hub, all communities', hub, 3), ('spoke, all communities', spoke, 3),
                                        ('spoke, connected communities', spoke, 2)):
        flows[label], runs = median_ms(flow(source, distribution))
        print(f'flow from a {label}: {flows[label]:.0f} ms {[round(t) for t in runs]}')
    boundary, runs = median_ms(lambda: client.get(f'/fleets/{fleet.id}/boundary', headers=headers))
    print(f'boundary: {boundary:.0f} ms {[round(t) for t in runs]}')

    assert afterNotice < TOPOLOGY_MS
    assert warm < TOPOLOGY_MS
    assert beforeNotice < TOPOLOGY_MS
    assert max(flows.values()) < FLOW_MS


def test_the_pages_other_requests(client, auth_headers, fleet):
    """What the Strategic View asks besides its map: the issues of the fleet (Needs attention), the summary of every
    server's health (the sidebar), the fleet's servers"""
    user, fleet, planned = fleet
    headers = auth_headers(user)
    times = {}
    for label, path, target in (('health issues of the fleet', f'/health/issues?fleet_id={fleet.id}', HEALTH_MS),
                                ('health summary', '/health/summary', HEALTH_MS),
                                ('server list', f'/servers/index/{fleet.id}', SERVER_LIST_MS)):
        def call():
            response = client.get(path, headers=headers)
            assert response.status_code == 200
        call()  # The first read makes the snapshots' copies when missing
        times[label], runs = median_ms(call)
        print(f'{label}: {times[label]:.0f} ms {[round(t) for t in runs]}')
        assert times[label] < target, label
