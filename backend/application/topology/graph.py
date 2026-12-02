"""The map: nodes and data-flow edges, built from the snapshots of a viewer's servers.

Nodes:
- `managed`: a server of the selected fleet (key `server:<id>`)
- `other_fleet`: a server of another of the viewer's fleets (same key)
- `external`: a MISP the viewer does not manage, one node per instance (key `uuid:<instance uuid>` when a link test
  told it, else `url:<normalised url>`)
- `sync_org`: an organisation that syncs with a managed server through a sync user, with no link to it on our side
  (key `org:<uuid>`, or `org-name:<name>` when its UUID is unknown)

Edges go in the direction data flows: one per ordered pair, carrying every mechanism behind it. A push link of A to B
and a pull link of B from A both make the edge A → B. A link that carries no events (sightings, galaxy clusters,
analyst data, collections, caching only, or nothing at all) still appears, flagged, so it can be inspected; the flow
ignores it. Sync users with no link explaining them give inferred mechanisms in both directions (the peer may push to
us and pull from us)."""

import json
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set

import application.models.flowConfig as flowConfig
from application.health.links import classify_link, is_enabled, latest_release_for

MANAGED, OTHER_FLEET, EXTERNAL, SYNC_ORG = 'managed', 'other_fleet', 'external', 'sync_org'
SERVER_KINDS = (MANAGED, OTHER_FLEET)

# Best first: an edge is as good as its best working mechanism
LEVELS = ('ok', 'degraded', 'unknown', 'broken')
LEVEL_RANK = {level: rank for rank, level in enumerate(LEVELS)}

# What a link carries besides events, by direction (`caching_enabled` fetches the remote's values, like a pull)
OUT_EXTRAS = (('push_sightings', 'sightings'), ('push_galaxy_clusters', 'galaxy_clusters'),
              ('push_analyst_data', 'analyst_data'), ('push_collections', 'collections'))
IN_EXTRAS = (('pull_galaxy_clusters', 'galaxy_clusters'), ('pull_analyst_data', 'analyst_data'),
             ('pull_collections', 'collections'), ('caching_enabled', 'caching'))

# Link test reasons (`health/links.py`) and what they mean for each direction (see `directionHealth`)
STOPS_BOTH = {'status', 'incompatible'}
STOPS_PUSH = {'pull_only', 'push_test_failed', 'no_sync_permission', 'sightings_only'}
PUSH_ONLY_REASONS = {'push_test_failed'}
UNTESTED = {'not_tested', 'test_failed'}

# Health rules behind the node rings
WORKER_STOP_RULES = {'workers_none', 'workers_dead'}
WORKER_DELAY_RULES = {'jobs_backlog'}
OUTDATED_RULES = {'unreachable', 'auth_failed', 'fetch_error'}
FLOW_SECTIONS = {'sharingGroups': 'sharing groups', 'orgBlocklist': 'organisation blocklist',
                 'eventBlockRule': 'event block rule', 'syncUsers': 'sync users', 'refs': 'organisation and tag names',
                 'connectedServers': 'sync links'}


def tagKey(name) -> str:
    """Tags compared the way MISP's database does (names are unique regardless of case)"""
    return str(name).strip().lower()


def orgKey(uuid) -> Optional[str]:
    return str(uuid).strip().lower() if flowConfig.isUuid(uuid) else None


@dataclass(frozen=True)
class Org:
    uuid: Optional[str]
    name: str = ''

    def to_dict(self) -> dict:
        return {'uuid': self.uuid, 'name': self.name}


def orgOf(record) -> Org:
    """An `Organisation` / `RemoteOrg` record of MISP"""
    record = record if isinstance(record, dict) else {}
    return Org(orgKey(record.get('uuid')), flowConfig.mispOps.text(record.get('name')))


# Rules

@dataclass
class TagRule:
    names: Set[str] = field(default_factory=set)        # Compared with `tagKey`
    unresolved: List[str] = field(default_factory=list)  # Values we can't turn into a name
    display: List[str] = field(default_factory=list)

    def __bool__(self):
        return bool(self.names or self.unresolved)


@dataclass
class OrgRule:
    uuids: Set[str] = field(default_factory=set)        # Listed by UUID in the rule
    idUuids: Set[str] = field(default_factory=set)      # Listed by local ID, resolved to a UUID
    names: Set[str] = field(default_factory=set)        # Listed by name (pull rules), lowercased
    unresolved: List[str] = field(default_factory=list)
    display: List[dict] = field(default_factory=list)

    def __bool__(self):
        return bool(self.uuids or self.idUuids or self.names or self.unresolved)

    def matches(self, org: Org) -> bool:
        return (org.uuid is not None and (org.uuid in self.uuids or org.uuid in self.idUuids)) or \
            (org.name != '' and org.name.lower() in self.names)


