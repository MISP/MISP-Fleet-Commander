"""What crosses the edge of what the viewer manages: per mechanism between one of their servers and a server or an
organisation they don't manage, what it lets out or in, and through which filters"""

import pytest

from topology_builders import SYNC_ROLE, build, group, link, org, rules, server, syncUser
from test_topology_graph import to

PARTNER = '20000000-0000-4000-8000-000000000009'
PARTNER_URL = 'https://partner.test/'
SG = '30000000-0000-4000-8000-000000000001'
SG2 = '30000000-0000-4000-8000-000000000002'
SG3 = '30000000-0000-4000-8000-000000000003'


def boundaryOf(g):
    from application.topology.boundary import boundary
    return boundary(g)


def partner(linkId=5, **kwargs):
    """A link of a managed server to a partner MISP nobody here manages (organisation 9)"""
    kwargs.setdefault('remoteOrg', org(9, 'Partner'))
    return link(linkId, PARTNER_URL, remoteUuid=PARTNER, **kwargs)


def crossing(g, mechanismId):
    found = [c for c in boundaryOf(g)['crossings'] if c['mechanism'] == mechanismId]
    assert len(found) == 1, f'{mechanismId} is not one crossing'
    return found[0]


# What crosses

def test_only_mechanisms_between_inside_and_outside_cross(app):
    g = build(server(1, links=[to(1, 2, push=True), partner(push=True, pull=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)]),
              server(3, fleet=2, hostOrg=org(3)))
    data = boundaryOf(g)
    assert [(c['mechanism'], c['direction'], c['inside'], c['outside']) for c in data['crossings']] == [
        ('push:1:5', 'out', 'server:1', f'uuid:{PARTNER}'), ('pull:1:5', 'in', 'server:1', f'uuid:{PARTNER}')]
    out = data['crossings'][0]
    assert out['edge'] == f'server:1>uuid:{PARTNER}' and out['timing'] == 'on_publish'
    assert out['link'] == {'id': '5', 'name': 'Link 5', 'vid': '1-5'} and out['events'] and not out['disabled']
    assert data['crossings'][1]['timing'] == 'our_pull'
    # A server of another fleet is still inside what the viewer manages
    assert set(data['borders']) == {'server:1'} and data['off_map'] == []


def test_crossings_of_other_fleets_off_the_map_are_counted(app):
    g = build(server(1, links=[to(1, 3, push=True)]),
              server(3, fleet=2, hostOrg=org(3), links=[partner(push=True), partner(6, pull=True),
                                                        link(7, 'https://far.test/', push=True)]))
    data = boundaryOf(g)
    assert data['crossings'] == []
    assert data['off_map'] == [{'node': 'server:3', 'label': 'MISP 3', 'fleet_id': 2, 'fleet_name': 'Fleet 2',
                                'out': 2, 'in': 1, 'peers': 2}]


def test_crossings_that_carry_no_events_are_kept_and_say_so(app):
    g = build(server(1, links=[partner(extras=('push_sightings',))]))
    out = crossing(g, 'push:1:5')
    assert not out['events'] and out['also'] == ['sightings']


# Outbound: our push

def test_a_push_lets_the_wider_distributions_out(app):
    g = build(server(1, links=[partner(push=True)]))
    out = crossing(g, 'push:1:5')
    assert out['distributions'] == {'0': 'no', '1': 'no', '2': 'yes', '3': 'yes'}
    assert out['arrives_as'] == {'2': 1} and out['published']
    assert out['filter']['state'] == 'open' and out['filter']['by'] == 'push_rules' and out['notes'] == []


def test_an_internal_push_to_the_host_organisation_lets_everything_out(app):
    g = build(server(1, links=[partner(push=True, internal=True, remoteOrg=org(1))]))
    out = crossing(g, 'push:1:5')
    assert out['distributions'] == {'0': 'yes', '1': 'yes', '2': 'yes', '3': 'yes'} and out['arrives_as'] == {}


def test_an_internal_push_to_another_organisation_keeps_the_narrow_distributions(app):
    g = build(server(1, links=[partner(push=True, internal=True)]))
    out = crossing(g, 'push:1:5')
    assert out['distributions']['0'] == 'no' and out['distributions']['1'] == 'no' and out['arrives_as'] == {}
    assert out['notes'][0]['code'] == 'internal_other_org'


def test_a_push_sending_events_unpublished(app):
    out = crossing(build(server(1, links=[partner(push=True, unpublish=True)])), 'push:1:5')
    assert not out['published'] and out['notes'][0]['code'] == 'unpublished_on_arrival'


