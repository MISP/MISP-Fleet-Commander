"""Where an event published on a managed server ends up, following MISP's sync rules hop by hop.

The event starts on its source server, published. Each copy it leaves somewhere is a `Copy` (distribution, sharing
group, published, owner organisation) and every mechanism leaving that server is tried with it:
- a push of the server (pushed on publish, so the hop is immediate);
- a pull of another server from it (the hop waits for that server's next pull);
- an inferred sync user (a peer pushing to us or pulling from us).

A hop `carries` the event, `stops` it (with the reasons), or `maybe` carries it: something it depends on can't be
known from here (a filter we can't evaluate, an untested link, a server we don't manage…). A copy that arrives
published is forwarded again by its new server, like MISP does. MISP keeps the first copy of an event version a server
receives and refuses later ones (not newer): the run follows the copies in the order they would land.

Two modes: current health (default: broken links and servers that won't forward stop the event) and configuration only
(what the configuration allows when everything works)."""

import heapq
import itertools
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from application.models.flowConfig import normaliseUrl
from application.topology.graph import EXTERNAL, SERVER_KINDS, Graph, Link, Mechanism, Node, Org, Rules, \
    ServerConfig, SharingGroup, SyncUser, tagKey

DISTRIBUTIONS = {0: 'Your organisation only', 1: 'This community only', 2: 'Connected communities',
                 3: 'All communities', 4: 'Sharing group'}

CARRIES, MAYBE, STOPS = 'carries', 'maybe', 'stops'
RESULT_RANK = {CARRIES: 0, MAYBE: 1, STOPS: 2}
SITE_ADMIN_ROLES = {'admin', 'site admin'}


class FlowError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class Copy(NamedTuple):
    distribution: int
    sharingGroup: Optional[str]
    published: bool
    owner: Optional[str]      # UUID of the organisation owning this copy (`Event.org_id`)
    certain: bool
    # The sharing group's definition on the server holding this copy: its own, or the one it captured on arrival
    group: Optional[SharingGroup] = None

    def dominates(self, other: 'Copy') -> bool:
        """Everything `other` can still reach, this copy reaches too"""
        return self.owner == other.owner and self.sharingGroup == other.sharingGroup and self.group == other.group \
            and (self.published or not other.published) and self.distribution >= other.distribution \
            and (self.certain or not other.certain)


@dataclass
class EventQuery:
    source: str
    org: Org
    distribution: int
    sharingGroup: Optional[str] = None
    tags: Tuple[str, ...] = ()
    health: bool = True

    def __post_init__(self):
        self.tags = tuple(str(tag).strip() for tag in self.tags if str(tag).strip())
        self.tagKeys = frozenset(tagKey(tag) for tag in self.tags)
        self.tagNames = frozenset(self.tags)

    def to_dict(self) -> dict:
        return {'source': self.source, 'org': self.org.to_dict(), 'distribution': self.distribution,
                'sharing_group': self.sharingGroup, 'tags': list(self.tags),
                'mode': 'health' if self.health else 'config'}


class Check:
    """What one hop found: reasons that stop it, make it uncertain, or are only worth knowing"""
    __slots__ = ('stops', 'maybes', 'notes')

    def __init__(self):
        self.stops, self.maybes, self.notes = [], [], []

    def stop(self, code: str, message: str):
        self.stops.append((code, message))

    def maybe(self, code: str, message: str):
        self.maybes.append((code, message))

    def note(self, code: str, message: str):
        self.notes.append((code, message))


class Outcome(NamedTuple):
    result: str
    reasons: List[dict]
    copies: List[Copy]


def reasonsOf(check: Check) -> List[dict]:
    return [{'level': level, 'code': code, 'message': message}
            for level, listed in (('stop', check.stops), ('maybe', check.maybes), ('note', check.notes))
            for code, message in listed]


def finish(check: Check, copies: List[Copy]) -> Outcome:
    """`certain` of the copies says whether *this hop* surely delivers them (the run combines it with the certainty of
    the copy it started from). The hop's uncertain reasons apply to all of them"""
    if check.stops or not copies:
        return Outcome(STOPS, reasonsOf(check), [])
    if check.maybes:
        copies = [copy._replace(certain=False) for copy in copies]
    return Outcome(CARRIES if any(copy.certain for copy in copies) else MAYBE, reasonsOf(check), copies)


def quoted(values: Iterable[str]) -> str:
    return ', '.join(f'"{value}"' for value in values)


def orgLabel(graph: Graph, org: Org) -> str:
    return org.name or graph.orgName(org.uuid) or org.uuid or 'an unknown organisation'


# MISP's rules about a link, shared with the boundary (`boundary.py`)

