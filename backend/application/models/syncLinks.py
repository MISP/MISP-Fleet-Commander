#!/usr/bin/env python3
"""Sync between two managed servers, set up from the Strategic View. An edge drawn from A to B means "events flow
from A to B": A pushes to B (an entry on A pointing at B, used with a new sync user on B), or B pulls from A (the
mirror), optionally both ways on the same entry.

This module plans, from stored data only (the map, the servers' last snapshots, their listed organisations): which
ends can be joined, what a link needs (organisations by UUID, a dedicated sync user and its key, the entry and its
settings), what it would carry (the flow engine with the link added), and what removing a link would stop. The writes
are a job (`syncLinkJob.py`), which checks everything again on the servers before its first write.

In the code, the server holding the entry is the **holder**, the one it points at (where the sync user lives) is the
**remote**. For "A pushes to B" the holder is A; for "B pulls from A" it is B."""

import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from application import redisModel
from application.DBModels import Server
from application.models import organisationDigests
from application.models import organisations as organisationModel
from application.models import topology as topologyModel
from application.models.flowConfig import normaliseUrl
from application.models.organisationDigests import normalisedName
from application.topology import whatIf
from application.topology.graph import EXTERNAL, SERVER_KINDS, SYNC_ORG, Graph, Link, Node, Org, settingValue
from application.topology.flow import DISTRIBUTIONS

KIND = 'sync_link'
MECHANISMS = ('push', 'pull')
EXTRAS = ('sightings', 'galaxy_clusters', 'analyst_data', 'collections')
EXTRA_LABELS = {'sightings': 'sightings', 'galaxy_clusters': 'galaxy clusters', 'analyst_data': 'analyst data',
                'collections': 'collections'}
# What the remote's sync user needs to store what is pushed to it
EXTRA_PERMISSIONS = {'sightings': 'perm_sighting', 'galaxy_clusters': 'perm_galaxy_editor',
                     'analyst_data': 'perm_analyst_data', 'collections': None}
PUSH_PERMISSIONS = {'perm_add': 'add events', 'perm_tagger': 'tag them'}
PERMISSION_LABELS = {'perm_sighting': 'add sightings', 'perm_galaxy_editor': 'edit galaxy clusters',
                     'perm_analyst_data': 'add analyst data', **PUSH_PERMISSIONS}
# The entry's flags per extra and direction (there is no `pull_sightings`: a pull always brings sightings)
EXTRA_FLAGS = {'push': {'sightings': 'push_sightings', 'galaxy_clusters': 'push_galaxy_clusters',
                        'analyst_data': 'push_analyst_data', 'collections': 'push_collections'},
               'pull': {'galaxy_clusters': 'pull_galaxy_clusters', 'analyst_data': 'pull_analyst_data',
                        'collections': 'pull_collections'}}
# "More options", MISP's defaults (off)
MORE_OPTIONS = ('caching_enabled', 'unpublish_event', 'publish_without_email', 'skip_proxy', 'remove_missing_tags')
OPTION_LABELS = {'caching_enabled': 'caching', 'unpublish_event': 'unpublish events',
                 'publish_without_email': 'publish without email', 'skip_proxy': 'skip proxy',
                 'remove_missing_tags': 'remove missing tags'}
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+$')
MAX_EMAIL_LENGTH = 255
MAX_NAME_LENGTH = 191
MAX_URL_LENGTH = 255
UNREACHABLE_RULES = {'unreachable': 'MFC could not reach it at its last refresh',
                     'auth_failed': "MFC's API key was refused there at its last refresh"}


class SyncLinkError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# Small readers

def flagOn(value) -> bool:
    return value is True or str(value).strip().lower() in ('1', 'true')


def queryResultOf(snapshot) -> dict:
    result = snapshot.get('query_result') if isinstance(snapshot, dict) else None
    return result if isinstance(result, dict) else {}


def setting(snapshot, name: str):
    return settingValue(queryResultOf(snapshot).get('serverSettings'), name)


def keyRole(snapshot) -> Optional[dict]:
    """The role of MFC's key on the server, as its last snapshot recorded it (`/users/view/me`)"""
    user = queryResultOf(snapshot).get('serverUser')
    role = user.get('Role') if isinstance(user, dict) else None
    return role if isinstance(role, dict) else None


def keyOrg(snapshot) -> Optional[dict]:
    """The organisation of MFC's key on the server (`org_id` of an entry it creates): `{id, uuid, name}`"""
    user = queryResultOf(snapshot).get('serverUser')
    org = user.get('Organisation') if isinstance(user, dict) else None
    if not isinstance(org, dict) or not org.get('uuid'):
        return None
    try:
        orgId = int(org.get('id'))
    except (TypeError, ValueError):
        orgId = None
    return {'id': orgId, 'uuid': str(org['uuid']).strip().lower(), 'name': str(org.get('name') or '')}


def syncRoles(snapshot) -> Optional[List[dict]]:
    """The server's sync roles (with sync permission, not admin), as its last refresh listed them; None if unknown"""
    section = queryResultOf(snapshot).get('syncUsers')
    roles = section.get('roles') if isinstance(section, dict) else None
    return [role for role in roles if isinstance(role, dict) and role.get('id') is not None] \
        if isinstance(roles, list) else None


def knownEmails(node: Node) -> Dict[str, object]:
    """Lowercased email → sync user, of the users of the server's sync roles"""
    return dict(node.config.usersByEmail) if node.config is not None else {}


def hostname(url: str) -> str:
    text = str(url or '').strip()
    if not text:
        return ''
    try:
        return (urlsplit(text if '://' in text else f'https://{text}').hostname or '').lower()
    except ValueError:
        return ''


def isLocalHost(host: str) -> bool:
    return host in ('', 'localhost', '::1', '0.0.0.0') or host.startswith('127.') or host.endswith('.localhost')


def orgListOf(server: Server) -> Optional[Dict[str, str]]:
    """UUID → name of the server's organisations as last listed (the Organisations tab's cache, else the digest kept
    for the fleet's comparison); None when none is kept"""
    cached = organisationModel.readCached(server)
    if cached is not None:
        return {org['uuid']: org.get('name') or '' for org in cached['organisations'] if org.get('uuid')}
    digest = organisationDigests.readDigest(server)
    return dict(digest['names']) if digest is not None else None


def label(graph: Graph, key: str) -> str:
    return graph.nodes[key].label if key in graph.nodes else key


# The pair