@dataclass
class Rules:
    tagsOr: TagRule = field(default_factory=TagRule)
    tagsNot: TagRule = field(default_factory=TagRule)
    orgsOr: OrgRule = field(default_factory=OrgRule)
    orgsNot: OrgRule = field(default_factory=OrgRule)
    urlParams: Optional[str] = None
    typeFilters: bool = False

    def __bool__(self):
        return bool(self.tagsOr or self.tagsNot or self.orgsOr or self.orgsNot or self.urlParams or self.typeFilters)

    def to_dict(self) -> dict:
        return {
            'tags': {'OR': self.tagsOr.display, 'NOT': self.tagsNot.display},
            'orgs': {'OR': self.orgsOr.display, 'NOT': self.orgsNot.display},
            'url_params': self.urlParams,
            'type_filters': self.typeFilters,
            'unresolved': self.tagsOr.unresolved + self.tagsNot.unresolved + self.orgsOr.unresolved
            + self.orgsNot.unresolved,
        }


def ruleList(rules: dict, field: str, operator: str) -> list:
    entry = rules.get(field)
    listed = entry.get(operator) if isinstance(entry, dict) else None
    return [value for value in listed if value not in (None, '')] if isinstance(listed, list) else []


def urlParamsOf(value) -> Optional[str]:
    """The extra index parameters of a pull rule, None when there are none"""
    if value in (None, '', [], {}):
        return None
    if isinstance(value, str):
        try:
            decoded = json.loads(value) if value.strip() else None
        except ValueError:
            return value.strip() or None
        if decoded in (None, '', [], {}):
            return None
        return json.dumps(decoded, sort_keys=True)
    return json.dumps(value, sort_keys=True)


def compileRules(raw, kind: str, tags: Dict[int, Optional[str]], orgs: Dict[int, 'Org'],
                 orgNames: Dict[str, str]) -> Rules:
    """`kind` is `push` (tags by local ID, orgs by local ID or UUID) or `pull` (tags by name, orgs by UUID or name, as
    the remote reads them)"""
    rules = flowConfig.decodedRules(raw)
    compiled = Rules()

    def tagRule(values) -> TagRule:
        rule = TagRule()
        for value in values:
            tagId = flowConfig.localId(value)
            if kind == 'push' or tagId is not None:
                name = tags.get(tagId) if tagId is not None and kind == 'push' else None
                if name is None:
                    rule.unresolved.append(f'tag #{value}' if tagId is not None else f'tag {value}')
                    rule.display.append(f'#{value}' if tagId is not None else str(value))
                else:
                    rule.names.add(tagKey(name))
                    rule.display.append(name)
            else:
                rule.names.add(tagKey(value))
                rule.display.append(str(value).strip())
        return rule

    def orgRule(values) -> OrgRule:
        rule = OrgRule()
        for value in values:
            uuid = orgKey(value)
            orgId = flowConfig.localId(value)
            if uuid is not None:
                rule.uuids.add(uuid)
                rule.display.append({'uuid': uuid, 'name': orgNames.get(uuid, '')})
            elif orgId is not None and kind == 'push' and orgId in orgs and orgs[orgId].uuid is not None:
                rule.idUuids.add(orgs[orgId].uuid)
                rule.display.append(orgs[orgId].to_dict())
            elif orgId is not None:
                rule.unresolved.append(f'organisation #{orgId}')
                rule.display.append({'uuid': None, 'name': f'#{orgId}'})
            elif kind == 'pull':
                rule.names.add(str(value).strip().lower())
                rule.display.append({'uuid': None, 'name': str(value).strip()})
            else:
                rule.unresolved.append(f'organisation {value}')
                rule.display.append({'uuid': None, 'name': str(value)})
        return rule

    compiled.tagsOr = tagRule(ruleList(rules, 'tags', 'OR'))
    compiled.tagsNot = tagRule(ruleList(rules, 'tags', 'NOT'))
    compiled.orgsOr = orgRule(ruleList(rules, 'orgs', 'OR'))
    compiled.orgsNot = orgRule(ruleList(rules, 'orgs', 'NOT'))
    if kind == 'pull':
        compiled.urlParams = urlParamsOf(rules.get('url_params'))
    compiled.typeFilters = bool(ruleList(rules, 'type_attributes', 'NOT') or ruleList(rules, 'type_objects', 'NOT'))
    return compiled


# A server's configuration

@dataclass
class RemoteUser:
    """The user a link authenticates as on the remote (`/servers/getRemoteUser`)"""
    email: str = ''
    org: Org = Org(None)
    syncInternal: Optional[bool] = None
    roleName: str = ''

    def to_dict(self) -> dict:
        return {'email': self.email, 'org': self.org.to_dict(), 'sync_internal': self.syncInternal,
                'role_name': self.roleName}


@dataclass
class Link:
    id: str
    name: str
    url: str
    push: bool
    pull: bool
    outExtras: List[str]
    inExtras: List[str]
    internal: bool
    unpublishEvent: bool
    orgId: Optional[int]
    org: Org                # Owner of what this link pulls
    remoteOrgId: Optional[int]
    remoteOrg: Org          # The remote's organisation, as known here
    pushRulesRaw: dict
    pushRules: Rules
    pullRules: Rules
    remoteUser: RemoteUser
    health: dict
    target: str = ''

    @property
    def disabled(self) -> bool:
        return self.health.get('disabled', False)


