"""Pull or push now on one sync link: the `sync_now` job, its checks, and what MISP's answers become.

MISP's answers follow `ServersController::pull` / `push` and `ServerShell`: a success is `saveSuccessResponse`
(`{saved, success, name, message, url, id}`), a refusal HTTP 403 `saveFailResponse` (`{saved: false, name, message,
url, errors}`), an unknown entry a 404. With background jobs on the message is `… queued for background execution. Job
ID: N`, and the job ends on `Pull completed. N events pulled, …` or `Job done.` (push)."""
import uuid

import pytest

EVENT = '5f0c2b7e-1a2b-4c3d-8e9f-0123456789ab'


class Reply:
    """A `requests.Response` as the unit reads it"""

    def __init__(self, status, body=None, location=None):
        self.status_code, self._body = status, body
        self.ok = status < 400
        self.reason = {200: 'OK', 302: 'Found', 403: 'Forbidden', 404: 'Not Found', 500: 'Internal Server Error'}[status]
        self.is_redirect = location is not None
        self.headers = {'Location': location} if location else {}

    def json(self):
        if self._body is None:
            raise ValueError('not JSON')
        return self._body


def success(message):
    return Reply(200, {'saved': True, 'success': True, 'name': message, 'message': message, 'url': '/servers/pull/3',
                       'id': '3'})


def refusal(direction, reason):
    return Reply(403, {'saved': False, 'name': f'Could not {direction} Server', 'message': f'Could not {direction} Server',
                       'url': f'/servers/{direction}/3', 'errors': reason, 'id': '3'})


def entry(linkId=3, name='lab-b', push=True, pull=True):
    return {'Server': {'id': str(linkId), 'name': name, 'url': f'https://{name}.test', 'push': push, 'pull': pull,
                       'push_sightings': False, 'caching_enabled': False}}