def test_the_sharing_groups_a_push_lets_out(app):
    groups = [group(SG, 'Listed', [org(1), org(9)], servers=[(5, False)]),
              group(SG2, 'Not listed', [org(1), org(9)]),
              group(SG3, 'Roaming, partner not in it', [org(1)], roaming=True)]
    out = crossing(build(server(1, links=[partner(push=True)], groups=groups)), 'push:1:5')
    assert out['sharing_groups'] == {'held': 3, 'cross': [{'uuid': SG, 'name': 'Listed', 'roaming': False}],
                                     'maybe': []}
    # The remote organisation is unknown: every group listing the link (or roaming) is a maybe
    unknown = crossing(build(server(1, links=[partner(push=True, remoteOrg={'id': '9', 'uuid': '', 'name': ''})],
                                    groups=groups)), 'push:1:5')
    assert [g['uuid'] for g in unknown['sharing_groups']['maybe']] == [SG, SG3]
    unreadable = crossing(build(server(1, links=[partner(push=True)], omit=('sharingGroups',))), 'push:1:5')
    assert unreadable['sharing_groups'] == {'held': None, 'cross': [], 'maybe': []}


@pytest.mark.parametrize('pushRules, state', [
    (rules(tagsOr=['7']), 'filtered'),
    (rules(orgsNot=['9']), 'filtered'),
    (rules(tagsOr=['99']), 'unclear'),        # A tag ID the server doesn't know
    (rules(typeNot=['ip-src']), 'open'),     # Attributes left out, not events
])
def test_the_push_rules_filter_what_leaves(app, pushRules, state):
    g = build(server(1, links=[partner(push=True, pushRules=pushRules)], tags={7: 'tlp:white'}, orgs=[org(9)]))
    out = crossing(g, 'push:1:5')
    assert out['filter']['state'] == state
    if pushRules == rules(typeNot=['ip-src']):
        assert [n['code'] for n in out['filter']['notes']] == ['type_filters']
    if state == 'filtered' and out['filter']['rules']['tags']['OR']:
        assert out['filter']['rules']['tags']['OR'] == ['tlp:white']


def test_what_a_push_lets_out_is_what_the_engine_pushes(app):
    """The exposure and the flow engine read the same rules: for every distribution, a push hop with no rule in the
    way carries exactly what the exposure says leaves"""
    from application.topology import flow as flowModule
    from application.topology.graph import Org
    cases = [partner(push=True), partner(6, push=True, internal=True, remoteOrg=org(1)),
             partner(7, push=True, internal=True)]
    g = build(server(1, links=cases))
    for mechanismId in ('push:1:5', 'push:1:6', 'push:1:7'):
        exposure = crossing(g, mechanismId)
        mechanism = g.mechanisms[mechanismId]
        for distribution in range(4):
            query = flowModule.EventQuery('server:1', Org(org(1)['uuid'], 'Org 1'), distribution, health=False)
            copy = flowModule.Copy(distribution, None, True, org(1)['uuid'], True)
            carries = flowModule.pushHop(g, mechanism, copy, query).result != flowModule.STOPS
            assert (exposure['distributions'][str(distribution)] == 'yes') == carries, (mechanismId, distribution)


# Outbound: a peer pulling with one of our sync users

def syncPeer(user, links=(), groups=(), hostOrg=None, roles=(SYNC_ROLE,), **kwargs):
    return build(server(1, hostOrg=hostOrg, links=list(links), users=[user], groups=list(groups), roles=roles,
                        **kwargs))


def test_a_sync_user_peer_sees_the_wider_distributions_and_its_own_events(app):
    g = syncPeer(syncUser(40, 'sync@far.test', org(9, 'Far')))
    out = crossing(g, 'user:1:40:out')
    assert out['direction'] == 'out' and out['outside'] == f'org:{org(9)["uuid"]}' and out['inferred']
    assert out['distributions'] == {'0': 'own', '1': 'yes', '2': 'yes', '3': 'yes'}
    assert out['own_org'] == {'uuid': org(9)['uuid'], 'name': 'Far'} and not out['own_org_is_host']
    assert out['timing'] == 'their_pull' and out['filter']['state'] == 'open' and out['filter']['by'] is None
    assert out['user'] == {'id': 40, 'email': 'sync@far.test', 'org': {'uuid': org(9)['uuid'], 'name': 'Far'}}
    incoming = crossing(g, 'user:1:40:in')
    assert incoming['direction'] == 'in' and incoming['timing'] == 'their_push'
    assert incoming['publishes'] is True and incoming['creates_groups'] is True
    assert boundaryOf(g)['borders']['server:1']['sync_users'] == 1


def test_a_sync_user_of_the_host_organisation_lets_its_own_events_out(app):
    out = crossing(syncPeer(syncUser(40, 'sibling@far.test', org(1))), 'user:1:40:out')
    assert out['own_org_is_host'] and out['notes'][0]['code'] == 'host_org_user'