@dataclass
class SharingGroup:
    uuid: str
    name: str
    roaming: bool
    members: Set[str]
    servers: Dict[str, bool]     # Link ID → all_orgs
    localAllOrgs: bool           # A "this instance" entry with all organisations
    creator: Optional[Org]
    local: bool = False          # A "this instance" entry (with or without all organisations)

    def identity(self) -> tuple:
        return (self.uuid, self.roaming, frozenset(self.members), frozenset(self.servers.items()), self.localAllOrgs,
                self.local)

    # An event copy carries the definition it travels with: copies compare and hash by it
    def __eq__(self, other) -> bool:
        return isinstance(other, SharingGroup) and self.identity() == other.identity()

    def __hash__(self) -> int:
        return hash(self.identity())

    def authorises(self, org: Org) -> Optional[bool]:
        """Whether a user of `org` on this server sees the group's events; None when the org is unknown"""
        if self.localAllOrgs:
            return True
        if org.uuid is None:
            return None
        return org.uuid in self.members


@dataclass
class SyncUser:
    id: int
    email: str
    org: Org
    serverId: Optional[str]
    role: Optional[dict]
    disabled: bool
    lastApiAccess: Optional[int]

    def permission(self, name: str) -> Optional[bool]:
        return None if self.role is None else bool(self.role.get(name))


@dataclass
class ServerConfig:
    hostOrgId: Optional[int] = None
    hostOrg: Optional[Org] = None
    # The instance's own URLs (normalised): `baseurl`, and `external_baseurl` when set (what it announces itself as)
    baseUrl: Optional[str] = None
    externalBaseUrl: Optional[str] = None
    sharingGroups: Optional[Dict[str, SharingGroup]] = None   # None: could not be read
    orgBlocklist: Optional[Set[str]] = None
    orgBlocklistEnabled: bool = True
    blockTags: Optional[Set[str]] = None
    eventBlocklistEnabled: bool = True
    syncUsers: Optional[List[SyncUser]] = None
    usersByEmail: Dict[str, SyncUser] = field(default_factory=dict)
    links: List[Link] = field(default_factory=list)
    linksById: Dict[str, Link] = field(default_factory=dict)
    tags: Dict[int, Optional[str]] = field(default_factory=dict)
    orgs: Dict[int, Org] = field(default_factory=dict)
    unreadable: List[str] = field(default_factory=list)       # Sections that could not be read