class End:
    """One end of a link to set up: the server, its node on the map and its last snapshot (slim copy)"""

    def __init__(self, server: Server, node: Optional[Node], snapshot: Optional[dict]):
        self.server = server
        self.node = node
        self.snapshot = snapshot

    @property
    def key(self) -> str:
        return f'server:{self.server.id}'

    @property
    def name(self) -> str:
        return self.node.label if self.node is not None else self.server.name

    @property
    def hostOrg(self) -> Optional[Org]:
        config = self.node.config if self.node is not None else None
        hostOrg = config.hostOrg if config is not None else None
        return hostOrg if hostOrg is not None and hostOrg.uuid else None


def endProblem(graph: Graph, node: Optional[Node], snapshot: Optional[dict], shown) -> Optional[str]:
    """Why this node can't be an end of a link set up from the map (S2), or None"""
    if node is None or node.key not in shown:
        return 'Not on this map'
    if node.kind == EXTERNAL:
        return "A server you don't manage: its admin would have to give you a key (not done from the map)"
    if node.kind == SYNC_ORG:
        return 'An organisation known only through a sync user, not a server'
    if node.kind not in SERVER_KINDS:
        return 'Not a server you manage'
    if not queryResultOf(snapshot):
        return 'No data yet: refresh it first'
    for reason in node.ringReasons:
        if reason.get('code') in UNREACHABLE_RULES:
            return UNREACHABLE_RULES[reason['code']]
    role = keyRole(snapshot)
    if role is None:
        return "Whether MFC's key is a site admin there is unknown: refresh it first"
    if not flagOn(role.get('perm_site_admin')):
        return "MFC's key isn't a site admin there: only a site admin can add sync entries and give a sync role"
    hostOrg = node.config.hostOrg if node.config is not None else None
    if hostOrg is None or not hostOrg.uuid:
        return 'Its host organisation (MISP.host_org_id) is not set or not known'
    return None


def mapOf(user, fleet_id: int) -> Tuple[object, Graph]:
    try:
        fleet = topologyModel.ownedFleet(user, fleet_id)
    except topologyModel.TopologyError as e:
        raise SyncLinkError(e.message, e.status)
    graph, _ = topologyModel.graphFor(user, fleet.id)
    return fleet, graph


def ends(user, fleet_id: int) -> dict:
    """Which nodes of the map can be an end of a link drawn on it, and why not: `{nodes: {key: {ok, reason}}}`"""
    _, graph = mapOf(user, fleet_id)
    shown = graph.onMap()
    managed = [graph.nodes[key] for key in shown if graph.nodes[key].kind in SERVER_KINDS]
    servers = {server.id: server for server in Server.query.filter(
        Server.id.in_([node.serverId for node in managed]), Server.user_id == user.id).all()}
    snapshots = dict(zip([node.serverId for node in managed],
                         redisModel.getServerInfosSlim([servers[node.serverId].uuid for node in managed
                                                        if node.serverId in servers]))) if managed else {}
    nodes = {}
    for key in sorted(shown):
        node = graph.nodes[key]
        if node.kind in SERVER_KINDS and node.serverId not in servers:
            reason = 'Not a server you manage'
        else:
            reason = endProblem(graph, node, snapshots.get(node.serverId), shown)
        nodes[key] = {'ok': reason is None, 'reason': reason}
    return {'nodes': nodes}


def loadEnd(user, graph: Graph, serverId) -> End:
    if isinstance(serverId, bool) or not isinstance(serverId, int):
        raise SyncLinkError('`source` and `target` must be server IDs')
    server = Server.query.filter_by(id=serverId, user_id=user.id).first()
    if server is None:
        raise SyncLinkError('Unknown server', 404)
    return End(server, graph.server(server.id), redisModel.getServerInfoSlim(server.uuid))


# The request

def boolean(body: dict, name: str, default: bool = False) -> bool:
    value = body.get(name, default)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise SyncLinkError(f'`{name}` must be true or false')
    return value


def optionalText(body: dict, name: str, limit: int) -> Optional[str]:
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise SyncLinkError(f'`{name}` must be a text of at most {limit} characters')
    return value.strip() or None


def booleans(body: dict, name: str, allowed) -> Dict[str, bool]:
    value = body.get(name) or {}
    if not isinstance(value, dict) or any(key not in allowed or not isinstance(flag, bool)
                                          for key, flag in value.items()):
        raise SyncLinkError(f"`{name}` must map some of {', '.join(allowed)} to true or false")
    return value


def parseRequest(body) -> dict:
    if not isinstance(body, dict):
        raise SyncLinkError('Expected `{source, target, mechanism, ...}`')
    mechanism = body.get('mechanism', 'push')
    if mechanism not in MECHANISMS:
        raise SyncLinkError('`mechanism` must be `push` or `pull`')
    roleId = body.get('role_id')
    if roleId is not None and (isinstance(roleId, bool) or not isinstance(roleId, int)):
        raise SyncLinkError('`role_id` must be a role ID')
    return {
        'source': body.get('source'), 'target': body.get('target'), 'mechanism': mechanism,
        'both': boolean(body, 'both'), 'paused': boolean(body, 'paused'),
        'email': optionalText(body, 'email', MAX_EMAIL_LENGTH), 'role_id': roleId,
        'url': optionalText(body, 'url', MAX_URL_LENGTH), 'name': optionalText(body, 'name', MAX_NAME_LENGTH),
        'extras': booleans(body, 'extras', EXTRAS), 'options': booleans(body, 'options', MORE_OPTIONS),
        'self_signed': body.get('self_signed') if isinstance(body.get('self_signed'), bool) else None,
        'internal': boolean(body, 'internal'),
    }


# Existing entries (S3)

def entriesBetween(holder: End, remote: End) -> List[Link]:
    config = holder.node.config if holder.node is not None else None
    return [link for link in (config.links if config is not None else []) if link.target == remote.key]


def flagsOf(link: Link) -> set:
    return {name for name in MECHANISMS if getattr(link, name)}


def neededFlags(mechanism: str, both: bool) -> set:
    return {mechanism} | ({'pull' if mechanism == 'push' else 'push'} if both else set())


def mechanismIdOf(holder: End, link: Link, kind: str) -> str:
    return f'{kind}:{holder.server.id}:{link.id}'


def linkBroken(link: Link) -> bool:
    from application.topology.graph import directionHealth
    levels = [directionHealth(link.health, direction)[0] for direction in MECHANISMS]
    return all(level == 'broken' for level in levels)


