"""Where a real event is: one lookup of its UUID on every server of the user (each of their fleets), as a job.

Each unit answers whether the server holds the event and, when it does, what its copy is like: original or synced
(`locked`), published, distribution, sharing group, creator, version, event tags. When it doesn't, whether the UUID is
on the server's event blocklist. The Strategic View lays these answers over what the flow engine predicts.

The lookups, in MISP's terms:
- `HEAD /events/view/<uuid>`: 200 or 404, no body. A site admin's key sees every event.
- `POST /events/index {"eventid": "<uuid>"}`: a 36-character value filters on the event's UUID only, and the REST
  answer carries the event's columns with its organisations, sharing group and exportable tags. (Not restSearch: its
  `uuid` also matches attribute UUIDs, and its JSON export only returns published events with IDS attributes.)
- `GET /eventBlocklists/index/event_uuid:<uuid>`: the blocklist rows for that UUID (a redirect when blocklisting is
  off).

The event's title and tags were fetched with its owner's keys: like a query's rows, only the owner sees them (an admin
reading someone else's trace gets the rest).
"""
import json
import re
from typing import Any, List, Optional, Tuple

from application.DBModels import Job, Server
from application.controllers.utils import mispRawRequest
from application.models import fleets as fleetModel
from application.models import jobs as jobModel
from application.models import userJobs
from application.models.jobs import UnitResult
from application.models.userJobs import JobError

KIND = 'event_trace'
UUID_PATTERN = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.IGNORECASE)
# An event index answer is one event (its galaxy clusters included); a blocklist answer, its rows for one UUID
ANSWER_MAX_BYTES = 512 * 1024
DISTRIBUTIONS = {0: 'Your organisation only', 1: 'This community only', 2: 'Connected communities',
                 3: 'All communities', 4: 'Sharing group'}
# Only the trace's owner sees these: they come from the event itself
OWNER_ONLY_EVENT_FIELDS = ('info', 'tags')
OWNER_ONLY_BLOCKLIST_FIELDS = ('comment', 'event_info')


def parseUuid(value) -> str:
    """The event UUID in `value`: a UUID, or any text holding one (an event's URL)"""
    if not isinstance(value, str) or len(value) > 2048:
        raise JobError('`uuid` must be an event UUID')
    found = UUID_PATTERN.search(value)
    if found is None:
        raise JobError('`uuid` must be an event UUID')
    return found.group(0).lower()


def serversOf(user) -> List[Server]:
    """Every server of the user, whichever fleet it is in"""
    return Server.query.filter(Server.user_id == user.id).order_by(Server.fleet_id, Server.name, Server.id).all()


def create(user, fleet_id: int, value) -> Job:
    """The trace of an event, queued: one unit per server of the user. `fleet_id` is the fleet whose map asked for it
    (the job is filed under it)"""
    fleet = fleetModel.getForUser(user, fleet_id)
    if fleet is None:
        raise JobError('Unknown fleet', 404)
    uuid = parseUuid(value)
    servers = serversOf(user)
    if not servers:
        raise JobError('You have no servers to ask', 409)
    job = jobModel.create(user, KIND, servers, params={'uuid': uuid}, title=f'Trace of event {uuid}', fleet=fleet)
    return userJobs.enqueue(job)


# A unit

def flag(value) -> bool:
    return value in (True, 1, '1', 'true', 'True')


