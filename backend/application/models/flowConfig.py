#!/usr/bin/env python3
"""The sync configuration of a MISP server that the Strategic View's data flow reads, collected with each full
refresh and kept in its snapshot like the rest of it (latest only):

- `sharingGroups`: the groups, their organisations and their servers (`server_id` 0 is the instance itself)
- `orgBlocklist`: the organisations whose events the server refuses
- `eventBlockRule`: the tags whose events the server refuses
- `syncUsers`: the users of the sync roles (allowed to sync, not admins) and those roles
- `refs`: the names and UUIDs behind the local IDs the other sections and the sync links hold (host organisation,
  organisations and tags named by ID in the links' rules)

Each section holds its data, or `{error, _status_code}` when MISP could not give it. The users index also returns API
keys, PGP keys and certificates: only `SYNC_USER_FIELDS` are kept.

A refresh drives a `Collection`: its first-round requests go out with the rest of the snapshot's, the second round
(users of the sync roles, tag names when needed) with the usage statistics."""

import json
import re
import time
from typing import Callable, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

import application.models.mispOps as mispOps
import application.models.organisations as organisationModel
import application.models.sharingGroups as sharingGroupModel

# Both lists: sync ignores whether a group is active
SHARING_GROUP_URLS = (mispOps.SHARING_GROUP_INDEX[0], mispOps.SHARING_GROUP_PASSIVE_INDEX)
ORG_BLOCKLIST_URL = '/org_blocklists/index'
EVENT_BLOCK_RULE_URL = '/servers/eventBlockRule'
ROLES_URL = '/roles/index'
ORGANISATION_INDEX_URL = mispOps.ORGANISATION_INDEX[0]
# Without statistics: counting the events and attributes of every tag is what makes this index slow
TAG_INDEX_URL = '/tags/index/exclude_statistics:1'
FIRST_ROUND_URLS = SHARING_GROUP_URLS + (ORG_BLOCKLIST_URL, EVENT_BLOCK_RULE_URL, ROLES_URL, ORGANISATION_INDEX_URL)
# A tag a push rule names but the tag index does not list is looked up again after this long
TAG_RETRY_SECONDS = 24 * 3600

SECTIONS = ('sharingGroups', 'orgBlocklist', 'eventBlockRule', 'syncUsers', 'refs')
# Read in the second round: kept from the previous snapshot until then
SECOND_ROUND_SECTIONS = ('syncUsers', 'refs')

UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


def syncUsersUrl(roleId: int) -> str:
    return f'/admin/users/index/searchrole:{int(roleId)}'


# Answers

def answerError(answer) -> Optional[dict]:
    """The section to store for an answer that holds no data (no answer, HTTP error, not JSON), or None"""
    if isinstance(answer, dict):
        statusCode = answer.get('_status_code')
        if 'error' in answer:
            return {'error': str(answer['error'])}
        if isinstance(statusCode, int) and statusCode >= 400:
            reason = answer.get('message') or answer.get('name') or f'HTTP {statusCode}'
            return {'error': str(reason), '_status_code': statusCode}
        if 'text' in answer and len(answer) == 1:
            return {'error': 'Unexpected answer (not JSON)'}
    elif answer is None:
        return {'error': 'No answer'}
    return None


def unexpected(what: str) -> dict:
    return {'error': f'Could not read the {what}: unexpected answer'}


def flag(value) -> bool:
    return mispOps.flag(value)