def existingPlan(holder: End, remote: End, mechanism: str, both: bool) -> dict:
    """How the holder's entries to the remote serve the request: `linked` (nothing to do), `edit` (turn flags on in
    the existing entry), `create` (no entry)"""
    needed = neededFlags(mechanism, both)
    found = entriesBetween(holder, remote)
    if not found:
        return {'kind': 'create'}
    entry = next((link for link in found if needed <= flagsOf(link)), None) or \
        next((link for link in found if flagsOf(link) & needed), None) or found[0]
    missing = sorted(needed - flagsOf(entry))
    base = {'link_id': entry.id, 'name': entry.name, 'url': entry.url, 'push': entry.push, 'pull': entry.pull,
            'duplicates': len(found) - 1}
    if not missing:
        return {'kind': 'linked', 'entry': base,
                'open': mechanismIdOf(holder, entry, 'push' if mechanism == 'push' else 'pull')}
    return {'kind': 'edit', 'entry': dict(base, turn_on=missing, broken=linkBroken(entry))}


def describeMechanism(source: End, target: End, mechanism: str) -> str:
    return f'{source.name} pushes to {target.name}' if mechanism == 'push' else f'{target.name} pulls from {source.name}'


def holderAndRemote(source: End, target: End, mechanism: str) -> Tuple[End, End]:
    return (source, target) if mechanism == 'push' else (target, source)


# The sync user (S4)

def roleChoices(snapshot) -> Optional[List[dict]]:
    roles = syncRoles(snapshot)
    if roles is None:
        return None
    return [{'id': role['id'], 'name': role.get('name') or f"#{role['id']}",
             **{name: role.get(name) for name in ('perm_add', 'perm_tagger', 'perm_sighting', 'perm_galaxy_editor',
                                                  'perm_analyst_data', 'perm_publish', 'perm_sync_internal')}}
            for role in roles]


def defaultRole(roles: List[dict]) -> Optional[dict]:
    if not roles:
        return None
    named = [role for role in roles if role['name'].strip().lower() == 'sync user']
    complete = [role for role in roles if all(role.get(name) is True
                                              for name in ('perm_add', 'perm_tagger', 'perm_sighting'))]
    return (named or complete or roles)[0]


def defaultEmail(holder: End, remote: End) -> str:
    """`sync@<holder's host>`, then `sync+2@…`, … when the remote has it already"""
    config = holder.node.config if holder.node is not None else None
    host = hostname(setting(holder.snapshot, 'MISP.external_baseurl') or '') or \
        hostname(setting(holder.snapshot, 'MISP.baseurl') or '') or hostname(holder.server.url) or \
        (config.baseUrl if config is not None and config.baseUrl else '') or 'misp.invalid'
    taken = knownEmails(remote.node)
    email, n = f'sync@{host}', 2
    while email.lower() in taken:
        email, n = f'sync+{n}@{host}', n + 1
    return email


def roleWarnings(role: dict, remote: End, push: bool) -> List[dict]:
    warnings = []
    if push:
        missing = [label for name, label in PUSH_PERMISSIONS.items() if role.get(name) is False]
        if missing:
            warnings.append({'code': 'role_cannot_store', 'message': f"The role \"{role['name']}\" on {remote.name} "
                             f"may not {' or '.join(missing)}: what is pushed would be refused"})
        if role.get('perm_publish') is False:
            warnings.append({'code': 'role_cannot_publish', 'message': f"The role \"{role['name']}\" on "
                             f"{remote.name} may not publish: pushed events arrive unpublished and go no further"})
    if any(role.get(name) is None for name in ('perm_add', 'perm_tagger', 'perm_sighting')):
        warnings.append({'code': 'role_permissions_unknown', 'message': f"Some permissions of \"{role['name']}\" "
                         f"are known only after {remote.name}'s next refresh"})
    return warnings


# Organisations (S5)

def organisationState(org: Org, there: End, local: bool) -> dict:
    """Whether the organisation is on the server, by UUID: `present`, `missing` (created by the job), `clash` (its
    name belongs to another UUID there: blocked) or `unknown` (not listed lately: checked when the job runs)"""
    entry = {'server': there.key, 'uuid': org.uuid, 'name': org.name, 'local': local, 'name_there': None,
             'holder_uuid': None}
    listed = orgListOf(there.server)
    if listed is None:
        return dict(entry, state='unknown')
    if org.uuid in listed:
        nameThere = listed[org.uuid]
        return dict(entry, state='present',
                    name_there=nameThere if normalisedName(nameThere) != normalisedName(org.name) else None)
    clash = next((uuid for uuid, name in listed.items() if normalisedName(name) == normalisedName(org.name)), None)
    if clash is not None:
        return dict(entry, state='clash', holder_uuid=clash)
    return dict(entry, state='missing')


def write(action: str, text: str, detail: str = '') -> dict:
    """One item of "What will be written": `action` (create, use, change, test, blocked, none) says what kind"""
    return {'action': action, 'text': text, 'detail': detail}


def organisationWrite(entry: dict, server: str, origin: str) -> dict:
    kind = 'local' if entry['local'] else 'external'
    name = entry['name']
    if entry['state'] == 'present':
        named = f", named \"{entry['name_there']}\"" if entry['name_there'] else ''
        return write('use', f'Use the organisation {name}', f'Already there{named}')
    if entry['state'] == 'missing':
        return write('create', f'Create the organisation {name}', f'{kind.capitalize()}, same UUID as on {origin}')
    if entry['state'] == 'unknown':
        return write('create', f'Create the organisation {name} if it is missing',
                     f'{kind.capitalize()}, same UUID as on {origin}; checked when the job runs')
    return write('blocked', f"Can't use the organisation {name}",
                 f'Its name belongs to another organisation on {server}')


# The entry's URL (S6) and settings (S7)

def urlChoices(remote: End) -> List[dict]:
    """The URLs the holder may reach the remote at: what the remote says it is (external, then base URL), then the URL
    MFC uses; empty and local ones left out, one per normalised URL"""
    candidates = [('external_baseurl', f"{remote.name}'s external URL", setting(remote.snapshot, 'MISP.external_baseurl')),
                  ('baseurl', f"{remote.name}'s base URL", setting(remote.snapshot, 'MISP.baseurl')),
                  ('mfc', 'the URL MFC uses', remote.server.url)]
    choices, seen = [], set()
    for source, text, value in candidates:
        url = str(value or '').strip().rstrip('/')
        if not url or isLocalHost(hostname(url)) or not re.match(r'^https?://', url, re.IGNORECASE):
            continue
        key = normaliseUrl(url)
        if key in seen:
            continue
        seen.add(key)
        choices.append({'url': url, 'source': source, 'label': text})
    return choices


