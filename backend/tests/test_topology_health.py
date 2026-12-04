"""What the map's findings mean for Needs attention: a cut-off's impact on the issues behind it, sharing group gaps as
issues, and how the stored views behind them are kept up to date"""

import copy
import uuid
from types import SimpleNamespace

import pytest

from topology_builders import build, group, instance, link, org, server, snapshot, url
from test_topology_graph import issue, to

SG = '30000000-0000-4000-8000-000000000001'


def linkIssue(serverId, remoteId, first_seen=1690000000):
    return dict(issue('sync_link', 'critical', serverId=serverId), id=f'sync_link:{serverId}:{remoteId}',
                subject=str(remoteId), first_seen=first_seen)


def viewOf(g):
    from application.topology.findings import findings
    from application.topology.healthView import view
    return view(g, findings(g))


# The view of one fleet

def test_a_broken_link_issue_carries_what_it_cuts_off(app):
    from application.topology.healthView import impact
    g = build(server(1, links=[to(1, 2, push=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True, test='unreachable')], issues=[linkIssue(2, 3)]),
              server(3, hostOrg=org(3)))
    found = viewOf(g)
    [entry] = found['causes']['sync_link:2:3']
    assert entry['targets'] == ['server:3'] and entry['sources'] == ['server:1', 'server:2']
    assert entry['distributions'] == [3, 2] and entry['others'] == [] and entry['self'] == 'sync_link:2:3'
    assert found['labels'] == {'server:1': 'MISP 1', 'server:2': 'MISP 2', 'server:3': 'MISP 3'}
    assert found['fleet_id'] == 1 and found['sg_gaps'] == {}
    result = impact([found], 'sync_link:2:3', 1)
    assert result['text'] == 'Cuts MISP 3 off from MISP 1 and MISP 2'
    assert result['targets'] == [{'key': 'server:3', 'label': 'MISP 3'}]
    assert result['finding'] == entry['finding'] and result['fleet_id'] == 1
    assert result['others'] == {'links': 0, 'servers': 0}
    assert impact([found], 'sync_link:1:2', 1) is None


def test_causes_that_cut_off_together_name_each_other(app):
    """3 gets events from 1 through 2 (push) and directly (push + 3 pulls from 1): all three are broken"""
    from application.topology.healthView import impact
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable'), to(1, 3, push=True, test='unreachable')],
                     issues=[linkIssue(1, 2), linkIssue(1, 3)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)]),
              server(3, hostOrg=org(3), links=[to(3, 1, pull=True, test='unreachable')], issues=[linkIssue(3, 1)]))
    found = viewOf(g)
    result = impact([found], 'sync_link:1:3', 1)
    # Its push and the pull from 1 of the same link count once
    assert result['others'] == {'links': 2, 'servers': 0}
    assert result['text'].endswith(', with 2 other broken links')
    assert {target['key'] for target in result['targets']} >= {'server:3'}


def test_a_server_that_wont_forward_carries_it_on_its_worker_issue(app):
    from application.topology.healthView import impact
    workers = issue('workers_none', 'critical', subject='prio', serverId=2)
    backlog = issue('jobs_backlog', 'warning', subject='prio', serverId=2)
    g = build(server(1, links=[to(1, 2, push=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)], issues=[workers, backlog]),
              server(3, hostOrg=org(3)))
    found = viewOf(g)
    assert list(found['causes']) == ['workers_none:2:prio']
    result = impact([found], 'workers_none:2:prio', 1)
    assert result['text'] == 'Cuts MISP 3 off from MISP 1 and MISP 2'


def test_a_cause_without_an_issue_attaches_nowhere(app):
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')]), server(2, hostOrg=org(2)))
    found = viewOf(g)
    assert found['causes'] == {} and found['labels'] == {'server:1': 'MISP 1', 'server:2': 'MISP 2'}


def test_a_sharing_group_gap_is_told_to_the_server_holding_it(app):
    from application.topology.healthView import gapsOf
    partners = group(SG, 'Partners', [org(1), org(2)], servers=[(2, False)])
    g = build(server(1, hostOrg=org(1), links=[to(1, 2, pull=True)], groups=[partners]),
              server(2, hostOrg=org(2)))
    found = viewOf(g)
    [gap] = found['sg_gaps']['1']
    assert gap['subject'] == f'{SG}:2' and gap['target'] == 'server:2' and gap['link_id'] == '2'
    assert gap['sharing_group'] == {'uuid': SG, 'name': 'Partners'} and gap['finding'] == f'sg_gap:{SG}:server:2'
    assert gap['reasons'] and all(set(reason) == {'code', 'message'} for reason in gap['reasons'])
    [read] = gapsOf([found], 1, 1)
    assert read['target_label'] == 'MISP 2' and read['fleet_id'] == 1
    # Only from the server's own fleet's view
    assert gapsOf([found], 1, 2) == []


