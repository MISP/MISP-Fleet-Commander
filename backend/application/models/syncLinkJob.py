#!/usr/bin/env python3
"""The `sync_link` job: writes a planned sync link on its two servers, changes or removes a link, or undoes a setup.

Unlike other jobs it is one sequential run (the runner hands it over whole): the remote's sync user and its key must
exist before the holder's entry can use them. Each server's result holds the list of its steps (what, outcome, the MISP
object's ID), sent as the job's progress while it runs. Actions (`params['action']`, see `syncLinks.py` for the plans):

- `create`: everything is checked again on both servers first (entries, the email, the role, the organisations), and
  the job stops before its first write when the approved plan no longer holds. Then the remote's organisation, user
  and key, the holder's organisation and entry, a read-back of the entry, and the link test. A failure before the
  entry exists removes what this job created, newest first (objects that were there before are never touched); once
  the entry exists nothing is removed (a failed test is usually fixed in the entry: its URL, its certificate check).
- `edit`: turn push / pull on or off in an existing entry (then test it when turned on).
- `remove`: delete an entry, then disable the sync user it used on the other side when the plan says so.
- `undo`: delete what a setup created, newest first, its entry included.

The sync key lives in a local variable between the user's creation and the entry's: never in the job's parameters,
its results, a log or the browser. A lock per pair of servers keeps two runs from racing into duplicate entries."""

import time
import uuid as uuidModule
from typing import Dict, List, Optional

from flask import current_app

import application.models.jobs as jobModel
from application import redisModel
from application.DBModels import Job, JobResult, Server, db
from application.models import syncLinkMisp as misp
from application.models.flowConfig import normaliseUrl
from application.models.mispOps import MispOpError
from application.models.organisationDigests import normalisedName

KIND = 'sync_link'
ACTIONS = ('create', 'edit', 'remove', 'undo')
LOCK_SECONDS = 20 * 60   # Released when the run ends; expires if a worker died holding it
OBJECT_LABELS = {'organisation': 'organisation', 'user': 'sync user', 'key': 'API key', 'entry': 'sync entry'}
FLAG_LABELS = {'push': 'push', 'pull': 'pull', 'push_sightings': 'sightings', 'push_galaxy_clusters': 'galaxy clusters',
               'pull_galaxy_clusters': 'galaxy clusters (pull)', 'push_analyst_data': 'analyst data',
               'pull_analyst_data': 'analyst data (pull)', 'push_collections': 'collections',
               'pull_collections': 'collections (pull)', 'caching_enabled': 'caching',
               'unpublish_event': 'unpublish events', 'publish_without_email': 'publish without email',
               'self_signed': 'self-signed certificates', 'internal': 'internal', 'skip_proxy': 'skip proxy',
               'remove_missing_tags': 'remove missing tags'}


class Stop(Exception):
    """The plan no longer holds on a server: nothing is written"""

    def __init__(self, serverId: int, message: str):
        super().__init__(message)
        self.serverId = serverId
        self.message = message


class Failed(Exception):
    """A write failed (its step says why)"""


# The pair lock

def lockName(serverIds) -> str:
    return 'sync-link-lock:' + ':'.join(str(serverId) for serverId in sorted(set(serverIds)))


def isLocked(serverIds) -> bool:
    return redisModel.redisClient.exists(lockName(serverIds)) > 0


def acquire(serverIds) -> Optional[str]:
    token = uuidModule.uuid4().hex
    return token if redisModel.redisClient.set(lockName(serverIds), token, nx=True, ex=LOCK_SECONDS) else None


def release(serverIds, token: str) -> None:
    name = lockName(serverIds)
    if redisModel.redisClient.get(name) == token:
        redisModel.redisClient.delete(name)


# Side effects the tests replace