def pushesLowDistributions(config: Optional[ServerConfig], link: Link) -> bool:
    """P5: "Your organisation only" and "This community only" events are pushed only over an internal link whose remote
    organisation is the host organisation"""
    hostOrgId = config.hostOrgId if config is not None else None
    return link.internal and hostOrgId is not None and hostOrgId == link.remoteOrgId


def groupListsLink(group: SharingGroup, link: Link) -> bool:
    """P6, the server part: a roaming group, an internal link, or a link the group lists"""
    return group.roaming or link.internal or link.id in group.servers


def groupHasRemoteOrg(group: SharingGroup, link: Link) -> Optional[bool]:
    """P6, the organisation part (required even with `all_orgs`); None when the remote organisation is unknown"""
    return None if link.remoteOrg.uuid is None else link.remoteOrg.uuid in group.members


def keptOnPull(config: Optional[ServerConfig], link: Link) -> Optional[bool]:
    """L5: a pulled event keeps "This community only" / "Connected communities" only over an internal link of the host
    organisation, with a remote user allowed to sync internally. None when that permission is unknown"""
    hostOrgId = config.hostOrgId if config is not None else None
    if hostOrgId is None or not link.internal or hostOrgId != link.orgId:
        return False
    return link.remoteUser.syncInternal


# Checks shared by the hops

def healthCheck(check: Check, mechanism: Mechanism) -> None:
    if mechanism.level == 'broken':
        messages = [reason['message'] for reason in mechanism.reasons if reason['level'] == 'broken']
        check.stop('link_broken', '; '.join(messages) or 'The link is broken')
    elif mechanism.level == 'unknown' and not mechanism.inferred:
        messages = [reason['message'] for reason in mechanism.reasons if reason['level'] == 'unknown']
        check.maybe('link_untested', '; '.join(messages) or 'The link has not been tested')


def pushRules(check: Check, graph: Graph, rules: Rules, query: EventQuery, who: str, remoteIndex: bool = False):
    """A push rule (P4), or the push rule a remote applies to what it lists for a puller (L3, `remoteIndex`: there
    organisations listed by UUID never match)"""
    if rules.tagsOr and not rules.tagsOr.names & query.tagKeys:
        if rules.tagsOr.unresolved:
            check.maybe('rule_unresolved', f'{who} only events tagged {quoted(rules.tagsOr.display)} '
                                           f'(cannot resolve {", ".join(rules.tagsOr.unresolved)})')
        else:
            check.stop('rule_tags', f'{who} only events tagged {quoted(rules.tagsOr.display)}')
    if rules.tagsNot:
        matched = sorted(name for name in rules.tagsNot.display if tagKey(name) in query.tagKeys)
        if matched:
            check.stop('rule_tags_not', f'{who} no events tagged {quoted(matched)}')
        elif rules.tagsNot.unresolved and query.tagKeys:
            check.maybe('rule_unresolved', f'{who} no events tagged {quoted(rules.tagsNot.display)} '
                                           f'(cannot resolve {", ".join(rules.tagsNot.unresolved)})')
    creator = orgLabel(graph, query.org)
    orgsOr, orgsNot = rules.orgsOr, rules.orgsNot
    if orgsOr:
        listed = orgsOr.idUuids if remoteIndex else orgsOr.uuids | orgsOr.idUuids
        if query.org.uuid is None or query.org.uuid not in listed:
            names = ', '.join(org.get('name') or org.get('uuid') or '?' for org in orgsOr.display)
            if orgsOr.unresolved:
                check.maybe('rule_unresolved', f'{who} only events created by {names} '
                                               f'(cannot resolve {", ".join(orgsOr.unresolved)})')
            elif remoteIndex and orgsOr.uuids and not orgsOr.idUuids:
                check.stop('rule_orgs', f'{who} only events created by {names}, listed by UUID: MISP\'s event index '
                                        f'compares them with organisation IDs, so nothing matches')
            else:
                check.stop('rule_orgs', f'{who} only events created by {names}, not by {creator}')
    if orgsNot:
        listed = orgsNot.idUuids if remoteIndex else orgsNot.uuids | orgsNot.idUuids
        if query.org.uuid is not None and query.org.uuid in listed:
            check.stop('rule_orgs_not', f'{who} no events created by {creator}')
        elif orgsNot.unresolved:
            check.maybe('rule_unresolved', f'{who} no events created by some organisations '
                                           f'(cannot resolve {", ".join(orgsNot.unresolved)})')