def settingValue(serverSettings, name: str):
    entries = serverSettings.get('finalSettings') if isinstance(serverSettings, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get('setting') == name:
            return entry.get('value')
    return None


# The settings the map reads (`parseConfig`, `managedNode`); of the rest of the diagnostics, only the versions
MAP_SETTINGS = frozenset(('MISP.uuid', 'MISP.host_org_id', 'MISP.baseurl', 'MISP.external_baseurl',
                          'MISP.enableOrgBlocklisting', 'MISP.enableEventBlocklisting'))


def mapSlice(snapshot):
    """What the map reads of a stored snapshot: its sync configuration sections and a few settings. A server's
    diagnostics make most of its snapshot (all of MISP's settings): the slice is a small fraction of it"""
    if not isinstance(snapshot, dict):
        return snapshot
    sliced = {'timestamp': snapshot.get('timestamp')}
    queryResult = snapshot.get('query_result')
    if not isinstance(queryResult, dict):
        return sliced
    result = {name: queryResult[name] for name in FLOW_SECTIONS if name in queryResult}
    settings = queryResult.get('serverSettings')
    if isinstance(settings, dict) and not sectionError(settings):
        result['serverSettings'] = {
            'finalSettings': [entry for entry in settings.get('finalSettings') or []
                              if isinstance(entry, dict) and entry.get('setting') in MAP_SETTINGS],
            'version': settings.get('version'),
        }
    elif 'serverSettings' in queryResult:
        result['serverSettings'] = settings
    # The other sections stay listed, empty: the map tells a snapshot holding nothing from one holding something
    result.update({name: None for name in queryResult if name not in result})
    sliced['query_result'] = result
    return sliced


def sectionError(section) -> bool:
    return isinstance(section, dict) and 'error' in section


def parseConfig(queryResult: dict, latestRelease: Optional[str], orgNames: Dict[str, str]) -> ServerConfig:
    config = ServerConfig()
    serverSettings = queryResult.get('serverSettings')
    refs = queryResult.get('refs') if isinstance(queryResult.get('refs'), dict) else {}
    if sectionError(queryResult.get('refs')) or 'refs' not in queryResult:
        config.unreadable.append('refs')
    for orgId, org in (refs.get('orgs') or {}).items() if isinstance(refs.get('orgs'), dict) else []:
        if flowConfig.localId(orgId) is not None and isinstance(org, dict):
            known = Org(orgKey(org.get('uuid')), flowConfig.mispOps.text(org.get('name')))
            config.orgs[flowConfig.localId(orgId)] = known
            if known.uuid and known.name:
                orgNames.setdefault(known.uuid, known.name)
    for tagId, name in (refs.get('tags') or {}).items() if isinstance(refs.get('tags'), dict) else []:
        if flowConfig.localId(tagId) is not None:
            config.tags[flowConfig.localId(tagId)] = name if isinstance(name, str) else None

    config.hostOrgId = flowConfig.localId(refs.get('host_org_id')) or flowConfig.hostOrgId(serverSettings)
    if config.hostOrgId is not None:
        config.hostOrg = config.orgs.get(config.hostOrgId)
    for name, attribute in (('MISP.baseurl', 'baseUrl'), ('MISP.external_baseurl', 'externalBaseUrl')):
        value = settingValue(serverSettings, name)
        if isinstance(value, str) and value.strip():
            setattr(config, attribute, flowConfig.normaliseUrl(value))
    # MISP checks these two with `!== false`: only an explicit false turns them off
    config.orgBlocklistEnabled = settingValue(serverSettings, 'MISP.enableOrgBlocklisting') is not False
    config.eventBlocklistEnabled = settingValue(serverSettings, 'MISP.enableEventBlocklisting') is not False

    groups = queryResult.get('sharingGroups')
    if isinstance(groups, list):
        config.sharingGroups = {}
        for group in groups:
            if not isinstance(group, dict) or not flowConfig.isUuid(group.get('uuid')):
                continue
            members = set()
            for member in group.get('members') or []:
                uuid = orgKey(member.get('uuid')) if isinstance(member, dict) else None
                if uuid is not None:
                    members.add(uuid)
                    orgNames.setdefault(uuid, flowConfig.mispOps.text(member.get('name')))
            servers, localAllOrgs, local = {}, False, False
            for entry in group.get('servers') or []:
                if not isinstance(entry, dict):
                    continue
                serverId = entry.get('server_id')
                if serverId in (0, '0'):
                    local = True
                    localAllOrgs = localAllOrgs or bool(entry.get('all_orgs'))
                elif flowConfig.localId(serverId) is not None:
                    servers[str(flowConfig.localId(serverId))] = bool(entry.get('all_orgs'))
            creator = group.get('creator') if isinstance(group.get('creator'), dict) else None
            uuid = orgKey(group['uuid'])
            config.sharingGroups[uuid] = SharingGroup(
                uuid=uuid, name=flowConfig.mispOps.text(group.get('name')), roaming=bool(group.get('roaming')),
                members=members, servers=servers, localAllOrgs=localAllOrgs,
                creator=Org(orgKey(creator.get('uuid')), flowConfig.mispOps.text(creator.get('name'))) if creator else None,
                local=local)
    else:
        config.unreadable.append('sharingGroups')

    blocklist = queryResult.get('orgBlocklist')
    if isinstance(blocklist, list):
        config.orgBlocklist = {orgKey(org.get('uuid')) for org in blocklist
                               if isinstance(org, dict) and orgKey(org.get('uuid')) is not None}
    else:
        config.unreadable.append('orgBlocklist')

    rule = queryResult.get('eventBlockRule')
    if isinstance(rule, dict) and 'error' not in rule:
        config.blockTags = {str(tag).strip() for tag in rule.get('tags') or []}
    elif isinstance(rule, dict) and rule.get('_status_code') == 404:
        config.blockTags = set()  # A MISP too old to have block rules
    else:
        config.unreadable.append('eventBlockRule')

    syncUsers = queryResult.get('syncUsers')
    if isinstance(syncUsers, dict) and isinstance(syncUsers.get('users'), list):
        roles = {role.get('id'): role for role in syncUsers.get('roles') or [] if isinstance(role, dict)}
        config.syncUsers = []
        for user in syncUsers['users']:
            if not isinstance(user, dict) or flowConfig.localId(user.get('id')) is None:
                continue
            org = user.get('org') if isinstance(user.get('org'), dict) else {}
            synced = SyncUser(
                id=flowConfig.localId(user['id']), email=flowConfig.mispOps.text(user.get('email')),
                org=Org(orgKey(org.get('uuid')), flowConfig.mispOps.text(org.get('name'))),
                serverId=str(flowConfig.localId(user.get('server_id'))) if flowConfig.localId(user.get('server_id')) else None,
                role=roles.get(user.get('role_id')), disabled=bool(user.get('disabled')),
                lastApiAccess=flowConfig.localId(user.get('last_api_access')))
            config.syncUsers.append(synced)
            if synced.email:
                config.usersByEmail[synced.email.lower()] = synced
    else:
        config.unreadable.append('syncUsers')

    links = queryResult.get('connectedServers')
    if not isinstance(links, list):
        config.unreadable.append('connectedServers')
        links = []
    latest = latest_release_for({'query_result': queryResult}, latestRelease)
    for entry in links:
        link = parseLink(entry, config, latest, orgNames)
        if link is not None:
            config.links.append(link)
            config.linksById[link.id] = link
    return config


def parseLink(entry, config: ServerConfig, latestRelease: Optional[str], orgNames: Dict[str, str]) -> Optional[Link]:
    server = flowConfig.linkServer(entry)
    if flowConfig.localId(server.get('id')) is None:
        return None
    org, remoteOrg = orgOf(entry.get('Organisation')), orgOf(entry.get('RemoteOrg'))
    orgId, remoteOrgId = flowConfig.localId(server.get('org_id')), flowConfig.localId(server.get('remote_org_id'))
    if org.uuid is None and orgId in config.orgs:
        org = config.orgs[orgId]
    if remoteOrg.uuid is None and remoteOrgId in config.orgs:
        remoteOrg = config.orgs[remoteOrgId]
    for known in (org, remoteOrg):
        if known.uuid is not None and known.name:
            orgNames.setdefault(known.uuid, known.name)
    user = entry.get('connectionUser') if isinstance(entry.get('connectionUser'), dict) else {}
    pushRulesRaw = flowConfig.decodedRules(server.get('push_rules'))
    return Link(
        id=str(flowConfig.localId(server['id'])),
        name=flowConfig.mispOps.text(server.get('name')),
        url=flowConfig.mispOps.text(server.get('url')),
        push=is_enabled(server.get('push')),
        pull=is_enabled(server.get('pull')),
        outExtras=[name for flag, name in OUT_EXTRAS if is_enabled(server.get(flag))],
        inExtras=[name for flag, name in IN_EXTRAS if is_enabled(server.get(flag))],
        internal=is_enabled(server.get('internal')),
        unpublishEvent=is_enabled(server.get('unpublish_event')),
        orgId=orgId, org=org, remoteOrgId=remoteOrgId, remoteOrg=remoteOrg,
        pushRulesRaw=pushRulesRaw,
        pushRules=compileRules(pushRulesRaw, 'push', config.tags, config.orgs, orgNames),
        pullRules=compileRules(server.get('pull_rules'), 'pull', config.tags, config.orgs, orgNames),
        remoteUser=RemoteUser(
            email=flowConfig.mispOps.text(user.get('email')),
            org=Org(orgKey(user.get('org_uuid')), flowConfig.mispOps.text(user.get('org_name'))),
            syncInternal=user.get('sync_internal') if isinstance(user.get('sync_internal'), bool) else None,
            roleName=flowConfig.mispOps.text(user.get('role_name'))),
        health=classify_link(entry, latestRelease),
    )


def directionHealth(health: dict, direction: str) -> (str, list):
    """The level of one direction of a link (`push` or `pull`) and the reasons behind it. A link test grades the
    whole link; some of its reasons stop only pushes (the remote refuses them) while pulls still get through"""
    level, reasons = 'ok', []
    for reason in health.get('reasons') or []:
        code = reason.get('code')
        if direction == 'pull' and code in PUSH_ONLY_REASONS:
            continue
        if code in UNTESTED:
            reasonLevel = 'unknown'
        elif code in STOPS_BOTH:
            reasonLevel = 'broken'
        elif code in STOPS_PUSH:
            reasonLevel = 'broken' if direction == 'push' else 'degraded'
        else:
            reasonLevel = 'degraded'
        message = reason.get('message') or ''
        if code == 'no_sync_permission':
            who = message.split(' lacks')[0] if ' lacks' in message else 'The remote user'
            message = f'{who} lacks the sync permission: ' + (
                'the remote refuses pushes' if direction == 'push' else 'pulls only get what that user can see')
        elif code == 'sightings_only' and direction == 'push':
            message = 'The remote user may only sync sightings: the remote refuses events'
        reasons.append({'level': reasonLevel, 'code': code, 'message': message})
        if LEVEL_RANK[reasonLevel] > LEVEL_RANK[level]:
            level = reasonLevel
    return level, reasons


# Graph

@dataclass
class ServerInput:
    """One of the viewer's servers, as `models/topology.py` reads it"""
    id: int
    name: str
    url: str
    fleet_id: Optional[int]
    snapshot: Optional[dict] = None          # `server-info:<uuid>`
    issues: List[dict] = field(default_factory=list)   # Serialized health issues (with `ack`)
    sync_orgs: Optional[dict] = None         # `server-sync-orgs:<uuid>`


@dataclass
class Node:
    key: str
    kind: str
    label: str
    serverId: Optional[int] = None
    fleetId: Optional[int] = None
    url: str = ''
    instanceUuid: Optional[str] = None
    config: Optional[ServerConfig] = None
    snapshotAt: Optional[int] = None
    ring: str = 'ok'
    ringReasons: List[dict] = field(default_factory=list)
    wontForward: Optional[str] = None        # `stopped` (no prio worker) or `delayed` (prio backlog)
    issueCounts: Dict[str, int] = field(default_factory=dict)
    linkIssues: Dict[str, Optional[int]] = field(default_factory=dict)   # `sync_link` issue ID → first seen
    # External and sync org nodes
    identity: str = ''
    names: List[str] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)
    orgs: Dict[str, Org] = field(default_factory=dict)
    linkedFrom: Set[int] = field(default_factory=set)
    org: Optional[Org] = None
    users: List[dict] = field(default_factory=list)

    @property
    def managed(self) -> bool:
        return self.kind in SERVER_KINDS