def runLinkTest(holder: Server, entryId: int) -> Optional[dict]:
    """MFC's usual link test of the entry (stored in the holder's snapshot like any link test); the tested entry as the
    snapshot now holds it, or None when it couldn't be tested"""
    from application.workers.tasks import doLinkTestTask
    doLinkTestTask.call_local([holder.id], remote_server_id=entryId)
    snapshot = redisModel.getServerInfo(holder.uuid) or {}
    links = (snapshot.get('query_result') or {}).get('connectedServers')
    for link in links if isinstance(links, list) else []:
        server = link.get('Server') if isinstance(link, dict) else None
        if isinstance(server, dict) and str(server.get('id')) == str(entryId):
            return link
    return None


def queueRefresh(servers: List[Server]) -> None:
    """A full refresh of each server, as "Refresh this server" asks (the map follows through its change notice)"""
    from application.workers.tasks import fetchServerInfoTask
    for server in servers:
        try:
            fetchServerInfoTask(server.id)
        except Exception:
            current_app.logger.exception(f'Could not queue a refresh of server {server.id}')


# A run

class Run:
    def __init__(self, job: Job, emit=None):
        self.job = job
        self.emit = emit
        self.rows: Dict[int, JobResult] = {row.server_id: row for row in job.results if row.server_id is not None}
        self.steps: Dict[int, List[dict]] = {serverId: [] for serverId in self.rows}
        self.started = time.time()
        self.seq = 0

    def server(self, serverId: Optional[int]) -> Optional[Server]:
        return db.session.get(Server, serverId) if serverId in self.rows else None

    def publish(self, serverId: int) -> None:
        row = self.rows[serverId]
        if row.status != 'pending':
            return
        row.response = {'steps': [dict(step) for step in self.steps[serverId]]}
        db.session.commit()
        self.progress(row)

    def progress(self, row: JobResult) -> None:
        if self.emit is None:
            return
        from application.models.jobRunner import progressPayload
        try:
            self.emit(self.job, progressPayload(self.job, row))
        except Exception:
            current_app.logger.exception('Could not send a job update')

    def begin(self, serverId: int, step: str, label: str, **extra) -> dict:
        self.seq += 1
        entry = {'seq': self.seq, 'step': step, 'label': label, 'status': 'running', **extra}
        self.steps[serverId].append(entry)
        self.publish(serverId)
        return entry

    def end(self, serverId: int, entry: dict, status: str, message: Optional[str] = None, **extra) -> dict:
        entry['status'] = status
        if message:
            entry['message'] = message
        entry.update(extra)
        self.publish(serverId)
        return entry

    def note(self, serverId: int, step: str, label: str, status: str = 'skipped', message: Optional[str] = None):
        return self.end(serverId, self.begin(serverId, step, label), status, message)

    def record(self, serverId: int, ok: bool, summary: str, skipped: bool = False) -> None:
        row = self.rows.get(serverId)
        if row is None or row.status != 'pending':
            return
        row.response = None
        jobModel.recordResult(row, 'skipped' if skipped else 'ok' if ok else 'error', summary=summary,
                              response={'steps': self.steps[serverId]}, started=self.started)
        self.progress(row)

    def recordRest(self, summary: str, ok: bool = False, skipped: bool = False) -> None:
        for serverId in list(self.rows):
            self.record(serverId, ok, summary, skipped=skipped)


def run(job: Job, params: dict, emit=None) -> None:
    """Run a `sync_link` job to its end, every result recorded (the runner then finishes the job)"""
    current = Run(job, emit)
    action = params.get('action')
    try:
        if action not in ACTIONS:
            current.recordRest(f'Unknown action `{action}`')
            return
        serverIds = list(current.rows)
        token = acquire(serverIds)
        if token is None:
            current.recordRest('Another setup or removal of this link is running: nothing written')
            return
        try:
            {'create': runCreate, 'edit': runEdit, 'remove': runRemove, 'undo': runUndo}[action](current, params)
        finally:
            release(serverIds, token)
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception(f'Job {job.id}: the sync link run failed')
        current.recordRest(f'Unexpected error: {e}')
    finally:
        current.recordRest('Not run')