def extrasOf(request: dict, role: Optional[dict], push: bool, pull: bool) -> Dict[str, dict]:
    """Each extra: `{on, available, reason}`. The remote's role gates the push direction only (a pull reads)"""
    extras = {}
    for name in EXTRAS:
        permission = EXTRA_PERMISSIONS[name]
        refused = push and role is not None and permission is not None and role.get(permission) is False
        wanted = request['extras'].get(name, True)
        why = f"The role \"{role['name']}\" may not {PERMISSION_LABELS[permission]}" if refused else None
        if name == 'sightings' and not push:
            extras[name] = {'on': True, 'available': False, 'reason': 'A pull always brings sightings'}
        elif refused and (name == 'sightings' or not pull):
            extras[name] = {'on': False, 'available': False, 'reason': why}
        elif refused:
            extras[name] = {'on': wanted, 'available': True, 'reason': f'{why}: pulled only'}
        else:
            extras[name] = {'on': wanted, 'available': True, 'reason': None}
    return extras


def entryFlags(push: bool, pull: bool, extras: Dict[str, dict], role: Optional[dict], paused: bool) -> dict:
    flags = {'push': push and not paused, 'pull': pull and not paused}
    for direction, on in (('push', push), ('pull', pull)):
        for name, flag in EXTRA_FLAGS[direction].items():
            permission = EXTRA_PERMISSIONS[name]
            allowed = direction == 'pull' or role is None or not permission or role.get(permission) is not False
            flags[flag] = bool(on and extras[name]['on'] and allowed)
    return flags


def andList(items: List[str]) -> str:
    """`a`, `a and b`, `a, b and c`"""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ''


def entryWrite(entry: dict, flags: dict, paused: bool) -> dict:
    ways = [name for name in MECHANISMS if entry[name]]
    if paused:
        what = f"Created paused: {andList(ways)} off until you turn {'them' if len(ways) > 1 else 'it'} on"
    else:
        what = f"{andList([{'push': 'pushes', 'pull': 'pulls'}[name] for name in ways]).capitalize()} events"
        extras = [EXTRA_LABELS[name] for name in EXTRAS
                  if any(flags.get(EXTRA_FLAGS[direction].get(name, '')) for direction in MECHANISMS)]
        if extras:
            what += f', with {andList(extras)}'
    options = [OPTION_LABELS[name] for name in MORE_OPTIONS if entry['options'].get(name)]
    if options:
        what += f'. Also: {andList(options)}'
    return write('create', f"Create the entry \"{entry['name']}\"", f"To {entry['url'] or '(no URL)'}. {what}")


# The preview's flow parts (S8)

def proposalFor(graph: Graph, holder: End, remote: End, push: bool, pull: bool, email: str, role: Optional[dict],
                internal: bool, entry: dict) -> whatIf.Proposal:
    owner = keyOrg(holder.snapshot)
    holderOrg = holder.hostOrg or Org(None)
    localOrg = Org(owner['uuid'], owner['name']) if owner else holderOrg
    config = holder.node.config
    return whatIf.Proposal(
        holder=holder.key, remote=remote.key, push=push, pull=pull,
        localOrg=localOrg, localOrgId=owner['id'] if owner else config.hostOrgId,
        remoteOrg=remote.hostOrg or Org(None),
        remoteOrgId=config.hostOrgId if internal else None,
        userEmail=email, userOrg=holderOrg, userRole=role, internal=internal,
        unpublishEvent=bool(entry['options'].get('unpublish_event')), name=entry['name'], url=entry['url'])


def editProposal(holder: End, remote: End, link: Link, turnOn: List[str]) -> whatIf.Proposal:
    """The existing entry with flags turned on, as a proposal for the overlay (its sync user exists already)"""
    return whatIf.Proposal(holder=holder.key, remote=remote.key, push='push' in turnOn, pull='pull' in turnOn,
                           localOrg=link.org, localOrgId=link.orgId, remoteOrg=link.remoteOrg,
                           remoteOrgId=link.remoteOrgId, userEmail=link.remoteUser.email,
                           userOrg=link.remoteUser.org, internal=link.internal,
                           unpublishEvent=link.unpublishEvent, name=link.name, url=link.url,
                           outExtras=list(link.outExtras), inExtras=list(link.inExtras), existing=link)


def preview(graph: Graph, fleet, user, proposals: List[whatIf.Proposal]) -> Tuple[dict, list, Graph]:
    after = whatIf.overlay(graph, add=proposals)
    newIds = {mechanismId for mechanismId in after.mechanisms if mechanismId.startswith('new:')}
    reach = whatIf.reachDiff(graph, after, newIds)
    conflicts = whatIf.conflictsCarried(after, organisationDigests.fleetFindings(fleet.id, user.id), newIds)
    return reach, conflicts, after


def lowerLines(graph: Graph, lower: List[dict]) -> List[str]:
    """One line per new mechanism on its sender's lower distributions"""
    lines = []
    for mechanismId in sorted({entry['mechanism'] for entry in lower}):
        parts = []
        for entry in [entry for entry in lower if entry['mechanism'] == mechanismId]:
            name = f"\"{DISTRIBUTIONS[entry['distribution']]}\""
            if entry['result'] == 'stops':
                parts.append(f'{name} not sent')
            elif entry['stored'] and entry['stored'][0] != entry['distribution']:
                parts.append(f"{name} stored as \"{DISTRIBUTIONS[entry['stored'][0]]}\"")
            else:
                parts.append(f'{name} kept')
        lines.append({'mechanism': mechanismId, 'text': '; '.join(parts)})
    return lines


# The plan