@dataclass
class Mechanism:
    id: str
    kind: str                     # push, pull, sync_user
    owner: str                    # The node whose configuration holds it
    source: str                   # Data flows from here…
    target: str                   # …to here
    events: bool
    also: List[str] = field(default_factory=list)
    link: Optional[Link] = None
    level: str = 'ok'
    reasons: List[dict] = field(default_factory=list)
    issueId: Optional[str] = None
    since: Optional[int] = None
    inferred: bool = False
    user: Optional[SyncUser] = None   # sync_user: the user on the owner
    matchedBy: Optional[str] = None   # sync_user: server_id, org or none
    activity: Optional[dict] = None

    @property
    def working(self) -> bool:
        return self.level != 'broken'


@dataclass
class Edge:
    id: str
    source: str
    target: str
    mechanisms: List[Mechanism] = field(default_factory=list)

    @property
    def events(self) -> bool:
        return any(mechanism.events for mechanism in self.mechanisms)

    @property
    def level(self) -> str:
        carrying = [m for m in self.mechanisms if m.events] or self.mechanisms
        return min((m.level for m in carrying), key=LEVEL_RANK.__getitem__) if carrying else 'unknown'

    @property
    def redundancyDegraded(self) -> bool:
        carrying = [m for m in self.mechanisms if m.events]
        return any(m.working for m in carrying) and any(not m.working for m in carrying)