# Reading several fleets' views

def fleetView(fleetId, causes, labels, gaps=None):
    return {'fleet_id': fleetId, 'causes': causes, 'sg_gaps': gaps or {}, 'labels': labels}


def entry(finding, targets, sources, others=(), selfRef='sync_link:1:5', distributions=(3,)):
    return {'finding': finding, 'targets': list(targets), 'sources': list(sources), 'distributions': list(distributions),
            'self': selfRef, 'others': [{'ref': ref, 'kind': kind} for ref, kind in others]}


def test_the_impact_merges_every_fleet_and_shows_the_issues_own_fleet():
    from application.topology.healthView import impact
    labels = {f'server:{n}': f'MISP {n}' for n in range(1, 9)}
    views = [
        fleetView(1, {'sync_link:1:5': [entry('cutoff:a', ['server:5'], ['server:1'],
                                              others=[('sync_link:2:5', 'link')])]}, labels),
        fleetView(2, {'sync_link:1:5': [entry('cutoff:b', ['server:6', 'server:7'], ['server:3'],
                                              others=[('server:server:4', 'server'), ('sync_link:2:5', 'link')],
                                              distributions=(2,))]}, labels),
    ]
    result = impact(views, 'sync_link:1:5', 1)
    assert [target['label'] for target in result['targets']] == ['MISP 5', 'MISP 6', 'MISP 7']
    assert [source['label'] for source in result['sources']] == ['MISP 1', 'MISP 3']
    assert result['distributions'] == [3, 2] and result['others'] == {'links': 1, 'servers': 1}
    assert result['finding'] == 'cutoff:a' and result['fleet_id'] == 1
    assert [found['id'] for found in result['findings']] == ['cutoff:a', 'cutoff:b']
    assert result['text'] == ("Cuts MISP 5, MISP 6 and MISP 7 off from MISP 1 and MISP 3, with 1 other broken link and "
                              "1 server that won't forward")
    # Seen from a fleet with none of its findings: no finding to show there
    elsewhere = impact(views[1:], 'sync_link:1:5', 1)
    assert elsewhere['finding'] is None and elsewhere['fleet_id'] == 2


def test_long_lists_are_cut_short():
    from application.topology.healthView import impactText
    assert impactText(['A', 'B', 'C', 'D', 'E'], ['S'], 0, 0, 'link') == 'Cuts A, B, C and 2 others off from S'
    assert impactText(['A', 'B', 'C', 'D'], ['S'], 0, 2, 'server') == \
        "Cuts A, B, C and D off from S, with 2 other servers that won't forward"
    assert impactText(['A'], ['S'], 1, 0, 'server') == "Cuts A off from S, with 1 broken link"


def test_the_servers_whose_issues_changed():
    from application.topology.healthView import changedServers, sameContent
    labels = {'server:5': 'MISP 5', 'server:1': 'MISP 1'}
    old = fleetView(1, {'sync_link:1:5': [entry('cutoff:a', ['server:5'], ['server:1'])],
                        'sync_link:2:5': [entry('cutoff:a', ['server:5'], ['server:1'], selfRef='sync_link:2:5')]},
                    labels)
    renamed = copy.deepcopy(old)
    renamed['labels']['server:5'] = 'MISP five'
    assert changedServers(old, renamed) == [1, 2]
    fixed = fleetView(1, {'sync_link:1:5': old['causes']['sync_link:1:5']}, labels,
                      gaps={'3': [{'subject': f'{SG}:4', 'target': 'server:5'}]})
    assert changedServers(old, fixed) == [2, 3]
    assert changedServers(old, copy.deepcopy(old)) == [] and sameContent(old, copy.deepcopy(old))
    assert sameContent(None, fleetView(1, {}, {})) and not sameContent(None, old)


# On the issues

def healthServer(id=1, fleet_id=1, user_id=42):
    return SimpleNamespace(id=id, uuid=f'uuid-{id}', fleet_id=fleet_id, authkey='k' * 40, user_id=user_id)


