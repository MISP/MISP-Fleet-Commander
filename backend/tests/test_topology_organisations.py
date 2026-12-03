"""Organisations a fleet's servers don't agree on, as the Strategic View draws them: conflicts grouped from the
fleet's organisation findings, and the flows that carry a conflicting organisation into a server where its name
belongs to another UUID"""

import pytest

from topology_builders import build, org, rules, server
from test_topology_graph import to

CIRCL, CIRCL_B, CIRCL_C = org(21, 'CIRCL'), org(22, 'CIRCL'), org(23, 'CIRCL')
ACME = org(31, 'ACME')


@pytest.fixture(autouse=True)
def _app(app):
    return app


def answer(g, digests, compared=None, raw=False):
    """`digests`: server ID → [org records]; every server with a digest is compared unless `compared` says. The
    findings are computed over the compared servers, as the fleet's are (`raw`: over all, as a stale read could)"""
    from application.models.organisationDigests import computeFindings
    from application.topology.organisations import organisations
    names = {serverId: {record['uuid']: record['name'] for record in records} for serverId, records in digests.items()}
    compared = sorted(compared if compared is not None else names)
    found = computeFindings(names if raw else {serverId: names[serverId] for serverId in compared})
    return organisations(g, {'servers': {}, 'compared': compared, 'findings': found})


def named(record, name):
    return dict(record, name=name)


def only(conflicts):
    assert len(conflicts) == 1, conflicts
    return conflicts[0]


# Conflicts

def test_a_fleet_that_lines_up_has_no_conflict(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL, ACME], 2: [CIRCL, ACME]})
    assert data == {'compared': ['server:1', 'server:2'], 'not_compared': [], 'conflicts': [], 'edges': {}}


def test_one_name_under_two_uuids(app):
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL], 3: [CIRCL_B]})['conflicts'])
    assert conflict['id'] == f"uuid:{CIRCL['uuid']}" and conflict['kind'] == 'uuid'
    assert conflict['severity'] == 'warning' and conflict['name'] == 'CIRCL' and conflict['names'] == ['CIRCL']
    # The most held variant first
    assert [(variant['uuid'], [holder['node'] for holder in variant['servers']]) for variant in conflict['variants']] \
        == [(CIRCL['uuid'], ['server:1', 'server:2']), (CIRCL_B['uuid'], ['server:3'])]
    assert conflict['servers'] == ['server:1', 'server:2', 'server:3'] and conflict['copies'] == []
    assert conflict['edges'] == [] and conflict['kept'] == []


def test_a_copy_made_by_sync(app):
    g = build(server(1), server(2, hostOrg=org(2)))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B, named(CIRCL, 'CIRCL_4821')]})['conflicts'])
    assert conflict['copies'] == [{'node': 'server:2', 'uuids': [CIRCL['uuid'], CIRCL_B['uuid']],
                                   'names': ['CIRCL_4821', 'CIRCL'], 'captured': True}]
    held = {variant['uuid']: variant for variant in conflict['variants']}
    assert held[CIRCL['uuid']]['names'] == ['CIRCL', 'CIRCL_4821']
    assert [holder['name'] for holder in held[CIRCL['uuid']]['servers']] == ['CIRCL', 'CIRCL_4821']


def test_a_copy_made_by_hand_is_not_said_to_come_from_sync(app):
    g = build(server(1), server(2, hostOrg=org(2)))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B, named(CIRCL, 'CIRCL Luxembourg')]})['conflicts'])
    assert conflict['copies'][0]['captured'] is False


def test_uuids_clashing_on_two_names_are_one_conflict(app):
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B, named(CIRCL_C, 'CIRCL.lu')], 3: [named(CIRCL_B, 'CIRCL.lu')]})
    conflict = only(data['conflicts'])
    assert {variant['uuid'] for variant in conflict['variants']} == {CIRCL['uuid'], CIRCL_B['uuid'], CIRCL_C['uuid']}
    # Titled by the name it clashes on most (CIRCL.lu: 3 findings, CIRCL: 2)
    assert conflict['names'] == ['CIRCL.lu', 'CIRCL'] and conflict['name'] == 'CIRCL.lu'


def test_one_uuid_under_two_names_informs(app):
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)))
    conflict = only(answer(g, {1: [ACME], 2: [ACME], 3: [named(ACME, 'ACME Corp')]})['conflicts'])
    assert conflict['id'] == f"name:{ACME['uuid']}" and conflict['kind'] == 'name' and conflict['severity'] == 'info'
    assert [(variant['key'], variant['names'], [holder['node'] for holder in variant['servers']])
            for variant in conflict['variants']] == [('acme', ['ACME'], ['server:1', 'server:2']),
                                                     ('acme corp', ['ACME Corp'], ['server:3'])]


def test_names_differing_only_in_case_and_spaces_line_up(app):
    g = build(server(1), server(2, hostOrg=org(2)))
    assert answer(g, {1: [ACME], 2: [named(ACME, ' acme ')]})['conflicts'] == []


def test_a_server_without_a_listing_is_not_compared(app):
    g = build(server(1), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B], 3: [CIRCL_C]}, compared=[1, 2])
    assert data['compared'] == ['server:1', 'server:2'] and data['not_compared'] == ['server:3']
    assert {variant['uuid'] for variant in only(data['conflicts'])['variants']} == {CIRCL['uuid'], CIRCL_B['uuid']}


