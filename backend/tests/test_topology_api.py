"""The Strategic View's endpoints: topology, flow, layout; and how changes reach the viewer"""

import time
import uuid

import pytest

from topology_builders import group, instance, link, org, snapshot, url

SG = '30000000-0000-4000-8000-000000000001'


@pytest.fixture(autouse=True)
def _latest_release(app, monkeypatch):
    from application.health import versions
    monkeypatch.setattr(versions, "latest_release", lambda *args, **kwargs: 'v2.5.20')


@pytest.fixture()
def api(client, auth_headers):
    def call(user, method, path, body=None):
        return getattr(client, method)(path, json=body, headers=auth_headers(user))
    return call


@pytest.fixture()
def notices(monkeypatch):
    """Notices the changes schedule, instead of the workers' queue"""
    import application.models.topology as topologyModel
    scheduled = []
    monkeypatch.setattr(topologyModel, 'scheduleNotice', lambda fleet_id, delay=2: scheduled.append((fleet_id, delay)))
    return scheduled


@pytest.fixture()
def fleets(db, make_user):
    """Two fleets of one user. Fleet A: servers 101 (pushes to 102) and 102; fleet B: server 103, which 102 pushes
    to, and 104, linked to nothing"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    user = make_user(f'topology-{uuid.uuid4().hex[:8]}@test.local')
    fleetA = Fleet(name='Fleet A', description='', user_id=user.id, timestamp=1)
    fleetB = Fleet(name='Fleet B', description='', user_id=user.id, timestamp=1)
    db.session.add_all([fleetA, fleetB])
    db.session.commit()
    servers = {}
    for n, fleet in ((101, fleetA), (102, fleetA), (103, fleetB), (104, fleetB)):
        server = Server(name=f'MISP {n}', url=url(n), user_id=user.id, fleet_id=fleet.id)
        server.authkey = f'key-{n}'
        db.session.add(server)
        servers[n] = server
    db.session.commit()

    def to(a, b, **kwargs):
        return link(b, url(b), localOrg=org(a), remoteOrg=org(b), remoteUuid=instance(b), **kwargs)
    sharing = group(SG, 'Partners', [org(101), org(102)], servers=[(102, False)])
    snapshots = {
        101: snapshot(101, hostOrg=org(101), links=[to(101, 102, push=True)], groups=[sharing]),
        102: snapshot(102, hostOrg=org(102), links=[to(102, 103, push=True)], groups=[sharing]),
        103: snapshot(103, hostOrg=org(103)),
        104: snapshot(104, hostOrg=org(104)),
    }
    for n, data in snapshots.items():
        redisModel.saveServerInfo(servers[n].uuid, data)
        redisModel.saveServerStatus(servers[n].uuid, {'version': '2.5.20', 'timestamp': 1700000000})
    yield user, fleetA, fleetB, servers
    for server in servers.values():
        redisModel.deleteServerData(server.uuid, server.id)


def key(server):
    return f'server:{server.id}'


# Topology

def test_the_topology_shows_the_fleet_and_its_neighbours(api, fleets):
    user, fleetA, fleetB, servers = fleets
    answer = api(user, 'get', f'/fleets/{fleetA.id}/topology')
    assert answer.status_code == 200
    data = answer.json
    nodes = {node['key']: node for node in data['nodes']}
    assert set(nodes) == {key(servers[101]), key(servers[102]), key(servers[103])}
    assert nodes[key(servers[103])]['kind'] == 'other_fleet' and nodes[key(servers[103])]['fleet_name'] == 'Fleet B'
    assert nodes[key(servers[101])]['host_org'] == {'uuid': org(101)['uuid'], 'name': 'Org 101'}
    assert nodes[key(servers[101])]['sharing_groups'] == [{'uuid': SG, 'name': 'Partners', 'roaming': False}]
    assert {edge['id'] for edge in data['edges']} == {f'{key(servers[101])}>{key(servers[102])}',
                                                      f'{key(servers[102])}>{key(servers[103])}'}
    assert data['findings'] == {'cutoffs': [], 'sg_gaps': []}
    assert data['fleets'] == {str(fleetA.id): 'Fleet A', str(fleetB.id): 'Fleet B'}


def test_only_the_owner_sees_a_topology(api, fleets, make_user):
    user, fleetA, _, _ = fleets
    other = make_user(f'other-{uuid.uuid4().hex[:8]}@test.local')
    assert api(other, 'get', f'/fleets/{fleetA.id}/topology').status_code == 404
    assert api(other, 'post', f'/fleets/{fleetA.id}/flow', {'source': 1, 'distribution': 3}).status_code == 404
    assert api(other, 'get', f'/fleets/{fleetA.id}/layout').status_code == 404
    assert api(other, 'get', f'/fleets/{fleetA.id}/boundary').status_code == 404


def test_findings_are_kept_until_a_server_changes(api, fleets, monkeypatch, notices):
    import application.models.servers as serverModel
    import application.models.topology as topologyModel
    import application.topology.findings as findingsModule
    user, fleetA, fleetB, servers = fleets
    calls = []
    real = findingsModule.findings
    monkeypatch.setattr(findingsModule, 'findings', lambda graph: calls.append(graph.selectedFleetId) or real(graph))
    api(user, 'get', f'/fleets/{fleetA.id}/topology')
    api(user, 'get', f'/fleets/{fleetA.id}/topology')
    assert calls == [fleetA.id]
    # The link 102 → 103 breaks: the owner is told once the fleet settles
    from application import redisModel
    for fleet in (fleetA, fleetB):
        redisModel.clearTopologyNotice(fleet.id)  # Adding the servers scheduled them already
    breakLink(serverModel, servers)
    assert notices == [(fleetA.id, 2)]
    # Meanwhile the map is the last one, said to be pending: computing the findings is the notice's work
    waiting = api(user, 'get', f'/fleets/{fleetA.id}/topology').json
    assert waiting['pending'] is True and waiting['findings'] == {'cutoffs': [], 'sg_gaps': []}
    assert calls == [fleetA.id]
    # The notice computes them (every fleet's); the map it reloads shows the cut-off
    topologyModel.notice(fleetA.id, Told(), now=time.time() + 60)
    assert sorted(calls) == sorted([fleetA.id, fleetA.id, fleetB.id])
    data = api(user, 'get', f'/fleets/{fleetA.id}/topology').json
    assert 'pending' not in data
    [cutoff] = data['findings']['cutoffs']
    assert [target['node'] for target in cutoff['targets']] == [key(servers[103])]
    assert len(calls) == 3


class Told:
    def __init__(self):
        self.fleets = []

    def topology_changed(self, fleet):
        self.fleets.append(fleet.id)


def breakLink(serverModel, servers):
    broken = link(103, url(103), push=True, localOrg=org(102), remoteOrg=org(103), remoteUuid=instance(103),
                  test='unreachable')
    serverModel.savePartialInfos(servers[102], {'connectedServers': [broken]})


def test_without_a_notice_on_its_way_the_map_is_computed(api, fleets, notices):
    import application.models.servers as serverModel
    from application import redisModel
    user, fleetA, fleetB, servers = fleets
    api(user, 'get', f'/fleets/{fleetA.id}/topology')
    breakLink(serverModel, servers)
    # Nothing would bring a kept map up to date (no worker took the notices, and they were forgotten)
    for fleet in (fleetA, fleetB):
        redisModel.clearTopologyNotice(fleet.id)
    data = api(user, 'get', f'/fleets/{fleetA.id}/topology').json
    assert 'pending' not in data and len(data['findings']['cutoffs']) == 1


def test_a_notice_of_another_fleet_counts_and_no_kept_map_is_computed(api, fleets, notices):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, _ = fleets
    for fleet in (fleetA, fleetB):
        redisModel.clearTopologyNotice(fleet.id)
    api(user, 'get', f'/fleets/{fleetA.id}/topology')
    topologyModel.changed(user.id, fleetB.id)
    # Fleet B's notice computes the findings of every fleet of the owner
    assert api(user, 'get', f'/fleets/{fleetA.id}/topology').json['pending'] is True
    # No map was kept for fleet B: it is computed
    assert 'pending' not in api(user, 'get', f'/fleets/{fleetB.id}/topology').json


def test_a_map_opened_while_the_notice_computes_is_the_last_one(app, fleets, notices, monkeypatch):
    """The notice clears its key before computing (a change meanwhile schedules the next one): the map opened during
    the computation is the last one, not the same findings computed a second time"""
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, _ = fleets
    topologyModel.topology(user, fleetA.id)
    topologyModel.changed(user.id, fleetA.id)
    seen = []
    compute = topologyModel.refreshFleets

    def openingMeanwhile(owner):
        # Only the computation is under way: no notice is scheduled (the fixture's own changes left some)
        for fleet in (fleetA, fleetB):
            redisModel.clearTopologyNotice(fleet.id)
        seen.append(topologyModel.topology(user, fleetA.id).get('pending'))
        return compute(owner)
    monkeypatch.setattr(topologyModel, 'refreshFleets', openingMeanwhile)
    topologyModel.notice(fleetA.id, Told(), now=time.time() + 60)
    assert seen == [True]
    assert not redisModel.topologyComputing(user.id)
    assert 'pending' not in topologyModel.topology(user, fleetA.id)


def test_the_notice_keeps_the_map_of_every_fleet(app, fleets, notices):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, _ = fleets
    topologyModel.changed(user.id, fleetA.id)
    topologyModel.notice(fleetA.id, Told(), now=time.time() + 60)
    version = redisModel.getTopologyVersion(user.id)
    for fleet in (fleetA, fleetB):
        kept = redisModel.getTopologyMap(fleet.id)
        assert kept[0] == version and kept[1]['fleet_id'] == fleet.id and 'pending' not in kept[1]


def test_a_process_without_the_graph_builds_it_from_what_it_was_built_from(api, db, fleets, monkeypatch):
    """Snapshots and health are read once per change: a process without the graph (or whose graph expired) uses what
    the graph was built from at the same counter value, with the acknowledgements as they are now"""
    import application.models.topology as topologyModel
    from application import redisModel
    from application.DBModels import HealthAck
    from application.models.health import issuesForUser
    user, fleetA, _, servers = fleets
    first = api(user, 'get', f'/fleets/{fleetA.id}/topology').json
    [issue, *_] = issuesForUser(user, server_id=servers[101].id)
    db.session.add(HealthAck(user_id=user.id, server_id=servers[101].id, issue_id=issue['id'],
                             issue_first_seen=issue['first_seen'], created=1))
    db.session.commit()
    topologyModel.forgetGraphs(user.id)
    monkeypatch.setattr(redisModel, 'getServerInfos', lambda uuids: pytest.fail('Snapshots read again'))
    again = api(user, 'get', f'/fleets/{fleetA.id}/topology').json
    assert again['edges'] == first['edges']
    counts = {node['key']: node['issues'] for node in again['nodes'] if node['kind'] != 'external'}
    expected = {node['key']: node['issues'] for node in first['nodes'] if node['kind'] != 'external'}
    expected[key(servers[101])] = dict(expected[key(servers[101])])
    expected[key(servers[101])][issue['severity']] -= 1
    assert counts == expected


# Flow

def test_a_flow_follows_the_links(api, fleets):
    user, fleetA, _, servers = fleets
    answer = api(user, 'post', f'/fleets/{fleetA.id}/flow', {'source': servers[101].id, 'distribution': 3,
                                                             'tags': ['tlp:green']})
    assert answer.status_code == 200
    data = answer.json
    assert data['nodes'][key(servers[103])]['status'] == 'reached' and data['nodes'][key(servers[103])]['hops'] == 2
    assert data['query']['org'] == {'uuid': org(101)['uuid'], 'name': 'Org 101'}  # The host organisation by default
    assert data['query']['tags'] == ['tlp:green'] and data['off_map'] == []
    edge = data['edges'][f'{key(servers[101])}>{key(servers[102])}']
    assert edge['result'] == 'carries' and edge['mechanisms'][f'push:{servers[101].id}:102']['result'] == 'carries'
    sharing = api(user, 'post', f'/fleets/{fleetA.id}/flow', {'source': servers[101].id, 'distribution': 4,
                                                              'sharing_group': SG, 'mode': 'config'}).json
    assert sharing['nodes'][key(servers[102])]['status'] == 'reached'
    assert sharing['nodes'][key(servers[103])]['status'] == 'unreached'


@pytest.mark.parametrize('body, status', [
    (None, 400),
    ({'distribution': 3}, 400),
    ({'source': 'one', 'distribution': 3}, 400),
    ({'source': 999999, 'distribution': 3}, 404),
    ({'source': 'SELF', 'distribution': 7}, 400),
    ({'source': 'SELF', 'distribution': True}, 400),
    ({'source': 'SELF', 'distribution': 4}, 400),
    ({'source': 'SELF', 'distribution': 4, 'sharing_group': '30000000-0000-4000-8000-000000000099'}, 400),
    ({'source': 'SELF', 'distribution': 3, 'org': 'not a uuid'}, 400),
    ({'source': 'SELF', 'distribution': 3, 'tags': 'tlp:green'}, 400),
    ({'source': 'SELF', 'distribution': 3, 'tags': ['']}, 400),
    ({'source': 'SELF', 'distribution': 3, 'mode': 'sometimes'}, 400),
])
def test_a_bad_flow_query_is_refused(api, fleets, body, status):
    user, fleetA, _, servers = fleets
    if isinstance(body, dict) and body.get('source') == 'SELF':
        body = dict(body, source=servers[101].id)
    answer = api(user, 'post', f'/fleets/{fleetA.id}/flow', body)
    assert answer.status_code == status and answer.json['error']


# Boundary

def test_the_boundary_lists_what_crosses_the_edge(api, fleets, notices):
    import application.models.servers as serverModel
    user, fleetA, _, servers = fleets
    # Fleet A's servers only talk to each other and to fleet B: nothing crosses
    assert api(user, 'get', f'/fleets/{fleetA.id}/boundary').json == {'fleet_id': fleetA.id, 'crossings': [],
                                                                      'borders': {}, 'off_map': []}
    partner = link(5, 'https://partner.test/', push=True, localOrg=org(101), remoteOrg=org(9, 'Partner'),
                   remoteUuid='20000000-0000-4000-8000-000000000009')
    serverModel.savePartialInfos(servers[101], {'connectedServers': [
        link(102, url(102), push=True, localOrg=org(101), remoteOrg=org(102), remoteUuid=instance(102)), partner]})
    answer = api(user, 'get', f'/fleets/{fleetA.id}/boundary')
    assert answer.status_code == 200
    [crossing] = answer.json['crossings']
    assert crossing['mechanism'] == f'push:{servers[101].id}:5' and crossing['direction'] == 'out'
    assert crossing['inside'] == key(servers[101]) and crossing['filter']['state'] == 'open'
    assert crossing['sharing_groups']['held'] == 1 and crossing['distributions']['3'] == 'yes'
    assert list(answer.json['borders']) == [key(servers[101])]


def test_the_organisations_the_servers_disagree_on(api, fleets, notices, monkeypatch, make_user):
    import application.models.health as healthModel
    from application import redisClient
    from application.models import organisationDigests
    monkeypatch.setattr(healthModel, 'publishServerHealth', lambda server: None)
    user, fleetA, _, servers = fleets
    path = f'/fleets/{fleetA.id}/organisations'
    assert api(user, 'get', path).json == {'compared': [], 'not_compared': sorted([key(servers[101]), key(servers[102])]),
                                           'conflicts': [], 'edges': {}}
    ours, theirs = org(21, 'CIRCL'), org(22, 'CIRCL')
    try:
        organisationDigests.remember(servers[101], [ours])
        organisationDigests.remember(servers[102], [theirs])
        answer = api(user, 'get', path)
        assert answer.status_code == 200
        [conflict] = answer.json['conflicts']
        assert conflict['kind'] == 'uuid' and conflict['name'] == 'CIRCL'
        # 101 pushes to 102, where CIRCL is another organisation: the first of its events creates a copy there
        edge = f'{key(servers[101])}>{key(servers[102])}'
        assert answer.json['edges'] == {edge: [{'conflict': conflict['id'], 'uuid': ours['uuid'],
                                                'state': 'would_copy'}]}
        assert api(make_user(f'other-{uuid.uuid4().hex[:8]}@test.local'), 'get', path).status_code == 404
    finally:
        redisClient.delete(f'fleet-org-findings:{fleetA.id}')


# Layout

def test_the_layout_is_saved_per_fleet(api, fleets):
    user, fleetA, fleetB, servers = fleets
    path = f'/fleets/{fleetA.id}/layout'
    assert api(user, 'get', path).json == {'positions': {}}
    saved = api(user, 'put', path, {'positions': {'server:1': {'x': 10, 'y': -2.5}, 'uuid:abc': {'x': 0, 'y': 0}}})
    assert saved.status_code == 200
    moved = api(user, 'put', path, {'positions': {'server:1': {'x': 11, 'y': 3}}}).json
    assert moved == {'positions': {'server:1': {'x': 11.0, 'y': 3.0}, 'uuid:abc': {'x': 0.0, 'y': 0.0}}}
    rearranged = api(user, 'put', path, {'positions': {'server:2': {'x': 1, 'y': 1}}, 'replace': True}).json
    assert rearranged == {'positions': {'server:2': {'x': 1.0, 'y': 1.0}}}
    assert api(user, 'get', f'/fleets/{fleetB.id}/layout').json == {'positions': {}}


@pytest.mark.parametrize('body', [
    None, {'positions': []}, {'positions': {'server:1': [1, 2]}}, {'positions': {'server:1': {'x': 1}}},
    {'positions': {'server:1': {'x': 'a', 'y': 1}}}, {'positions': {'server:1': {'x': True, 'y': 1}}},
    {'positions': {'': {'x': 1, 'y': 1}}}, {'positions': {'k' * 256: {'x': 1, 'y': 1}}},
])
def test_a_bad_layout_is_refused(api, fleets, body):
    user, fleetA, _, _ = fleets
    assert api(user, 'put', f'/fleets/{fleetA.id}/layout', body).status_code == 400


def test_a_layout_is_bounded(api, fleets, monkeypatch):
    import application.models.topology as topologyModel
    user, fleetA, _, _ = fleets
    monkeypatch.setattr(topologyModel, 'MAX_LAYOUT_POSITIONS', 2)
    path = f'/fleets/{fleetA.id}/layout'
    assert api(user, 'put', path, {'positions': {'a': {'x': 1, 'y': 1}, 'b': {'x': 1, 'y': 1}}}).status_code == 200
    assert api(user, 'put', path, {'positions': {'c': {'x': 1, 'y': 1}}}).status_code == 400
    assert api(user, 'put', path, {'positions': {'c': {'x': 1, 'y': 1}}, 'replace': True}).status_code == 200


def test_a_deleted_fleet_takes_its_layout_along(api, fleets, db):
    from application.DBModels import FleetLayoutPosition
    user, fleetA, fleetB, _ = fleets
    api(user, 'put', f'/fleets/{fleetB.id}/layout', {'positions': {'a': {'x': 1, 'y': 1}}})
    fleetId = fleetB.id
    db.session.delete(fleetB)
    db.session.commit()
    assert FleetLayoutPosition.query.filter_by(fleet_id=fleetId).count() == 0


# Changes

def test_changes_are_noted_once_per_quiet_period(app, fleets, notices):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, _, servers = fleets
    redisModel.clearTopologyNotice(fleetA.id)
    before = redisModel.getTopologyVersion(user.id)
    topologyModel.changed(user.id, fleetA.id, now=1000.0)
    topologyModel.changed(user.id, fleetA.id, now=1001.0)
    assert redisModel.getTopologyVersion(user.id) == before + 2
    assert notices == [(fleetA.id, 2)]


def test_the_notice_waits_for_the_fleet_to_settle(app, fleets, notices):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, _, _ = fleets

    class Emitter:
        told = []

        def topology_changed(self, fleet):
            self.told.append(fleet.id)
    emitter = Emitter()
    topologyModel.changed(user.id, fleetA.id, now=1000.0)
    assert topologyModel.notice(fleetA.id, emitter, now=1001.5) is False
    assert notices[-1] == (fleetA.id, pytest.approx(0.5))
    assert emitter.told == []
    assert topologyModel.notice(fleetA.id, emitter, now=1002.5) is True
    assert emitter.told == [fleetA.id]
    # Its findings are ready for the map that reloads
    version = redisModel.getTopologyVersion(user.id)
    assert redisModel.getTopologyFindings(fleetA.id, version) == {'cutoffs': [], 'sg_gaps': []}
    # The next change schedules a new notice
    notices.clear()
    topologyModel.changed(user.id, fleetA.id, now=1010.0)
    assert notices == [(fleetA.id, 2)]


def test_the_notice_reaches_the_owner_only(app, fleets, monkeypatch):
    from application.controllers.websocket import SocketioEmitter, userRoom
    user, fleetA, _, _ = fleets
    emitter = SocketioEmitter.__new__(SocketioEmitter)
    sent = []

    class Socket:
        def emit(self, event, data, to=None):
            sent.append((event, data, to))
    emitter.socketio = Socket()
    emitter.topology_changed(fleetA)
    assert sent == [('TOPOLOGY_CHANGED', {'fleet_id': fleetA.id}, userRoom(user.id))]


def test_only_a_reachability_change_of_a_connection_test_counts(app, fleets, notices):
    import application.models.servers as serverModel
    from application import redisModel
    user, fleetA, _, servers = fleets
    before = redisModel.getTopologyVersion(user.id)
    serverModel.recordConnectionTest(servers[101], {'version': '2.5.20'})
    assert redisModel.getTopologyVersion(user.id) == before
    serverModel.recordConnectionTest(servers[101], {'error': 'Timeout'})
    assert redisModel.getTopologyVersion(user.id) == before + 1


def test_a_server_moved_to_another_fleet_changes_both(app, db, fleets, notices):
    from application import redisModel
    user, fleetA, fleetB, servers = fleets
    redisModel.clearTopologyNotice(fleetA.id)
    redisModel.clearTopologyNotice(fleetB.id)
    servers[102].fleet_id = fleetB.id
    db.session.commit()
    assert {fleetId for fleetId, _ in notices} == {fleetA.id, fleetB.id}


def test_the_layout_migration(flask_cli):
    import sqlite3
    flask_cli.upgrade()
    with sqlite3.connect(flask_cli.db_path) as connection:
        columns = [row[1] for row in connection.execute('PRAGMA table_info(fleet_layout_positions)')]
    assert columns == ['id', 'fleet_id', 'node_key', 'x', 'y', 'updated']
    result = flask_cli.run('db', 'downgrade', 'a7c3e9f4b2d8')
    assert result.returncode == 0, result.stderr