def missingServers(current: Run, *serverIds) -> bool:
    missing = [serverId for serverId in serverIds if serverId is not None and current.server(serverId) is None]
    if missing:
        current.recordRest('A server of this link was deleted: nothing written')
    return bool(missing)


# Create

def recheck(current: Run, params: dict, holder: Server, remote: Server) -> dict:
    """The plan against the servers as they are now. Raises Stop; returns what the writes need: the organisations
    (with their local ID when present, their full record where they come from) and the role"""
    entry, user = params['entry'], params['user']

    def read(server, call, what):
        try:
            return call()
        except MispOpError as e:
            raise Stop(server.id, f'Could not list its {what}: {e.message}')

    wanted = {normaliseUrl(url) for url in [entry['url'], remote.url] + list(params.get('remote_urls') or [])} - {''}
    for found in read(holder, lambda: misp.entries(holder), 'sync entries'):
        if normaliseUrl(found['url']) in wanted:
            raise Stop(holder.id, f"It already has an entry for {remote.name} (\"{found['name']}\", #{found['id']}): "
                                  f"MFC never adds a second one")
    if read(remote, lambda: misp.usersByEmail(remote, user['email']), 'users'):
        raise Stop(remote.id, f"{user['email']} already exists there: draw the link again with another email")
    role = next((known for known in read(remote, lambda: misp.roles(remote), 'roles')
                 if known['id'] == user['role_id']), None)
    if role is None or not role['perm_sync'] or role['perm_admin'] or role['perm_site_admin']:
        raise Stop(remote.id, f"The role \"{user['role_name']}\" is gone or is no longer a sync role")
    listed = {holder.id: read(holder, lambda: misp.organisations(holder), 'organisations'),
              remote.id: read(remote, lambda: misp.organisations(remote), 'organisations')}
    organisations = []
    for org in params['organisations']:
        there = listed[org['server']]
        source = listed[holder.id if org['server'] == remote.id else remote.id]
        record = next((known for known in source if known['uuid'] == org['uuid']), None) or \
            {'uuid': org['uuid'], 'name': org['name']}
        present = next((known for known in there if known['uuid'] == org['uuid']), None)
        if present is None:
            clash = next((known for known in there if normalisedName(known['name']) == normalisedName(record['name'])),
                         None)
            if clash is not None:
                raise Stop(org['server'], f"\"{clash['name']}\" there is another organisation (UUID {clash['uuid']}): "
                                          f"MISP would refuse to create {record['name']}; align them first")
        organisations.append(dict(org, id=present['id'] if present else None, name_there=present['name']
                                  if present else None, record=record))
    return {'organisations': organisations, 'role': role}


def keyComment(params: dict, holder: Server) -> str:
    return f"Sync from {holder.name}, set up by MISP Fleet Commander, {time.strftime('%Y-%m-%d')}"


def addOrganisation(current: Run, created: list, org: dict, server: Server) -> int:
    kind = 'local' if org['local'] else 'external'
    if org['id'] is not None:
        named = f" (named \"{org['name_there']}\" there)" if org['name_there'] and org['name_there'] != org['name'] \
            else ''
        current.end(server.id, current.begin(server.id, 'organisation', f"Organisation {org['name']}"), 'ok',
                    f'Already there{named}', object='organisation', id=org['id'], created=False)
        return org['id']
    step = current.begin(server.id, 'organisation', f"Create organisation {org['name']} ({kind})")
    try:
        added = misp.addOrganisation(server, org['record'], org['local'])
    except MispOpError as e:
        current.end(server.id, step, 'error', e.message)
        raise Failed()
    created.append((server, 'organisation', added['id'], step))
    current.end(server.id, step, 'ok', 'Created', object='organisation', id=added['id'], created=True)
    return added['id']


