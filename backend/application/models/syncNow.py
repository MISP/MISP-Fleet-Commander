#!/usr/bin/env python3
"""Pull or push now on one sync link: the job of kind `sync_now`, run on the server holding the entry (the holder).

In MISP's terms (`ServersController::pull` / `push`):
- `POST /servers/pull/{id}/{technique}`: `full` lists every event the remote shares and fetches the new or changed
  ones, then proposals, sightings and analyst data; `update` only the events already held here; an event UUID fetches
  that event. (`incremental` passes the controller but fails in MISP's model: never sent.)
- `POST /servers/push/{id}/{technique}`: `full` sends every event the remote lacks or holds in an older version;
  `incremental` the events created since the entry's last push; an event id pushes that event (the holder's own id).
- With background jobs on, MISP only queues the run (`… queued for background execution. Job ID: N`) and the unit
  follows that job for a while. Without, MISP answers once the whole run is over.

MISP lets an `update` pull or a single event through when the entry's pull is off, and pushes sightings when its push
is off. MFC never does: a direction that is off in the entry is refused before anything is queued."""

from typing import Optional

from application.DBModels import Job, JobResult, Server
from application.controllers.utils import MISP_CONNECT_TIMEOUT, errorText, mispRawRequest, responseJson
from application.models import jobs as jobModel
from application.models import mispJobs
from application.models.jobs import UnitResult
from application.models.mispOps import MispOpError, checked, flag

KIND = 'sync_now'
TECHNIQUES = {
    'pull': {'full': 'new and changed events', 'update': 'updates to events already here', 'event': 'one event'},
    'push': {'full': 'new and changed events', 'incremental': 'events created since the last push',
             'event': 'one event'},
}
# A synchronous MISP answers once the whole run is over
REQUEST_TIMEOUT = (MISP_CONNECT_TIMEOUT, 600)
# How long a queued MISP job is followed: the MFC worker waits meanwhile
FOLLOW_SECONDS = 300
FOLLOW_INTERVAL = 5
QUEUE = 'default'
UNFINISHED = ('queued', 'running')


class SyncNowError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def parseRequest(body) -> dict:
    """`{direction, technique, event?}` → `{direction, technique, event}` (`event`: a lowercased UUID or None)"""
    from application.models.eventTrace import UUID_PATTERN
    if not isinstance(body, dict):
        raise SyncNowError('The body must be an object: `{direction, technique, event?}`')
    direction = body.get('direction')
    if direction not in TECHNIQUES:
        raise SyncNowError('`direction` must be `pull` or `push`')
    technique = body.get('technique', 'full')
    if technique not in TECHNIQUES[direction]:
        raise SyncNowError(f"`technique` must be one of: {', '.join(TECHNIQUES[direction])}")
    event = None
    if technique == 'event':
        value = body.get('event')
        found = UUID_PATTERN.fullmatch(value.strip()) if isinstance(value, str) else None
        if found is None:
            raise SyncNowError('`event` must be an event UUID')
        event = found.group(0).lower()
    return {'direction': direction, 'technique': technique, 'event': event}


def entryOf(server: Server, linkId: int) -> Optional[dict]:
    """The sync entry as the server's last snapshot holds it (`Server` of a connected server), or None"""
    from application import redisModel
    snapshot = redisModel.getServerInfo(server.uuid) or {}
    links = (snapshot.get('query_result') or {}).get('connectedServers')
    for link in links if isinstance(links, list) else []:
        entry = link.get('Server') if isinstance(link, dict) else None
        if isinstance(entry, dict) and str(entry.get('id')) == str(linkId):
            return entry
    return None


def runningFor(server: Server, linkId: int, direction: str) -> Optional[Job]:
    """An unfinished pull (or push) now of that entry"""
    jobs = Job.query.filter(Job.kind == KIND, Job.status.in_(UNFINISHED),
                            Job.results.any(JobResult.server_id == server.id)).all()
    return next((job for job in jobs if (job.params or {}).get('link_id') == linkId
                 and (job.params or {}).get('direction') == direction), None)


def describe(request: dict) -> str:
    if request['technique'] == 'event':
        return f"event {request['event']}"
    return TECHNIQUES[request['direction']][request['technique']]


def titleOf(server: Server, remoteName: str, request: dict) -> str:
    if request['direction'] == 'pull':
        return f"Pull from {remoteName} into {server.name}: {describe(request)}"
    return f"Push from {server.name} to {remoteName}: {describe(request)}"


