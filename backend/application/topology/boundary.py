"""What crosses the edge of what the viewer manages.

Inside: the viewer's servers (the selected fleet's and their other fleets'). Outside: servers they don't manage and
organisations that reach a server through a sync user. Every mechanism with one end on each side is a *crossing*; its
exposure says what it lets out (distributions, sharing groups, filters) or in (filters, how it is stored, whether it
travels on), from the configuration alone, with the rules the flow engine applies. No event is traced."""

from typing import Dict, List, Optional, Set

from application.topology.flow import groupHasRemoteOrg, groupListsLink, keptOnPull, pushesLowDistributions
from application.topology.graph import EXTERNAL, SERVER_KINDS, SYNC_ORG, Graph, Link, Mechanism, Node, Rules, \
    ServerConfig, SharingGroup

INSIDE = frozenset(SERVER_KINDS)
OUTSIDE = frozenset((EXTERNAL, SYNC_ORG))

YES, NO, MAYBE, OWN = 'yes', 'no', 'maybe', 'own'
OPEN, FILTERED, UNCLEAR = 'open', 'filtered', 'unclear'

TIMING = {('push', 'out'): 'on_publish', ('pull', 'in'): 'our_pull', ('sync_user', 'out'): 'their_pull',
          ('sync_user', 'in'): 'their_push'}


def note(code: str, message: str) -> dict:
    return {'code': code, 'message': message}


def direction(graph: Graph, mechanism: Mechanism) -> Optional[str]:
    """`out` when data leaves what the viewer manages through this mechanism, `in` when it enters, else None"""
    source, target = graph.nodes[mechanism.source].kind, graph.nodes[mechanism.target].kind
    if source in INSIDE and target in OUTSIDE:
        return 'out'
    if source in OUTSIDE and target in INSIDE:
        return 'in'
    return None


# Filters

def filterOf(rules: Rules, by: Optional[str], link: Optional[Link] = None, remoteIndex: bool = False) -> dict:
    """How much of what the distribution allows a rule set lets through. `remoteIndex`: the push rules a server applies
    to what it lists for a sync user tied to that link (L3), where organisations listed by UUID never match"""
    notes = []
    blocksAll = False
    unresolved = rules.tagsOr.unresolved + rules.tagsNot.unresolved + rules.orgsOr.unresolved \
        + rules.orgsNot.unresolved
    narrows = bool(rules.tagsOr or rules.tagsNot)
    if remoteIndex:
        orgsOr, orgsNot = rules.orgsOr, rules.orgsNot
        if orgsOr:
            narrows = True
            if orgsOr.uuids and not orgsOr.idUuids and not orgsOr.unresolved:
                blocksAll = True
                notes.append(note('lists_nothing', 'Its organisation rule names organisations by UUID: MISP\'s event '
                                                   'index compares them with organisation IDs, so nothing is listed'))
            elif orgsOr.uuids:
                notes.append(note('uuid_ignored', 'Organisations its rule names by UUID are ignored by MISP\'s event '
                                                  'index'))
        if orgsNot:
            narrows = narrows or bool(orgsNot.idUuids or orgsNot.unresolved)
            if orgsNot.uuids:
                notes.append(note('uuid_ignored', 'Organisations its rule excludes by UUID are not excluded: MISP\'s '
                                                  'event index compares them with organisation IDs'))
    else:
        narrows = narrows or bool(rules.orgsOr or rules.orgsNot)
    state = FILTERED if narrows else OPEN
    if rules.urlParams:
        state = UNCLEAR
        notes.append(note('url_params', f'Extra filters sent with each pull: {rules.urlParams}'))
    if unresolved:
        state = UNCLEAR
        notes.append(note('unresolved', f'Cannot resolve {", ".join(unresolved)}'))
    if rules.typeFilters:
        notes.append(note('type_filters', 'Some attribute or object types are left out (events still go)'))
    return {
        'state': state,
        'by': by,
        'link': {'id': link.id, 'name': link.name} if link is not None else None,
        'rules': rules.to_dict(),
        'blocks_all': blocksAll,
        'notes': notes,
    }


NO_FILTER = {'state': OPEN, 'by': None, 'link': None, 'rules': None, 'blocks_all': False, 'notes': []}


# Sharing groups

def groupRef(group: SharingGroup) -> dict:
    return {'uuid': group.uuid, 'name': group.name, 'roaming': group.roaming}