def entrySettings(entry: dict, remoteOrgId: int) -> dict:
    settings = {name: value for name, value in entry.items() if name not in ('url', 'name')}
    return dict(settings, name=entry['name'], url=entry['url'], remote_org_id=remoteOrgId)


def readBack(holder: Server, entryId: int, entry: dict) -> List[str]:
    """What MISP didn't keep of the entry as asked (an older MISP drops the columns it doesn't know)"""
    saved = next((found for found in misp.entries(holder) if found['id'] == entryId), None)
    if saved is None:
        return ['the entry is not listed']
    lost = []
    for name, wanted in entry.items():
        if name in FLAG_LABELS and bool(wanted) and not saved.get(name):
            lost.append(f'{FLAG_LABELS[name]} not kept')
    if normaliseUrl(saved.get('url')) != normaliseUrl(entry['url']):
        lost.append(f"URL saved as {saved.get('url')}")
    return lost


def testOutcome(link: Optional[dict], directions: List[str]) -> Optional[str]:
    """None when the entry works in every direction asked; else why not"""
    from application.health.links import classify_link
    from application.topology.graph import directionHealth
    if link is None:
        return 'it could not be tested (a test of its links was already running): test it from the link panel'
    health = classify_link(link)
    problems = []
    for direction in directions:
        level, reasons = directionHealth(health, direction)
        if level in ('broken', 'unknown'):
            problems.extend(reason['message'] for reason in reasons if reason['level'] == level
                            and reason['message'] not in problems)
    return '; '.join(problems) if problems else None


def whenDataMoves(params: dict, holder: Server, remote: Server) -> str:
    if params.get('paused'):
        return 'Paused: push and pull are off until you turn them on in the link panel'
    parts = []
    if params['entry'].get('push'):
        parts.append(f"new publications on {holder.name} now push to {remote.name}; existing events go with "
                     f"{holder.name}'s next scheduled full push")
    if params['entry'].get('pull'):
        parts.append(f"{holder.name} pulls from {remote.name} at its next scheduled pull")
    return '. '.join(part[0].upper() + part[1:] for part in parts)


