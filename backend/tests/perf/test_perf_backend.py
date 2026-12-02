"""The Strategic View's server-side targets on the synthetic fleet (see README.md): a fleet's map in under 300 ms, a
flow in under 200 ms. Times are the median of a few runs, printed with `-s`.

The map is timed as a viewer meets it: after a change, once the notice has computed the findings (the map reloads
when told, `TOPOLOGY_CHANGED`), with the graph built again (the notice runs in a worker, whose graph the web process
does not share); and again with the graph kept. A map opened before the notice computes the findings itself: that
time is printed, not held to the target."""

import os
import statistics
import time
import uuid

import pytest

import synthetic

TOPOLOGY_MS = 300
FLOW_MS = 200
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
    beforeNotice, runs = median_ms(get, runs=3, before=lambda: topologyModel.changed(user.id, fleet.id))
    print(f'topology before the notice (findings computed by the map): {beforeNotice:.0f} ms '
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
    assert max(flows.values()) < FLOW_MS