def plan(user, fleet_id: int, body) -> dict:
    """What drawing an edge from `source` to `target` would write and carry. Nothing is asked from the servers"""
    request = parseRequest(body)
    fleet, graph = mapOf(user, fleet_id)
    shown = graph.onMap()
    source, target = loadEnd(user, graph, request['source']), loadEnd(user, graph, request['target'])
    blockers, warnings, notes = [], [], []
    if source.server.id == target.server.id:
        raise SyncLinkError('A server cannot sync with itself')
    for end in (source, target):
        problem = endProblem(graph, end.node, end.snapshot, shown)
        if problem is not None:
            blockers.append({'code': 'end', 'server': end.key, 'message': f'{end.name}: {problem}'})
    mechanism, both = request['mechanism'], request['both']
    holder, remote = holderAndRemote(source, target, mechanism)
    answer = {
        'source': source.key, 'target': target.key, 'holder': holder.key, 'remote': remote.key,
        'mechanism': mechanism, 'both': both, 'paused': request['paused'],
        'title': describeMechanism(source, target, mechanism) + (' (both ways)' if both else ''),
        'blockers': blockers, 'warnings': warnings, 'notes': notes, 'alternatives': [], 'already': [],
    }
    if any(end.node is None or end.node.config is None for end in (source, target)):
        return dict(answer, kind='blocked')

    # What already carries events between them
    for mechanismId, edge in ((m.id, graph.edgeOf(m)) for m in graph.incoming.get(target.key, ())
                              if m.source == source.key):
        found = graph.mechanisms[mechanismId]
        answer['already'].append({'mechanism': mechanismId, 'edge': edge.id, 'kind': found.kind,
                                  'level': found.level, 'inferred': found.inferred})
    existing = existingPlan(holder, remote, mechanism, both)
    other = 'pull' if mechanism == 'push' else 'push'
    otherHolder, otherRemote = holderAndRemote(source, target, other)
    otherExisting = existingPlan(otherHolder, otherRemote, other, both)
    if existing['kind'] == 'create' and otherExisting['kind'] != 'create':
        entry = otherExisting['entry']
        answer['alternatives'].append({
            'mechanism': other, 'kind': otherExisting['kind'],
            'title': describeMechanism(source, target, other),
            'message': f"{describeMechanism(source, target, other)} ({otherHolder.name}'s existing entry "
                       f"\"{entry['name']}\", no new user or key)" if otherExisting['kind'] == 'edit' else
                       f"{describeMechanism(source, target, other)} already ({otherHolder.name}'s entry "
                       f"\"{entry['name']}\")"})

    if existing['kind'] == 'linked':
        return dict(answer, kind='linked', entry=existing['entry'], open=existing['open'])
    if existing['kind'] == 'edit':
        return editPlan(answer, graph, fleet, user, holder, remote, existing['entry'])
    return createPlan(answer, graph, fleet, user, request, holder, remote)


def editPlan(answer: dict, graph: Graph, fleet, user, holder: End, remote: End, entry: dict) -> dict:
    link = holder.node.config.linksById[entry['link_id']]
    turnOn = entry['turn_on']
    if entry['broken']:
        answer['warnings'].append({'code': 'entry_broken', 'message': f"The last test of {holder.name}'s entry "
                                   f"\"{entry['name']}\" failed: it won't carry anything until that is fixed"})
    if entry['duplicates']:
        answer['notes'].append({'code': 'duplicates', 'message': f"{holder.name} has {entry['duplicates'] + 1} "
                                f"entries for {remote.name}: this one is changed"})
    answer['writes'] = [
        {'server': holder.key, 'name': holder.name, 'lines': [
            write('change', f"Turn {' and '.join(turnOn)} on in the entry \"{entry['name']}\"",
                  'Its other settings stay as they are'),
            write('test', 'Test the link')]},
        {'server': remote.key, 'name': remote.name, 'lines': [write('none', 'Nothing changes here')]}]
    reach, conflicts, _ = preview(graph, fleet, user, [editProposal(holder, remote, link, turnOn)])
    answer.update(kind='edit', entry=entry, reach=reach, conflicts=conflicts, lower=lowerLines(graph, reach['lower']))
    return answer


