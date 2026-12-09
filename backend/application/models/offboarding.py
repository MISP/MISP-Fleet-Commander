#!/usr/bin/env python3
"""Offboarding a person: their accounts on a server, found by exact email, are disabled, their API keys revoked and
their web sessions ended.

In MISP's terms:
- `GET /admin/users/index/searchemail:<x>` matches a part of the email, in any case: only exact matches are kept.
  Its rows carry the user, `Organisation {id, name}` and `Role {id, name, perm_site_admin…}`, without `perm_sync`,
  read from `/roles/index` instead.
- A disabled account is refused on its next request, by web session or API key alike. Revoking the keys (they expire
  now, and stay listed) and ending the sessions are kept as a second lock, and as a record.
- `POST /admin/users/destroy` without an id ends the sessions of every user of the server: `endSessions` only ever
  sends one, in the path."""

import time
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

from application.models.mispOps import MispOpError, decodedRecords, flag, number, text
from application.models.syncLinkMisp import disableUser, request, rows

EMAIL_MAX = 254
OWN_ACCOUNT_URL = '/users/view/me'
ROLES_URL = '/roles/index'


def normalisedEmail(value) -> Optional[str]:
    """The email to look for, or None when it can't be one"""
    if not isinstance(value, str):
        return None
    email = value.strip()
    if not email or len(email) > EMAIL_MAX or any(char.isspace() for char in email) or email.count('@') != 1:
        return None
    local, domain = email.split('@')
    return email if local and domain else None


def searchUrl(email: str) -> str:
    return f"/admin/users/index/searchemail:{quote(email, safe='@')}"


def syncRoleIds(roleRecords: list) -> set:
    roles = [record.get('Role') if isinstance(record.get('Role'), dict) else record
             for record in roleRecords if isinstance(record, dict)]
    return {number(role.get('id')) for role in roles if flag(role.get('perm_sync'))}


def ownAccountId(body) -> int:
    """MFC's own account on the server, from `/users/view/me`"""
    user = body.get('User') if isinstance(body, dict) else None
    return number(user.get('id')) if isinstance(user, dict) else 0


def lastSeen(user: dict) -> int:
    return max(number(user.get(name)) for name in ('last_login', 'current_login', 'last_api_access'))


def exactAccounts(records: list, email: str, syncRoles: set) -> List[dict]:
    """The accounts of `records` (the user index's rows) having exactly this email"""
    accounts = []
    for record in records:
        if not isinstance(record, dict):
            continue
        user = record.get('User') if isinstance(record.get('User'), dict) else record
        if text(user.get('email')).lower() != email.lower() or not number(user.get('id')):
            continue
        org = record.get('Organisation') if isinstance(record.get('Organisation'), dict) else {}
        role = record.get('Role') if isinstance(record.get('Role'), dict) else {}
        accounts.append({
            'id': number(user.get('id')),
            'email': text(user.get('email')),
            'org': text(org.get('name')),
            'role': text(role.get('name')),
            'disabled': flag(user.get('disabled')),
            'last_seen': lastSeen(user),
            'sync': number(user.get('role_id')) in syncRoles,
            'site_admin': flag(role.get('perm_site_admin')),
        })
    return sorted(accounts, key=lambda account: account['id'])


def accountsOn(server, email: str) -> Tuple[List[dict], int]:
    """(the server's accounts with this email, MFC's own account id there), read now"""
    users = request(server, 'GET', searchUrl(email))
    if not isinstance(users, list):
        raise MispOpError('Could not list the users: unexpected answer')
    roles = rows(request(server, 'GET', ROLES_URL), 'Role', 'roles')
    return exactAccounts(users, email, syncRoleIds(roles)), ownAccountId(request(server, 'GET', OWN_ACCOUNT_URL))


def survey(servers: list, email: str, fetch: Optional[Callable] = None) -> Dict[int, dict]:
    """Server id → `{accounts, own_id}` or `{error}`, read from every server at once. `fetch` stands in for
    `pluginLists.fetchIndexes` in tests"""
    from application.models.pluginLists import fetchIndexes
    fetch = fetch or fetchIndexes
    reachable = [server for server in servers if server.authkey]
    answers = {url: fetch(reachable, url) if reachable else {} for url in (searchUrl(email), ROLES_URL, OWN_ACCOUNT_URL)}
    results: Dict[int, dict] = {}
    for server in servers:
        if not server.authkey:
            results[server.id] = {'error': 'This server has no API key'}
            continue
        try:
            users = answers[searchUrl(email)].get(server.id, {'error': 'No answer'})
            # Refuses an error or an unexpected answer. The rows are then read whole: it keeps the `User` part of
            # each, without the org and role
            decodedRecords(users, 'User', 'users')
            roles = decodedRecords(answers[ROLES_URL].get(server.id, {'error': 'No answer'}), 'Role', 'roles')
            own = answers[OWN_ACCOUNT_URL].get(server.id, {'error': 'No answer'})
            status = own.get('_status_code') if isinstance(own, dict) else None
            if not isinstance(own, dict) or 'error' in own or (isinstance(status, int) and status >= 400):
                reason = own.get('error') or f'HTTP {status}' if isinstance(own, dict) else 'unexpected answer'
                raise MispOpError(f"Could not read MFC's own account: {reason}")
            results[server.id] = {'accounts': exactAccounts(users, email, syncRoleIds(roles)),
                                  'own_id': ownAccountId(own)}
        except MispOpError as e:
            results[server.id] = {'error': e.message}
    return results