def localId(value) -> Optional[int]:
    """A MISP record ID (`"12"` or `12`), or None"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def isUuid(value) -> bool:
    return isinstance(value, str) and UUID_RE.match(value.strip().lower()) is not None


def rows(answer, model: str) -> Optional[list]:
    """The records of an index answer, `[{model: {...}, ...}]` or `[{...}]` (some indexes flatten them), or `{model:
    [...]}`. None when the answer is something else"""
    if isinstance(answer, dict) and isinstance(answer.get(model), list):
        answer = answer[model]
    elif isinstance(answer, dict) and isinstance(answer.get('response'), list):
        answer = answer['response']
    elif isinstance(answer, dict) and isinstance(answer.get('data'), list):
        answer = answer['data']
    if not isinstance(answer, list):
        return None
    return [entry.get(model, entry) if isinstance(entry.get(model), dict) else entry
            for entry in answer if isinstance(entry, dict)]


# Sections

def parseSharingGroups(active, passive=None):
    """Both indexes merged by UUID. Older MISPs list inactive groups only in the second one; when it cannot be read,
    the first one is kept alone"""
    error = answerError(active)
    if error is not None:
        return error
    try:
        entries = mispOps.decodedSharingGroupEntries(active)
    except mispOps.MispOpError:
        return unexpected('sharing groups')
    if passive is not None and answerError(passive) is None:
        try:
            entries = entries + mispOps.decodedSharingGroupEntries(passive)
        except mispOps.MispOpError:
            pass
    return [{
        'id': group['id'],
        'uuid': group['uuid'],
        'name': group['name'],
        'active': group['active'],
        'roaming': group['roaming'],
        'local': group['local'],
        'creator': {'uuid': group['creator']['uuid'], 'name': group['creator']['name']} if group['creator'] else None,
        'members': [{'id': member['id'], 'uuid': member['uuid'], 'name': member['name']}
                    for member in group['members']],
        'servers': [{'server_id': server['server_id'], 'name': server['name'], 'all_orgs': server['all_orgs']}
                    for server in group['servers']],
    } for group in sharingGroupModel.parse(entries)]


def parseOrgBlocklist(answer):
    error = answerError(answer)
    if error is not None:
        return error
    entries = rows(answer, 'OrgBlocklist')
    if entries is None:
        return unexpected('organisation blocklist')
    blocked = {}
    for entry in entries:
        uuid = entry.get('org_uuid')
        if isUuid(uuid):
            blocked.setdefault(mispOps.uuidKey(uuid), {'uuid': mispOps.uuidKey(uuid),
                                                       'name': mispOps.text(entry.get('org_name'))})
    return sorted(blocked.values(), key=lambda org: (org['name'].lower(), org['uuid']))


def parseEventBlockRule(answer):
    """`{tags}`: MISP refuses an event carrying any of these tags (exact names). A rule MISP cannot decode blocks
    nothing, like in MISP, and is flagged `invalid`"""
    error = answerError(answer)
    if error is not None:
        return error
    if not isinstance(answer, dict) or 'value' not in answer:
        return unexpected('event block rule')
    value = answer.get('value')
    if value in (None, '', False):
        return {'tags': []}
    try:
        rule = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {'tags': [], 'invalid': True}
    if not isinstance(rule, dict):
        return {'tags': [], 'invalid': bool(rule)}
    tags = rule.get('tags')
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list):
        tags = []
    return {'tags': [str(tag) for tag in tags if isinstance(tag, (str, int)) and str(tag) != '']}


# What a sync user may store when a server pushes to it (events, their tags, sightings, clusters, analyst data)
STORE_PERMISSIONS = ('perm_add', 'perm_tagger', 'perm_sighting', 'perm_galaxy_editor', 'perm_analyst_data')


def parseSyncRoles(answer):
    """The roles made for syncing: allowed to sync, not admins (the admin roles may sync too, but their users are
    people and their tools). `[{id, name, perm_sync_internal, perm_sync_authoritative, perm_publish,
    perm_sharing_group, perm_add, perm_tagger, perm_sighting, perm_galaxy_editor, perm_analyst_data}]`: without
    `perm_publish`, what their user receives is stored unpublished and goes no further; the last five say what a
    sync user of that role may store when a server pushes to it"""
    error = answerError(answer)
    if error is not None:
        return error
    roles = rows(answer, 'Role')
    if roles is None:
        return unexpected('roles')
    return sorted([{
        'id': localId(role.get('id')),
        'name': mispOps.text(role.get('name')),
        'perm_sync_internal': flag(role.get('perm_sync_internal')),
        'perm_sync_authoritative': flag(role.get('perm_sync_authoritative')),
        'perm_publish': flag(role.get('perm_publish')),
        'perm_sharing_group': flag(role.get('perm_sharing_group')),
        **{name: flag(role.get(name)) for name in STORE_PERMISSIONS},
    } for role in roles if localId(role.get('id')) is not None and flag(role.get('perm_sync'))
        and not flag(role.get('perm_admin')) and not flag(role.get('perm_site_admin'))],
        key=lambda role: role['id'])


def parseSyncUsers(answers: Iterable, organisations: Optional[Dict[int, dict]] = None) -> Optional[list]:
    """The users listed by each sync role's index (`/admin/users/index/searchrole:<id>`). None when one of the
    answers holds no users. `organisations` (local ID → {uuid, name}) gives their organisation's UUID"""
    organisations = organisations or {}
    users = {}
    for answer in answers:
        if answerError(answer) is not None or not isinstance(answer, list):
            return None
        for entry in answer:
            if not isinstance(entry, dict):
                continue
            user = entry.get('User') if isinstance(entry.get('User'), dict) else entry
            userId = localId(user.get('id'))
            if userId is None:
                continue
            org = entry.get('Organisation') if isinstance(entry.get('Organisation'), dict) else {}
            orgId = localId(user.get('org_id')) or localId(org.get('id'))
            known = organisations.get(orgId) or {}
            server = entry.get('Server') if isinstance(entry.get('Server'), dict) else {}
            users[userId] = {
                'id': userId,
                'email': mispOps.text(user.get('email')),
                'org': {'id': orgId, 'uuid': known.get('uuid'),
                        'name': known.get('name') or mispOps.text(org.get('name'))},
                'server_id': localId(user.get('server_id')) or localId(server.get('id')),
                'role_id': localId(user.get('role_id')),
                'disabled': flag(user.get('disabled')),
                'last_api_access': localId(user.get('last_api_access')),
            }
    return sorted(users.values(), key=lambda user: user['id'])