def createPlan(answer: dict, graph: Graph, fleet, user, request: dict, holder: End, remote: End) -> dict:
    blockers, warnings, notes = answer['blockers'], answer['warnings'], answer['notes']
    mechanism, both, paused = request['mechanism'], request['both'], request['paused']
    push = mechanism == 'push' or both
    pull = mechanism == 'pull' or both

    # The sync user on the remote
    roles = roleChoices(remote.snapshot)
    role = None
    if roles is None:
        blockers.append({'code': 'roles_unknown', 'server': remote.key,
                         'message': f"{remote.name}'s sync roles are not known: refresh it first"})
    elif not roles:
        blockers.append({'code': 'no_sync_role', 'server': remote.key, 'message': f"{remote.name} has no sync role "
                         f"(a role with the sync permission that isn't an admin role): add one there first"})
    else:
        role = next((known for known in roles if known['id'] == request['role_id']), None) \
            if request['role_id'] is not None else defaultRole(roles)
        if role is None:
            raise SyncLinkError(f'{remote.name} has no such sync role')
        warnings.extend(roleWarnings(role, remote, push))
    email = request['email'] or defaultEmail(holder, remote)
    if not EMAIL_RE.match(email):
        blockers.append({'code': 'email', 'server': remote.key, 'message': f'"{email}" is not an email address'})
    elif email.lower() in knownEmails(remote.node):
        blockers.append({'code': 'email_taken', 'server': remote.key,
                         'message': f'{remote.name} already has {email}: choose another'})
    holderOrg = holder.hostOrg or Org(None)
    sameOrg = sorted(known.email for known in knownEmails(remote.node).values()
                     if known.org.uuid == holderOrg.uuid and not known.disabled)
    if sameOrg:
        notes.append({'code': 'org_has_sync_user', 'message': f"{remote.name} already has {', '.join(sameOrg)} in "
                      f"{holderOrg.name or 'its organisation'}; this link gets its own"})
    advanced = setting(remote.snapshot, 'Security.advanced_authkeys')
    validity = setting(remote.snapshot, 'Security.advanced_authkeys_validity')
    key = {'advanced': None if advanced is None else flagOn(advanced),
           'validity_days': int(validity) if str(validity or '').strip().isdigit() and int(validity) > 0 else None}

    # Organisations, by UUID
    organisations = []
    if holder.hostOrg is not None and remote.hostOrg is not None:
        organisations = [organisationState(holder.hostOrg, remote, local=True),
                         organisationState(remote.hostOrg, holder, local=False)]
    for entry in organisations:
        if entry['state'] == 'clash':
            there = holder if entry['server'] == holder.key else remote
            blockers.append({'code': 'org_clash', 'server': there.key, 'uuid': entry['uuid'],
                             'holder_uuid': entry['holder_uuid'], 'name': entry['name'],
                             'message': f"{there.name} has another organisation named \"{entry['name']}\" (UUID "
                                        f"{entry['holder_uuid']}): MISP would refuse to create this one, and using the "
                                        f"other would give events a wrong owner. Align them first"})

    # The entry
    urls = urlChoices(remote)
    url = request['url'] or (urls[0]['url'] if urls else '')
    if not url:
        blockers.append({'code': 'url', 'server': remote.key,
                         'message': f'No URL to reach {remote.name} at: give one'})
    elif not re.match(r'^https?://\S+$', url, re.IGNORECASE):
        blockers.append({'code': 'url', 'server': remote.key, 'message': 'The URL must start with http:// or https://'})
    else:
        for link in holder.node.config.links:
            if normaliseUrl(link.url) == normaliseUrl(url) and link.target != remote.key:
                blockers.append({'code': 'url_taken', 'server': holder.key, 'link_id': link.id,
                                 'message': f"{holder.name} already has an entry for this URL (\"{link.name}\"): "
                                            f"MFC never adds a second one"})
                break
    sameHostOrg = holder.hostOrg is not None and remote.hostOrg is not None and \
        holder.hostOrg.uuid == remote.hostOrg.uuid
    internal = request['internal'] and sameHostOrg
    extras = extrasOf(request, role, push, pull)
    options = {name: bool(request['options'].get(name, False)) for name in MORE_OPTIONS}
    entry = {
        'name': request['name'] or remote.server.name, 'url': url, 'urls': urls, 'push': push, 'pull': pull,
        'extras': extras, 'options': options,
        'self_signed': request['self_signed'] if request['self_signed'] is not None else bool(remote.server.skip_ssl),
        'internal': {'on': internal, 'offered': sameHostOrg,
                     'reason': None if sameHostOrg else 'Only between servers of the same host organisation'},
    }
    flags = entryFlags(push, pull, extras, role, paused)
    notes.append({'code': 'unfiltered', 'message': f"No filter rules: everything {holder.name if push else remote.name} "
                  f"shares beyond its own organisation can reach {remote.name if push else holder.name}. "
                  f"Add rules on the new link right after, or start it paused"})

    keyDetail = 'An advanced auth key, with a comment naming this setup' if key['advanced'] else "The user's own key"
    if key['validity_days']:
        keyDetail += f", valid {key['validity_days']} days ({remote.name}'s limit)"
    keyDetail += '. It goes straight into the entry: never shown, never kept by MFC'
    remoteLines = [organisationWrite(entry_, remote.name, holder.name) for entry_ in organisations
                   if entry_['server'] == remote.key]
    remoteLines += [write('create', f'Create the sync user {email}',
                          f"Role \"{role['name'] if role else '?'}\", in {holderOrg.name or 'its organisation'}. "
                          f"No email is sent"),
                    write('create', 'Create its API key', keyDetail)]
    holderLines = [organisationWrite(entry_, holder.name, remote.name) for entry_ in organisations
                   if entry_['server'] == holder.key]
    holderLines += [entryWrite(entry, flags, paused),
                    write('test', 'Test the link', 'The entry is read back first, then tested like any link')]
    answer['writes'] = [{'server': remote.key, 'name': remote.name, 'lines': remoteLines},
                        {'server': holder.key, 'name': holder.name, 'lines': holderLines}]
    answer.update(kind='create', entry=entry, flags=flags, organisations=organisations, key=key,
                  user={'email': email, 'role': role, 'roles': roles or [], 'org': holderOrg.to_dict()})
    proposal = proposalFor(graph, holder, remote, push, pull, email, role, internal, entry)
    reach, conflicts, _ = preview(graph, fleet, user, [proposal])
    answer.update(reach=reach, conflicts=conflicts, lower=lowerLines(graph, reach['lower']))
    return answer


def approved(plan: dict) -> dict:
    """What the job needs of a create plan: never more than what can be shown (no key ever)"""
    entry = plan['entry']
    return {
        'action': 'create', 'mechanism': plan['mechanism'], 'both': plan['both'], 'paused': plan['paused'],
        'source': plan['source'], 'target': plan['target'], 'title': plan['title'],
        'holder': int(plan['holder'].split(':')[1]), 'remote': int(plan['remote'].split(':')[1]),
        'entry': {'name': entry['name'], 'url': entry['url'], 'self_signed': bool(entry['self_signed']),
                  'internal': bool(entry['internal']['on']), **plan['flags'],
                  **{name: bool(on) for name, on in entry['options'].items()}},
        'user': {'email': plan['user']['email'], 'role_id': plan['user']['role']['id'],
                 'role_name': plan['user']['role']['name']},
        'organisations': [{'server': int(org['server'].split(':')[1]), 'uuid': org['uuid'], 'name': org['name'],
                           'local': org['local'], 'expected': org['state']} for org in plan['organisations']],
    }


# Starting a setup

def lockedOut(serverIds) -> None:
    from application.models import syncLinkJob
    if syncLinkJob.isLocked(serverIds):
        raise SyncLinkError('A setup or removal of this link is running: wait for it to end', 409)


def startJob(user, fleet, servers: List[Server], params: dict, title: str):
    import application.models.jobs as jobModel
    from application.models import userJobs
    job = jobModel.create(user, KIND, servers, params=params, title=title, fleet=fleet)
    try:
        return userJobs.enqueue(job)
    except userJobs.JobError as e:
        raise SyncLinkError(e.message, e.status)


def serverOf(user, key: str) -> Optional[Server]:
    if not isinstance(key, str) or not key.startswith('server:'):
        return None
    return Server.query.filter_by(id=int(key.split(':')[1]), user_id=user.id).first()


def create(user, fleet_id: int, body):
    """Plan again (never trusting what the browser holds) and queue the job of a `create` or `edit` plan"""
    planned = plan(user, fleet_id, body)
    if planned['blockers']:
        raise SyncLinkError(planned['blockers'][0]['message'], 409)
    if planned['kind'] == 'linked':
        raise SyncLinkError(f"{planned['title']} already: nothing to do", 409)
    if planned['kind'] not in ('create', 'edit'):
        raise SyncLinkError('Nothing can be set up between these servers', 409)
    fleet = topologyModel.ownedFleet(user, fleet_id)
    holder, remote = serverOf(user, planned['holder']), serverOf(user, planned['remote'])
    lockedOut([holder.id, remote.id])
    if planned['kind'] == 'edit':
        entry = planned['entry']
        params = {'action': 'edit', 'holder': holder.id, 'remote': remote.id, 'link_id': int(entry['link_id']),
                  'entry_name': entry['name'], 'set': {flag: True for flag in entry['turn_on']},
                  'title': planned['title']}
        return startJob(user, fleet, [holder], params,
                        f"Turn {' and '.join(entry['turn_on'])} on: {planned['title']}")
    params = approved(planned)
    params['remote_urls'] = sorted(({normaliseUrl(choice['url']) for choice in planned['entry']['urls']} |
                                    {normaliseUrl(remote.url)}) - {''})
    return startJob(user, fleet, [remote, holder], params, f"Set up sync: {planned['title']}")


