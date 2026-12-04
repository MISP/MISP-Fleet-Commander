"""The flow engine, one scenario or more per MISP sync rule it mirrors (push P*, pull L*, receiving R*, forwarding F*)"""

import pytest

from topology_builders import build, flow, group, instance, link, org, rules, server, syncUser, url
from test_topology_graph import PARTNER, issue, to

SG = '30000000-0000-4000-8000-000000000001'


def copiesOf(result, n):
    reach = result.nodes.get(f'server:{n}')
    return sorted((copy.distribution, copy.published) for copy in reach.landedCopies()) if reach else []


def codes(result, mechanismId, level=None):
    return [reason['code'] for reason in result.mechanisms[mechanismId].to_dict()['reasons']
            if (level is None and reason['level'] != 'note') or reason['level'] == level]


def chain(*hops, **extra):
    """Servers 1 → 2 → … pushing to the next one"""
    count = len(hops) + 1
    return build(*[server(n, hostOrg=org(n), links=[to(n, n + 1, push=True, **hops[n - 1])] if n <= len(hops) else [],
                          **extra.get(n, {}))
                   for n in range(1, count + 1)])


# Push and forwarding

def test_all_communities_is_forwarded_on_every_push(app):
    result = flow(chain({}, {}), 1, 3)
    assert result.status('server:3') == 'reached'
    assert copiesOf(result, 3) == [(3, True)]
    assert result.nodeDict('server:3')['hops'] == 2 and result.nodeDict('server:3')['timing'] == 'immediate'


def test_connected_communities_is_pushed_as_community_only_so_it_goes_one_push(app):
    result = flow(chain({}, {}), 1, 2)
    assert copiesOf(result, 2) == [(1, True)]
    assert result.status('server:3') == 'unreached'
    assert codes(result, 'push:2:3') == ['distribution']


@pytest.mark.parametrize('distribution', [0, 1])
def test_community_and_organisation_only_are_never_pushed(app, distribution):
    result = flow(chain({}), 1, distribution)
    assert result.status('server:2') == 'unreached' and codes(result, 'push:1:2') == ['distribution']


def test_an_internal_link_to_the_host_organisation_pushes_everything_unchanged(app):
    g = build(server(1, links=[link(2, url(2), push=True, internal=True, localOrg=org(1), remoteOrg=org(1),
                                    remoteUuid=instance(2))]),
              server(2, hostOrg=org(1)))
    assert copiesOf(flow(g, 1, 1), 2) == [(1, True)]
    assert copiesOf(flow(g, 1, 2), 2) == [(2, True)]


def test_an_internal_link_to_another_organisation_still_refuses_community_only(app):
    g = build(server(1, links=[to(1, 2, push=True, internal=True)]), server(2, hostOrg=org(2)))
    assert flow(g, 1, 1).status('server:2') == 'unreached'
    assert copiesOf(flow(g, 1, 2), 2) == [(2, True)]  # No 2 → 1 on an internal link


def test_push_rules_filter_on_tags_by_id_and_creators(app):
    def pushing(pushRules):
        return build(server(1, links=[to(1, 2, push=True, pushRules=pushRules)], tags={12: 'tlp:green',
                                                                                       13: 'tlp:red'}),
                     server(2, hostOrg=org(2)))
    onlyGreen = pushing(rules(tagsOr=['12']))
    assert codes(flow(onlyGreen, 1), 'push:1:2') == ['rule_tags']
    assert flow(onlyGreen, 1, tags=['TLP:Green']).status('server:2') == 'reached'
    assert codes(flow(pushing(rules(tagsNot=[13])), 1, tags=['tlp:red']), 'push:1:2') == ['rule_tags_not']
    assert codes(flow(pushing(rules(orgsOr=[org(5)['uuid']])), 1), 'push:1:2') == ['rule_orgs']
    assert flow(pushing(rules(orgsOr=['1'])), 1).status('server:2') == 'reached'  # Local ID of the creator
    assert codes(flow(pushing(rules(orgsNot=[org(1)['uuid']])), 1), 'push:1:2') == ['rule_orgs_not']
    unknownTag = flow(pushing(rules(tagsOr=['99'])), 1)
    assert unknownTag.status('server:2') == 'maybe' and codes(unknownTag, 'push:1:2') == ['rule_unresolved']