def runCreate(current: Run, params: dict) -> None:
    holder, remote = current.server(params['holder']), current.server(params['remote'])
    if missingServers(current, params['holder'], params['remote']):
        return
    checks = {server.id: current.begin(server.id, 'check', f'Check {server.name} as it is now')
              for server in (remote, holder)}
    try:
        state = recheck(current, params, holder, remote)
    except Stop as stop:
        for serverId, step in checks.items():
            current.end(serverId, step, 'error' if serverId == stop.serverId else 'skipped',
                        stop.message if serverId == stop.serverId else None)
        current.record(stop.serverId, False, f'Nothing written: {stop.message}')
        current.recordRest('Nothing written')
        return
    for serverId, step in checks.items():
        current.end(serverId, step, 'ok')

    created: list = []
    orgIds: Dict[int, int] = {}
    key = None
    entryId = None
    try:
        for org in [org for org in state['organisations'] if org['server'] == remote.id]:
            orgIds[remote.id] = addOrganisation(current, created, org, remote)
        user = params['user']
        step = current.begin(remote.id, 'user', f"Create user {user['email']} (role \"{user['role_name']}\")")
        try:
            userId, key = misp.addUser(remote, user['email'], orgIds[remote.id], user['role_id'])
        except MispOpError as e:
            current.end(remote.id, step, 'error', e.message)
            raise Failed()
        created.append((remote, 'user', userId, step))
        current.end(remote.id, step, 'ok', 'Created (no email sent)', object='user', id=userId, created=True,
                    email=user['email'])

        step = current.begin(remote.id, 'key', 'Take its API key for the entry')
        keyId, message = None, 'From the new user'
        try:
            if key is None:
                keyId, key = misp.addKey(remote, userId, keyComment(params, holder))
                message = 'Minted (an advanced auth key)'
            else:
                keyId, message = commentAutoKey(remote, userId, key, keyComment(params, holder))
        except MispOpError as e:
            current.end(remote.id, step, 'error', e.message)
            raise Failed()
        current.end(remote.id, step, 'ok', message, object='key', id=keyId, created=True, with_user=True)

        for org in [org for org in state['organisations'] if org['server'] == holder.id]:
            orgIds[holder.id] = addOrganisation(current, created, org, holder)
        entry = params['entry']
        step = current.begin(holder.id, 'entry', f"Create the entry \"{entry['name']}\" → {entry['url']}")
        try:
            entryId = misp.addServer(holder, entrySettings(entry, orgIds[holder.id]), key)
        except MispOpError as e:
            current.end(holder.id, step, 'error', e.message)
            raise Failed()
        current.end(holder.id, step, 'ok', f'Created (#{entryId})', object='entry', id=entryId, created=True,
                    name=entry['name'])
    except Failed:
        key = None
        rollback(current, created)
        failedOn = next((serverId for serverId, steps in current.steps.items()
                         if any(step['status'] == 'error' and step['step'] != 'rollback' for step in steps)), None)
        message = next((step.get('message') for step in current.steps.get(failedOn, [])
                        if step['status'] == 'error'), '')
        if not created:
            tail = 'nothing was written'
        elif all(step.get('undone') for _, _, _, step in created):
            tail = 'what this job created was removed'
        else:
            tail = 'some of what this job created is left (see its steps)'
        current.record(failedOn, False, f'Failed: {message}; {tail}')
        current.recordRest(f'Not set up: {tail}')
        return
    finally:
        key = None   # Never kept beyond the entry's creation

    step = current.begin(holder.id, 'read_back', 'Read the entry back')
    try:
        lost = readBack(holder, entryId, params['entry'])
        current.end(holder.id, step, 'ok' if not lost else 'warning',
                    'As asked' if not lost else f"{holder.name}'s MISP: {'; '.join(lost)}", lost=lost)
    except MispOpError as e:
        current.end(holder.id, step, 'warning', f'Could not read it back: {e.message}')

    directions = [name for name in ('push', 'pull') if params['entry'].get(name)] or \
        ([params['mechanism']] + (['pull' if params['mechanism'] == 'push' else 'push'] if params.get('both') else []))
    step = current.begin(holder.id, 'test', 'Test it')
    problem = testOutcome(runLinkTest(holder, entryId), directions)
    current.end(holder.id, step, 'ok' if problem is None else 'error', 'Passed' if problem is None else problem)
    current.record(remote.id, True, f"Sync user {params['user']['email']} ready")
    if problem is not None:
        current.record(holder.id, False, f'Created (#{entryId}); test failed: {problem}')
        queueRefresh([holder])
        return
    current.note(holder.id, 'refresh', 'Refresh both servers', 'ok', 'Queued')
    queueRefresh([holder, remote])
    current.record(holder.id, True, f'Entry #{entryId} created and tested. {whenDataMoves(params, holder, remote)}')


def commentAutoKey(remote: Server, userId: int, key: str, comment: str):
    """(AuthKey ID or None, message): with advanced auth keys, the key MISP created with the user is an AuthKey row:
    give it the setup's comment (best effort)"""
    try:
        keys = misp.keysOf(remote, userId)
    except MispOpError:
        return None, 'From the new user'
    match = next((found for found in keys if found['start'] and key.startswith(found['start'])
                  and found['end'] and key.endswith(found['end'])), None)
    if match is None:
        return None, 'From the new user'
    try:
        misp.commentKey(remote, match['id'], comment)
    except MispOpError as e:
        return match['id'], f'From the new user (an advanced auth key; its comment could not be set: {e.message})'
    return match['id'], 'From the new user (an advanced auth key, commented)'