def organisationsById(answer) -> Optional[Dict[int, dict]]:
    """Local ID → {uuid, name} from the organisation index, or None when it could not be read"""
    if answerError(answer) is not None:
        return None
    try:
        listed = organisationModel.decodeList([answer])
    except (mispOps.MispOpError, KeyError, TypeError, ValueError):
        return None
    return {org['id']: {'uuid': org['uuid'], 'name': org['name']} for org in listed if org['id']}


def tagsById(answer) -> Optional[Dict[int, str]]:
    """Local ID → name from the tag index, or None when it could not be read"""
    if answerError(answer) is not None:
        return None
    tags = rows(answer, 'Tag')
    if tags is None:
        return None
    return {localId(tag.get('id')): str(tag.get('name')) for tag in tags
            if localId(tag.get('id')) is not None and isinstance(tag.get('name'), str)}


# Sync rules of the links

def decodedRules(value) -> dict:
    """A link's `push_rules` / `pull_rules`: a JSON text in MISP, `{}` when empty or unreadable"""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else {}
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def ruleValues(rules: dict, field: str) -> list:
    """The values of a rule's OR and NOT lists"""
    entry = rules.get(field)
    if not isinstance(entry, dict):
        return []
    values = []
    for operator in ('OR', 'NOT'):
        listed = entry.get(operator)
        if isinstance(listed, list):
            values.extend(listed)
    return values


def linkServer(link) -> dict:
    return link.get('Server') if isinstance(link, dict) and isinstance(link.get('Server'), dict) else {}


def ruleOrgIds(links) -> set:
    """Organisations the links' push and pull rules name by local ID (push rules may also hold UUIDs, pull rules
    UUIDs or names: those need no lookup)"""
    ids = set()
    for link in links if isinstance(links, list) else []:
        server = linkServer(link)
        for field in ('push_rules', 'pull_rules'):
            for value in ruleValues(decodedRules(server.get(field)), 'orgs'):
                if localId(value) is not None:
                    ids.add(localId(value))
    return ids


def pushRuleTagIds(links) -> set:
    """Tags the push rules of the links name by local ID: MISP compares them with the event's tag IDs. The rules of a
    link that does not push count too: when a remote pulls with a sync user tied to that link, MISP filters what it
    lists with them"""
    ids = set()
    for link in links if isinstance(links, list) else []:
        server = linkServer(link)
        for value in ruleValues(decodedRules(server.get('push_rules')), 'tags'):
            if localId(value) is not None:
                ids.add(localId(value))
    return ids


