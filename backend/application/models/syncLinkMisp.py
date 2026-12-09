#!/usr/bin/env python3
"""The MISP calls a sync link setup makes, in MISP's REST terms. Every call goes through `request` and raises
MispOpError with a readable reason when MISP can't be reached or refuses.

A sync key passes through here twice: in `addUser`'s answer (MISP returns the new user's key) and in `addServer`'s
request (the entry is created with it), whose answer echoes it back. Neither answer is ever returned whole: callers get
the fields they need, picked by name, so the key can't end up in a job result or a log."""

import json
import re
from typing import List, Optional, Tuple
from urllib.parse import quote

from application.controllers.utils import errorText, misplabelledFailure, mispRawRequest
from application.models import organisations as organisationModel
from application.models.flowConfig import normaliseUrl
from application.models.mispOps import MispOpError, flag, number, text, uuidKey

ANSWER_MAX_BYTES = 8 * 1024 * 1024
KEY_RE = re.compile(r'^[A-Za-z0-9]{40}$')
# What a setup reads back of an entry and reports (never its key)
ENTRY_FIELDS = ('id', 'name', 'url', 'push', 'pull', 'push_sightings', 'push_galaxy_clusters', 'pull_galaxy_clusters',
                'push_analyst_data', 'pull_analyst_data', 'push_collections', 'pull_collections', 'caching_enabled',
                'unpublish_event', 'publish_without_email', 'self_signed', 'internal', 'skip_proxy',
                'remove_missing_tags', 'remote_org_id', 'org_id')
FLAG_FIELDS = tuple(name for name in ENTRY_FIELDS if name not in ('id', 'name', 'url', 'remote_org_id', 'org_id'))


def decoded(response):
    try:
        return json.loads(response.content or b'null')
    except (ValueError, TypeError):
        return None


def refusal(status: int, body) -> str:
    parts = []
    if isinstance(body, dict):
        message = body.get('message') if isinstance(body.get('message'), str) else body.get('name')
        if isinstance(message, str) and message:
            parts.append(message)
        details = errorText(body.get('errors')) if body.get('errors') not in (None, '') else ''
        if details and details not in parts:
            parts.append(details)
    return f"HTTP {status}: {' - '.join(parts)}" if parts else f'HTTP {status}'


def request(server, method: str, path: str, data=None):
    """The decoded answer of a call MISP accepted; MispOpError otherwise"""
    response = mispRawRequest(server, method, path, data=data, max_bytes=ANSWER_MAX_BYTES)
    if isinstance(response, dict):
        raise MispOpError(str(response.get('error') or 'No answer'))
    body = decoded(response)
    if response.status_code >= 400:
        raise MispOpError(refusal(response.status_code, body), response)
    failure = misplabelledFailure(body)
    if failure:
        raise MispOpError(failure, response)
    return body


def rows(body, model: str, what: str) -> List[dict]:
    if not isinstance(body, list):
        raise MispOpError(f'Could not list the {what}: unexpected answer')
    return [entry[model] if isinstance(entry.get(model), dict) else entry for entry in body if isinstance(entry, dict)]


# Organisations

def organisations(server) -> List[dict]:
    """Every organisation of the server, as the Organisations tab compacts them (its cache and digest are refreshed)"""
    listed = organisationModel.parse(rows(request(server, 'GET', '/organisations/index/scope:all'),
                                          'Organisation', 'organisations'))
    organisationModel.store(server, listed)
    return listed


def addOrganisation(server, org: dict, local: bool) -> dict:
    """Create an organisation with the UUID and description of `org` (a compact record of another server)"""
    fields = {'uuid': uuidKey(org['uuid']), 'name': text(org.get('name')), 'local': bool(local)}
    for name in organisationModel.COPIED_FIELDS[1:]:
        if text(org.get(name)):
            fields[name] = text(org.get(name))
    try:
        body = request(server, 'POST', '/admin/organisations/add', organisationModel.mispPayload(fields))
    finally:
        organisationModel.forget([server])
    record = body.get('Organisation') if isinstance(body, dict) else None
    if not isinstance(record, dict) or not number(record.get('id')):
        raise MispOpError('MISP did not say which organisation it created')
    return organisationModel.compact(record)