def deleteObject(server: Server, kind: str, objectId: int) -> None:
    if kind == 'entry':
        misp.deleteServer(server, objectId)
    elif kind == 'user':
        misp.deleteUser(server, objectId)
    elif kind == 'key':
        misp.deleteKey(server, objectId)
    elif kind == 'organisation':
        misp.deleteOrganisation(server, objectId)


def gone(error: MispOpError) -> bool:
    return error.response is not None and getattr(error.response, 'status_code', None) == 404


def rollback(current: Run, created: list) -> None:
    """Remove what this run created, newest first. An organisation MISP refuses to delete (in use) is kept"""
    for server, kind, objectId, origin in reversed(created):
        step = current.begin(server.id, 'rollback', f'Remove the {OBJECT_LABELS[kind]} it created (#{objectId})',
                             object=kind, id=objectId)
        try:
            deleteObject(server, kind, objectId)
        except MispOpError as e:
            if gone(e):
                origin['undone'] = True
                current.end(server.id, step, 'ok', 'Already gone')
            elif kind == 'organisation':
                current.end(server.id, step, 'kept', f'Kept: {e.message} (MISP keeps an organisation in use)')
            else:
                current.end(server.id, step, 'error', e.message)
            continue
        origin['undone'] = True
        current.end(server.id, step, 'ok', 'Removed')


# Edit, remove, undo

def runEdit(current: Run, params: dict) -> None:
    holder = current.server(params['holder'])
    if missingServers(current, params['holder']):
        return
    changes = params['set']
    words = ', '.join(f"{name} {'on' if on else 'off'}" for name, on in changes.items())
    step = current.begin(holder.id, 'edit_entry', f"Turn {words} in the entry \"{params['entry_name']}\"")
    try:
        saved = misp.editServer(holder, params['link_id'], changes)
    except MispOpError as e:
        current.end(holder.id, step, 'error', e.message)
        current.record(holder.id, False, f'Not changed: {e.message}')
        current.recordRest('Not changed')
        return
    lost = [FLAG_LABELS.get(name, name) for name, on in changes.items() if saved and bool(saved.get(name)) != on]
    current.end(holder.id, step, 'ok' if not lost else 'warning', 'Saved' if not lost else
                f"{holder.name}'s MISP kept {', '.join(lost)} as they were")
    turnedOn = [name for name, on in changes.items() if on and name in ('push', 'pull')]
    if turnedOn:
        step = current.begin(holder.id, 'test', 'Test it')
        problem = testOutcome(runLinkTest(holder, params['link_id']), turnedOn)
        current.end(holder.id, step, 'ok' if problem is None else 'error', 'Passed' if problem is None else problem)
        if problem is not None:
            current.record(holder.id, False, f'Changed; test failed: {problem}')
            queueRefresh([holder])
            return
    queueRefresh([holder])
    current.record(holder.id, True, f'Turned {words}')


def runRemove(current: Run, params: dict) -> None:
    holder = current.server(params['holder'])
    if missingServers(current, params['holder']):
        return
    step = current.begin(holder.id, 'delete_entry', f"Delete the entry \"{params['entry_name']}\" (#{params['link_id']})")
    try:
        misp.deleteServer(holder, params['link_id'])
        current.end(holder.id, step, 'ok', 'Deleted', object='entry', id=params['link_id'])
    except MispOpError as e:
        if not gone(e):
            current.end(holder.id, step, 'error', e.message)
            current.record(holder.id, False, f'Not deleted: {e.message}')
            current.recordRest('Left as it is: the entry could not be deleted')
            return
        current.end(holder.id, step, 'ok', 'Already gone')
    current.record(holder.id, True, f"Entry \"{params['entry_name']}\" deleted")
    refresh = [holder]
    user, remoteId = params.get('user'), params.get('remote')
    remote = current.server(remoteId) if remoteId is not None else None
    if user and remote is not None:
        step = current.begin(remote.id, 'disable_user', f"Disable {user['email']}")
        try:
            misp.disableUser(remote, user['id'])
            current.end(remote.id, step, 'ok', 'Disabled (it can be enabled again)', object='user', id=user['id'])
            current.record(remote.id, True, f"{user['email']} disabled")
        except MispOpError as e:
            if gone(e):
                current.end(remote.id, step, 'ok', 'Already gone')
                current.record(remote.id, True, f"{user['email']} is gone already")
            else:
                current.end(remote.id, step, 'error', e.message)
                current.record(remote.id, False, f"Could not disable {user['email']}: {e.message} (run it again to "
                                                 f"finish)")
        refresh.append(remote)
    queueRefresh(refresh)
    current.recordRest('Nothing to change here', skipped=True)