@pytest.fixture()
def fleet(db, make_user):
    """One user with one fleet: lab-a holds a sync entry #3 to lab-b (push and pull on) and #4 to lab-c (push only)"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    user = make_user(f'sync-now-{uuid.uuid4().hex[:8]}@test.local')
    fleet = Fleet(name='Lab', description='', user_id=user.id, timestamp=1)
    db.session.add(fleet)
    db.session.commit()
    server = Server(name='lab-a', url='https://lab-a.test/', user_id=user.id, fleet_id=fleet.id)
    server.authkey = 'key-a'
    db.session.add(server)
    db.session.commit()
    redisModel.saveServerInfo(server.uuid, {'query_result': {'connectedServers': [
        entry(), entry(4, 'lab-c', push=True, pull=False)]}})
    yield user, fleet, server
    redisModel.deleteServerData(server.uuid, server.id)


@pytest.fixture()
def queued(monkeypatch):
    from application.workers import tasks
    calls = []
    monkeypatch.setattr(tasks, 'runJob', lambda job_id: calls.append(job_id))
    return calls


# The request

@pytest.mark.parametrize('body, expected', [
    ({'direction': 'pull'}, {'direction': 'pull', 'technique': 'full', 'event': None}),
    ({'direction': 'pull', 'technique': 'update'}, {'direction': 'pull', 'technique': 'update', 'event': None}),
    ({'direction': 'push', 'technique': 'incremental'}, {'direction': 'push', 'technique': 'incremental', 'event': None}),
    ({'direction': 'push', 'technique': 'event', 'event': f' {EVENT.upper()} '},
     {'direction': 'push', 'technique': 'event', 'event': EVENT}),
])
def test_what_can_be_asked(app, body, expected):
    from application.models.syncNow import parseRequest
    assert parseRequest(body) == expected


@pytest.mark.parametrize('body, message', [
    (None, 'must be an object'),
    ({'direction': 'both'}, '`direction`'),
    # MISP accepts an incremental pull in its controller, then fails in its model
    ({'direction': 'pull', 'technique': 'incremental'}, 'full, update, event'),
    ({'direction': 'push', 'technique': 'update'}, 'full, incremental, event'),
    ({'direction': 'pull', 'technique': 'pull_relevant_clusters'}, '`technique`'),
    ({'direction': 'pull', 'technique': 'event'}, 'event UUID'),
    ({'direction': 'pull', 'technique': 'event', 'event': '42'}, 'event UUID'),
    ({'direction': 'pull', 'technique': 'event', 'event': f'https://x.test/events/view/{EVENT}'}, 'event UUID'),
])
def test_what_is_refused(app, body, message):
    from application.models.syncNow import SyncNowError, parseRequest
    with pytest.raises(SyncNowError) as refused:
        parseRequest(body)
    assert message in refused.value.message


# The route

def test_a_pull_now_is_queued_on_the_server_holding_the_entry(client, auth_headers, fleet, queued):
    user, lab, server = fleet
    response = client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'pull', 'technique': 'update'},
                           headers=auth_headers(user))
    assert response.status_code == 202
    job = response.get_json()['job']
    assert response.get_json()['job_id'] == job['id'] and queued == [job['id']]
    assert job['kind'] == 'sync_now'
    assert job['params'] == {'link_id': 3, 'link_name': 'lab-b', 'direction': 'pull', 'technique': 'update',
                             'event': None}
    assert job['title'] == 'Pull from lab-b into lab-a: updates to events already here'
    assert job['fleet_id'] == lab.id
    assert [(result['server_name'], result['status']) for result in job['results']] == [('lab-a', 'pending')]


def test_a_push_of_one_event_is_titled_with_it(client, auth_headers, fleet, queued):
    user, _, server = fleet
    response = client.post(f'/servers/syncNow/{server.id}/4', json={'direction': 'push', 'technique': 'event',
                                                                    'event': EVENT}, headers=auth_headers(user))
    assert response.status_code == 202
    assert response.get_json()['job']['title'] == f'Push from lab-a to lab-c: event {EVENT}'


def test_a_pull_now_is_refused(client, auth_headers, fleet, make_user, queued):
    user, _, server = fleet
    headers = auth_headers(user)

    def ask(linkId=3, serverId=server.id, headers=headers, **body):
        return client.post(f'/servers/syncNow/{serverId}/{linkId}', json=body or {'direction': 'pull'}, headers=headers)

    # A direction that is off in the entry, even with a technique MISP would let through
    off = ask(4, direction='pull', technique='update')
    assert off.status_code == 409 and off.get_json()['error'] == 'Pull is off in this connection: turn it on first'
    missing = ask(9)
    assert missing.status_code == 404 and 'refresh the server' in missing.get_json()['error']
    assert ask(direction='sideways').status_code == 400
    assert ask(serverId=987654).status_code == 404
    stranger = make_user(f'stranger-{uuid.uuid4().hex[:8]}@test.local')
    assert ask(headers=auth_headers(stranger)).status_code == 404
    assert client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'pull'}).status_code == 401
    assert queued == []


def test_one_run_per_entry_and_direction_at_a_time(client, auth_headers, fleet, queued):
    user, _, server = fleet
    headers = auth_headers(user)
    first = client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'pull'}, headers=headers)
    assert first.status_code == 202
    again = client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'pull', 'technique': 'update'},
                        headers=headers)
    assert again.status_code == 409
    assert again.get_json()['error'] == 'A pull of this connection is running already: "Pull from lab-b into lab-a: ' \
                                        'new and changed events"'
    # The other direction, and another entry, are not held up
    assert client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'push'}, headers=headers).status_code == 202
    assert client.post(f'/servers/syncNow/{server.id}/4', json={'direction': 'push'}, headers=headers).status_code == 202
    assert len(queued) == 3


def test_not_started_through_the_jobs_api(client, auth_headers, fleet, queued):
    user, _, server = fleet
    response = client.post('/jobs', json={'kind': 'sync_now', 'server_ids': [server.id],
                                          'params': {'link_id': 3, 'direction': 'pull', 'technique': 'full'}},
                           headers=auth_headers(user))
    assert response.status_code == 400 and queued == []


# The unit

@pytest.fixture()
def misp(monkeypatch):
    """`answers[path]`: the Reply (or error dict) to a POST; the paths asked are kept. `follow` is replaced by
    `state['follow']` (a JobOutcome, or a MispOpError to raise)"""
    from application.models import mispJobs, syncNow
    state = {'answers': {}, 'asked': [], 'follow': None, 'followed': []}

    def fake(server, method, url, data=None, timeout=None, max_bytes=None, allow_redirects=True):
        assert method == 'POST' and allow_redirects is False and timeout == syncNow.REQUEST_TIMEOUT
        state['asked'].append(url)
        return state['answers'][url]

    def follow(server, jobId, queue, timeout=300, interval=3):
        state['followed'].append((jobId, queue, timeout, interval))
        if isinstance(state['follow'], Exception):
            raise state['follow']
        return state['follow']
    monkeypatch.setattr(syncNow, 'mispRawRequest', fake)
    monkeypatch.setattr(mispJobs, 'follow', follow)
    return state


def run(server, **params):
    from application.models.syncNow import unit
    return unit(server, {'link_id': 3, 'link_name': 'lab-b', 'event': None, **params})


def test_a_queued_pull_is_followed_to_its_end(fleet, misp):
    from application.models.mispJobs import JobOutcome
    _, _, server = fleet
    misp['answers']['/servers/pull/3/full'] = success('Pull queued for background execution. Job ID: 12')
    done = 'Pull completed. 3 events pulled, 0 events could not be pulled, 0 proposals pulled, 2 sightings pulled, ' \
           '0 clusters pulled, 0 analyst data pulled, 0 collections pulled.'
    misp['follow'] = JobOutcome(12, 'done', 100, done)
    result = run(server, direction='pull', technique='full')
    assert result.ok and result.summary == done and result.http_status == 200
    assert misp['followed'] == [(12, 'default', 300, 5)]
    assert result.response == {'direction': 'pull', 'technique': 'full', 'misp_job': 12, 'state': 'done',
                               'progress': 100, 'message': done,
                               'answer': 'Pull queued for background execution. Job ID: 12'}


def test_a_push_job_says_nothing_but_done(fleet, misp):
    from application.models.mispJobs import JobOutcome
    _, _, server = fleet
    misp['answers']['/servers/push/3/incremental'] = success('Push queued for background execution. Job ID: 13')
    misp['follow'] = JobOutcome(13, 'done', 100, 'Job done.')
    result = run(server, direction='push', technique='incremental')
    assert result.ok and result.summary == 'Push done (MISP job 13)'


@pytest.mark.parametrize('outcome, ok, summary', [
    (('failed', 100, 'ERROR: Not authorised. This is either due to an invalid auth key…'), False,
     'ERROR: Not authorised. This is either due to an invalid auth key…'),
    (('failed', 0, ''), False, 'MISP job 12 failed'),
    # The run started: how it ends is on MISP's jobs page
    (('running', 40, ''), True, 'Still running in MISP after 5 min (job 12, 40%)'),
])
def test_how_a_followed_job_ends(fleet, misp, outcome, ok, summary):
    from application.models.mispJobs import JobOutcome
    _, _, server = fleet
    misp['answers']['/servers/pull/3/update'] = success('Pull queued for background execution. Job ID: 12')
    misp['follow'] = JobOutcome(12, *outcome)
    result = run(server, direction='pull', technique='update')
    assert (result.ok, result.summary) == (ok, summary)
    assert result.response['state'] == outcome[0]


def test_a_job_that_cannot_be_followed_was_still_queued(fleet, misp):
    from application.models.mispOps import MispOpError
    _, _, server = fleet
    misp['answers']['/servers/pull/3/full'] = success('Pull queued for background execution. Job ID: 12')
    misp['follow'] = MispOpError('Could not read the MISP job: HTTP 404 Not Found')
    result = run(server, direction='pull', technique='full')
    assert result.ok
    assert result.summary == 'Queued as MISP job 12; could not follow it: Could not read the MISP job: HTTP 404 Not Found'
    assert result.response['state'] == 'queued'


def test_without_background_jobs_misp_answers_when_it_is_over(fleet, misp):
    _, _, server = fleet
    misp['answers']['/servers/push/3/full'] = success('Push complete. 4 events pushed, 1 events could not be pushed.')
    result = run(server, direction='push', technique='full')
    assert result.ok and result.http_status == 200
    assert result.summary == 'Push complete. 4 events pushed, 1 events could not be pushed.'
    assert misp['followed'] == [] and result.response['state'] == 'done'


@pytest.mark.parametrize('answer, summary', [
    (refusal('pull', 'Pull setting not enabled for this server.'),
     'MISP refused the pull: Pull setting not enabled for this server.'),
    (Reply(404, {'name': 'Invalid server', 'message': 'Invalid server', 'url': '/servers/pull/3'}),
     'MISP refused the pull: MISP has no sync connection #3'),
    (Reply(403, {'name': 'Authentication failed. Please make sure you pass the API key…', 'message': 'Authentication '
                 'failed. Please make sure you pass the API key…', 'url': '/servers/pull/3'}),
     'MISP did not pull: HTTP 403 Forbidden: Authentication failed. Please make sure you pass the API key…'),
    (Reply(500), 'MISP did not pull: HTTP 500 Internal Server Error'),
    ({'error': 'Server unreachable'}, 'MISP did not pull: Server unreachable'),
    ({'error': 'Request timed out'}, 'MISP did not answer within 10 min: the pull may still be running there'),
    (Reply(302, location='https://misp.internal/servers/index'),
     'MISP answered with a redirect: the pull may not have run'),
])
def test_what_did_not_run(fleet, misp, answer, summary):
    _, _, server = fleet
    misp['answers']['/servers/pull/3/full'] = answer
    result = run(server, direction='pull', technique='full')
    assert not result.ok and result.summary == summary
    assert misp['followed'] == []


def test_a_pull_of_one_event_sends_its_uuid(fleet, misp, monkeypatch):
    from application.models import eventTrace
    _, _, server = fleet
    monkeypatch.setattr(eventTrace, 'lookUp', lambda *args: pytest.fail('a pulled event is the remote\'s'))
    misp['answers'][f'/servers/pull/3/{EVENT}'] = success('Pull completed. 1 events pulled, 0 events could not be '
                                                          'pulled, 0 proposals pulled, 0 sightings pulled, 0 clusters '
                                                          'pulled, 0 analyst data pulled, 0 collections pulled.')
    result = run(server, direction='pull', technique='event', event=EVENT)
    assert result.ok and misp['asked'] == [f'/servers/pull/3/{EVENT}']


def test_a_push_of_one_event_sends_the_holders_id(fleet, misp, monkeypatch):
    from application.models import eventTrace
    _, _, server = fleet
    looked = []
    monkeypatch.setattr(eventTrace, 'lookUp', lambda srv, uuid_: looked.append(uuid_) or (None, {'id': '42'}))
    misp['answers']['/servers/push/3/42'] = success('Push complete. 1 events pushed, 0 events could not be pushed.')
    result = run(server, direction='push', technique='event', event=EVENT)
    assert result.ok and looked == [EVENT] and misp['asked'] == ['/servers/push/3/42']


@pytest.mark.parametrize('lookup, summary', [
    ((None, None), f'lab-a does not hold event {EVENT}'),
    (('Server unreachable', None), 'Could not look the event up: Server unreachable'),
])
def test_a_push_of_an_event_the_holder_lacks(fleet, misp, monkeypatch, lookup, summary):
    from application.models import eventTrace
    _, _, server = fleet
    monkeypatch.setattr(eventTrace, 'lookUp', lambda *args: lookup)
    result = run(server, direction='push', technique='event', event=EVENT)
    assert not result.ok and result.summary == summary and misp['asked'] == []


def test_a_direction_turned_off_since_is_not_run(fleet, misp):
    """A retry, or a run queued before the direction was turned off: the stored entry is read again"""
    _, _, server = fleet
    from application.models.syncNow import unit
    result = unit(server, {'link_id': 4, 'link_name': 'lab-c', 'direction': 'pull', 'technique': 'update',
                           'event': None})
    assert not result.ok and result.summary == 'Pull is off in this connection: turn it on first'
    assert misp['asked'] == []


@pytest.mark.parametrize('params', [
    {'direction': 'pull', 'technique': 'incremental'},
    {'direction': 'sideways', 'technique': 'full'},
    {'direction': 'pull', 'technique': 'full', 'link_id': '3'},
])
def test_parameters_the_unit_never_sends(fleet, misp, params):
    _, _, server = fleet
    result = run(server, **params)
    assert not result.ok and result.summary == 'Unknown pull or push' and misp['asked'] == []


def test_a_run_and_its_retry(app, client, auth_headers, fleet, misp, queued):
    """Run through the job runner, then retried by the jobs API with the same parameters"""
    import application.models.jobRunner as jobRunner
    from application.DBModels import Job, db
    user, _, server = fleet
    misp['answers']['/servers/pull/3/full'] = refusal('pull', 'Pull setting not enabled for this server.')
    response = client.post(f'/servers/syncNow/{server.id}/3', json={'direction': 'pull'}, headers=auth_headers(user))
    jobRunner.run(response.get_json()['job_id'])
    job = db.session.get(Job, response.get_json()['job_id'])
    assert job.status == 'failed'
    assert job.results[0].summary == 'MISP refused the pull: Pull setting not enabled for this server.'
    retried = client.post(f'/jobs/{job.id}/retry', json={'only_failed': True}, headers=auth_headers(user))
    assert retried.status_code == 202
    again = retried.get_json()['job']
    assert again['kind'] == 'sync_now' and again['params'] == job.params
    assert again['title'] == f'Retry: {job.title}'