def test_a_sharing_group_is_pushed_to_listed_servers_of_member_organisations(app):
    def pushing(**groupOptions):
        members = groupOptions.pop('members', [org(1), org(2)])
        sharing = group(SG, 'Partners', members, **groupOptions)
        return build(server(1, links=[to(1, 2, push=True)], groups=[sharing]),
                     server(2, hostOrg=org(2), groups=[sharing]))
    assert copiesOf(flow(pushing(servers=[(2, False)]), 1, 4, sharingGroup=SG), 2) == [(4, True)]
    assert codes(flow(pushing(), 1, 4, sharingGroup=SG), 'push:1:2') == ['sg_server']
    assert flow(pushing(roaming=True), 1, 4, sharingGroup=SG).status('server:2') == 'reached'
    # `all_orgs` on the server entry does not waive the remote organisation
    notMember = flow(pushing(servers=[(2, True)], members=[org(1)]), 1, 4, sharingGroup=SG)
    assert codes(notMember, 'push:1:2') == ['sg_org']


def test_a_receiver_refuses_a_sharing_group_its_sync_user_is_not_in(app):
    sharing = group(SG, 'Partners', [org(1), org(2)], servers=[(2, False)])
    theirs = group(SG, 'Partners', [org(2)])
    g = build(server(1, links=[to(1, 2, push=True)], groups=[sharing]), server(2, hostOrg=org(2), groups=[theirs]))
    assert codes(flow(g, 1, 4, sharingGroup=SG), 'push:1:2') == ['sg_not_authorised']


def test_a_new_sharing_group_needs_a_sync_user_allowed_to_create_it(app):
    sharing = group(SG, 'Partners', [org(1), org(2)], servers=[(2, False)])
    role = {'id': 5, 'name': 'Sync', 'perm_publish': True, 'perm_sharing_group': False}
    g = build(server(1, links=[to(1, 2, push=True, user={'email': 'a@sync.test'})], groups=[sharing]),
              server(2, hostOrg=org(2), users=[syncUser(10, 'a@sync.test', org(1))], roles=[role]))
    result = flow(g, 1, 4, sharingGroup=SG)
    assert copiesOf(result, 2) == [(0, True)] and 'sg_not_captured' in codes(result, 'push:1:2', 'note')
    unknownUser = build(server(1, links=[to(1, 2, push=True)], groups=[sharing]), server(2, hostOrg=org(2)))
    assert copiesOf(flow(unknownUser, 1, 4, sharingGroup=SG), 2) == [(0, True), (4, True)]


def pushChain(sharing, firstLinks=()):
    """1 pushes to 2, 2 pushes to 3, each through a sync user of its own organisation; only 1 has the group"""
    return build(server(1, links=[to(1, 2, push=True), *firstLinks], groups=[sharing]),
                 server(2, hostOrg=org(2), links=[to(2, 3, push=True)], users=[syncUser(10, 'sync@2.test', org(1))]),
                 server(3, hostOrg=org(3), users=[syncUser(11, 'sync@3.test', org(2))]))


def test_a_sharing_group_travels_with_its_event_and_is_captured_on_arrival(app):
    """Only the source has the group: the next servers hold the copy they captured (R7), so later hops are as sure
    as the first one"""
    everyone = flow(pushChain(group(SG, 'Partners', [org(1), org(2), org(3)], roaming=True)), 1, 4, sharingGroup=SG)
    assert everyone.status('server:3') == 'reached' and copiesOf(everyone, 3) == [(4, True)]
    twoOnly = flow(pushChain(group(SG, 'Partners', [org(1), org(2)], roaming=True)), 1, 4, sharingGroup=SG)
    assert twoOnly.status('server:3') == 'unreached' and codes(twoOnly, 'push:2:3') == ['sg_org']