def hostOrgId(serverSettings) -> Optional[int]:
    """`MISP.host_org_id` from the diagnostics, or None when unset or unknown"""
    entries = serverSettings.get('finalSettings') if isinstance(serverSettings, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get('setting') == 'MISP.host_org_id':
            return localId(entry.get('value'))
    return None


def instanceUuid(serverSettings) -> Optional[str]:
    """`MISP.uuid` from the diagnostics"""
    entries = serverSettings.get('finalSettings') if isinstance(serverSettings, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get('setting') == 'MISP.uuid' and isUuid(entry.get('value')):
            return mispOps.uuidKey(entry['value'])
    return None


# Identity of remote servers

def normaliseUrl(url) -> str:
    """The same MISP reached through slightly different URLs gets one key: lowercased host, default port and trailing
    slash dropped, scheme ignored (`host[:port][/path]`)"""
    text = str(url or '').strip()
    if not text:
        return ''
    parsed = urlsplit(text if '://' in text else f'https://{text}')
    host = (parsed.hostname or '').lower()
    try:
        port = parsed.port
    except ValueError:
        port = None
    default = {'https': 443, 'http': 80}.get((parsed.scheme or 'https').lower())
    netloc = host if port is None or port == default else f'{host}:{port}'
    return f'{netloc}{parsed.path.rstrip("/")}'


def remoteIdentityKey(link) -> str:
    """The key of the MISP a sync link reaches: `uuid:<instance UUID>` when a test told it, else `url:<normalised
    URL>`"""
    identity = link.get('remoteIdentity') if isinstance(link, dict) else None
    if isinstance(identity, dict) and isUuid(identity.get('uuid')):
        return f"uuid:{mispOps.uuidKey(identity['uuid'])}"
    return f"url:{normaliseUrl(linkServer(link).get('url'))}"


def testedIdentity(link) -> Optional[dict]:
    """The remote instance UUID the link's last test returned (`{uuid, url, seen_at}`), or None"""
    test = link.get('connectionTest') if isinstance(link, dict) else None
    if not isinstance(test, dict) or not isUuid(test.get('uuid')):
        return None
    return {'uuid': mispOps.uuidKey(test['uuid']), 'url': linkServer(link).get('url'), 'seen_at': test.get('timestamp')}


def carryRemoteIdentity(links, previousLinks) -> None:
    """Give each link `remoteIdentity`: from its last test when it told the remote's UUID, else the one known before
    while the link still points to the same URL. A failed test would otherwise turn the remote into another node"""
    if not isinstance(links, list):
        return
    previousById = {}
    for old in previousLinks if isinstance(previousLinks, list) else []:
        oldId = linkServer(old).get('id')
        if oldId is not None:
            previousById[str(oldId)] = old
    for link in links:
        if not isinstance(link, dict):
            continue
        identity = testedIdentity(link)
        if identity is None:
            old = previousById.get(str(linkServer(link).get('id')))
            known = old.get('remoteIdentity') if isinstance(old, dict) else None
            if not isinstance(known, dict) or not isUuid(known.get('uuid')):
                known = testedIdentity(old) if isinstance(old, dict) else None
            if known is not None and normaliseUrl(known.get('url')) == normaliseUrl(linkServer(link).get('url')):
                identity = known
        if identity is not None:
            link['remoteIdentity'] = identity
        else:
            link.pop('remoteIdentity', None)


# A refresh

def carriedSections(previous: Optional[dict]) -> dict:
    """The sections of a previous `query_result`, for a refresh that does not read them"""
    previous = previous if isinstance(previous, dict) else {}
    return {name: previous[name] for name in SECTIONS if name in previous}


class Collection:
    """What one full refresh collects. `previous` is the server's last `query_result` (sections are carried over
    from it until the round that reads them)"""

    def __init__(self, previous: Optional[dict], now: Optional[int] = None):
        self.previous = previous if isinstance(previous, dict) else {}
        self.now = int(time.time()) if now is None else now
        self.organisations = None
        self.roles = None
        self.rolesSection = None
        self.hostOrg = None
        self.links = []
        self.secondUrls = []

    def firstRoundUrls(self, alreadyRequested: Iterable[str] = ()) -> List[str]:
        requested = set(alreadyRequested)
        return [url for url in FIRST_ROUND_URLS if url not in requested]

    def readFirstRound(self, answerOf: Callable[[str], object], serverSettings, links) -> dict:
        """The sections read in the first round, plus the second round's carried over from the previous snapshot"""
        self.organisations = organisationsById(answerOf(ORGANISATION_INDEX_URL))
        self.hostOrg = hostOrgId(serverSettings)
        self.links = links if isinstance(links, list) else []
        self.rolesSection = parseSyncRoles(answerOf(ROLES_URL))
        self.roles = self.rolesSection if isinstance(self.rolesSection, list) else None
        sections = {
            'sharingGroups': parseSharingGroups(*(answerOf(url) for url in SHARING_GROUP_URLS)),
            'orgBlocklist': parseOrgBlocklist(answerOf(ORG_BLOCKLIST_URL)),
            'eventBlockRule': parseEventBlockRule(answerOf(EVENT_BLOCK_RULE_URL)),
        }
        for name in SECOND_ROUND_SECTIONS:
            if name in self.previous:
                sections[name] = self.previous[name]
        self.secondUrls = [syncUsersUrl(role['id']) for role in self.roles or []]
        if self.tagLookupDue():
            self.secondUrls.append(TAG_INDEX_URL)
        return sections

    def previousRefs(self) -> dict:
        refs = self.previous.get('refs')
        return refs if isinstance(refs, dict) and 'error' not in refs else {}

    def previousTags(self) -> Dict[int, Optional[str]]:
        tags = self.previousRefs().get('tags')
        return {localId(tagId): name for tagId, name in tags.items() if localId(tagId) is not None} \
            if isinstance(tags, dict) else {}

    def tagLookupDue(self) -> bool:
        """A push rule names a tag never looked up, or one not found a day ago or more"""
        wanted = pushRuleTagIds(self.links)
        if not wanted:
            return False
        known = self.previousTags()
        if any(tagId not in known for tagId in wanted):
            return True
        checkedAt = self.previousRefs().get('tags_checked_at')
        missing = any(known[tagId] is None for tagId in wanted)
        return missing and (not isinstance(checkedAt, int) or self.now - checkedAt >= TAG_RETRY_SECONDS)

    def secondRoundUrls(self) -> List[str]:
        return list(self.secondUrls)

    def readSecondRound(self, answerOf: Callable[[str], object]) -> dict:
        sections = {}
        if self.roles is None:
            sections['syncUsers'] = self.rolesSection
        else:
            users = parseSyncUsers([answerOf(syncUsersUrl(role['id'])) for role in self.roles], self.organisations)
            sections['syncUsers'] = {'roles': self.roles, 'users': users} if users is not None else \
                {'error': 'Could not list the users of the sync roles'}
        sections['refs'] = self.refs(sections['syncUsers'], answerOf)
        return sections

    def refs(self, syncUsers, answerOf: Callable[[str], object]) -> dict:
        previous = self.previousRefs()
        previousOrgs = previous.get('orgs') if isinstance(previous.get('orgs'), dict) else {}
        wantedOrgs = ruleOrgIds(self.links)
        if self.hostOrg is not None:
            wantedOrgs.add(self.hostOrg)
        users = syncUsers.get('users') if isinstance(syncUsers, dict) else None
        for user in users if isinstance(users, list) else []:
            if user['org']['id'] is not None:
                wantedOrgs.add(user['org']['id'])
        orgs = {}
        for orgId in sorted(wantedOrgs):
            known = (self.organisations or {}).get(orgId) or previousOrgs.get(str(orgId))
            if known is None:
                user = next((user for user in users or [] if user['org']['id'] == orgId), None)
                known = {'uuid': None, 'name': user['org']['name']} if user is not None else None
            if known is not None:
                orgs[str(orgId)] = {'uuid': known.get('uuid'), 'name': known.get('name')}

        wantedTags = pushRuleTagIds(self.links)
        knownTags = self.previousTags()
        checkedAt = previous.get('tags_checked_at')
        if TAG_INDEX_URL in self.secondUrls:
            listed = tagsById(answerOf(TAG_INDEX_URL))
            checkedAt = self.now
            for tagId in wantedTags:
                if listed is not None and tagId in listed:
                    knownTags[tagId] = listed[tagId]
                elif knownTags.get(tagId) is None:
                    knownTags[tagId] = None
        return {
            'host_org_id': self.hostOrg,
            'orgs': orgs,
            'tags': {str(tagId): knownTags.get(tagId) for tagId in sorted(wantedTags) if tagId in knownTags},
            'tags_checked_at': checkedAt if isinstance(checkedAt, int) else None,
        }