def test_conflicts_carried_by_a_flow_come_first(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)), server(3, hostOrg=org(3)))
    zeta, zeta2 = org(41, 'Zeta'), org(42, 'Zeta')
    data = answer(g, {1: [zeta, CIRCL], 2: [zeta2, ACME], 3: [CIRCL_B, named(ACME, 'ACME Corp')]})
    assert [(conflict['kind'], conflict['name']) for conflict in data['conflicts']] == [
        ('uuid', 'Zeta'), ('uuid', 'CIRCL'), ('name', 'ACME')]


# The flows that carry them

def test_a_push_into_a_server_holding_the_name_under_another_uuid_would_make_a_copy(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B]})
    conflict = only(data['conflicts'])
    [edge] = conflict['edges']
    assert edge == {'edge': 'server:1>server:2', 'source': 'server:1', 'target': 'server:2', 'uuid': CIRCL['uuid'],
                    'name': 'CIRCL', 'state': 'would_copy', 'there': {'name': None, 'holder': CIRCL_B['uuid']},
                    'mechanisms': ['push:1:2'], 'broken': False}
    # Nothing flows from 2 to 1: 2's CIRCL never arrives there
    assert data['edges'] == {'server:1>server:2': [{'conflict': conflict['id'], 'uuid': CIRCL['uuid'],
                                                    'state': 'would_copy'}]}


def test_a_flow_into_a_server_holding_a_copy(app):
    g = build(server(1), server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B, named(CIRCL, 'CIRCL_4821')]})['conflicts'])
    [edge] = conflict['edges']
    assert edge['edge'] == 'server:1>server:2' and edge['state'] == 'copy' and edge['mechanisms'] == ['pull:2:1']
    assert edge['there'] == {'name': 'CIRCL_4821', 'holder': CIRCL_B['uuid']}


def test_both_directions_carry_their_own_variant(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), links=[to(2, 1, push=True)]))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B]})['conflicts'])
    assert sorted((edge['edge'], edge['uuid']) for edge in conflict['edges']) == [
        ('server:1>server:2', CIRCL['uuid']), ('server:2>server:1', CIRCL_B['uuid'])]


def test_a_renamed_organisation_is_carried_without_harm(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [ACME], 2: [named(ACME, 'ACME Corp')]})
    assert only(data['conflicts'])['edges'] == [] and data['edges'] == {}


def test_a_blocklist_keeps_the_organisation_out(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), blocklist=[CIRCL]))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B]})['conflicts'])
    assert conflict['edges'] == []
    [kept] = conflict['kept']
    assert kept['edge'] == 'server:1>server:2' and kept['uuid'] == CIRCL['uuid']
    assert [reason['code'] for reason in kept['reasons']] == ['org_blocked']


def test_a_push_rule_keeps_the_organisation_out(app):
    g = build(server(1, orgs=[CIRCL], links=[to(1, 2, push=True, pushRules=rules(orgsNot=[CIRCL['id']]))]),
              server(2, hostOrg=org(2)))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B]})['conflicts'])
    assert conflict['edges'] == [] and [reason['code'] for reason in conflict['kept'][0]['reasons']] == \
        ['rule_orgs_not']


def test_one_carrying_mechanism_is_enough(app):
    g = build(server(1, orgs=[CIRCL], links=[to(1, 2, push=True, pushRules=rules(orgsNot=[CIRCL['id']]))]),
              server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]))
    conflict = only(answer(g, {1: [CIRCL], 2: [CIRCL_B]})['conflicts'])
    [edge] = [edge for edge in conflict['edges'] if edge['uuid'] == CIRCL['uuid']]
    assert edge['mechanisms'] == ['pull:2:1'] and conflict['kept'] == []


def test_a_broken_link_still_carries_it_once_fixed(app):
    g = build(server(1, links=[to(1, 2, push=True, test='unreachable')]), server(2, hostOrg=org(2)))
    [edge] = only(answer(g, {1: [CIRCL], 2: [CIRCL_B]})['conflicts'])['edges']
    assert edge['broken'] is True


def test_a_flow_without_events_carries_nothing(app):
    g = build(server(1, links=[to(1, 2, extras=('push_sightings',))]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B]})
    assert only(data['conflicts'])['edges'] == [] and data['edges'] == {}


def test_servers_that_are_not_compared_carry_nothing(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B]}, compared=[1])
    assert data['conflicts'] == [] and data['not_compared'] == ['server:2']


def test_servers_of_another_fleet_are_not_compared(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, fleet=2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL], 2: [CIRCL_B]})
    assert data['compared'] == ['server:1'] and data['conflicts'] == [] and data['not_compared'] == []


@pytest.mark.parametrize('kinds', [(CIRCL_B,), (named(CIRCL, 'CIRCL Corp'),)])
def test_findings_about_a_server_that_is_not_compared_are_left_out(app, kinds):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2)))
    data = answer(g, {1: [CIRCL], 2: list(kinds)}, compared=[1], raw=True)
    assert data['conflicts'] == [] and data['edges'] == {}