# Keys

def activeKeys(server, userId: int, now: Optional[int] = None) -> List[dict]:
    """The user's API keys still valid: `{id, end}` (the key's last characters, as MISP shows them)"""
    now = int(time.time()) if now is None else now
    body = request(server, 'GET', f'/auth_keys/index/{int(userId)}')
    keys = []
    for record in rows(body, 'AuthKey', 'API keys'):
        expiration = number(record.get('expiration'))
        if number(record.get('user_id')) not in (0, int(userId)):
            continue
        if expiration == 0 or expiration > now:
            keys.append({'id': number(record.get('id')), 'end': text(record.get('authkey_end'))})
    return keys


def revokeKey(server, keyId: int) -> None:
    """The key expires now; it stays listed. A MISP without `revoke` (older ones) gets the same through the key's
    edit form, which takes a timestamp"""
    try:
        request(server, 'POST', f'/auth_keys/revoke/{int(keyId)}')
    except MispOpError as e:
        if 'already expired' in e.message.lower():
            return
        status = getattr(e.response, 'status_code', None)
        if status not in (403, 404, 405):
            raise
        request(server, 'POST', f'/auth_keys/edit/{int(keyId)}', {'expiration': int(time.time()) - 60})


def endSessions(server, userId: int) -> None:
    try:
        userId = int(userId) if not isinstance(userId, bool) else 0
    except (TypeError, ValueError):
        userId = 0
    if userId <= 0:
        # Without an id, MISP would end every user's sessions
        raise MispOpError('Refused: ending sessions needs one account')
    request(server, 'POST', f'/admin/users/destroy/{userId}')


# One account

def plan(account: dict, keyCount: Optional[int]) -> str:
    """What offboarding does to the account, as the preview says it"""
    steps = [] if account['disabled'] else ['disable']
    if keyCount:
        steps.append(f"revoke {keyCount} API key{'s' if keyCount != 1 else ''}")
    steps.append('end sessions')
    return ' · '.join(steps)


def describe(account: dict, keyCount: Optional[int], keysError: Optional[str] = None) -> str:
    parts = [part for part in (account['org'], account['role']) if part]
    parts.append('disabled' if account['disabled'] else 'active')
    parts.append(f"last seen {time.strftime('%Y-%m-%d', time.gmtime(account['last_seen']))}"
                 if account['last_seen'] else 'never seen')
    if keysError:
        parts.append(f'API keys not listed: {keysError}')
    elif keyCount is not None:
        parts.append(f"{keyCount} active API key{'s' if keyCount != 1 else ''}" if keyCount else 'no active API key')
    return ' · '.join(parts)


def offboard(server, account: dict) -> Tuple[List[str], List[str], List[str]]:
    """(what was done, what failed, notes) for one account. A disabled account is refused by MISP whatever its keys
    and sessions: failing to end the sessions is a note, failing to disable or to revoke a key is an error"""
    done, errors, notes = [], [], []
    if account['disabled']:
        done.append('already disabled')
    else:
        try:
            disableUser(server, account['id'])
            done.append('disabled')
        except MispOpError as e:
            errors.append(f'not disabled: {e.message}')
    try:
        keys = activeKeys(server, account['id'])
    except MispOpError as e:
        errors.append(f'API keys not listed: {e.message}')
        keys = []
    revoked = 0
    for key in keys:
        try:
            revokeKey(server, key['id'])
            revoked += 1
        except MispOpError as e:
            errors.append(f"API key …{key['end']} not revoked: {e.message}")
    if keys:
        done.append(f"{revoked} API key{'s' if revoked != 1 else ''} revoked")
    try:
        endSessions(server, account['id'])
        done.append('sessions ended')
    except MispOpError as e:
        notes.append(f'sessions not ended ({e.message})')
    return done, errors, notes


def accountLabel(account: dict) -> str:
    return f"{account['email']} (#{account['id']})"