def test_a_captured_sharing_group_lists_the_servers_the_receiver_knows_by_url(app):
    """The sender's entries travel as URLs: the receiver keeps those it has a link to, and its own URL becomes its
    "this instance" entry"""
    def pushing(servers):
        return pushChain(group(SG, 'Partners', [org(1), org(2), org(3)], servers=servers), firstLinks=[to(1, 3)])
    onlyTwo = flow(pushing([(2, False)]), 1, 4, sharingGroup=SG)
    assert onlyTwo.status('server:2') == 'reached' and codes(onlyTwo, 'push:2:3') == ['sg_server']
    alsoThree = flow(pushing([(2, False), (3, False)]), 1, 4, sharingGroup=SG)
    assert alsoThree.status('server:3') == 'reached' and copiesOf(alsoThree, 3) == [(4, True)]


def test_a_pulled_sharing_group_is_captured_for_the_next_puller(app):
    sharing = group(SG, 'Partners', [org(1), org(2), org(3)])
    g = build(server(1, groups=[sharing]), server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]),
              server(3, hostOrg=org(3), links=[to(3, 2, pull=True)]))
    result = flow(g, 1, 4, sharingGroup=SG)
    assert result.status('server:3') == 'reached' and copiesOf(result, 3) == [(4, True)]


def test_unpublish_event_stops_the_forwarding(app):
    g = build(server(1, links=[to(1, 2, push=True, unpublish=True)]),
              server(2, hostOrg=org(2), links=[to(2, 3, push=True)]),
              server(3, hostOrg=org(3), links=[to(3, 2, pull=True)]))
    result = flow(g, 1)
    assert copiesOf(result, 2) == [(3, False)]
    assert codes(result, 'push:2:3') == ['unpublished'] and codes(result, 'pull:3:2') == ['unpublished']


def test_a_sync_user_that_may_not_publish_stores_events_unpublished(app):
    role = {'id': 5, 'name': 'Sync', 'perm_publish': False, 'perm_sharing_group': True}
    g = build(server(1, links=[to(1, 2, push=True, user={'email': 'a@sync.test'})]),
              server(2, hostOrg=org(2), users=[syncUser(10, 'a@sync.test', org(1))], roles=[role]))
    assert copiesOf(flow(g, 1), 2) == [(3, False)]


# Pull

def test_pulls_downgrade_and_wait_for_the_next_pull(app):
    g = build(server(1), server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]),
              server(3, hostOrg=org(3), links=[to(3, 2, pull=True)]),
              server(4, hostOrg=org(4), links=[to(4, 3, pull=True)]))
    result = flow(g, 1, 2)
    assert copiesOf(result, 2) == [(1, True)] and copiesOf(result, 3) == [(0, True)]
    assert result.nodeDict('server:3')['timing'] == 'next_pull' and result.nodeDict('server:3')['pulls'] == 2
    assert codes(result, 'pull:4:3') == ['not_visible']


def test_an_internal_pull_keeps_the_distribution_when_the_remote_user_may_sync_internally(app):
    def pulling(syncInternal):
        return build(server(1), server(2, hostOrg=org(2), links=[
            link(1, url(1), pull=True, internal=True, localOrg=org(2), remoteOrg=org(1), remoteUuid=instance(1),
                 user={'sync_internal': syncInternal})]))
    assert copiesOf(flow(pulling(True), 1, 1), 2) == [(1, True)]
    assert copiesOf(flow(pulling(False), 1, 1), 2) == [(0, True)]
    unknown = flow(pulling(None), 1, 1)
    assert copiesOf(unknown, 2) == [(0, True), (1, True)]
    assert {copy.distribution: copy.certain for copy in unknown.nodes['server:2'].landedCopies()} == {0: True,
                                                                                                    1: False}


def test_organisation_only_reaches_a_sibling_that_pulls_as_the_same_organisation(app):
    g = build(server(1), server(2, hostOrg=org(1), links=[link(1, url(1), pull=True, localOrg=org(1),
                                                                remoteOrg=org(1), remoteUuid=instance(1))]),
              server(3, hostOrg=org(3), links=[to(3, 1, pull=True)]))
    result = flow(g, 1, 0)
    assert copiesOf(result, 2) == [(0, True)]
    assert codes(result, 'pull:3:1') == ['not_visible']