def pullRules(check: Check, graph: Graph, link: Link, query: EventQuery, who: str) -> None:
    """The puller's own rules (L4), sent to the remote as index filters: tags and organisations by name or UUID"""
    rules = link.pullRules
    if rules.tagsOr and not rules.tagsOr.names & query.tagKeys:
        if rules.tagsOr.unresolved:
            check.maybe('rule_unresolved', f'{who} only events tagged {quoted(rules.tagsOr.display)} '
                                           f'(tag IDs of the remote: {", ".join(rules.tagsOr.unresolved)})')
        else:
            check.stop('rule_tags', f'{who} only events tagged {quoted(rules.tagsOr.display)}')
    if rules.tagsNot:
        matched = sorted(name for name in rules.tagsNot.display if tagKey(name) in query.tagKeys)
        if matched:
            check.stop('rule_tags_not', f'{who} no events tagged {quoted(matched)}')
        elif rules.tagsNot.unresolved and query.tagKeys:
            check.maybe('rule_unresolved', f'{who} no events tagged {quoted(rules.tagsNot.display)} '
                                           f'(tag IDs of the remote: {", ".join(rules.tagsNot.unresolved)})')
    creator = orgLabel(graph, query.org)
    creatorOrg = Org(query.org.uuid, query.org.name or graph.orgName(query.org.uuid))
    if rules.orgsOr and not rules.orgsOr.matches(creatorOrg):
        names = ', '.join(org.get('name') or org.get('uuid') or '?' for org in rules.orgsOr.display)
        if rules.orgsOr.unresolved:
            check.maybe('rule_unresolved', f'{who} only events created by {names} '
                                           f'(organisation IDs of the remote: {", ".join(rules.orgsOr.unresolved)})')
        else:
            check.stop('rule_orgs', f'{who} only events created by {names}, not by {creator}')
    if rules.orgsNot:
        if rules.orgsNot.matches(creatorOrg):
            check.stop('rule_orgs_not', f'{who} no events created by {creator}')
        elif rules.orgsNot.unresolved:
            check.maybe('rule_unresolved', f'{who} no events created by some organisations '
                                           f'(organisation IDs of the remote: {", ".join(rules.orgsNot.unresolved)})')
    if rules.urlParams:
        check.maybe('url_params', f'{who} with extra filters ({rules.urlParams})')
    if rules.typeFilters:
        check.note('type_filters', f'{link.name or "The link"} leaves out some attribute or object types')


def groupFor(check: Check, node: Node, copy: Copy) -> Optional[SharingGroup]:
    """The sharing group of the copy as `node` holds it: its own definition, else the one the copy brought along
    (MISP captures it on arrival)"""
    groups = node.config.sharingGroups if node.config is not None else None
    if groups is not None and copy.sharingGroup in groups:
        return groups[copy.sharingGroup]
    if copy.group is not None:
        return copy.group
    if groups is None:
        check.maybe('unreadable', f'The sharing groups of {node.label} could not be read')
        return None
    check.maybe('sg_missing', f'{node.label} does not list the sharing group')
    return None


def announcedUrl(node: Node) -> str:
    """The URL a server gives for itself in the sharing groups it sends"""
    config = node.config
    if config is not None and (config.externalBaseUrl or config.baseUrl):
        return config.externalBaseUrl or config.baseUrl
    return normaliseUrl(node.url)


def captured(group: SharingGroup, sender: Node, target: Node) -> SharingGroup:
    """`target`'s copy of a sharing group `sender` sends along with an event (R7): the same organisations and roaming;
    the server list matched by URL. `sender`'s own entry carries its URL; the URL of `target` becomes its own ("this
    instance") entry; a URL `target` has no link to is dropped"""
    if target.config is None:
        return group
    own = {url for url in (target.config.baseUrl, target.config.externalBaseUrl, normaliseUrl(target.url)) if url}
    byUrl = {}
    for link in target.config.links:
        byUrl.setdefault(normaliseUrl(link.url), link.id)
    rows = [(announcedUrl(sender), group.localAllOrgs)] if group.local else []
    for linkId, allOrgs in group.servers.items():
        link = sender.config.linksById.get(linkId) if sender.config is not None else None
        if link is not None:
            rows.append((normaliseUrl(link.url), allOrgs))
    servers, local, localAllOrgs = {}, False, False
    for url, allOrgs in rows:
        if url in own:
            local, localAllOrgs = True, localAllOrgs or allOrgs
        elif url in byUrl:
            servers[byUrl[url]] = servers.get(byUrl[url], False) or allOrgs
    return SharingGroup(uuid=group.uuid, name=group.name, roaming=group.roaming, members=set(group.members),
                        servers=servers, localAllOrgs=localAllOrgs, creator=group.creator, local=local)