def test_a_sync_user_peer_gets_the_groups_its_organisation_is_in(app):
    groups = [group(SG, 'With Far', [org(1), org(9)]), group(SG2, 'Without', [org(1)]),
              group(SG3, 'Everyone here', [org(1)], localAllOrgs=True)]
    out = crossing(syncPeer(syncUser(40, 'sync@far.test', org(9, 'Far')), groups=groups), 'user:1:40:out')
    assert [g['name'] for g in out['sharing_groups']['cross']] == ['Everyone here', 'With Far']


def test_a_sync_user_tied_to_a_link_is_filtered_by_its_push_rules(app):
    tied = partner(pushRules=rules(tagsOr=['7']))
    out = crossing(syncPeer(syncUser(40, 'sync@far.test', org(9), serverId=5), links=[tied], tags={7: 'tlp:white'}),
                   'user:1:40:out')
    assert out['outside'] == f'uuid:{PARTNER}'   # The link's remote: the peer is that partner
    assert out['filter']['state'] == 'filtered' and out['filter']['by'] == 'tied_link'
    assert out['filter']['link'] == {'id': '5', 'name': 'Link 5'}


def test_an_organisation_rule_by_uuid_lists_nothing_for_a_sync_user(app):
    """MISP's event index compares the rule's organisations with organisation IDs: UUIDs never match"""
    tied = partner(pushRules=rules(orgsOr=[org(1)['uuid']]))
    out = crossing(syncPeer(syncUser(40, 'sync@far.test', org(9), serverId=5), links=[tied]), 'user:1:40:out')
    assert out['filter']['blocks_all'] and [n['code'] for n in out['filter']['notes']] == ['lists_nothing']
    # Excluding by UUID excludes nothing
    excluding = partner(pushRules=rules(orgsNot=[org(3)['uuid']]))
    out = crossing(syncPeer(syncUser(40, 'sync@far.test', org(9), serverId=5), links=[excluding]), 'user:1:40:out')
    assert out['filter']['state'] == 'open' and [n['code'] for n in out['filter']['notes']] == ['uuid_ignored']


def test_a_sync_user_that_may_not_publish(app):
    role = dict(SYNC_ROLE, perm_publish=False, perm_sharing_group=False)
    incoming = crossing(syncPeer(syncUser(40, 'sync@far.test', org(9)), roles=(role,)), 'user:1:40:in')
    assert incoming['publishes'] is False and incoming['creates_groups'] is False
    assert incoming['notes'][0]['code'] == 'not_published'


# Inbound: our pull

def test_a_pull_is_filtered_by_its_rules_and_stored_downgraded(app):
    g = build(server(1, links=[partner(pull=True, pullRules=rules(tagsNot=['tlp:red']))]))
    incoming = crossing(g, 'pull:1:5')
    assert incoming['filter']['state'] == 'filtered' and incoming['filter']['by'] == 'pull_rules'
    assert incoming['stored_downgrade'] == 'yes' and incoming['publishes'] is True
    assert incoming['owner'] == {'uuid': org(1)['uuid'], 'name': 'Org 1'}


def test_extra_pull_parameters_make_the_filter_unclear(app):
    g = build(server(1, links=[partner(pull=True, pullRules=rules(urlParams='{"timestamp": "7d"}'))]))
    incoming = crossing(g, 'pull:1:5')
    assert incoming['filter']['state'] == 'unclear' and incoming['filter']['notes'][0]['code'] == 'url_params'


@pytest.mark.parametrize('syncInternal, stored', [(True, 'no'), (False, 'yes'), (None, 'maybe')])
def test_an_internal_pull_keeps_the_distribution_when_the_remote_user_may(app, syncInternal, stored):
    user = {'email': 'sync@partner.test', 'org': org(1), 'sync_internal': syncInternal}
    g = build(server(1, links=[partner(pull=True, internal=True, user=user)]))
    assert crossing(g, 'pull:1:5')['stored_downgrade'] == stored


def test_the_guards_of_a_border_server(app):
    g = build(server(1, links=[partner(pull=True)], blocklist=[org(7), org(8)], blockTags=['tlp:red', 'pap:red']))
    assert boundaryOf(g)['borders']['server:1'] == {'org_blocklist': 2, 'org_blocklist_enabled': True,
                                                    'block_tags': ['pap:red', 'tlp:red'], 'sync_users': 0}
    unread = build(server(1, links=[partner(pull=True)], omit=('orgBlocklist', 'eventBlockRule')))
    guards = boundaryOf(unread)['borders']['server:1']
    assert guards['org_blocklist'] is None and guards['block_tags'] is None