def create(user, serverId: int, linkId: int, body) -> Job:
    """Queue a pull or push now of the server's entry `linkId`, after the checks that need no MISP call"""
    from application.models import servers as serverModel
    from application.models import userJobs
    request = parseRequest(body)
    server = serverModel.getForUser(user, serverId)
    if server is None:
        raise SyncNowError('Unknown server', 404)
    entry = entryOf(server, linkId)
    if entry is None:
        raise SyncNowError(f'{server.name} has no sync connection #{linkId} (as last refreshed): refresh the server',
                           404)
    direction = request['direction']
    if not flag(entry.get(direction)):
        raise SyncNowError(f"{direction.capitalize()} is off in this connection: turn it on first", 409)
    running = runningFor(server, linkId, direction)
    if running is not None:
        raise SyncNowError(f'A {direction} of this connection is running already: "{running.title}"', 409)
    remoteName = str(entry.get('name') or entry.get('url') or f'#{linkId}')
    params = {'link_id': linkId, 'link_name': remoteName, **request}
    job = jobModel.create(user, KIND, [server], params=params, title=titleOf(server, remoteName, request),
                          fleet=server.fleet)
    try:
        return userJobs.enqueue(job)
    except userJobs.JobError as e:
        raise SyncNowError(e.message, e.status)


# The unit

def localEventId(server: Server, uuid: str) -> str:
    """The holder's id of the event, as MISP's push takes it"""
    from application.models.eventTrace import lookUp
    error, copy = lookUp(server, uuid)
    if error is not None:
        raise MispOpError(f'Could not look the event up: {error}')
    if copy is None or not str(copy.get('id') or '').isdigit():
        raise MispOpError(f'{server.name} does not hold event {uuid}')
    return str(int(copy['id']))


def answerText(answer) -> str:
    if isinstance(answer, dict):
        for key in ('message', 'name', 'success'):
            if isinstance(answer.get(key), str) and answer[key]:
                return answer[key]
    return ''


def sent(server: Server, direction: str, linkId: int, technique: str):
    """MISP's answer to the pull or push (a `requests.Response`); MispOpError with the reason when it did not run"""
    result = mispRawRequest(server, 'POST', f'/servers/{direction}/{linkId}/{technique}', {}, timeout=REQUEST_TIMEOUT,
                            allow_redirects=False)
    if isinstance(result, dict) and result.get('error') == 'Request timed out':
        raise MispOpError(f'MISP did not answer within {REQUEST_TIMEOUT[1] // 60} min: the {direction} may still be '
                          f'running there')
    if not isinstance(result, dict) and not result.ok:
        # MISP's refusals carry the reason in `errors` (`Pull setting not enabled for this server.`)
        answer = responseJson(result)
        reason = errorText(answer.get('errors')) if isinstance(answer, dict) else ''
        if result.status_code == 404:
            reason = reason or f'MISP has no sync connection #{linkId}'
        if reason:
            raise MispOpError(f'MISP refused the {direction}: {reason}', result)
    return checked(result, f'MISP did not {direction}')


def followed(server: Server, jobId: int, direction: str, response: dict) -> UnitResult:
    try:
        outcome = mispJobs.follow(server, jobId, QUEUE, timeout=FOLLOW_SECONDS, interval=FOLLOW_INTERVAL)
    except MispOpError as e:
        response.update(state='queued')
        return UnitResult(True, summary=f'Queued as MISP job {jobId}; could not follow it: {e.message}',
                          response=response)
    response.update(state=outcome.state, progress=outcome.progress, message=outcome.message)
    if outcome.state == 'running':
        return UnitResult(True, summary=f'Still running in MISP after {FOLLOW_SECONDS // 60} min (job {jobId}, '
                                        f'{outcome.progress}%)', response=response)
    if outcome.state == 'failed':
        return UnitResult(False, summary=outcome.message or f'MISP job {jobId} failed', response=response)
    # A push's job ends on `Job done.`: its counts only go to MISP's log
    done = outcome.message if direction == 'pull' and outcome.message else \
        f"{direction.capitalize()} done (MISP job {jobId})"
    return UnitResult(True, summary=done, response=response)


def unit(server: Server, params: dict) -> UnitResult:
    direction, technique, linkId = params.get('direction'), params.get('technique'), params.get('link_id')
    if direction not in TECHNIQUES or technique not in TECHNIQUES[direction] or not isinstance(linkId, int):
        return UnitResult(False, summary='Unknown pull or push')
    response = {'direction': direction, 'technique': technique}
    # Checked again here for a retry, or a run queued before the direction was turned off
    entry = entryOf(server, linkId)
    if entry is not None and not flag(entry.get(direction)):
        return UnitResult(False, summary=f'{direction.capitalize()} is off in this connection: turn it on first',
                          response=response)
    try:
        asked = technique
        if technique == 'event':
            asked = params['event'] if direction == 'pull' else localEventId(server, params['event'])
        result = sent(server, direction, linkId, asked)
    except MispOpError as e:
        return UnitResult(False, http_status=getattr(e.response, 'status_code', None), summary=e.message,
                          response=response)
    if result.is_redirect:
        return UnitResult(False, http_status=result.status_code,
                          summary=f'MISP answered with a redirect: the {direction} may not have run', response=response)
    text = answerText(responseJson(result))
    response['answer'] = text
    jobId = mispJobs.jobIdIn(text)
    if jobId is not None:
        response['misp_job'] = jobId
        outcome = followed(server, jobId, direction, response)
        outcome.http_status = result.status_code  # MISP's answer to the pull or push itself
        return outcome
    response['state'] = 'done'
    return UnitResult(True, http_status=result.status_code, summary=text or f'{direction.capitalize()} done',
                      response=response)