def visibility(check: Check, graph: Graph, source: Node, copy: Copy, userOrg: Org, siteAdmin: bool,
               puller: str) -> None:
    """Whether the copy on `source` is listed for a user of `userOrg` (L2)"""
    if siteAdmin:
        return
    if copy.owner is not None and userOrg.uuid == copy.owner:
        return  # A user sees every event its organisation owns
    distribution = copy.distribution
    if 1 <= distribution <= 3:
        return
    who = f'{puller} pulls as a user of {orgLabel(graph, userOrg)}' if userOrg.uuid or userOrg.name else \
        f'The organisation {puller} pulls as is unknown'
    if distribution == 4:
        if source.config is None:
            return  # Already uncertain: not managed here
        group = groupFor(check, source, copy)
        if group is None:
            return
        authorised = group.authorises(userOrg)
        if authorised is None:
            check.maybe('remote_user_unknown', f'{who}: whether it sees "{group.name}" on {source.label} is unknown')
        elif not authorised:
            check.stop('sg_not_visible', f'{who}, which is not in "{group.name}" on {source.label}')
        return
    owner = graph.orgName(copy.owner) or 'another organisation'
    if userOrg.uuid is None or copy.owner is None:
        check.maybe('owner_unknown', f'"{DISTRIBUTIONS[0]}" on {source.label}: who owns it or who pulls is unknown')
    else:
        check.stop('not_visible', f'"{DISTRIBUTIONS[0]}" on {source.label} (owned by {owner}): {who}')


def receive(check: Check, graph: Graph, target: Node, copies: List[Copy], query: EventQuery, via: str,
            userOrg: Org = Org(None), user: Optional[SyncUser] = None, sender: Optional[Node] = None) -> List[Copy]:
    """What `target` stores (R1–R3, R6, R7). `via` is `push` (stored by the sync user `user`, of `userOrg`) or `pull`
    (stored by the admin running the pull). A copy in a sharing group arrives with the definition `sender` holds; the
    stored copy holds `target`'s own, or the one it captures"""
    config = target.config
    if config is None:
        if target.kind == EXTERNAL:
            check.note('external', f'{target.label} is not managed here: its own blocklists are unknown')
        return copies
    creator = orgLabel(graph, query.org)
    if config.orgBlocklist is None:
        check.maybe('unreadable', f'The organisation blocklist of {target.label} could not be read')
    elif config.orgBlocklistEnabled and query.org.uuid is not None and query.org.uuid in config.orgBlocklist:
        check.stop('org_blocked', f'{target.label} refuses the events of {creator} (organisation blocklist)')
    if config.blockTags is None:
        check.maybe('unreadable', f'The event block rule of {target.label} could not be read')
    else:
        blocked = sorted(config.blockTags & query.tagNames)
        if blocked:
            check.stop('tag_blocked', f'{target.label} refuses events tagged {quoted(blocked)} (event block rule)')

    variants = []
    for copy in copies:
        sentGroup = copy.group
        if copy.distribution == 4 and via == 'pull':
            # The admin running the pull captures any sharing group
            groups = config.sharingGroups or {}
            if copy.sharingGroup in groups:
                copy = copy._replace(group=groups[copy.sharingGroup])
            elif sentGroup is not None and sender is not None:
                copy = copy._replace(group=captured(sentGroup, sender, target))
        if copy.distribution == 4 and via == 'push':
            groups = config.sharingGroups
            if groups is None:
                check.maybe('unreadable', f'The sharing groups of {target.label} could not be read')
            elif copy.sharingGroup in groups:
                group = groups[copy.sharingGroup]
                copy = copy._replace(group=group)
                authorised = group.authorises(userOrg)
                if authorised is None:
                    check.maybe('remote_user_unknown',
                                f'Whether the sync user on {target.label} may use "{group.name}" is unknown')
                elif not authorised:
                    check.stop('sg_not_authorised', f'The sync user on {target.label} ({orgLabel(graph, userOrg)}) is '
                                                    f'not in its copy of "{group.name}": {target.label} refuses it')
            else:
                name = sentGroup.name if sentGroup is not None else 'the sharing group'
                mayCreate = user.permission('perm_sharing_group') if user is not None else None
                member = (userOrg.uuid in sentGroup.members) if sentGroup is not None and userOrg.uuid else None
                if mayCreate is False or member is False:
                    check.note('sg_not_captured', f'{target.label} cannot create "{name}" for its sync user: the '
                                                  f'event is stored as "{DISTRIBUTIONS[0]}"')
                    copy = copy._replace(distribution=0, sharingGroup=None, group=None)
                else:
                    if sentGroup is not None and sender is not None:
                        copy = copy._replace(group=captured(sentGroup, sender, target))
                    if mayCreate is None or member is None:
                        check.note('sg_capture_unknown', f'{target.label} does not have "{name}" yet: it is created if '
                                                         f'the sync user may, else the event is stored as '
                                                         f'"{DISTRIBUTIONS[0]}"')
                        variants.append(copy._replace(distribution=0, sharingGroup=None, group=None))
                        copy = copy._replace(certain=False)
        variants.append(copy)
    if via == 'push' and user is not None and user.permission('perm_publish') is False:
        check.note('not_published', f'The sync user on {target.label} may not publish: the event is stored '
                                    f'unpublished and goes no further')
        variants = [copy._replace(published=False) for copy in variants]
    return variants


