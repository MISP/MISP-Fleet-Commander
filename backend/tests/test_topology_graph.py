"""The data-flow map: nodes, identity of remote servers, edges and their mechanisms, node rings, sync-user peers"""

from topology_builders import build, instance, link, org, server, syncUser


def to(a: int, b: int, **kwargs):
    """Server a's link to server b (link ID b unless given)"""
    from topology_builders import url
    kwargs.setdefault('remoteUuid', instance(b))
    return link(kwargs.pop('linkId', b), url(b), localOrg=org(a), remoteOrg=org(b), **kwargs)


def issue(rule, severity='warning', subject=None, serverId=1, ack=None):
    return {'id': f'{rule}:{serverId}' + (f':{subject}' if subject else ''), 'rule': rule, 'severity': severity,
            'subject': subject, 'title': rule, 'detail': '', 'ack': ack, 'first_seen': 1700000000}


PARTNER = '20000000-0000-4000-8000-000000000009'


def test_a_push_and_the_matching_pull_share_one_edge(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]))
    edge = g.edges['server:1>server:2']
    assert sorted(mechanism.id for mechanism in edge.mechanisms) == ['pull:2:1', 'push:1:2']
    assert 'server:2>server:1' not in g.edges
    assert edge.level == 'ok' and edge.events and not edge.redundancyDegraded
    assert [mechanism.id for mechanism in g.outgoing['server:1']] == ['push:1:2', 'pull:2:1']


def test_a_remote_known_by_url_here_and_by_uuid_there_is_one_node(app):
    g = build(server(1, links=[link(5, 'https://partner.test/', push=True, remoteOrg=org(9, 'Partner'),
                                    remoteUuid=PARTNER)]),
              server(2, links=[link(6, 'https://PARTNER.test', pull=True, remoteOrg=org(9, 'Partner'),
                                    test='untested')]))
    externals = [node for node in g.nodes.values() if node.kind == 'external']
    assert [node.key for node in externals] == [f'uuid:{PARTNER}']
    assert externals[0].label == 'Partner' and externals[0].linkedFrom == {1, 2}
    assert f'server:1>uuid:{PARTNER}' in g.edges and f'uuid:{PARTNER}>server:2' in g.edges


def test_a_remote_without_uuid_is_keyed_by_its_url(app):
    g = build(server(1, links=[link(5, 'https://Other.test:443/misp/', push=True, test='untested')]))
    assert 'url:other.test/misp' in g.nodes


def test_a_managed_server_is_recognised_by_its_uuid_or_its_url(app):
    g = build(server(1, links=[link(2, 'https://internal-name:8443', push=True, remoteUuid=instance(2)),
                               link(3, 'https://misp3.test/', push=True, test='untested')]),
              server(2), server(3))
    assert {edge for edge in g.edges} == {'server:1>server:2', 'server:1>server:3'}


def test_servers_of_other_fleets_are_on_the_map_only_when_linked(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, fleet=2), server(3, fleet=2))
    assert g.nodes['server:2'].kind == 'other_fleet' and g.nodes['server:3'].kind == 'other_fleet'
    assert g.onMap() == {'server:1', 'server:2'}


def test_links_that_carry_no_events_stay_visible(app):
    g = build(server(1, links=[to(1, 2, extras=('push_sightings',)), to(1, 3, linkId=7)]), server(2), server(3))
    sightings = g.mechanisms['push:1:2']
    assert not sightings.events and sightings.also == ['sightings']
    unused = g.mechanisms['push:1:7']
    assert not unused.events and unused.reasons[0]['code'] == 'disabled'
    assert 'server:1' not in g.outgoing


def test_each_direction_of_a_link_has_its_own_health(app):
    g = build(server(1, links=[to(1, 2, push=True, pull=True, test='pull_only')]), server(2))
    assert g.mechanisms['push:1:2'].level == 'broken'
    assert g.mechanisms['pull:1:2'].level == 'degraded'
    g = build(server(1, links=[to(1, 2, push=True, pull=True, test='push_failed')]), server(2))
    assert g.mechanisms['push:1:2'].level == 'broken'
    assert g.mechanisms['pull:1:2'].level == 'ok' and g.mechanisms['pull:1:2'].reasons == []


def test_an_edge_is_as_good_as_its_best_mechanism(app):
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')]), server(2, links=[to(2, 1, pull=True)]))
    edge = g.edges['server:1>server:2']
    assert edge.level == 'ok' and edge.redundancyDegraded


def test_the_ring_says_what_the_flow_needs_to_know(app):
    g = build(server(1, issues=[issue('workers_dead', 'critical', 'prio'), issue('outdated', 'info', ack={'until': None})]),
              server(2, issues=[issue('unreachable', 'critical', serverId=2)]),
              server(3, omit=('orgBlocklist',)),
              server(4, issues=[issue('workers_dead', 'warning', 'email', serverId=4)]),
              server(5, issues=[issue('jobs_backlog', 'warning', 'prio', serverId=5)]))
    first = g.nodes['server:1']
    assert first.ring == 'wont_forward' and first.wontForward == 'stopped'
    assert first.issueCounts == {'critical': 1, 'warning': 0, 'info': 0}  # The acknowledged one is not counted
    assert g.nodes['server:2'].ring == 'config_outdated'
    assert g.nodes['server:3'].ring == 'config_outdated'
    assert g.nodes['server:3'].ringReasons[0]['code'] == 'unreadable:orgBlocklist'
    assert g.nodes['server:4'].ring == 'ok'
    assert g.nodes['server:5'].ring == 'wont_forward' and g.nodes['server:5'].wontForward == 'delayed'