def runUndo(current: Run, params: dict) -> None:
    if missingServers(current, params.get('holder'), params.get('remote')):
        return
    for item in params['objects']:
        server = current.server(item['server'])
        step = current.begin(server.id, 'undo', f"Delete the {OBJECT_LABELS[item['object']]} "
                                                f"{item.get('label') or ''} (#{item['id']})".replace('  ', ' '),
                             object=item['object'], id=item['id'])
        try:
            deleteObject(server, item['object'], item['id'])
            current.end(server.id, step, 'ok', 'Deleted')
        except MispOpError as e:
            if gone(e):
                current.end(server.id, step, 'ok', 'Already gone')
            elif item['object'] == 'organisation':
                current.end(server.id, step, 'kept', f'Kept: {e.message} (MISP keeps an organisation in use)')
            else:
                current.end(server.id, step, 'error', e.message)
    for serverId, steps in current.steps.items():
        errors = [step for step in steps if step['status'] == 'error']
        kept = [step for step in steps if step['status'] == 'kept']
        summary = 'Undone' if not errors else f"Not all undone: {errors[0].get('message', '')} (run it again to " \
                                              f"finish)"
        if kept and not errors:
            summary += f" ({len(kept)} organisation{'s' if len(kept) > 1 else ''} kept: in use)"
        current.record(serverId, not errors, summary if steps else 'Nothing to undo here')
    queueRefresh([server for server in (current.server(serverId) for serverId in current.rows) if server])


# The setup a link comes from

def createdObjects(job: Job) -> List[dict]:
    """What a setup created and still holds (not removed by its rollback), newest first"""
    objects = []
    for row in job.results:
        steps = (row.response or {}).get('steps') if isinstance(row.response, dict) else None
        for step in steps or []:
            if step.get('created') and not step.get('undone') and not step.get('with_user') and step.get('id'):
                named = step.get('email') or (f"\"{step['name']}\"" if step.get('name') else '')
                objects.append({'server': row.server_id, 'server_name': row.server_name, 'object': step['object'],
                                'id': step['id'], 'label': named, 'seq': step.get('seq', 0)})
    return sorted(objects, key=lambda item: -item['seq'])


def setupOf(user, holderId: int, linkId) -> Optional[Job]:
    """The latest setup job that created this entry and hasn't been undone"""
    jobs = Job.query.filter(Job.kind == KIND, Job.user_id == user.id) \
        .filter(Job.results.any(JobResult.server_id == holderId)).order_by(Job.created.desc()).limit(200).all()
    undone = {(job.params or {}).get('setup_job') for job in jobs
              if job.status == 'done' and (job.params or {}).get('action') == 'undo'}
    for job in jobs:
        if (job.params or {}).get('action') != 'create' or job.id in undone:
            continue
        for row in job.results:
            steps = (row.response or {}).get('steps') if isinstance(row.response, dict) else None
            if row.server_id == holderId and any(step.get('step') == 'entry' and step.get('created')
                                                 and not step.get('undone') and str(step.get('id')) == str(linkId)
                                                 for step in steps or []):
                return job
    return None
