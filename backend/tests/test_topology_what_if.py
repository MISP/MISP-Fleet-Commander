"""The flow engine on a map with a sync link added or taken away: what a new link would bring (who newly receives
whose events, what leaves what we manage, what happens to lower distributions, which organisation conflicts it would
carry), and what removing one would stop. The map itself is never changed."""

import pytest

from topology_builders import SYNC_ROLE, build, org, server, url
from test_topology_graph import to

CIRCL, CIRCL_B = org(21, 'CIRCL'), org(22, 'CIRCL')


@pytest.fixture(autouse=True)
def _app(app):
    return app


def proposal(g, holder: int, remote: int, push=True, pull=False, **kwargs):
    from application.topology.graph import Org
    from application.topology.whatIf import Proposal
    holderNode, remoteNode = g.server(holder), g.server(remote)
    hostOrg = holderNode.config.hostOrg
    defaults = dict(holder=holderNode.key, remote=remoteNode.key, push=push, pull=pull,
                    localOrg=hostOrg, localOrgId=holderNode.config.hostOrgId,
                    remoteOrg=remoteNode.config.hostOrg or Org(None), remoteOrgId=None,
                    userEmail=f'sync@misp{holder}.test', userOrg=hostOrg, userRole=dict(SYNC_ROLE),
                    name=remoteNode.label, url=url(remote))
    defaults.update(kwargs)
    return Proposal(**defaults)


def chain():
    """1 pushes to 2; 3 and 4 stand alone"""
    return build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)),
                 server(4, hostOrg=org(4)))


def gainsOf(diff):
    return {entry['node']: entry['sources'] for entry in diff['gains']}


# The overlay

def test_the_map_is_left_as_it_is():
    from application.topology.whatIf import overlay
    g = chain()
    edges, mechanisms = dict(g.edges), dict(g.mechanisms)
    outgoing = {key: list(listed) for key, listed in g.outgoing.items()}
    users = dict(g.server(3).config.usersByEmail)
    after = overlay(g, add=[proposal(g, 2, 3)], remove=['push:1:2'])
    assert 'new:push:server:2' in after.mechanisms and 'push:1:2' not in after.mechanisms
    assert 'server:1>server:2' not in after.edges and 'server:2>server:3' in after.edges
    # The future sync user is on the overlay's node only
    assert 'sync@misp2.test' in after.server(3).config.usersByEmail
    assert g.edges == edges and g.mechanisms == mechanisms and g.server(3).config.usersByEmail == users
    assert {key: list(listed) for key, listed in g.outgoing.items()} == outgoing
    assert g.edges['server:1>server:2'].mechanisms[0].id == 'push:1:2'


def test_a_new_mechanism_joins_an_existing_edge_without_touching_it():
    from application.topology.whatIf import overlay
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), links=[to(2, 1)]))
    after = overlay(g, add=[proposal(g, 2, 1, push=False, pull=True)])
    assert [m.id for m in after.edges['server:1>server:2'].mechanisms] == ['push:1:2', 'new:pull:server:2']
    assert [m.id for m in g.edges['server:1>server:2'].mechanisms] == ['push:1:2']


# Reach diff

def test_a_push_brings_the_events_that_reach_its_sender():
    from application.topology.whatIf import overlay, reachDiff
    g = chain()
    p = proposal(g, 2, 3)
    after = overlay(g, add=[p])
    diff = reachDiff(g, after, {'new:push:server:2'})
    assert gainsOf(diff) == {'server:3': ['server:1', 'server:2']}
    assert diff['gains'][0]['status'] == 'reached' and diff['gains'][0]['label'] == 'MISP 3'
    assert diff['outside'] == [] and diff['sources'] == ['server:1', 'server:2']


def test_a_pull_brings_them_too():
    from application.topology.whatIf import overlay, reachDiff
    g = chain()
    after = overlay(g, add=[proposal(g, 3, 2, push=False, pull=True)])
    assert gainsOf(reachDiff(g, after, {'new:pull:server:3'})) == {'server:3': ['server:1', 'server:2']}


def test_both_ways_bring_events_both_ways():
    from application.topology.whatIf import overlay, reachDiff
    g = chain()
    after = overlay(g, add=[proposal(g, 2, 3, push=True, pull=True)])
    diff = reachDiff(g, after, {'new:push:server:2', 'new:pull:server:2'})
    assert gainsOf(diff) == {'server:3': ['server:1', 'server:2'], 'server:2': ['server:3']}


def test_what_already_arrives_is_no_gain():
    from application.topology.whatIf import overlay, reachDiff
    g = build(server(1, links=[to(1, 2, push=True), to(1, 3, push=True)]), server(2, hostOrg=org(2)),
              server(3, hostOrg=org(3)))
    after = overlay(g, add=[proposal(g, 2, 3)])
    assert gainsOf(reachDiff(g, after, {'new:push:server:2'})) == {'server:3': ['server:2']}


def test_onward_servers_gain_too():
    from application.topology.whatIf import overlay, reachDiff
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3), links=[to(3, 4, push=True)]),
              server(4, hostOrg=org(4)))
    after = overlay(g, add=[proposal(g, 1, 3)])
    assert gainsOf(reachDiff(g, after, {'new:push:server:1'})) == {'server:3': ['server:1'],
                                                                   'server:4': ['server:1']}