def localUser(node: Node, email: str) -> Optional[SyncUser]:
    if node.config is None or not email:
        return None
    return node.config.usersByEmail.get(email.lower())


# Hops

def pushHop(graph: Graph, mechanism: Mechanism, copy: Copy, query: EventQuery) -> Outcome:
    """`source` pushes to `target` through its link (P1–P9, then R1–R7 on the target)"""
    check = Check()
    source, target, link = graph.nodes[mechanism.source], graph.nodes[mechanism.target], mechanism.link
    config = source.config
    name = link.name or target.label
    if not copy.published:
        check.stop('unpublished', f'Not published on {source.label}: only published events are pushed')
    if query.health:
        healthCheck(check, mechanism)
        if source.wontForward == 'stopped':
            check.stop('wont_forward', f'{source.label} has no running prio worker: publishing pushes nothing')
        elif source.wontForward == 'delayed':
            check.note('delayed', f'The prio queue of {source.label} is backlogged: the push is delayed')
    distribution = copy.distribution
    if distribution < 2:
        if not pushesLowDistributions(config, link):
            detail = '' if not link.internal else \
                f' (the link is internal, but the remote organisation is not the host organisation of {source.label})'
            check.stop('distribution', f'"{DISTRIBUTIONS[distribution]}" events are not pushed to {name}{detail}')
    pushRules(check, graph, link.pushRules, query, f'{name} pushes')
    group = None
    if distribution == 4:
        group = groupFor(check, source, copy)
        if group is not None:
            if not groupListsLink(group, link):
                check.stop('sg_server', f'{name} is not in the server list of "{group.name}"')
            member = groupHasRemoteOrg(group, link)
            if member is None:
                check.maybe('remote_org_unknown', f'The remote organisation of {name} is unknown')
            elif not member:
                check.stop('sg_org', f'The remote organisation of {name} ({orgLabel(graph, link.remoteOrg)}) is not in '
                                     f'"{group.name}"')
    if link.pushRules.typeFilters:
        check.note('type_filters', f'{name} leaves out some attribute or object types')
    if check.stops:
        return finish(check, [])
    published = True
    if link.unpublishEvent:
        published = False
        check.note('unpublished_on_arrival', f'{name} sends events unpublished: {target.label} does not forward them')
    if distribution == 2 and not link.internal:
        distribution = 1
        check.note('downgraded', f'Sent as "{DISTRIBUTIONS[1]}"')
    userOrg = link.remoteUser.org
    user = localUser(target, link.remoteUser.email)
    if user is not None and user.org.uuid:
        userOrg = user.org
    arriving = Copy(distribution, copy.sharingGroup if distribution == 4 else None, published, userOrg.uuid, True,
                    group if distribution == 4 else None)
    return finish(check, receive(check, graph, target, [arriving], query, 'push', userOrg, user, source))


def remoteFilter(check: Check, graph: Graph, source: Node, email: str, query: EventQuery, puller: str) -> None:
    """A managed source filters what it lists for the user `email` with the push rules of the link that user is tied
    to (L3)"""
    if source.config is None:
        return
    if source.config.syncUsers is None:
        check.maybe('unreadable', f'The sync users of {source.label} could not be read: its filters for {puller} are '
                                  f'unknown')
        return
    user = localUser(source, email)
    if user is None or user.serverId is None:
        return
    entry = source.config.linksById.get(user.serverId)
    if entry is not None and entry.pushRules:
        pushRules(check, graph, entry.pushRules, query,
                  f'{source.label} lists for {puller} (push rules of its link "{entry.name or entry.id}")',
                  remoteIndex=True)


def downgradedOnPull(check: Check, target: Node, link: Link, copy: Copy) -> List[Copy]:
    """L5: 1 → 0 and 2 → 1 unless the link is internal to the host organisation and the remote user may sync
    internally"""
    if copy.distribution not in (1, 2):
        return [copy]
    kept = keptOnPull(target.config, link)
    lower = copy._replace(distribution=copy.distribution - 1)
    if kept is True:
        return [copy]
    if kept is None:
        check.note('downgrade_unknown', f'Stored as "{DISTRIBUTIONS[lower.distribution]}", unless the remote user may '
                                        f'sync internally (unknown)')
        return [lower, copy._replace(certain=False)]
    check.note('downgraded', f'Stored as "{DISTRIBUTIONS[lower.distribution]}"')
    return [lower]