def edgeId(source: str, target: str) -> str:
    return f'{source}>{target}'


class Graph:
    def __init__(self, fleets: Dict[int, str], selectedFleetId: Optional[int]):
        self.fleets = fleets
        self.selectedFleetId = selectedFleetId
        self.nodes: Dict[str, Node] = {}
        self.edges: Dict[str, Edge] = {}
        self.mechanisms: Dict[str, Mechanism] = {}
        self.outgoing: Dict[str, List[Mechanism]] = {}   # Event-carrying mechanisms by the node data leaves
        self.incoming: Dict[str, List[Mechanism]] = {}
        self.orgNames: Dict[str, str] = {}
        self.orgSensitivity: Dict[str, bool] = {}   # See `flow.orgSensitive`

    def add(self, mechanism: Mechanism) -> None:
        if mechanism.source == mechanism.target or mechanism.id in self.mechanisms:
            return
        self.mechanisms[mechanism.id] = mechanism
        key = edgeId(mechanism.source, mechanism.target)
        edge = self.edges.get(key)
        if edge is None:
            edge = self.edges[key] = Edge(key, mechanism.source, mechanism.target)
        edge.mechanisms.append(mechanism)
        if mechanism.events:
            self.outgoing.setdefault(mechanism.source, []).append(mechanism)
            self.incoming.setdefault(mechanism.target, []).append(mechanism)

    def edgeOf(self, mechanism: Mechanism) -> Edge:
        return self.edges[edgeId(mechanism.source, mechanism.target)]

    def server(self, serverId: int) -> Optional[Node]:
        return self.nodes.get(f'server:{serverId}')

    def onMap(self) -> Set[str]:
        """The selected fleet's servers and whatever they are directly linked with"""
        selected = {key for key, node in self.nodes.items() if node.kind == MANAGED}
        shown = set(selected)
        for edge in self.edges.values():
            if edge.source in selected or edge.target in selected:
                shown.update((edge.source, edge.target))
        return shown

    def orgName(self, uuid: Optional[str]) -> str:
        return self.orgNames.get(uuid, '') if uuid else ''


def build(servers: Iterable[ServerInput], fleets: Dict[int, str], selectedFleetId: Optional[int],
          latestRelease: Optional[str] = None) -> Graph:
    graph = Graph(fleets, selectedFleetId)
    servers = list(servers)
    serversById = {server.id: server for server in servers}
    byUuid, byUrl = {}, {}
    for server in servers:
        node = managedNode(server, selectedFleetId, latestRelease, graph.orgNames)
        graph.nodes[node.key] = node
        if node.instanceUuid:
            byUuid.setdefault(node.instanceUuid, node.key)
        if flowConfig.normaliseUrl(server.url):
            byUrl.setdefault(flowConfig.normaliseUrl(server.url), node.key)

    # A remote known by UUID through one link and by URL only through another is still one node
    urlToUuid = {}
    for node in list(graph.nodes.values()):
        for link, entry in linkEntries(node, serversById):
            identity = entry.get('remoteIdentity') if isinstance(entry, dict) else None
            if isinstance(identity, dict) and flowConfig.isUuid(identity.get('uuid')):
                uuid = flowConfig.mispOps.uuidKey(identity['uuid'])
                for url in (link.url, identity.get('url')):
                    if flowConfig.normaliseUrl(url):
                        urlToUuid.setdefault(flowConfig.normaliseUrl(url), uuid)

    def resolve(link: Link, entry: dict) -> str:
        identity = flowConfig.remoteIdentityKey(entry)
        url = flowConfig.normaliseUrl(link.url)
        if identity.startswith('uuid:') and identity[5:] in byUuid:
            return byUuid[identity[5:]]
        if url in byUrl:
            return byUrl[url]
        if identity.startswith('uuid:'):
            return identity
        if url in urlToUuid:
            return byUuid.get(urlToUuid[url], f'uuid:{urlToUuid[url]}')
        return f'url:{url}'

    for node in [node for node in graph.nodes.values() if node.managed]:
        for link, entry in linkEntries(node, serversById):
            link.target = resolve(link, entry)
            if link.target == node.key:
                continue
            if link.target not in graph.nodes:
                graph.nodes[link.target] = Node(key=link.target, kind=EXTERNAL, label='',
                                                identity='uuid' if link.target.startswith('uuid:') else 'url')
            target = graph.nodes[link.target]
            if target.kind == EXTERNAL:
                noteExternal(target, link, node)
            addLinkMechanisms(graph, node, link)

    for node in graph.nodes.values():
        if node.kind == EXTERNAL:
            node.label = mostCommon([org.name for org in node.orgs.values() if org.name]) or \
                mostCommon(node.names) or (node.urls[0] if node.urls else node.key)

    addSyncUserPeers(graph, servers)
    return graph