def test_a_new_path_out_of_what_we_manage():
    from application.topology.whatIf import overlay, reachDiff
    from topology_builders import link
    partner = link(9, 'https://partner.example', push=True, localOrg=org(3), remoteOrg=org(9, 'Partner'),
                   remoteUuid='20000000-0000-4000-8000-000000000009')
    g = build(server(1), server(3, hostOrg=org(3), links=[partner]))
    after = overlay(g, add=[proposal(g, 1, 3)])
    diff = reachDiff(g, after, {'new:push:server:1'})
    assert [(entry['node'], entry['kind'], entry['sources']) for entry in diff['outside']] == \
        [('uuid:20000000-0000-4000-8000-000000000009', 'external', ['server:1'])]


def test_lower_distributions_over_a_push():
    from application.topology.whatIf import overlay, reachDiff
    g = chain()
    after = overlay(g, add=[proposal(g, 2, 3)])
    lower = {entry['distribution']: entry for entry in reachDiff(g, after, {'new:push:server:2'})['lower']}
    assert lower[2]['result'] == 'carries' and lower[2]['stored'] == [1]
    assert lower[1]['result'] == 'stops' and lower[1]['reasons'][0]['code'] == 'distribution'
    assert lower[0]['result'] == 'stops'


def test_lower_distributions_over_a_pull():
    from application.topology.whatIf import overlay, reachDiff
    g = chain()
    after = overlay(g, add=[proposal(g, 3, 2, push=False, pull=True)])
    lower = {entry['distribution']: entry for entry in reachDiff(g, after, {'new:pull:server:3'})['lower']}
    assert lower[2]['stored'] == [1] and lower[1]['stored'] == [0]


def test_a_sync_role_that_may_not_publish_stops_the_events_there():
    from application.topology.whatIf import overlay, reachDiff
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3), links=[to(3, 4, push=True)]),
              server(4, hostOrg=org(4)))
    after = overlay(g, add=[proposal(g, 1, 3, userRole=dict(SYNC_ROLE, perm_publish=False))])
    # 3 stores them unpublished: they go no further
    assert gainsOf(reachDiff(g, after, {'new:push:server:1'})) == {'server:3': ['server:1']}


# Loss diff

def test_removing_a_link_stops_what_only_it_carried():
    from application.topology.whatIf import lossDiff, overlay
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), links=[to(2, 3, push=True)]),
              server(3, hostOrg=org(3)))
    after = overlay(g, remove=['push:2:3'])
    diff = lossDiff(g, after, {'push:2:3'})
    assert {entry['node']: entry['sources'] for entry in diff['stops']} == {'server:3': ['server:1', 'server:2']}
    assert diff['stops'][0]['status'] == 'unreached' and diff['still'] == []


def test_another_path_still_reaches():
    from application.topology.whatIf import lossDiff, overlay
    g = build(server(1, links=[to(1, 2, push=True), to(1, 3, push=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)]), server(3, hostOrg=org(3)))
    diff = lossDiff(g, overlay(g, remove=['push:2:3']), {'push:2:3'})
    assert {entry['node']: entry['sources'] for entry in diff['stops']} == {'server:3': ['server:2']}
    [still] = diff['still']
    assert still['node'] == 'server:3' and still['sources'] == ['server:1'] and still['through'] == ['server:1']


def test_removing_a_link_nothing_crosses_stops_nothing():
    from application.topology.whatIf import lossDiff, overlay
    g = build(server(1, links=[to(1, 2, push=True, unpublish=True)]), server(2, hostOrg=org(2),
                                                                          links=[to(2, 3, push=True)]),
              server(3, hostOrg=org(3)))
    diff = lossDiff(g, overlay(g, remove=['push:2:3']), {'push:2:3'})
    # 2's own events still stop
    assert [entry['node'] for entry in diff['stops']] == ['server:3'] and diff['sources'] == ['server:2']


# Organisation conflicts

def test_a_new_link_into_a_server_holding_the_name_under_another_uuid():
    from application.models.organisationDigests import computeFindings
    from application.topology.whatIf import conflictsCarried, overlay
    g = build(server(1), server(2, hostOrg=org(2)))
    names = {1: {CIRCL['uuid']: 'CIRCL'}, 2: {CIRCL_B['uuid']: 'CIRCL'}}
    fleet = {'servers': {}, 'compared': [1, 2], 'findings': computeFindings(names)}
    after = overlay(g, add=[proposal(g, 1, 2)])
    [found] = conflictsCarried(after, fleet, {'new:push:server:1'})
    assert found['uuid'] == CIRCL['uuid'] and found['state'] == 'would_copy'
    assert found['source'] == 'server:1' and found['target'] == 'server:2'
    assert found['mechanisms'] == ['new:push:server:1']
    # A pull from 2 carries 2's CIRCL into 1
    after = overlay(g, add=[proposal(g, 1, 2, push=False, pull=True)])
    [found] = conflictsCarried(after, fleet, {'new:pull:server:1'})
    assert found['uuid'] == CIRCL_B['uuid'] and found['target'] == 'server:1'