def pullHop(graph: Graph, mechanism: Mechanism, copy: Copy, query: EventQuery) -> Outcome:
    """`target` pulls from `source` through its link (L1–L7, then R1–R3 on the target)"""
    check = Check()
    source, target, link = graph.nodes[mechanism.source], graph.nodes[mechanism.target], mechanism.link
    name = link.name or source.label
    if not copy.published:
        check.stop('unpublished', f'Not published on {source.label}: pulls only fetch published events')
    if query.health:
        healthCheck(check, mechanism)
    if source.kind not in SERVER_KINDS:
        check.maybe('through_external', f'{source.label} is not managed here: what it lets {target.label} pull is '
                                        f'unknown')
    userOrg = link.remoteUser.org
    user = localUser(source, link.remoteUser.email)
    if user is not None and user.org.uuid:
        userOrg = user.org
    if not link.remoteUser.email and not userOrg.uuid:
        check.maybe('remote_user_unknown', f'The user {target.label} pulls with is unknown (link not tested)')
    siteAdmin = link.remoteUser.roleName.lower() in SITE_ADMIN_ROLES and user is None
    visibility(check, graph, source, copy, userOrg, siteAdmin, target.label)
    if not siteAdmin:
        remoteFilter(check, graph, source, link.remoteUser.email, query, target.label)
    pullRules(check, graph, link, query, f'{target.label} pulls through "{name}"')
    if check.stops:
        return finish(check, [])
    sent = groupFor(Check(), source, copy) if copy.distribution == 4 else None
    arriving = [Copy(c.distribution, c.sharingGroup, True, link.org.uuid, c.certain,
                     sent if c.distribution == 4 else None)
                for c in downgradedOnPull(check, target, link, copy._replace(certain=True))]
    return finish(check, receive(check, graph, target, arriving, query, 'pull', sender=source))


def syncUserHop(graph: Graph, mechanism: Mechanism, copy: Copy, query: EventQuery) -> Outcome:
    """A peer known only through a sync user: it pushes to the managed server, or pulls from it, as that user. Its own
    configuration is unknown: MISP's usual rules are assumed and the hop is never certain"""
    check = Check()
    source, target, user = graph.nodes[mechanism.source], graph.nodes[mechanism.target], mechanism.user
    inbound = mechanism.target == mechanism.owner
    peer = source if inbound else target
    check.maybe('inferred', f'{peer.label} syncs through the sync user {user.email}: how is inferred')
    if not copy.published:
        check.stop('unpublished', f'Not published on {source.label}')
    distribution = copy.distribution
    if inbound:
        if distribution < 2:
            check.stop('distribution', f'"{DISTRIBUTIONS[distribution]}" events are not pushed')
        if check.stops:
            return finish(check, [])
        if distribution == 2:
            distribution = 1
        arriving = Copy(distribution, copy.sharingGroup if distribution == 4 else None, True, user.org.uuid, True,
                        copy.group if distribution == 4 else None)
        return finish(check, receive(check, graph, target, [arriving], query, 'push', user.org, user, source))
    visibility(check, graph, source, copy, user.org, False, peer.label)
    remoteFilter(check, graph, source, user.email, query, peer.label)
    if check.stops:
        return finish(check, [])
    if distribution in (1, 2):
        distribution -= 1
        check.note('downgraded', f'Stored as "{DISTRIBUTIONS[distribution]}" (unless the peer\'s link is internal)')
    arriving = Copy(distribution, copy.sharingGroup if distribution == 4 else None, True, None, True,
                    copy.group if distribution == 4 else None)
    return finish(check, receive(check, graph, target, [arriving], query, 'pull', sender=source))


HOPS = {'push': pushHop, 'pull': pullHop, 'sync_user': syncUserHop}


def orgSensitive(graph: Graph, mechanism: Mechanism) -> bool:
    """Whether the creator organisation can change what this hop does: an organisation rule on the way, or a
    blocklist at the receiver. Hops that don't care can share their outcome between runs of different creators"""
    known = graph.orgSensitivity.get(mechanism.id)
    if known is None:
        source, target = graph.nodes[mechanism.source], graph.nodes[mechanism.target]
        rules = []
        if mechanism.link is not None:
            rules.append(mechanism.link.pushRules if mechanism.kind == 'push' else mechanism.link.pullRules)
        if mechanism.kind != 'push' and source.config is not None:
            rules.extend(link.pushRules for link in source.config.links)  # What the remote lists for a puller
        known = any(rule.orgsOr or rule.orgsNot for rule in rules) or \
            bool(target.config is not None and target.config.orgBlocklist)
        graph.orgSensitivity[mechanism.id] = known
    return known


def hop(graph: Graph, mechanism: Mechanism, copy: Copy, query: EventQuery, memo: Optional[dict]) -> Outcome:
    """A hop's outcome depends on the mechanism, the copy arriving (not on how sure it is), the mode, the tags and,
    for some hops, the creator: `memo` keeps it for the other runs of a batch"""
    if memo is None:
        return HOPS[mechanism.kind](graph, mechanism, copy, query)
    key = (mechanism.id, copy.distribution, copy.sharingGroup, copy.group, copy.published, copy.owner, query.health,
           query.tagKeys, query.org.uuid if orgSensitive(graph, mechanism) else None)
    outcome = memo.get(key)
    if outcome is None:
        outcome = memo[key] = HOPS[mechanism.kind](graph, mechanism, copy, query)
    return outcome