def test_a_link_issue_dates_its_mechanisms(app):
    linkIssue = dict(issue('sync_link', 'critical'), id='sync_link:1:2', subject='2', first_seen=1690000000)
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')], issues=[linkIssue]), server(2))
    assert g.mechanisms['push:1:2'].since == 1690000000 and g.mechanisms['push:1:2'].issueId == 'sync_link:1:2'


def test_a_sync_user_our_own_link_uses_adds_nothing(app):
    g = build(server(1, links=[to(1, 2, push=True, user={'email': 'a@sync.test'})]),
              server(2, users=[syncUser(10, 'A@sync.test', org(1))]))
    assert not any(mechanism.kind == 'sync_user' for mechanism in g.mechanisms.values())


def test_a_sync_user_tied_to_a_link_explains_that_remote(app):
    g = build(server(1, links=[link(4, 'https://partner.test', pull=True, remoteOrg=org(9, 'Partner'),
                                    remoteUuid=PARTNER)],
                     users=[syncUser(10, 'p@partner.test', org(8, 'Other'), serverId=4)]))
    inbound, outbound = g.mechanisms['user:1:10:in'], g.mechanisms['user:1:10:out']
    assert inbound.source == f'uuid:{PARTNER}' and inbound.target == 'server:1' and inbound.inferred
    assert outbound.target == f'uuid:{PARTNER}' and inbound.matchedBy == 'server_id'
    assert g.edges[f'uuid:{PARTNER}>server:1'].mechanisms[0].id == 'pull:1:4'


def test_a_sync_user_of_a_remote_organisation_explains_that_remote(app):
    g = build(server(1, links=[link(4, 'https://partner.test', push=True, remoteOrg=org(9, 'Partner'),
                                    remoteUuid=PARTNER)],
                     users=[syncUser(10, 'p@partner.test', org(9, 'Partner'))]))
    assert g.mechanisms['user:1:10:in'].source == f'uuid:{PARTNER}'
    assert g.mechanisms['user:1:10:in'].matchedBy == 'org'


def test_a_sync_user_nothing_explains_gets_its_organisation_node(app):
    seven = org(7, 'Seven')
    g = build(server(1, users=[syncUser(10, 'x@seven.test', seven), syncUser(11, 'old@seven.test', seven,
                                                                               disabled=True)],
                     syncOrgs={'orgs': [{'uuid': seven['uuid'], 'name': 'Seven', 'requests_24h': 42, 'keys': 1}]}),
              server(2, users=[syncUser(12, 'y@seven.test', seven)]))
    node = g.nodes[f"org:{seven['uuid']}"]
    assert node.kind == 'sync_org' and node.label == 'Seven'
    assert [user['email'] for user in node.users] == ['x@seven.test', 'y@seven.test']
    assert g.mechanisms['user:1:10:in'].activity['requests_24h'] == 42
    assert g.mechanisms['user:2:12:in'].activity['requests_24h'] is None  # Not monitored
    assert 'user:1:11:in' not in g.mechanisms


def test_a_managed_peer_with_its_own_link_is_not_inferred_twice(app):
    g = build(server(1, users=[syncUser(10, 'b@sync.test', org(2), serverId=2)], links=[to(1, 2, pull=True)]),
              server(2, hostOrg=org(2), links=[to(2, 1, push=True, test='untested')]))
    assert not any(mechanism.kind == 'sync_user' for mechanism in g.mechanisms.values())


def withDiagnostics(input):
    """The server as a refresh stores it: the diagnostics of a real MISP around its sync configuration"""
    import dataclasses
    import json
    from pathlib import Path
    full = json.loads((Path(__file__).parent / 'fixtures' / 'snapshot_misp_3.0.0.json').read_text())
    own = input.snapshot['query_result']
    mine = {entry['setting'] for entry in own['serverSettings']['finalSettings']}
    settings = full['query_result']['serverSettings']
    settings['finalSettings'] = [entry for entry in settings['finalSettings'] if entry['setting'] not in mine] \
        + own['serverSettings']['finalSettings']
    full['query_result'].update({name: value for name, value in own.items() if name != 'serverSettings'})
    full['timestamp'] = input.snapshot['timestamp']
    return dataclasses.replace(input, snapshot=full)


def test_the_map_reads_only_its_slice_of_a_snapshot(app):
    """Built from `mapSlice` of the stored snapshots, the map is the one built from the snapshots themselves"""
    import dataclasses
    import json
    from application.topology.findings import findings
    from application.topology.graph import mapSlice
    from application.topology.serialize import topologyDict
    servers = [withDiagnostics(server(1, links=[to(1, 2, push=True), to(1, 3, push=True, test='unreachable')],
                                      settings={'MISP.enableOrgBlocklisting': False,
                                                'MISP.baseurl': 'https://misp1.test'})),
               withDiagnostics(server(2, hostOrg=org(2), links=[to(2, 3, push=True)], omit=('orgBlocklist',))),
               withDiagnostics(server(3, hostOrg=org(3)))]
    sliced = [dataclasses.replace(input, snapshot=mapSlice(input.snapshot)) for input in servers]

    def payload(inputs):
        g = build(*inputs)
        return topologyDict(g, findings(g), 0)
    assert payload(sliced) == payload(servers)
    assert payload(servers)['findings']['cutoffs']
    assert len(json.dumps(sliced[0].snapshot)) * 10 < len(json.dumps(servers[0].snapshot))
    assert mapSlice(None) is None and mapSlice({'timestamp': 1}) == {'timestamp': 1}