def groupsCrossing(config: Optional[ServerConfig], decide) -> dict:
    """The sharing groups `config` holds whose events cross: `decide(group)` says True, False or None (unknown)"""
    groups = config.sharingGroups if config is not None else None
    if groups is None:
        return {'held': None, 'cross': [], 'maybe': []}
    cross, maybe = [], []
    for group in sorted(groups.values(), key=lambda group: (group.name.lower(), group.uuid)):
        verdict = decide(group)
        if verdict is True:
            cross.append(groupRef(group))
        elif verdict is None:
            maybe.append(groupRef(group))
    return {'held': len(groups), 'cross': cross, 'maybe': maybe}


# Exposures

def pushOut(border: Node, peer: Node, mechanism: Mechanism) -> dict:
    """The border pushes to the peer (P2, P4–P6, P8, P9)"""
    link, config = mechanism.link, border.config
    low = pushesLowDistributions(config, link)
    notes = []
    if link.internal and not low:
        why = 'its host organisation is unknown' if config is None or config.hostOrgId is None else \
            f'the remote organisation is not the host organisation of {border.label}'
        notes.append(note('internal_other_org', f'The link is internal, but {why}: "Your organisation only" and '
                                                f'"This community only" events stay'))
    if link.unpublishEvent:
        notes.append(note('unpublished_on_arrival', f'Sent unpublished: {peer.label} does not forward them'))

    def decide(group: SharingGroup) -> Optional[bool]:
        return groupHasRemoteOrg(group, link) if groupListsLink(group, link) else False

    return {
        'distributions': {'0': YES if low else NO, '1': YES if low else NO, '2': YES, '3': YES},
        'arrives_as': {} if link.internal else {'2': 1},
        'sharing_groups': groupsCrossing(config, decide),
        'own_org': None,
        'own_org_is_host': False,
        'published': not link.unpublishEvent,
        'filter': filterOf(link.pushRules, 'push_rules', link),
        'notes': notes,
    }


def tiedLink(config: Optional[ServerConfig], mechanism: Mechanism) -> Optional[Link]:
    user = mechanism.user
    if config is None or user is None or not user.serverId:
        return None
    return config.linksById.get(user.serverId)


def syncUserOut(border: Node, peer: Node, mechanism: Mechanism) -> dict:
    """The peer pulls from the border as one of its sync users (L2, L3)"""
    config, user = border.config, mechanism.user
    hostOrg = config.hostOrg if config is not None else None
    ownIsHost = bool(user.org.uuid and hostOrg is not None and hostOrg.uuid == user.org.uuid)
    tied = tiedLink(config, mechanism)
    notes = [note('downgraded_there', f'{peer.label} stores "Connected communities" as "This community only" and '
                                      f'"This community only" as "Your organisation only", unless its own link is '
                                      f'internal')]
    if ownIsHost:
        notes.insert(0, note('host_org_user', f'The sync user belongs to {hostOrg.name or "the host organisation"}, '
                                              f'the host organisation of {border.label}: it sees that organisation\'s '
                                              f'"Your organisation only" events'))
    if tied is not None and tied.pushRules:
        crossing = filterOf(tied.pushRules, 'tied_link', tied, remoteIndex=True)
    else:
        crossing = dict(NO_FILTER, link={'id': tied.id, 'name': tied.name} if tied is not None else None,
                        by='tied_link' if tied is not None else None)
    return {
        'distributions': {'0': OWN if user.org.uuid or user.org.name else MAYBE, '1': YES, '2': YES, '3': YES},
        'arrives_as': {'1': 0, '2': 1},
        'sharing_groups': groupsCrossing(config, lambda group: group.authorises(user.org)),
        'own_org': user.org.to_dict(),
        'own_org_is_host': ownIsHost,
        'published': True,
        'filter': crossing,
        'notes': notes,
    }


def pullIn(border: Node, peer: Node, mechanism: Mechanism) -> dict:
    """The border pulls from the peer (L4, L5, then R2, R3 on the border)"""
    link = mechanism.link
    kept = keptOnPull(border.config, link)
    notes = []
    if kept is None:
        notes.append(note('downgrade_unknown', 'Whether the remote user may sync internally is unknown'))
    return {
        'stored_downgrade': NO if kept is True else MAYBE if kept is None else YES,
        'publishes': True,
        'creates_groups': True,
        'owner': link.org.to_dict(),
        'filter': filterOf(link.pullRules, 'pull_rules', link),
        'notes': notes,
    }