def waits(mechanism: Mechanism) -> int:
    """1 when the hop waits for a scheduled pull, 0 when it happens on publish"""
    if mechanism.kind == 'push':
        return 0
    if mechanism.kind == 'sync_user':
        return 0 if mechanism.target == mechanism.owner else 1
    return 1


# A run

@dataclass
class NodeReach:
    """The copies a node may end up with. MISP keeps the first copy of an event version that arrives and refuses the
    later ones (not newer), so once a node holds a certain copy, copies that need more pull waits never land"""
    copies: List[Copy] = field(default_factory=list)
    costs: Dict[Copy, Tuple[int, int]] = field(default_factory=dict)   # (pulls, hops) of each kept copy
    settled: Optional[int] = None                    # Pull waits of the first certain copy that landed
    landed: Set[Copy] = field(default_factory=set)
    best: Optional[Tuple[int, int]] = None           # (pulls, hops) of the cheapest landed copy
    bestCertain: Optional[Tuple[int, int]] = None    # Same, among certain copies
    via: List[str] = field(default_factory=list)     # Mechanisms that delivered a landed copy

    def status(self) -> str:
        if self.bestCertain is not None:
            return 'reached'
        return 'maybe' if self.best is not None else 'unreached'

    def landedCopies(self) -> List[Copy]:
        return [copy for copy in self.copies if copy in self.landed]


@dataclass
class MechanismResult:
    result: str
    reasons: Dict[str, List[dict]] = field(default_factory=dict)   # Per result

    def add(self, outcome: Outcome) -> None:
        if RESULT_RANK[outcome.result] < RESULT_RANK[self.result]:
            self.result = outcome.result
        listed = self.reasons.setdefault(outcome.result, [])
        for reason in outcome.reasons:
            if reason not in listed:
                listed.append(reason)

    def note(self, code: str, message: str) -> None:
        reason = {'level': 'note', 'code': code, 'message': message}
        for listed in self.reasons.values():
            if reason not in listed:
                listed.append(reason)

    def to_dict(self) -> dict:
        return {'result': self.result, 'reasons': self.reasons.get(self.result, [])}


class FlowResult:
    def __init__(self, graph: Graph, query: EventQuery):
        self.graph = graph
        self.query = query
        self.nodes: Dict[str, NodeReach] = {}
        self.mechanisms: Dict[str, MechanismResult] = {}

    def status(self, key: str) -> str:
        if key == self.query.source:
            return 'source'
        reach = self.nodes.get(key)
        return reach.status() if reach is not None else 'unreached'

    def carrying(self) -> Set[str]:
        return {mechanismId for mechanismId, result in self.mechanisms.items() if result.result != STOPS}

    def nodeDict(self, key: str) -> dict:
        reach = self.nodes.get(key)
        status = self.status(key)
        if reach is None or status == 'unreached':
            return {'status': 'unreached'}
        pulls, hops = reach.bestCertain or reach.best
        return {
            'status': status,
            'hops': hops,
            'pulls': pulls,
            'timing': 'immediate' if pulls == 0 else 'next_pull',
            'copies': [{'distribution': copy.distribution, 'sharing_group': copy.sharingGroup,
                        'published': copy.published, 'owner': copy.owner, 'certain': copy.certain}
                       for copy in reach.landedCopies()],
            'via': sorted({self.graph.edgeOf(self.graph.mechanisms[mechanismId]).id for mechanismId in reach.via}),
        }

    def to_dict(self, shown: Set[str]) -> dict:
        edges = {}
        for mechanismId, result in self.mechanisms.items():
            mechanism = self.graph.mechanisms[mechanismId]
            if mechanism.source not in shown or mechanism.target not in shown:
                continue
            edge = edges.setdefault(self.graph.edgeOf(mechanism).id, {'result': STOPS, 'mechanisms': {}})
            edge['mechanisms'][mechanismId] = result.to_dict()
            if RESULT_RANK[result.result] < RESULT_RANK[edge['result']]:
                edge['result'] = result.result
        offMap = {}
        for key in self.nodes:
            node = self.graph.nodes[key]
            status = self.status(key)
            if key not in shown and status in ('reached', 'maybe') and node.kind in SERVER_KINDS:
                entry = offMap.setdefault(node.fleetId, {'fleet_id': node.fleetId,
                                                         'name': self.graph.fleets.get(node.fleetId, ''),
                                                         'reached': 0, 'maybe': 0})
                entry[status] += 1
        return {
            'query': self.query.to_dict(),
            'nodes': {key: self.nodeDict(key) for key in sorted(shown)},
            'edges': edges,
            'off_map': sorted(offMap.values(), key=lambda entry: (entry['name'].lower(), entry['fleet_id'] or 0)),
        }