def mostCommon(values: List[str]) -> str:
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(sorted(counts), key=lambda value: counts[value]) if counts else ''


def linkEntries(node: Node, servers: Dict[int, ServerInput]):
    """The node's links with their snapshot entries"""
    if node.config is None:
        return []
    server = servers.get(node.serverId)
    queryResult = (server.snapshot or {}).get('query_result') if server is not None else None
    entries = queryResult.get('connectedServers') if isinstance(queryResult, dict) else None
    byId = {}
    for entry in entries if isinstance(entries, list) else []:
        linkId = flowConfig.localId(flowConfig.linkServer(entry).get('id'))
        if linkId is not None:
            byId[str(linkId)] = entry
    return [(link, byId.get(link.id, {})) for link in node.config.links]


def managedNode(server: ServerInput, selectedFleetId, latestRelease, orgNames) -> Node:
    snapshot = server.snapshot if isinstance(server.snapshot, dict) else {}
    queryResult = snapshot.get('query_result') if isinstance(snapshot.get('query_result'), dict) else {}
    config = parseConfig(queryResult, latestRelease, orgNames)
    node = Node(
        key=f'server:{server.id}', kind=MANAGED if server.fleet_id == selectedFleetId else OTHER_FLEET,
        label=server.name, serverId=server.id, fleetId=server.fleet_id, url=server.url,
        instanceUuid=flowConfig.instanceUuid(queryResult.get('serverSettings')), config=config,
        snapshotAt=snapshot.get('timestamp') if isinstance(snapshot.get('timestamp'), int) else None,
    )
    if config.hostOrg is not None and config.hostOrg.uuid and config.hostOrg.name:
        orgNames.setdefault(config.hostOrg.uuid, config.hostOrg.name)
    applyIssues(node, server.issues)
    if snapshot and queryResult:
        for section in config.unreadable:
            node.ringReasons.append({'state': 'config_outdated', 'code': f'unreadable:{section}',
                                     'message': f'Its {FLOW_SECTIONS.get(section, section)} could not be read'})
        if node.ring == 'ok' and config.unreadable:
            node.ring = 'config_outdated'
    return node


def applyIssues(node: Node, issues: List[dict]) -> None:
    """The ring and the issue counts of a managed server, from its health issues"""
    node.issueCounts = {'critical': 0, 'warning': 0, 'info': 0}
    wontForward, outdated = [], []
    for issue in issues or []:
        if issue.get('ack') is None and issue.get('severity') in node.issueCounts:
            node.issueCounts[issue['severity']] += 1
        rule, subject = issue.get('rule'), issue.get('subject')
        if rule == 'sync_link':
            node.linkIssues[issue.get('id')] = issue.get('first_seen')
        message = issue.get('title') or rule
        if issue.get('detail'):
            message = f"{message}: {issue['detail']}"
        # `issue_id`: the issue a cut-off caused by this state is told on (Needs attention)
        reason = {'code': rule, 'message': message, 'issue_id': issue.get('id')}
        if rule in WORKER_STOP_RULES and subject in (None, 'prio'):
            wontForward.append(dict(reason, state='wont_forward'))
            node.wontForward = 'stopped'
        elif rule in WORKER_DELAY_RULES and subject == 'prio':
            wontForward.append(dict(reason, state='wont_forward'))
            node.wontForward = node.wontForward or 'delayed'
        elif rule in OUTDATED_RULES or (rule == 'stale' and subject == 'snapshot'):
            outdated.append(dict(reason, state='config_outdated'))
    node.ringReasons = wontForward + outdated
    node.ring = 'wont_forward' if wontForward else 'config_outdated' if outdated else 'ok'