# Removing a link (S12)

def entryMechanisms(graph: Graph, holderKey: str, linkId) -> list:
    return sorted((mechanism for mechanism in graph.mechanisms.values()
                   if mechanism.owner == holderKey and mechanism.kind in MECHANISMS and mechanism.link is not None
                   and mechanism.link.id == str(linkId)), key=lambda mechanism: mechanism.id)


def impactOf(graph: Graph, mechanisms: list) -> dict:
    ids = {mechanism.id for mechanism in mechanisms if mechanism.events}
    if not ids:
        return {'stops': [], 'outside': [], 'still': [], 'sources': []}
    return whatIf.lossDiff(graph, whatIf.overlay(graph, remove=[mechanism.id for mechanism in mechanisms]), ids)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count != 1 else ''}"


def rulesSummary(link: Link) -> List[str]:
    """What the entry's filter rules hold, in a few words per direction"""
    summary = []
    for direction, rules in (('push', link.pushRules), ('pull', link.pullRules)):
        if not rules:
            continue
        parts = []
        tags = len(rules.tagsOr.display) + len(rules.tagsNot.display)
        orgs = len(rules.orgsOr.display) + len(rules.orgsNot.display)
        if tags:
            parts.append(plural(tags, 'tag'))
        if orgs:
            parts.append(plural(orgs, 'organisation'))
        if rules.typeFilters:
            parts.append('type filters')
        if rules.urlParams:
            parts.append('URL parameters')
        summary.append(f"{direction} rules: {', '.join(parts) or 'set'}")
    return summary


def settingsSummary(link: Link) -> List[str]:
    on = [name for name in MECHANISMS if getattr(link, name)]
    on += [EXTRA_LABELS.get(name, name) for name in link.outExtras + link.inExtras]
    if link.internal:
        on.append('internal')
    if link.unpublishEvent:
        on.append('unpublish events')
    return list(dict.fromkeys(on))


def userPlan(graph: Graph, holderNode: Node, link: Link, remoteNode: Optional[Node]) -> dict:
    """What happens to the sync user the entry uses on the other side: disabled (never deleted) when it is ours to
    disable and nothing else we know uses it; else left, and why"""
    email = link.remoteUser.email
    who = email or 'the sync user'
    if remoteNode is None or remoteNode.kind not in SERVER_KINDS or remoteNode.config is None:
        name = remoteNode.label if remoteNode is not None else 'the remote'
        return {'action': 'none', 'reason': 'not_managed', 'email': email,
                'message': f"{name} isn't managed here: its admin should disable {who} there"}
    if not email:
        return {'action': 'none', 'reason': 'unknown', 'email': '',
                'message': f'No link test named the user this entry uses: no user is disabled on {remoteNode.label}'}
    user = remoteNode.config.usersByEmail.get(email.lower())
    if user is None:
        return {'action': 'none', 'reason': 'not_found', 'email': email,
                'message': f"{email} isn't among {remoteNode.label}'s sync users (as last refreshed): nothing is "
                           f"disabled there"}
    if user.disabled:
        return {'action': 'none', 'reason': 'disabled', 'email': email, 'message': f'{email} is disabled already'}
    shared = [f'{node.label} ("{other.name}")' for node in graph.nodes.values()
              if node.managed and node.config is not None for other in node.config.links
              if other.target == remoteNode.key and other.remoteUser.email.lower() == email.lower()
              and not (node.key == holderNode.key and other.id == link.id)]
    if shared:
        return {'action': 'none', 'reason': 'shared', 'email': email,
                'message': f"{email} is also used by {', '.join(shared)}: left enabled"}
    return {'action': 'disable', 'id': user.id, 'email': email, 'server': remoteNode.key,
            'message': f'{email} is disabled on {remoteNode.label} (it can be enabled again)'}


def objectLine(item: dict) -> str:
    from application.models.syncLinkJob import OBJECT_LABELS
    named = f" {item['label']}" if item.get('label') else ''
    return f"delete the {OBJECT_LABELS[item['object']]}{named} it created (#{item['id']})"


def changesOf(graph: Graph, objects: List[dict]) -> List[dict]:
    changes: Dict[str, List[str]] = {}
    for item in objects:
        changes.setdefault(f"server:{item['server']}", []).append(objectLine(item))
    return [{'server': key, 'name': label(graph, key), 'lines': lines} for key, lines in changes.items()]


def removalOf(user, fleet_id: int, mechanismId):
    if not isinstance(mechanismId, str):
        raise SyncLinkError('`mechanism` must be the ID of a push or pull of a sync entry')
    fleet, graph = mapOf(user, fleet_id)
    mechanism = graph.mechanisms.get(mechanismId)
    if mechanism is None:
        raise SyncLinkError('Unknown link: refresh the map', 404)
    if mechanism.kind not in MECHANISMS or mechanism.link is None:
        raise SyncLinkError('Only a sync entry can be removed here: a sync user is disabled from Remote '
                            'administration')
    holderNode = graph.nodes[mechanism.owner]
    if holderNode.kind not in SERVER_KINDS or serverOf(user, holderNode.key) is None:
        raise SyncLinkError('Only an entry of a server you manage can be removed', 404)
    link = mechanism.link
    return fleet, graph, mechanism, link, holderNode, graph.nodes.get(link.target)


STAYS = ['events already synced, on both sides', 'the organisations on both sides']
STAYS_AFTER_UNDO = ['events already synced, on both sides',
                    'organisations that were there before the setup, and any MISP keeps because they are in use']