def admit(reach: NodeReach, copy: Copy, cost: Tuple[int, int]) -> bool:
    """Keep the copy unless one kept already reaches at least as far and lands no later; drop the copies not landed
    yet that it outdoes"""
    pulls = cost[0]
    costs = reach.costs
    outdone = None
    for kept in reach.copies:
        if kept.dominates(copy) and costs[kept][0] <= pulls:
            return False
        if kept not in reach.landed and copy.dominates(kept) and pulls <= costs[kept][0]:
            outdone = (outdone or []) + [kept]
    for kept in outdone or ():
        reach.copies.remove(kept)
        del costs[kept]
    if copy in reach.costs:
        if cost >= reach.costs[copy]:
            return False
    else:
        reach.copies.append(copy)
    reach.costs[copy] = cost
    return True


def validate(graph: Graph, query: EventQuery) -> Node:
    source = graph.nodes.get(query.source)
    if source is None or source.kind not in SERVER_KINDS:
        raise FlowError('Unknown source server', 404)
    if query.distribution not in DISTRIBUTIONS:
        raise FlowError('The distribution must be 0 to 4')
    if query.distribution == 4:
        groups = source.config.sharingGroups if source.config is not None else None
        if not query.sharingGroup:
            raise FlowError('A sharing group is needed for the sharing group distribution')
        if groups is not None and query.sharingGroup not in groups:
            raise FlowError(f'{source.label} has no such sharing group')
    return source


def run(graph: Graph, query: EventQuery, targets: Optional[Set[str]] = None, memo: Optional[dict] = None) \
        -> FlowResult:
    """Propagate the event, cheapest first (fewest pull waits, then fewest hops): when a copy is taken from the queue,
    every copy that could land before it already has. `targets` stops the run as soon as they are all reached for
    certain. `memo` shares hop outcomes between the runs of a batch (see `hop`)"""
    source = validate(graph, query)
    result = FlowResult(graph, query)
    groups = (source.config.sharingGroups or {}) if source.config is not None else {}
    start = Copy(query.distribution, query.sharingGroup if query.distribution == 4 else None, True, query.org.uuid,
                 True, groups.get(query.sharingGroup) if query.distribution == 4 else None)
    result.nodes[source.key] = NodeReach(copies=[start], costs={start: (0, 0)}, settled=0, landed={start},
                                         best=(0, 0), bestCertain=(0, 0))
    counter = itertools.count()
    queue = [(0, 0, next(counter), source.key, start, None)]
    remaining = set(targets or ()) - {source.key}
    while queue:
        pulls, hops, _, key, copy, viaId = heapq.heappop(queue)
        reach = result.nodes[key]
        if viaId is not None:
            if reach.costs.get(copy) != (pulls, hops):
                continue  # Outdone, or queued again at a lower cost
            if reach.settled is not None and pulls > reach.settled:
                # It lands after the copy the node already holds: MISP refuses it (not newer)
                reach.copies.remove(copy)
                del reach.costs[copy]
                result.mechanisms[viaId].note('already_there', f'{graph.nodes[key].label} already has the event: it '
                                                               f'arrives earlier through another path')
                continue
            reach.landed.add(copy)
            if viaId not in reach.via:
                reach.via.append(viaId)
            if reach.best is None or (pulls, hops) < reach.best:
                reach.best = (pulls, hops)
            if copy.certain:
                if reach.settled is None:
                    reach.settled = pulls
                if reach.bestCertain is None or (pulls, hops) < reach.bestCertain:
                    reach.bestCertain = (pulls, hops)
                if key in remaining:
                    remaining.discard(key)
                    if not remaining:
                        return result
        for mechanism in graph.outgoing.get(key, ()):
            if mechanism.target == source.key:
                if mechanism.id not in result.mechanisms:
                    result.mechanisms[mechanism.id] = MechanismResult(STOPS, {STOPS: [{
                        'level': 'note', 'code': 'origin',
                        'message': f'{source.label} holds the original: sync never overwrites it'}]})
                continue
            outcome = hop(graph, mechanism, copy, query, memo)
            known = result.mechanisms.get(mechanism.id)
            if known is None:
                known = result.mechanisms[mechanism.id] = MechanismResult(outcome.result)
            known.add(outcome)
            if not outcome.copies:
                continue
            target = result.nodes.setdefault(mechanism.target, NodeReach())
            cost = (pulls + waits(mechanism), hops + 1)
            for arrived in outcome.copies:
                if not copy.certain and arrived.certain:
                    arrived = arrived._replace(certain=False)
                if admit(target, arrived, cost):
                    heapq.heappush(queue, (cost[0], cost[1], next(counter), mechanism.target, arrived, mechanism.id))
    return result