def deleteOrganisation(server, orgId: int) -> None:
    try:
        request(server, 'POST', f'/admin/organisations/delete/{int(orgId)}')
    finally:
        organisationModel.forget([server])


# Users and keys

def userRecord(record: dict) -> dict:
    return {'id': number(record.get('id')), 'email': text(record.get('email')), 'org_id': number(record.get('org_id')),
            'role_id': number(record.get('role_id')), 'disabled': flag(record.get('disabled'))}


def usersByEmail(server, email: str) -> List[dict]:
    """The users with exactly this email (MISP's filter matches a part of it, any case)"""
    body = request(server, 'GET', f"/admin/users/index/searchemail:{quote(email, safe='@')}")
    return [userRecord(record) for record in rows(body, 'User', 'users')
            if text(record.get('email')).lower() == email.lower()]


def roles(server) -> List[dict]:
    return [{'id': number(role.get('id')), 'name': text(role.get('name')), **{name: flag(role.get(name)) for name in (
        'perm_sync', 'perm_admin', 'perm_site_admin', 'perm_add', 'perm_tagger', 'perm_publish')}}
            for role in rows(request(server, 'GET', '/roles/index'), 'Role', 'roles')]


def addUser(server, email: str, orgId: int, roleId: int) -> Tuple[int, Optional[str]]:
    """(user ID, its API key when MISP's answer holds one). No mail is sent; MISP picks a random password"""
    body = request(server, 'POST', '/admin/users/add', {'email': email, 'org_id': int(orgId), 'role_id': int(roleId),
                                                        'notify': 0})
    record = body.get('User') if isinstance(body, dict) else None
    if not isinstance(record, dict) or not number(record.get('id')):
        raise MispOpError('MISP did not say which user it created')
    key = record.get('authkey')
    return number(record['id']), key if isinstance(key, str) and KEY_RE.match(key) else None


def keysOf(server, userId: int) -> List[dict]:
    """The user's advanced auth keys: `{id, start, end, comment}`"""
    body = request(server, 'GET', f'/auth_keys/index/{int(userId)}')
    return [{'id': number(record.get('id')), 'start': text(record.get('authkey_start')),
             'end': text(record.get('authkey_end')), 'comment': text(record.get('comment')),
             'user_id': number(record.get('user_id'))}
            for record in rows(body, 'AuthKey', 'API keys')]


def commentKey(server, keyId: int, comment: str) -> None:
    request(server, 'POST', f'/auth_keys/edit/{int(keyId)}', {'comment': comment})


def addKey(server, userId: int, comment: str) -> Tuple[int, str]:
    """(AuthKey ID, the key): a new advanced auth key of the user"""
    body = request(server, 'POST', f'/auth_keys/add/{int(userId)}', {'comment': comment})
    record = body.get('AuthKey') if isinstance(body, dict) else None
    key = record.get('authkey_raw') if isinstance(record, dict) else None
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise MispOpError('MISP did not give the new key')
    return number(record.get('id')), key


def deleteKey(server, keyId: int) -> None:
    request(server, 'POST', f'/auth_keys/delete/{int(keyId)}')


def deleteUser(server, userId: int) -> None:
    """Its API keys go with it"""
    request(server, 'POST', f'/admin/users/delete/{int(userId)}')


def disableUser(server, userId: int) -> None:
    request(server, 'POST', f'/admin/users/edit/{int(userId)}', {'disabled': True})


# Sync entries

def entryRecord(record: dict) -> dict:
    entry = {name: record.get(name) for name in ENTRY_FIELDS if name in record}
    for name in FLAG_FIELDS:
        if name in entry:
            entry[name] = flag(entry[name])
    for name in ('id', 'remote_org_id', 'org_id'):
        if name in entry:
            entry[name] = number(entry[name])
    entry['name'], entry['url'] = text(record.get('name')), text(record.get('url'))
    return entry