def noteExternal(target: Node, link: Link, owner: Node) -> None:
    if link.remoteOrg.uuid or link.remoteOrg.name:
        target.orgs[link.remoteOrg.uuid or link.remoteOrg.name.lower()] = link.remoteOrg
    if link.name and link.name not in target.names:
        target.names.append(link.name)
    if link.url and link.url not in target.urls:
        target.urls.append(link.url)
    target.linkedFrom.add(owner.serverId)


def addLinkMechanisms(graph: Graph, node: Node, link: Link) -> None:
    issueId = f'sync_link:{node.serverId}:{link.id}'
    common = dict(owner=node.key, link=link, issueId=issueId if issueId in node.linkIssues else None,
                  since=node.linkIssues.get(issueId))
    out = (node.key, link.target)
    back = (link.target, node.key)
    if link.push or link.outExtras:
        level, reasons = directionHealth(link.health, 'push')
        graph.add(Mechanism(id=f'push:{node.serverId}:{link.id}', kind='push', source=out[0], target=out[1],
                            events=link.push, also=list(link.outExtras), level=level, reasons=reasons, **common))
    if link.pull or link.inExtras:
        level, reasons = directionHealth(link.health, 'pull')
        graph.add(Mechanism(id=f'pull:{node.serverId}:{link.id}', kind='pull', source=back[0], target=back[1],
                            events=link.pull, also=list(link.inExtras), level=level, reasons=reasons, **common))
    if link.disabled:
        # Configured but not used: shown so it can be cleaned up
        graph.add(Mechanism(id=f'push:{node.serverId}:{link.id}', kind='push', source=out[0], target=out[1],
                            events=False, level='unknown', reasons=[{'level': 'unknown', 'code': 'disabled',
                                                                     'message': 'Push, pull and caching are all off'}],
                            **common))


def addSyncUserPeers(graph: Graph, servers: List[ServerInput]) -> None:
    """Sync users of a managed server that no link of ours explains: someone syncs with it through them"""
    explained = set()   # (server key, lowercased email)
    for node in graph.nodes.values():
        for link in node.config.links if node.config is not None else []:
            if link.remoteUser.email and link.target in graph.nodes:
                explained.add((link.target, link.remoteUser.email.lower()))
    volumes = {server.id: server.sync_orgs for server in servers}
    for node in [node for node in graph.nodes.values() if node.managed and node.config is not None]:
        config = node.config
        for user in config.syncUsers or []:
            if user.disabled or (node.key, user.email.lower()) in explained:
                continue
            peer, matchedBy = None, None
            byServer = config.linksById.get(user.serverId) if user.serverId else None
            if byServer is not None and byServer.target in graph.nodes:
                peer, matchedBy = byServer.target, 'server_id'
            elif user.org.uuid is not None:
                byOrg = next((link for link in config.links if link.remoteOrg.uuid == user.org.uuid
                              and link.target in graph.nodes), None)
                if byOrg is not None:
                    peer, matchedBy = byOrg.target, 'org'
            if peer is not None and graph.nodes[peer].managed:
                # A managed peer: its own links say how it syncs (its test may just not have named the user)
                peerNode = graph.nodes[peer]
                if any(link.target == node.key for link in peerNode.config.links):
                    continue
            if peer is None:
                peer = syncOrgNode(graph, user.org)
                matchedBy = 'none'
            peerNode = graph.nodes[peer]
            if peerNode.kind == SYNC_ORG:
                peerNode.users.append({'server_id': node.serverId, 'id': user.id, 'email': user.email})
            activity = {'last_api_access': user.lastApiAccess,
                        'requests_24h': orgVolume(volumes.get(node.serverId), user.org)}
            common = dict(kind='sync_user', owner=node.key, events=True, inferred=True, user=user,
                          matchedBy=matchedBy, activity=activity, level='unknown',
                          reasons=[{'level': 'unknown', 'code': 'inferred',
                                    'message': f'Inferred from the sync user {user.email}'}])
            graph.add(Mechanism(id=f'user:{node.serverId}:{user.id}:in', source=peer, target=node.key, **common))
            graph.add(Mechanism(id=f'user:{node.serverId}:{user.id}:out', source=node.key, target=peer, **common))


def syncOrgNode(graph: Graph, org: Org) -> str:
    key = f'org:{org.uuid}' if org.uuid else f'org-name:{org.name.strip().lower()}'
    if key not in graph.nodes:
        graph.nodes[key] = Node(key=key, kind=SYNC_ORG, label=org.name or org.uuid or 'Unknown organisation', org=org)
    return key


def orgVolume(syncOrgs: Optional[dict], org: Org) -> Optional[int]:
    """Requests made over 24 h by the sync users of an organisation (Usage monitoring), None when not measured"""
    if not isinstance(syncOrgs, dict) or not isinstance(syncOrgs.get('orgs'), list):
        return None
    for entry in syncOrgs['orgs']:
        if not isinstance(entry, dict):
            continue
        if (org.uuid and orgKey(entry.get('uuid')) == org.uuid) or \
                (not org.uuid and org.name and str(entry.get('name', '')).lower() == org.name.lower()):
            return entry.get('requests_24h')
    return 0