def evaluateWith(views, srv=None, links=None):
    """The issues of a server whose snapshot has broken links to remotes 3 and 5, with these stored views"""
    from application.health import Context, ServerState, evaluate_state
    from application.models.servers import parseMISPConnectionOutput
    from test_health import NOW, SNAPSHOT, okStatus
    srv = srv or healthServer()
    data = copy.deepcopy(SNAPSHOT)
    data['query_result']['connectedServers'] = [
        {'Server': {'id': str(remote), 'name': f'Remote {remote}', 'url': f'https://r{remote}.example.org',
                    'push': True, 'pull': False},
         'connectionTest': parseMISPConnectionOutput({'status': 2, 'timestamp': NOW - 5}),
         'connectionUser': {'email': 'sync@r.example.org', 'sync_flag': True}}
        for remote in (links or (3, 5))]
    ctx = Context(now=NOW, latest_release='v2.5.51', topology_views={srv.user_id: views})
    return [found for found in evaluate_state(ServerState(srv, data, okStatus()), ctx)]


def test_a_broken_link_issue_gains_its_impact_and_moves_up_not_its_severity(app):
    labels = {'server:5': 'MISP 5', 'server:9': 'MISP 9', 'server:1': 'MISP 1'}
    views = [fleetView(1, {'sync_link:1:5': [entry('cutoff:a', ['server:5', 'server:9'], ['server:1'])]}, labels)]
    issues = [found for found in evaluateWith(views) if found.rule == 'sync_link']
    assert [(found.id, found.severity) for found in issues] == [('sync_link:1:5', 'critical'),
                                                                ('sync_link:1:3', 'critical')]
    cutting = issues[0]
    assert cutting.impact['text'] == 'Cuts MISP 5 and MISP 9 off from MISP 1'
    assert cutting.map == {'fleet_id': 1, 'link': '1-5', 'finding': 'cutoff:a'}
    assert issues[1].impact is None and issues[1].map == {'fleet_id': 1, 'link': '1-3'}
    assert cutting.to_dict()['impact']['targets'] == [{'key': 'server:5', 'label': 'MISP 5'},
                                                      {'key': 'server:9', 'label': 'MISP 9'}]


def test_impact_orders_within_a_severity():
    from application.health import Issue, sort_issues

    def make(id, severity, first_seen, targets=0):
        made = Issue(id=id, rule='sync_link', severity=severity, category='sync', server_id=1, fleet_id=1, title=id,
                     first_seen=first_seen)
        if targets:
            made.impact = {'targets': [{'key': f't{n}'} for n in range(targets)], 'sources': [{'key': 's'}]}
        return made
    issues = [make('old', 'critical', 1), make('small', 'critical', 5, 1), make('big', 'critical', 9, 3),
              make('warn', 'warning', 1, 9)]
    assert [found.id for found in sort_issues(issues)] == ['big', 'small', 'old', 'warn']


def test_a_sharing_group_gap_is_an_issue_of_its_holder(app):
    labels = {'server:2': 'MISP 2'}
    gap = {'subject': f'{SG}:2', 'finding': f'sg_gap:{SG}:server:2', 'sharing_group': {'uuid': SG, 'name': 'Partners'},
           'target': 'server:2', 'link_id': 2, 'org': {'uuid': org(1)['uuid'], 'name': 'Org 1'},
           'reasons': [{'code': 'sg_org', 'message': 'The remote organisation of MISP 2 (Org 2) is not in "Partners"'},
                       {'code': 'sg_org', 'message': 'The remote organisation of MISP 2 (Org 2) is not in "Partners"'},
                       {'code': 'distribution', 'message': 'Not pushed.'}]}
    views = [fleetView(1, {}, labels, gaps={'1': [gap]}), fleetView(2, {}, labels, gaps={'1': [gap]})]
    [found] = [found for found in evaluateWith(views) if found.rule == 'sg_gap']
    assert (found.id, found.severity, found.category) == (f'sg_gap:1:{SG}:2', 'warning', 'sharing_groups')
    assert found.title == 'Sharing group “Partners” lists MISP 2, but its events don\'t get there'
    assert found.detail == 'The remote organisation of MISP 2 (Org 2) is not in "Partners"; Not pushed.'
    assert found.action == {'kind': 'open_map', 'fleet_id': 1, 'finding': f'sg_gap:{SG}:server:2'}
    assert found.map == {'fleet_id': 1, 'finding': f'sg_gap:{SG}:server:2'}
    assert found.evidence['target'] == {'key': 'server:2', 'label': 'MISP 2'}


def test_without_an_owner_nothing_is_read(app):
    from application.health import Context, ServerState, evaluate_state
    from test_health import NOW, SNAPSHOT, okStatus
    srv = SimpleNamespace(id=1, uuid='uuid-1', fleet_id=None, authkey='k' * 40)
    issues = evaluate_state(ServerState(srv, SNAPSHOT, okStatus()), Context(now=NOW, latest_release='v2.5.51'))
    assert all(found.impact is None for found in issues)


# Kept up to date

