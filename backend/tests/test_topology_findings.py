"""What the map points out: servers cut off by current health, sharing groups that can't reach a server they list"""

from topology_builders import build, group, org, server
from test_topology_graph import issue, to

SG = '30000000-0000-4000-8000-000000000001'


def findingsOf(g):
    from application.topology.findings import findings
    return findings(g)


def test_a_broken_link_cuts_off_what_lies_behind_it(app):
    linkIssue = dict(issue('sync_link', 'critical', serverId=2), id='sync_link:2:3', subject='3',
                     first_seen=1690000000)
    g = build(server(1, links=[to(1, 2, push=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True, test='unreachable')], issues=[linkIssue]),
              server(3, hostOrg=org(3)))
    [cutoff] = findingsOf(g)['cutoffs']
    # "Connected communities" is pushed as "community only" by 2 itself, so only 2's own events are concerned
    assert cutoff['targets'] == [{'node': 'server:3', 'by_distribution': {'3': ['server:1', 'server:2'],
                                                                          '2': ['server:2']}}]
    assert cutoff['sources'] == ['server:1', 'server:2'] and cutoff['distributions'] == [3, 2]
    assert [cause['mechanism'] for cause in cutoff['causes']] == ['push:2:3']
    assert cutoff['causes'][0]['reasons'][0]['message'] == 'Server unreachable'
    assert cutoff['since'] == 1690000000 and cutoff['causes'][0]['issue_id'] == 'sync_link:2:3'
    assert cutoff['title'] == 'MISP 3 is cut off from MISP 1 and MISP 2'


def test_one_broken_link_is_one_finding_for_everything_behind_it(app):
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True), to(2, 4, push=True)]),
              server(3, hostOrg=org(3)), server(4, hostOrg=org(4)), server(5, hostOrg=org(5)))
    [cutoff] = findingsOf(g)['cutoffs']
    assert [(target['node'], list(target['by_distribution'])) for target in cutoff['targets']] == [
        ('server:2', ['3', '2']), ('server:3', ['3']), ('server:4', ['3'])]
    assert cutoff['title'] == 'MISP 2, MISP 3 and MISP 4 are cut off from MISP 1'
    assert cutoff['id'].startswith('cutoff:') and cutoff['id'] == findingsOf(g)['cutoffs'][0]['id']


def test_nothing_is_cut_off_while_another_mechanism_still_carries(app):
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')]),
              server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]))
    assert findingsOf(g) == {'cutoffs': [], 'sg_gaps': []}


def test_a_server_that_wont_forward_cuts_off_what_it_pushes_to(app):
    g = build(server(1, links=[to(1, 2, push=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)],
                     issues=[issue('workers_none', 'critical', serverId=2)]),
              server(3, hostOrg=org(3)))
    cutoffs = findingsOf(g)['cutoffs']
    # Its own events don't leave it either
    assert [target['node'] for target in cutoffs[0]['targets']] == ['server:3']
    assert cutoffs[0]['sources'] == ['server:1', 'server:2']
    cause = cutoffs[0]['causes'][0]
    assert cause['mechanism'] == 'push:2:3' and cause['reasons'][0]['code'] == 'workers_none'


def test_what_the_configuration_only_maybe_delivers_is_not_cut_off(app):
    from topology_builders import link
    partner = '20000000-0000-4000-8000-000000000009'
    # 1 → partner (not managed) → 3 pulls from it: only "maybe" even with every link working
    g = build(server(1, links=[link(9, 'https://partner.test', push=True, remoteUuid=partner, test='unreachable')]),
              server(3, hostOrg=org(3), links=[link(9, 'https://partner.test', pull=True, localOrg=org(3),
                                                     remoteUuid=partner)]))
    [cutoff] = findingsOf(g)['cutoffs']
    assert [target['node'] for target in cutoff['targets']] == [f'uuid:{partner}']


def test_untested_links_cut_nothing_off(app):
    g = build(server(1, links=[to(1, 2, push=True, test='untested')]), server(2, hostOrg=org(2)))
    assert findingsOf(g)['cutoffs'] == []


def test_a_sharing_group_that_cannot_reach_a_server_it_lists(app):
    sharing = group(SG, 'Partners', [org(1), org(3)], servers=[(2, False), (3, False), (4, False)])
    g = build(server(1, links=[to(1, 2, push=True), to(1, 3, push=True), to(1, 4, pull=True)], groups=[sharing]),
              server(2, hostOrg=org(2), groups=[sharing]),
              server(3, hostOrg=org(3), groups=[sharing]),
              server(4, hostOrg=org(4)))
    gaps = findingsOf(g)['sg_gaps']
    assert [(gap['target'], gap['holders'][0]['node']) for gap in gaps] == [('server:2', 'server:1'),
                                                                            ('server:4', 'server:1')]
    assert [reason['code'] for reason in gaps[0]['holders'][0]['reasons']] == ['sg_org']
    assert gaps[1]['holders'][0]['reasons'][0]['code'] == 'no_path'  # Linked only for pulling from it
    assert gaps[0]['title'] == '"Partners" lists MISP 2, but its events don\'t get there'
    # Created by the holder's host organisation, a member: the same event can be traced again
    assert gaps[0]['holders'][0]['org'] == {'uuid': org(1)['uuid'], 'name': 'Org 1'}


def test_a_sharing_group_gap_names_the_group_creator_when_the_host_is_not_a_member(app):
    sharing = group(SG, 'Partners', [org(3), org(5)], servers=[(2, False)], creator=org(5))
    g = build(server(1, links=[to(1, 2, push=True)], groups=[sharing]), server(2, hostOrg=org(2), groups=[sharing]))
    [gap] = findingsOf(g)['sg_gaps']
    assert gap['holders'][0]['org'] == {'uuid': org(5)['uuid'], 'name': 'Org 5'}


def test_roaming_groups_list_no_server(app):
    sharing = group(SG, 'Roaming', [org(1)], servers=[(2, False)], roaming=True)
    g = build(server(1, links=[to(1, 2, pull=True)], groups=[sharing]), server(2, hostOrg=org(2)))
    assert findingsOf(g)['sg_gaps'] == []


def test_the_topology_lists_the_map(app):
    from application.topology.serialize import topologyDict
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, fleet=2, hostOrg=org(2)), server(3, fleet=2))
    data = topologyDict(g, findingsOf(g), 1700000000)
    assert [node['key'] for node in data['nodes']] == ['server:1', 'server:2']
    assert data['nodes'][1]['kind'] == 'other_fleet' and data['nodes'][1]['fleet_name'] == 'Fleet 2'
    edge = data['edges'][0]
    assert edge['id'] == 'server:1>server:2' and edge['immediate'] and not edge['inferred']
    mechanism = edge['mechanisms'][0]
    assert mechanism['vid'] == '1-2' and mechanism['rules']['tags'] == {'OR': [], 'NOT': []}
    assert mechanism['remote_user']['org']['uuid'] == org(1)['uuid']