def removePlan(user, fleet_id: int, body) -> dict:
    """What removing the entry behind a push or pull mechanism would stop, change and lose (`{mechanism}`)"""
    from application.models import syncLinkJob
    mechanismId = body.get('mechanism') if isinstance(body, dict) else None
    fleet, graph, mechanism, link, holderNode, remoteNode = removalOf(user, fleet_id, mechanismId)
    mechanisms = entryMechanisms(graph, holderNode.key, link.id)
    carrying = [known for known in mechanisms if known.events]
    remoteLabel = remoteNode.label if remoteNode is not None else link.name
    answer = {
        'mechanism': mechanism.id, 'kind': 'delete', 'holder': holderNode.key, 'remote': link.target,
        'holder_name': holderNode.label, 'remote_name': remoteLabel,
        'entry': {'id': link.id, 'name': link.name, 'url': link.url, 'push': link.push, 'pull': link.pull,
                  'settings': settingsSummary(link), 'rules': rulesSummary(link)},
        'impact': impactOf(graph, mechanisms),
        'broken_now': bool(carrying) and all(known.level == 'broken' for known in carrying),
        'others': [{'mechanism': known.id, 'kind': known.kind} for known in carrying if known.id != mechanism.id],
        'soft': None, 'setup': None, 'user': None,
    }
    if mechanism.events and len(carrying) > 1:
        answer['soft'] = {'flag': mechanism.kind, 'label': f'Turn {mechanism.kind} off instead (keeps the entry)',
                          'impact': impactOf(graph, [mechanism])}
    setup = syncLinkJob.setupOf(user, holderNode.serverId, link.id)
    if setup is not None:
        objects = syncLinkJob.createdObjects(setup)
        answer.update(kind='undo', setup={'job_id': setup.id, 'title': setup.title, 'created': setup.created,
                                          'objects': objects},
                      changes=changesOf(graph, objects), stays=STAYS_AFTER_UNDO, confirm='Undo this setup')
        return answer
    userSide = userPlan(graph, holderNode, link, remoteNode)
    changes = [{'server': holderNode.key, 'name': holderNode.label,
                'lines': [f"delete the entry \"{link.name}\" (#{link.id})"]}]
    if userSide['action'] == 'disable':
        changes.append({'server': userSide['server'], 'name': remoteLabel,
                        'lines': [f"disable {userSide['email']} (it can be enabled again)"]})
    else:
        changes.append({'server': link.target, 'name': remoteLabel, 'lines': [userSide['message']]})
    answer.update(user=userSide, changes=changes, stays=STAYS,
                  confirm=f"Delete entry and disable {userSide['email']}" if userSide['action'] == 'disable'
                  else 'Delete entry')
    return answer


def remove(user, fleet_id: int, body):
    """Queue the removal planned by `removePlan` (planned again here): `{mechanism, mode: delete | turn_off}`"""
    mode = body.get('mode', 'delete') if isinstance(body, dict) else None
    if mode not in ('delete', 'turn_off'):
        raise SyncLinkError('`mode` must be `delete` or `turn_off`')
    planned = removePlan(user, fleet_id, body)
    fleet = topologyModel.ownedFleet(user, fleet_id)
    holder = serverOf(user, planned['holder'])
    entry = planned['entry']
    if mode == 'turn_off':
        if planned['soft'] is None:
            raise SyncLinkError('This entry carries nothing else: delete it, or edit it from the link panel', 409)
        lockedOut([holder.id])
        flag = planned['soft']['flag']
        params = {'action': 'edit', 'holder': holder.id, 'link_id': int(entry['id']), 'entry_name': entry['name'],
                  'set': {flag: False}}
        return startJob(user, fleet, [holder], params, f"Turn {flag} off in \"{entry['name']}\" on {holder.name}")
    if planned['kind'] == 'undo':
        return undo(user, fleet_id, {'job_id': planned['setup']['job_id']})
    userSide = planned['user']
    remote = serverOf(user, userSide.get('server')) if userSide['action'] == 'disable' else None
    lockedOut([holder.id] + ([remote.id] if remote is not None else []))
    params = {'action': 'remove', 'holder': holder.id, 'link_id': int(entry['id']), 'entry_name': entry['name'],
              'remote': remote.id if remote is not None else None,
              'user': {'id': userSide['id'], 'email': userSide['email']} if remote is not None else None}
    return startJob(user, fleet, [holder] + ([remote] if remote is not None else []), params,
                    f"Remove the sync entry \"{entry['name']}\" on {holder.name}")


def setupJob(user, jobId):
    from application.DBModels import Job
    job = Job.query.filter_by(id=jobId, user_id=user.id).first() if isinstance(jobId, str) else None
    if job is None or job.kind != KIND or (job.params or {}).get('action') != 'create':
        raise SyncLinkError('Unknown setup', 404)
    if job.status in ('queued', 'running'):
        raise SyncLinkError('This setup is still running', 409)
    return job


def undoPlan(user, fleet_id: int, body) -> dict:
    """What undoing a setup deletes (`{job_id}`), and what that would stop when its entry is on the map"""
    from application.models import syncLinkJob
    job = setupJob(user, body.get('job_id') if isinstance(body, dict) else None)
    _, graph = mapOf(user, fleet_id)
    objects = syncLinkJob.createdObjects(job)
    entry = next((item for item in objects if item['object'] == 'entry'), None)
    mechanisms = entryMechanisms(graph, f"server:{job.secret_params['holder']}", entry['id']) if entry else []
    return {'kind': 'undo', 'setup': {'job_id': job.id, 'title': job.title, 'created': job.created,
                                      'objects': objects},
            'impact': impactOf(graph, mechanisms), 'changes': changesOf(graph, objects), 'stays': STAYS_AFTER_UNDO,
            'confirm': 'Undo this setup'}


def undo(user, fleet_id: int, body):
    """Queue the undo of a setup: everything it created, newest first (`{job_id}`)"""
    from application.models import syncLinkJob
    job = setupJob(user, body.get('job_id') if isinstance(body, dict) else None)
    fleet = topologyModel.ownedFleet(user, fleet_id)
    objects = syncLinkJob.createdObjects(job)
    if not objects:
        raise SyncLinkError('This setup left nothing to undo', 409)
    params = job.secret_params
    servers = [server for server in (Server.query.filter_by(id=serverId, user_id=user.id).first()
                                     for serverId in (params['remote'], params['holder'])) if server is not None]
    if len(servers) != 2:
        raise SyncLinkError('A server of this setup was deleted', 409)
    lockedOut([server.id for server in servers])
    return startJob(user, fleet, servers, {'action': 'undo', 'setup_job': job.id, 'holder': params['holder'],
                                           'remote': params['remote'], 'objects': objects},
                    f"Undo: {job.title}")