def test_a_puller_sees_a_sharing_group_only_when_its_organisation_is_in_it(app):
    sharing = group(SG, 'Partners', [org(1), org(2)])
    g = build(server(1, groups=[sharing]), server(2, hostOrg=org(2), links=[to(2, 1, pull=True)]),
              server(3, hostOrg=org(3), links=[to(3, 1, pull=True)]))
    result = flow(g, 1, 4, sharingGroup=SG)
    assert copiesOf(result, 2) == [(4, True)]
    assert codes(result, 'pull:3:1') == ['sg_not_visible']


def test_the_remote_filters_a_pull_with_the_push_rules_of_the_link_its_sync_user_is_tied_to(app):
    def pulling(pushRules):
        return build(server(1, links=[link(7, 'https://elsewhere.test', pushRules=pushRules, test='untested')],
                            users=[syncUser(10, 'b@sync.test', org(2), serverId=7)], tags={12: 'tlp:green'}),
                     server(2, hostOrg=org(2), links=[to(2, 1, pull=True, user={'email': 'b@sync.test'})]))
    assert codes(flow(pulling(rules(tagsOr=['12'])), 1), 'pull:2:1') == ['rule_tags']
    assert flow(pulling(rules(tagsOr=['12'])), 1, tags=['tlp:green']).status('server:2') == 'reached'
    # The event index compares organisation rules with IDs: UUIDs never match there
    assert codes(flow(pulling(rules(orgsOr=[org(1)['uuid']])), 1), 'pull:2:1') == ['rule_orgs']
    assert flow(pulling(rules(orgsOr=['1'])), 1).status('server:2') == 'reached'


def test_pull_rules_are_filters_of_the_remote_index(app):
    def pulling(pullRules):
        return build(server(1), server(2, hostOrg=org(2), links=[to(2, 1, pull=True, pullRules=pullRules)]))
    assert codes(flow(pulling(rules(tagsOr=['tlp:green'])), 1), 'pull:2:1') == ['rule_tags']
    assert flow(pulling(rules(tagsOr=['tlp:green'])), 1, tags=['tlp:green']).status('server:2') == 'reached'
    assert codes(flow(pulling(rules(orgsOr=['Org 5'])), 1), 'pull:2:1') == ['rule_orgs']
    assert flow(pulling(rules(orgsOr=['org 1'])), 1).status('server:2') == 'reached'
    withParams = flow(pulling(rules(urlParams='{"timestamp": "3d"}')), 1)
    assert withParams.status('server:2') == 'maybe' and codes(withParams, 'pull:2:1') == ['url_params']
    assert flow(pulling(rules(urlParams='{}')), 1).status('server:2') == 'reached'


# Receiving

def test_the_receiver_blocklists_and_block_rule(app):
    def receiving(**options):
        return build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), **options))
    assert codes(flow(receiving(blockTags=['tlp:red']), 1, tags=['tlp:red']), 'push:1:2') == ['tag_blocked']
    assert flow(receiving(blockTags=['tlp:red']), 1, tags=['TLP:RED']).status('server:2') == 'reached'  # Exact names
    assert codes(flow(receiving(blocklist=[org(1)]), 1), 'push:1:2') == ['org_blocked']
    disabled = receiving(blocklist=[org(1)], settings={'MISP.enableOrgBlocklisting': False})
    assert flow(disabled, 1).status('server:2') == 'reached'
    unreadable = flow(receiving(omit=('orgBlocklist',)), 1)
    assert unreadable.status('server:2') == 'maybe' and codes(unreadable, 'push:1:2') == ['unreadable']


# Health

def test_broken_links_stop_the_event_only_with_current_health(app):
    g = chain({'test': 'unreachable'}, {})
    assert codes(flow(g, 1), 'push:1:2') == ['link_broken']
    assert flow(g, 1, health=False).status('server:3') == 'reached'
    untested = flow(chain({'test': 'untested'}), 1)
    assert untested.status('server:2') == 'maybe' and codes(untested, 'push:1:2') == ['link_untested']