def entries(server) -> List[dict]:
    """The server's sync entries (`servers/index` never holds their keys), each with its remote organisation"""
    found = []
    for item in request(server, 'GET', '/servers/index') or []:
        if not isinstance(item, dict) or not isinstance(item.get('Server'), dict):
            continue
        entry = entryRecord(item['Server'])
        remoteOrg = item.get('RemoteOrg') if isinstance(item.get('RemoteOrg'), dict) else {}
        entry['remote_org'] = {'uuid': uuidKey(remoteOrg.get('uuid') or '') or None,
                               'name': text(remoteOrg.get('name'))}
        found.append(entry)
    return found


def failedAfterSaving(error: MispOpError) -> bool:
    """MISP saves an entry, then fails to encode its answer when the key it holds is encrypted
    (`Security.encryption_key` set): HTTP 500, yet the write took"""
    return error.response is not None and getattr(error.response, 'status_code', None) == 500


# What an edit of an entry is checked against once MISP failed after saving: what `/servers/index` lists (never the key)
CHECKED_FIELDS = tuple(name for name in ENTRY_FIELDS if name != 'id') + ('push_rules', 'pull_rules')


def comparable(name: str, value):
    if name in FLAG_FIELDS:
        return flag(value)
    if name in ('remote_org_id', 'org_id'):
        return number(value)
    if name in ('push_rules', 'pull_rules'):
        # Sent as JSON text; MISP keeps it, maybe written differently
        try:
            return json.loads(value) if isinstance(value, str) and value.strip() else value or None
        except ValueError:
            return value
    if name == 'url':
        return text(value).rstrip('/')
    return text(value)


def editTook(server, entryId: int, changes: dict) -> Optional[bool]:
    """After MISP answered an edit of an entry with HTTP 500: whether the entry, as MISP lists it now, holds every
    change that can be read back. None when it can't be told (MISP can't be read, or nothing sent can be read back,
    such as a key alone)"""
    fields = changes.get('Server') if isinstance(changes.get('Server'), dict) else changes
    try:
        listed = request(server, 'GET', '/servers/index') or []
    except MispOpError:
        return None
    record = next((item['Server'] for item in listed if isinstance(item, dict) and isinstance(item.get('Server'), dict)
                   and number(item['Server'].get('id')) == int(entryId)), None)
    if record is None:
        return False
    checked = [name for name in CHECKED_FIELDS if name in fields and name in record]
    if not checked:
        return None
    return all(comparable(name, fields[name]) == comparable(name, record[name]) for name in checked)


def sameEntry(entry: dict, settings: dict) -> bool:
    return entry['name'] == settings['name'] and normaliseUrl(entry['url']) == normaliseUrl(settings['url'])


def addServer(server, settings: dict, key: str) -> int:
    """Create a sync entry with the key; its ID. MISP's answer holds the key: only the ID is read from it. When that
    answer fails after saving, the entry is found by name and URL (the job checked there was none before)"""
    try:
        body = request(server, 'POST', '/servers/add', dict(settings, authkey=key))
    except MispOpError as e:
        if not failedAfterSaving(e):
            raise
        found = [entry for entry in entries(server) if sameEntry(entry, settings)]
        if len(found) != 1:
            raise
        return found[0]['id']
    record = body.get('Server') if isinstance(body, dict) else None
    entryId = number(record.get('id')) if isinstance(record, dict) else 0
    if not entryId:
        raise MispOpError('MISP did not say which entry it created')
    return entryId


def editServer(server, entryId: int, changes: dict) -> dict:
    """Change an entry (its key is kept: none is sent); the entry as saved. An answer failing after saving (see
    `failedAfterSaving`) is checked against the entry as listed"""
    try:
        body = request(server, 'POST', f'/servers/edit/{int(entryId)}', {'Server': dict(changes)})
    except MispOpError as e:
        if not failedAfterSaving(e):
            raise
        saved = next((entry for entry in entries(server) if entry['id'] == int(entryId)), None)
        if saved is None:
            raise
        return saved
    record = body.get('Server') if isinstance(body, dict) else None
    return entryRecord(record) if isinstance(record, dict) else {}


def deleteServer(server, entryId: int) -> None:
    request(server, 'POST', f'/servers/delete/{int(entryId)}')