def syncUserIn(border: Node, peer: Node, mechanism: Mechanism) -> dict:
    """The peer pushes to the border as one of its sync users (R5–R7)"""
    user = mechanism.user
    publishes = user.permission('perm_publish')
    notes = []
    if publishes is False:
        notes.append(note('not_published', f'The sync user may not publish: what {peer.label} pushes is stored '
                                           f'unpublished and goes no further'))
    return {
        'stored_downgrade': NO,
        'publishes': publishes,
        'creates_groups': user.permission('perm_sharing_group'),
        'owner': user.org.to_dict(),
        'filter': dict(NO_FILTER),
        'notes': notes,
    }


EXPOSURES = {('push', 'out'): pushOut, ('sync_user', 'out'): syncUserOut, ('pull', 'in'): pullIn,
             ('sync_user', 'in'): syncUserIn}


def crossingDict(graph: Graph, mechanism: Mechanism, way: str) -> dict:
    border = graph.nodes[mechanism.source if way == 'out' else mechanism.target]
    peer = graph.nodes[mechanism.target if way == 'out' else mechanism.source]
    link, user = mechanism.link, mechanism.user
    data = {
        'mechanism': mechanism.id,
        'edge': graph.edgeOf(mechanism).id,
        'kind': mechanism.kind,
        'direction': way,
        'inside': border.key,
        'outside': peer.key,
        'events': mechanism.events,
        'also': list(mechanism.also),
        'disabled': bool(link is not None and link.disabled),
        'inferred': mechanism.inferred,
        'level': mechanism.level,
        'timing': TIMING.get((mechanism.kind, way)),
        'link': {'id': link.id, 'name': link.name, 'vid': f'{border.serverId}-{link.id}'} if link is not None else None,
        'user': {'id': user.id, 'email': user.email, 'org': user.org.to_dict()} if user is not None else None,
        'activity': mechanism.activity,
    }
    exposure = EXPOSURES.get((mechanism.kind, way))
    if exposure is not None:
        data.update(exposure(border, peer, mechanism))
    else:
        # A link owned by the peer: not ours to describe (a managed peer is inside, so this is not reached today)
        data.update({'filter': dict(NO_FILTER), 'notes': []})
    return data


def guardsOf(node: Node) -> dict:
    """What the border refuses whoever sends it: organisations on its blocklist, events carrying blocked tags"""
    config = node.config
    blocklist = config.orgBlocklist if config is not None else None
    return {
        'org_blocklist': len(blocklist) if blocklist is not None else None,
        'org_blocklist_enabled': bool(config.orgBlocklistEnabled) if config is not None else True,
        'block_tags': sorted(config.blockTags) if config is not None and config.blockTags is not None else None,
    }


def boundary(graph: Graph, shown: Optional[Set[str]] = None) -> dict:
    """Every crossing on the map, the guards of the servers they cross at, and the crossings of other-fleet servers
    on the map whose peers are not on it"""
    shown = graph.onMap() if shown is None else shown
    crossings: List[dict] = []
    borders: Dict[str, dict] = {}
    offMap: Dict[str, dict] = {}
    for mechanism in graph.mechanisms.values():
        way = direction(graph, mechanism)
        if way is None:
            continue
        inside = mechanism.source if way == 'out' else mechanism.target
        outside = mechanism.target if way == 'out' else mechanism.source
        if inside not in shown:
            continue
        if outside in shown:
            crossings.append(crossingDict(graph, mechanism, way))
            border = borders.setdefault(inside, dict(guardsOf(graph.nodes[inside]), sync_users=set()))
            if mechanism.user is not None:
                border['sync_users'].add(mechanism.user.id)
        elif graph.nodes[inside].kind != 'managed' and mechanism.events and not (
                mechanism.link is not None and mechanism.link.disabled):
            node = graph.nodes[inside]
            entry = offMap.setdefault(inside, {'node': inside, 'label': node.label, 'fleet_id': node.fleetId,
                                               'fleet_name': graph.fleets.get(node.fleetId, ''), 'out': 0, 'in': 0,
                                               'peers': set()})
            entry[way] += 1
            entry['peers'].add(outside)

    def label(key: str) -> str:
        return graph.nodes[key].label.lower()

    # Per peer, then per border: what leaves before what enters
    crossings.sort(key=lambda c: (label(c['outside']), c['outside'], label(c['inside']), c['inside'],
                                  c['direction'] != 'out', c['kind'], c['mechanism']))
    for border in borders.values():
        border['sync_users'] = len(border['sync_users'])
    return {
        'fleet_id': graph.selectedFleetId,
        'crossings': crossings,
        'borders': borders,
        'off_map': [dict(entry, peers=len(entry['peers']))
                    for key, entry in sorted(offMap.items(), key=lambda item: (label(item[0]), item[0]))],
    }