def number(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def jsonOf(response) -> Any:
    try:
        return json.loads(response.content or b'null')
    except (ValueError, TypeError):
        return None


def failure(response) -> Optional[str]:
    """Why the server couldn't be asked, from a transport failure or MISP's refusal; None when it answered"""
    if isinstance(response, dict):
        return response.get('error') or 'No answer'
    status = response.status_code
    if status in (401, 403):
        return f'The key was refused (HTTP {status})'
    if status >= 500:
        return f'The server failed (HTTP {status})'
    return None


def organisation(value) -> Optional[dict]:
    if not isinstance(value, dict) or not value.get('uuid'):
        return None
    return {'uuid': str(value['uuid']).lower(), 'name': str(value.get('name') or '')}


def eventTags(event: dict) -> List[dict]:
    tags = []
    for entry in event.get('EventTag') or []:
        if not isinstance(entry, dict):
            continue
        tag = entry.get('Tag') if isinstance(entry.get('Tag'), dict) else {}
        name = str(tag.get('name') or '').strip()
        if name:
            tags.append({'name': name, 'local': flag(entry.get('local'))})
    return tags


def copyOf(item: dict, uuid: str) -> Optional[dict]:
    """The copy described by one event of an index answer, or None when it isn't that event. Recent MISPs list events
    flat, older ones under `Event`"""
    if not isinstance(item, dict):
        return None
    event = dict(item.get('Event')) if isinstance(item.get('Event'), dict) else dict(item)
    for key in ('Org', 'Orgc', 'SharingGroup', 'EventTag'):
        if key not in event and key in item:
            event[key] = item[key]
    if str(event.get('uuid') or '').lower() != uuid:
        return None
    distribution = number(event.get('distribution'))
    group = event.get('SharingGroup') if isinstance(event.get('SharingGroup'), dict) else None
    return {
        'id': str(event.get('id') or ''),
        'info': str(event.get('info') or ''),
        'published': flag(event.get('published')),
        'distribution': distribution,
        'sharing_group': {'uuid': str(group.get('uuid') or '').lower() or None, 'name': str(group.get('name') or '')}
        if distribution == 4 and group else None,
        'locked': flag(event.get('locked')),
        'timestamp': number(event.get('timestamp')),
        'publish_timestamp': number(event.get('publish_timestamp')),
        'orgc': organisation(event.get('Orgc')),
        'org': organisation(event.get('Org')),
        'tags': eventTags(event),
        'attribute_count': number(event.get('attribute_count')),
    }


def lookUp(server: Server, uuid: str) -> Tuple[Optional[str], Optional[dict]]:
    """(error, copy): the server's copy of the event; (None, None) when the index doesn't list it"""
    response = mispRawRequest(server, 'POST', '/events/index', {'eventid': uuid}, max_bytes=ANSWER_MAX_BYTES)
    error = failure(response)
    if error is not None:
        return error, None
    if response.status_code != 200:
        return f'Unexpected answer to the event index (HTTP {response.status_code})', None
    answer = jsonOf(response)
    if not isinstance(answer, list):
        return 'Unexpected answer to the event index', None
    for item in answer:
        copy = copyOf(item, uuid)
        if copy is not None:
            return None, copy
    return None, None


def blocklisted(server: Server, uuid: str):
    """The server's blocklist entry for the UUID, False when there is none, None when it can't be told (blocklisting
    off: MISP redirects; the key may not read it; anything unexpected)"""
    response = mispRawRequest(server, 'GET', f'/eventBlocklists/index/event_uuid:{uuid}', max_bytes=ANSWER_MAX_BYTES)
    if isinstance(response, dict) or response.status_code != 200 or getattr(response, 'history', None):
        return None
    answer = jsonOf(response)
    if not isinstance(answer, list):
        return None
    for row in answer:
        row = row.get('EventBlocklist', row) if isinstance(row, dict) else None
        if isinstance(row, dict) and str(row.get('event_uuid') or '').lower() == uuid:
            return {'created': str(row.get('created') or ''), 'comment': str(row.get('comment') or ''),
                    'event_info': str(row.get('event_info') or ''), 'event_orgc': str(row.get('event_orgc') or '')}
    return False


def siteAdmin(server: Server) -> Optional[bool]:
    """Whether the server's key is a site admin's, as its last snapshot recorded it"""
    from application.models.queryCapability import isOn, snapshotRole
    role = snapshotRole(server)
    if role is None or 'perm_site_admin' not in role:
        return None
    return isOn(role.get('perm_site_admin'))


def summaryOf(answer: dict) -> str:
    if not answer['present']:
        if answer['blocklisted']:
            return "Doesn't hold it · on its event blocklist"
        if answer['site_admin'] is False:
            return "Doesn't show it to this key (not a site admin's)"
        return "Doesn't hold it"
    copy = answer['event']
    if copy is None:
        return 'Holds it · its details are not listed (protected event?)'
    parts = ['Holds a synced copy' if copy['locked'] else 'Holds the original',
             'published' if copy['published'] else 'not published']
    if copy['distribution'] == 4 and copy['sharing_group']:
        parts.append(f"sharing group {copy['sharing_group']['name'] or copy['sharing_group']['uuid']}")
    elif copy['distribution'] in DISTRIBUTIONS:
        parts.append(DISTRIBUTIONS[copy['distribution']])
    return ' · '.join(parts)


def unit(server: Server, params: dict) -> UnitResult:
    """Whether the server holds the event, and its copy or its blocklist entry"""
    where = {'fleet_id': server.fleet_id}  # Every answer says it: the map groups the servers it doesn't show by fleet
    try:
        uuid = parseUuid(params.get('uuid'))
    except JobError as e:
        return UnitResult(False, summary=e.message, response=where)
    answer = {'present': False, 'event': None, 'blocklisted': None, 'site_admin': siteAdmin(server), **where}
    response = mispRawRequest(server, 'HEAD', f'/events/view/{uuid}')
    error = failure(response)
    if error is not None:
        return UnitResult(False, http_status=None if isinstance(response, dict) else response.status_code,
                          summary=error, response=where)
    status = response.status_code
    if status == 200:
        answer['present'] = True
        error, copy = lookUp(server, uuid)
        if error is not None:
            return UnitResult(False, http_status=status, summary=f'Holds it, but {error[0].lower()}{error[1:]}',
                              response=where)
        answer['event'] = copy
    elif status == 404:
        answer['blocklisted'] = blocklisted(server, uuid)
    else:
        # A MISP that doesn't answer HEAD: the index alone says whether it holds the event
        error, copy = lookUp(server, uuid)
        if error is not None:
            return UnitResult(False, http_status=status, summary=error, response=where)
        answer['present'] = copy is not None
        answer['event'] = copy
        if copy is None:
            answer['blocklisted'] = blocklisted(server, uuid)
    return UnitResult(True, http_status=200, summary=summaryOf(answer), response=answer)


# Reading a trace back

def forViewer(serialized: dict, job: Job, user) -> dict:
    """A serialized trace as `user` may see it: its owner, everything; an admin, without the event's own content"""
    if job.kind != KIND or job.user_id == user.id:
        return serialized
    for result in serialized.get('results') or []:
        answer = result.get('response')
        if not isinstance(answer, dict):
            continue
        answer = dict(answer)
        if isinstance(answer.get('event'), dict):
            answer['event'] = {key: value for key, value in answer['event'].items()
                               if key not in OWNER_ONLY_EVENT_FIELDS}
        if isinstance(answer.get('blocklisted'), dict):
            answer['blocklisted'] = {key: value for key, value in answer['blocklisted'].items()
                                     if key not in OWNER_ONLY_BLOCKLIST_FIELDS}
        result['response'] = answer
    return serialized