@pytest.fixture(autouse=True)
def _latest_release(app, monkeypatch):
    from application.health import versions
    monkeypatch.setattr(versions, 'latest_release', lambda *args, **kwargs: 'v2.5.20')


@pytest.fixture()
def notices(monkeypatch):
    import application.models.topology as topologyModel
    scheduled = []
    monkeypatch.setattr(topologyModel, 'scheduleNotice', lambda fleet_id, delay=2: scheduled.append((fleet_id, delay)))
    return scheduled


@pytest.fixture()
def published(monkeypatch):
    import application.models.health as healthModel
    sent = []
    monkeypatch.setattr(healthModel, 'publishServerHealth', lambda server: sent.append(server.id))
    return sent


def linkTo(servers, a, b, **kwargs):
    return link(servers[b].id, url(b), localOrg=org(a), remoteOrg=org(b), remoteUuid=instance(b), **kwargs)


@pytest.fixture()
def estate(db, make_user):
    """Fleet A: 101 pushes to 102 (broken) and holds a sharing group listing 102, whose organisation isn't in it.
    Fleet B: 103, which 102 pushes to"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    user = make_user(f'attention-{uuid.uuid4().hex[:8]}@test.local')
    fleetA = Fleet(name='Fleet A', description='', user_id=user.id, timestamp=1)
    fleetB = Fleet(name='Fleet B', description='', user_id=user.id, timestamp=1)
    db.session.add_all([fleetA, fleetB])
    db.session.commit()
    servers = {}
    for n, fleet in ((101, fleetA), (102, fleetA), (103, fleetB)):
        made = Server(name=f'MISP {n}', url=url(n), user_id=user.id, fleet_id=fleet.id)
        made.authkey = f'key-{n}'
        db.session.add(made)
        servers[n] = made
    db.session.commit()
    partners = group(SG, 'Partners', [org(101)], servers=[(servers[102].id, False)])
    snapshots = {
        101: snapshot(101, hostOrg=org(101), links=[linkTo(servers, 101, 102, push=True, test='unreachable')],
                      groups=[partners]),
        102: snapshot(102, hostOrg=org(102), links=[linkTo(servers, 102, 103, push=True)]),
        103: snapshot(103, hostOrg=org(103)),
    }
    for n, data in snapshots.items():
        redisModel.saveServerInfo(servers[n].uuid, data)
        redisModel.saveServerStatus(servers[n].uuid, {'version': '2.5.20', 'timestamp': 1700000000})
    yield user, fleetA, fleetB, servers
    for made in servers.values():
        redisModel.deleteServerData(made.uuid, made.id)
    for fleet in (fleetA, fleetB):
        redisModel.deleteTopologyHealth(fleet.id)


class Emitter:
    def __init__(self):
        self.told = []

    def topology_changed(self, fleet):
        self.told.append(fleet.id)


def issuesOf(user):
    from application.models.health import issuesForUser
    return {found['id']: found for found in issuesForUser(user, include_acked=True)}


def test_the_notice_brings_needs_attention_up_to_date(app, estate, notices, published):
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, servers = estate
    s101, s102 = servers[101].id, servers[102].id
    topologyModel.changed(user.id, fleetA.id, now=1000.0)
    emitter = Emitter()
    assert topologyModel.notice(fleetA.id, emitter, now=1010.0) is True
    # Both fleets' views are stored; fleet B's says nothing, so its map isn't told
    assert emitter.told == [fleetA.id]
    assert redisModel.getTopologyHealth(fleetB.id)['causes'] == {}
    assert sorted(published) == [s101]
    issues = issuesOf(user)
    broken = issues[f'sync_link:{s101}:{s102}']
    assert broken['impact']['text'] == 'Cuts MISP 102 and MISP 103 off from MISP 101'
    assert broken['map'] == {'fleet_id': fleetA.id, 'link': f'{s101}-{s102}', 'finding': broken['impact']['finding']}
    gap = issues[f'sg_gap:{s101}:{SG}:{s102}']
    assert gap['category'] == 'sharing_groups' and gap['severity'] == 'warning'
    assert gap['action']['kind'] == 'open_map' and gap['map']['finding'] == f'sg_gap:{SG}:server:{s102}'
    # Nothing changed: nobody is told again
    published.clear()
    redisModel.bumpTopologyVersion(user.id)
    topologyModel.forgetGraphs(user.id)
    assert topologyModel.refreshFleets(user) == [] and published == []


def test_a_sharing_group_gap_recheck_answers_from_the_map_computed_again(app, estate, notices, published, client,
                                                                        auth_headers, monkeypatch):
    """The refresh fixes the group; the answer must not come from the findings of before the fix"""
    import application.models.healthRecheck as healthRecheck
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, servers = estate
    s101, s102 = servers[101].id, servers[102].id
    topologyModel.changed(user.id, fleetA.id, now=1000.0)
    topologyModel.notice(fleetA.id, Emitter(), now=1010.0)
    gapId = f'sg_gap:{s101}:{SG}:{s102}'
    assert issuesOf(user)[gapId]['recheck'] == 'map'

    refreshed = []

    def refresh(who, server, found):
        fixed = group(SG, 'Partners', [org(101), org(102)], servers=[(s102, False)])
        redisModel.saveServerInfo(server.uuid, snapshot(101, hostOrg=org(101), groups=[fixed], links=[
            linkTo(servers, 101, 102, push=True, test='unreachable')]))
        topologyModel.serverChanged(server)
        refreshed.append(server.id)
    monkeypatch.setattr(healthRecheck, 'checkRefresh', refresh)

    answer = client.post('/health/recheck', headers=auth_headers(user), json={'issue_id': gapId})
    body = answer.get_json()
    assert answer.status_code == 200, body
    assert refreshed == [s101]
    assert (body['check'], body['outcome'], body['issue']) == ('map', 'cleared', None)
    assert redisModel.getTopologyHealth(fleetA.id)['sg_gaps'] == {}


def test_a_fleet_without_a_view_asks_for_one_once(app, estate, notices, published):
    from application import redisModel
    user, fleetA, fleetB, servers = estate
    for fleet in (fleetA, fleetB):
        redisModel.deleteTopologyHealth(fleet.id)
        redisModel.clearTopologyNotice(fleet.id)
    redisModel.redisClient.delete(f'topology-health-requested:{user.id}')
    issues = issuesOf(user)
    assert all(found['impact'] is None for found in issues.values())
    assert not any(found['rule'] == 'sg_gap' for found in issues.values())
    assert notices == [(fleetA.id, 2)]
    issuesOf(user)
    assert notices == [(fleetA.id, 2)]


def test_the_map_brings_its_fleets_view_up_to_date(app, estate, notices, published, client, auth_headers):
    from application import redisModel
    user, fleetA, _, servers = estate
    redisModel.deleteTopologyHealth(fleetA.id)
    redisModel.bumpTopologyVersion(user.id)
    answer = client.get(f'/fleets/{fleetA.id}/topology', headers=auth_headers(user))
    assert answer.status_code == 200
    stored = redisModel.getTopologyHealth(fleetA.id)
    assert stored['version'] == redisModel.getTopologyVersion(user.id)
    assert list(stored['causes']) == [f'sync_link:{servers[101].id}:{servers[102].id}']
    assert published == [servers[101].id]


def test_another_fleets_map_is_told_when_its_findings_change(app, db, estate, notices, published):
    """103 (fleet B) pushes to 102 (fleet A), which pushes to 101; 103 only sends sightings to 101 directly. Breaking
    102's push (fleet A) cuts 101 off from 103: fleet B's findings change too"""
    import application.models.topology as topologyModel
    from application import redisModel
    user, fleetA, fleetB, servers = estate

    def save(n, **kwargs):
        redisModel.saveServerInfo(servers[n].uuid, snapshot(n, hostOrg=org(n), **kwargs))
    save(101)
    save(102, links=[linkTo(servers, 102, 101, push=True)])
    save(103, links=[linkTo(servers, 103, 102, push=True), linkTo(servers, 103, 101, extras=('push_sightings',))])
    topologyModel.changed(user.id, fleetA.id, now=1000.0)
    topologyModel.notice(fleetA.id, Emitter(), now=1e10)
    assert redisModel.getTopologyHealth(fleetB.id)['causes'] == {}
    save(102, links=[linkTo(servers, 102, 101, push=True, test='unreachable')])
    topologyModel.changed(user.id, fleetA.id, now=2000.0)
    emitter = Emitter()
    assert topologyModel.notice(fleetA.id, emitter, now=1e10) is True
    assert emitter.told == [fleetA.id, fleetB.id]


def test_a_deleted_fleet_forgets_its_view(app, db, estate, notices, published):
    import application.models.topology as topologyModel
    from application import redisModel
    from application.DBModels import Fleet
    user, _, _, _ = estate
    lonely = Fleet(name='Lonely', description='', user_id=user.id, timestamp=1)
    db.session.add(lonely)
    db.session.commit()
    topologyModel.refreshFleets(user)
    assert redisModel.getTopologyHealth(lonely.id) is not None
    db.session.delete(lonely)
    db.session.commit()
    assert redisModel.getTopologyHealth(lonely.id) is None