def test_a_server_without_prio_worker_pushes_nothing_but_can_be_pulled_from(app):
    g = build(server(1, links=[to(1, 2, push=True)], issues=[issue('workers_dead', 'critical', 'prio')]),
              server(2, hostOrg=org(2)), server(3, hostOrg=org(3), links=[to(3, 1, pull=True)]))
    result = flow(g, 1)
    assert codes(result, 'push:1:2') == ['wont_forward'] and result.status('server:3') == 'reached'
    assert flow(g, 1, health=False).status('server:2') == 'reached'


# Paths

def test_beyond_an_external_server_the_flow_is_only_possible(app):
    g = build(server(1, links=[link(9, 'https://partner.test', push=True, remoteOrg=org(9), remoteUuid=PARTNER)]),
              server(2, hostOrg=org(2), links=[link(9, 'https://partner.test', pull=True, localOrg=org(2),
                                                     remoteOrg=org(9), remoteUuid=PARTNER)]))
    result = flow(g, 1)
    assert result.status(f'uuid:{PARTNER}') == 'reached'
    assert 'external' in codes(result, 'push:1:9', 'note')
    assert result.status('server:2') == 'maybe' and codes(result, 'pull:2:9') == ['through_external']


def test_a_server_keeps_the_copy_that_lands_first(app):
    # 1 → 2 over an internal link keeps "connected communities"; 2 pushes it to 3 as "community only" at once.
    # 3 would get "connected communities" through its internal pull from 1, but that copy lands later: refused
    g = build(server(1, links=[link(2, url(2), push=True, internal=True, localOrg=org(1), remoteOrg=org(1),
                                    remoteUuid=instance(2))]),
              server(2, hostOrg=org(1), links=[to(2, 3, push=True)]),
              server(3, hostOrg=org(3), links=[
                  link(1, url(1), pull=True, internal=True, localOrg=org(3), remoteOrg=org(1),
                       remoteUuid=instance(1), user={'sync_internal': True}),
                  to(3, 4, push=True)]),
              server(4, hostOrg=org(4)))
    result = flow(g, 1, 2)
    assert copiesOf(result, 3) == [(1, True)]
    assert 'already_there' in codes(result, 'pull:3:1', 'note')
    assert result.status('server:4') == 'unreached' and codes(result, 'push:3:4') == ['distribution']


def test_nothing_overwrites_the_original(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, hostOrg=org(2), links=[to(2, 1, push=True)]))
    result = flow(g, 1)
    assert copiesOf(result, 1) == [(3, True)]
    assert result.mechanisms['push:2:1'].to_dict()['reasons'][0]['code'] == 'origin'


def test_servers_reached_in_other_fleets_are_counted_off_the_map(app):
    g = build(server(1, links=[to(1, 2, push=True)]), server(2, fleet=2, hostOrg=org(2), links=[to(2, 3, push=True)]),
              server(3, fleet=2, hostOrg=org(3)))
    data = flow(g, 1).to_dict(g.onMap())
    assert set(data['nodes']) == {'server:1', 'server:2'}
    assert data['off_map'] == [{'fleet_id': 2, 'name': 'Fleet 2', 'reached': 1, 'maybe': 0}]
    assert data['edges']['server:1>server:2']['result'] == 'carries'


def test_peers_known_by_a_sync_user_maybe_receive(app):
    seven = org(7, 'Seven')
    g = build(server(1, users=[syncUser(10, 'x@seven.test', seven)]))
    result = flow(g, 1)
    assert result.status(f"org:{seven['uuid']}") == 'maybe'
    assert flow(g, 1, 0).status(f"org:{seven['uuid']}") == 'unreached'


def test_a_bad_query_is_refused(app):
    from application.topology.flow import FlowError
    g = build(server(1))
    with pytest.raises(FlowError):
        flow(g, 1, 4)
    with pytest.raises(FlowError):
        flow(g, 1, 4, sharingGroup=SG)
    with pytest.raises(FlowError):
        flow(g, 9)
