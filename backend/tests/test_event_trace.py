"""Tracing a real event: its UUID looked up on every server of the user, as a job of kind `event_trace`.

MISP's answers follow its code: `HEAD /events/view/<uuid>` (200 / 404, no body), the REST event index filtered by
`eventid` (flat events with `Org`, `Orgc`, `SharingGroup`, `EventTag[].Tag`), the event blocklist index filtered by
`event_uuid` (flat rows; a redirect when blocklisting is off)."""
import json
import uuid

import pytest

EVENT = '5f0c2b7e-1a2b-4c3d-8e9f-0123456789ab'
OTHER = '6a1d3c8f-2b3c-4d4e-9f0a-123456789abc'
ORG_A = {'id': '1', 'name': 'CIRCL', 'uuid': '55f6ea5e-2c60-40e5-964f-47a8950d210f'}
ORG_B = {'id': '4', 'name': 'Partner', 'uuid': '5d4a2c4e-8e9f-4b2a-9c3d-0e1f2a3b4c5d'}


class FakeResponse:
    def __init__(self, status_code, content=b'', history=None):
        self.status_code = status_code
        self.content = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.headers = {'Content-Type': 'application/json'}
        self.history = history or []


def indexed(locked=False, published=True, distribution='3', group=None, tags=(), uuid_=EVENT, timestamp='1764600000'):
    event = {
        'id': '42', 'org_id': '4', 'orgc_id': '1', 'info': 'Phishing wave', 'uuid': uuid_, 'published': published,
        'distribution': distribution, 'sharing_group_id': '7' if group else '0', 'locked': locked,
        'timestamp': timestamp, 'publish_timestamp': '1764600100', 'attribute_count': '12',
        'Org': ORG_B, 'Orgc': ORG_A,
        'EventTag': [{'id': str(i), 'event_id': '42', 'tag_id': str(10 + i), 'local': local,
                      'Tag': {'id': str(10 + i), 'name': name, 'colour': '#ffffff', 'is_galaxy': False}}
                     for i, (name, local) in enumerate(tags)],
    }
    if group:
        event['SharingGroup'] = group
    return event


@pytest.fixture()
def misp(monkeypatch):
    """Fake MISP servers: `answers[(url or None, method, path)]` is a FakeResponse, an error dict, or None (404).
    Requests are kept as (server url, method, path, body)"""
    from application.models import eventTrace
    state = {'answers': {}, 'requests': []}

    def fake(server, method, url, data=None, timeout=None, max_bytes=None):
        state['requests'].append((server.url, method, url, data))
        answer = state['answers'].get((server.url, method, url), state['answers'].get((None, method, url)))
        if answer is None:
            return FakeResponse(404, {'name': 'Not Found', 'message': 'Not Found'})
        return answer
    monkeypatch.setattr(eventTrace, 'mispRawRequest', fake)
    return state


@pytest.fixture()
def fleets(db, make_user):
    """One user, two fleets: A (misp-a, misp-b) and B (misp-c)"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    user = make_user(f'trace-{uuid.uuid4().hex[:8]}@test.local')
    fleetA = Fleet(name='Fleet A', description='', user_id=user.id, timestamp=1)
    fleetB = Fleet(name='Fleet B', description='', user_id=user.id, timestamp=1)
    db.session.add_all([fleetA, fleetB])
    db.session.commit()
    servers = {}
    for name, fleet in (('misp-a', fleetA), ('misp-b', fleetA), ('misp-c', fleetB)):
        server = Server(name=name, url=f'https://{name}.test/', user_id=user.id, fleet_id=fleet.id)
        server.authkey = f'key-{name}'
        db.session.add(server)
        servers[name] = server
    db.session.commit()
    yield user, fleetA, fleetB, servers
    for server in servers.values():
        redisModel.deleteServerData(server.uuid, server.id)


def role(server, siteAdmin):
    from application import redisModel
    redisModel.saveServerInfo(server.uuid, {'query_result': {'serverUser': {'Role': {
        'id': '1', 'name': 'admin' if siteAdmin else 'Sync', 'perm_site_admin': siteAdmin}}}})


def runTrace(user, servers, value=EVENT):
    import application.models.jobRunner as jobRunner
    import application.models.jobs as jobModel
    job = jobModel.create(user, 'event_trace', servers, params={'uuid': value}, title='test')
    jobRunner.run(job.id, max_concurrency=2)
    return job


def resultOf(job, server):
    [result] = [r for r in job.results if r.server_id == server.id]
    return result


# The UUID

@pytest.mark.parametrize('value', [EVENT, EVENT.upper(), f'  {EVENT} ', f'https://misp.test/events/view/{EVENT}',
                                   f'{{{EVENT}}}'])
def test_the_uuid_is_found_in_what_was_given(app, value):
    from application.models.eventTrace import parseUuid
    assert parseUuid(value) == EVENT


@pytest.mark.parametrize('value', [None, 42, '', '1234', 'not-a-uuid', 'x' * 3000, ['a']])
def test_anything_else_is_refused(app, value):
    from application.models.eventTrace import parseUuid
    from application.models.userJobs import JobError
    with pytest.raises(JobError):
        parseUuid(value)


# A unit

def test_a_server_holding_the_original(app, fleets, misp):
    user, _, _, servers = fleets
    server = servers['misp-a']
    role(server, True)
    misp['answers'][(None, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(200)
    misp['answers'][(None, 'POST', '/events/index')] = FakeResponse(200, [indexed(tags=[('tlp:green', False),
                                                                                       ('workflow:todo', True)])])
    job = runTrace(user, [server])
    result = resultOf(job, server)
    assert result.status == 'ok'
    assert result.summary == 'Holds the original · published · All communities'
    assert result.response == {
        'present': True, 'blocklisted': None, 'site_admin': True, 'fleet_id': server.fleet_id,
        'event': {
            'id': '42', 'info': 'Phishing wave', 'published': True, 'distribution': 3, 'sharing_group': None,
            'locked': False, 'timestamp': 1764600000, 'publish_timestamp': 1764600100,
            'orgc': {'uuid': ORG_A['uuid'], 'name': 'CIRCL'}, 'org': {'uuid': ORG_B['uuid'], 'name': 'Partner'},
            'tags': [{'name': 'tlp:green', 'local': False}, {'name': 'workflow:todo', 'local': True}],
            'attribute_count': 12,
        },
    }
    # The index is asked for that event only, and the blocklist isn't read
    assert [(method, path, body) for _, method, path, body in misp['requests']] == [
        ('HEAD', f'/events/view/{EVENT}', None), ('POST', '/events/index', {'eventid': EVENT})]


def test_a_synced_copy_in_a_sharing_group(app, fleets, misp):
    user, _, _, servers = fleets
    misp['answers'][(None, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(200)
    group = {'id': '7', 'name': 'Partners', 'uuid': '30000000-0000-4000-8000-00000000000A'}
    misp['answers'][(None, 'POST', '/events/index')] = FakeResponse(200, [
        {'Event': indexed(locked='1', published='0', distribution='4', group=group)}])  # An older MISP: under `Event`
    job = runTrace(user, [servers['misp-b']])
    result = resultOf(job, servers['misp-b'])
    assert result.summary == 'Holds a synced copy · not published · sharing group Partners'
    event = result.response['event']
    assert event['locked'] is True and event['published'] is False and event['distribution'] == 4
    assert event['sharing_group'] == {'uuid': '30000000-0000-4000-8000-00000000000a', 'name': 'Partners'}
    assert result.response['site_admin'] is None  # No snapshot: not known


def test_an_index_listing_another_event_or_none(app, fleets, misp):
    """HEAD says it holds the event, the index doesn't list it (a protected event the server can't sign)"""
    user, _, _, servers = fleets
    misp['answers'][(None, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(200)
    misp['answers'][(None, 'POST', '/events/index')] = FakeResponse(200, [indexed(uuid_=OTHER)])
    job = runTrace(user, [servers['misp-a']])
    result = resultOf(job, servers['misp-a'])
    assert result.status == 'ok'
    assert result.response['present'] is True and result.response['event'] is None
    assert 'details are not listed' in result.summary


def test_a_server_without_the_event_and_its_blocklist(app, fleets, misp):
    user, _, _, servers = fleets
    a, b, c = servers['misp-a'], servers['misp-b'], servers['misp-c']
    for server in (a, b, c):
        role(server, True)
    path = f'/eventBlocklists/index/event_uuid:{EVENT}'
    misp['answers'][(a.url, 'GET', path)] = FakeResponse(200, [{
        'id': '3', 'event_uuid': EVENT, 'created': '2026-11-30 10:00:00', 'event_info': 'Phishing wave',
        'comment': 'Noise', 'event_orgc': 'CIRCL'}])
    misp['answers'][(b.url, 'GET', path)] = FakeResponse(200, [])
    # Blocklisting off: MISP redirects to its home page
    misp['answers'][(c.url, 'GET', path)] = FakeResponse(200, b'<html></html>', history=[FakeResponse(302)])
    job = runTrace(user, [a, b, c])
    assert resultOf(job, a).response == {'present': False, 'event': None, 'site_admin': True, 'fleet_id': a.fleet_id,
                                         'blocklisted': {
        'created': '2026-11-30 10:00:00', 'comment': 'Noise', 'event_info': 'Phishing wave', 'event_orgc': 'CIRCL'}}
    assert resultOf(job, a).summary == "Doesn't hold it · on its event blocklist"
    assert resultOf(job, b).response['blocklisted'] is False
    assert resultOf(job, b).summary == "Doesn't hold it"
    assert resultOf(job, c).response['blocklisted'] is None
    assert all(resultOf(job, server).status == 'ok' for server in (a, b, c))
    assert not any(path == '/events/index' for _, _, path, _ in misp['requests'])


def test_a_key_that_isnt_a_site_admins_may_not_see_it(app, fleets, misp):
    user, _, _, servers = fleets
    role(servers['misp-a'], False)
    job = runTrace(user, [servers['misp-a']])
    result = resultOf(job, servers['misp-a'])
    assert result.response['site_admin'] is False
    assert result.summary == "Doesn't show it to this key (not a site admin's)"


def test_servers_that_cant_be_asked(app, fleets, misp):
    user, _, _, servers = fleets
    a, b, c = servers['misp-a'], servers['misp-b'], servers['misp-c']
    misp['answers'][(a.url, 'HEAD', f'/events/view/{EVENT}')] = {'error': 'Server unreachable'}
    misp['answers'][(b.url, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(403)
    misp['answers'][(c.url, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(200)
    misp['answers'][(c.url, 'POST', '/events/index')] = FakeResponse(200, {'not': 'a list'})
    job = runTrace(user, [a, b, c])
    assert (resultOf(job, a).status, resultOf(job, a).summary) == ('error', 'Server unreachable')
    assert resultOf(job, a).response == {'fleet_id': a.fleet_id}
    assert (resultOf(job, b).status, resultOf(job, b).summary) == ('error', 'The key was refused (HTTP 403)')
    assert resultOf(job, c).status == 'error'
    assert resultOf(job, c).summary == 'Holds it, but unexpected answer to the event index'
    assert job.status == 'failed'


def test_a_misp_that_doesnt_answer_head_is_read_from_its_index(app, fleets, misp):
    user, _, _, servers = fleets
    a, b = servers['misp-a'], servers['misp-b']
    misp['answers'][(None, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(405)
    misp['answers'][(a.url, 'POST', '/events/index')] = FakeResponse(200, [indexed(locked=True)])
    misp['answers'][(b.url, 'POST', '/events/index')] = FakeResponse(200, [])
    misp['answers'][(b.url, 'GET', f'/eventBlocklists/index/event_uuid:{EVENT}')] = FakeResponse(200, [])
    job = runTrace(user, [a, b])
    assert resultOf(job, a).response['present'] is True and resultOf(job, a).response['event']['locked'] is True
    assert resultOf(job, b).response['present'] is False and resultOf(job, b).response['blocklisted'] is False


# The API

@pytest.fixture()
def queued(monkeypatch):
    from application.workers import tasks
    calls = []
    monkeypatch.setattr(tasks, 'runJob', lambda job_id: calls.append(job_id))
    return calls


def test_a_trace_asks_every_server_of_the_user(client, auth_headers, fleets, queued):
    user, fleetA, _, servers = fleets
    response = client.post(f'/fleets/{fleetA.id}/trace', json={'uuid': f'https://x.test/events/view/{EVENT.upper()}'},
                           headers=auth_headers(user))
    assert response.status_code == 202
    job = response.get_json()['job']
    assert response.get_json()['job_id'] == job['id'] and queued == [job['id']]
    assert job['kind'] == 'event_trace' and job['params'] == {'uuid': EVENT}
    assert job['title'] == f'Trace of event {EVENT}'
    assert job['fleet_id'] == fleetA.id and job['fleet_name'] == 'Fleet A'
    # Both fleets' servers
    assert sorted(result['server_name'] for result in job['results']) == ['misp-a', 'misp-b', 'misp-c']
    assert {result['status'] for result in job['results']} == {'pending'}


def test_a_trace_is_refused(client, auth_headers, fleets, make_user, queued):
    user, fleetA, _, _ = fleets
    bad = client.post(f'/fleets/{fleetA.id}/trace', json={'uuid': 'nope'}, headers=auth_headers(user))
    assert bad.status_code == 400 and 'UUID' in bad.get_json()['error']
    assert client.post(f'/fleets/{fleetA.id}/trace', json=[EVENT], headers=auth_headers(user)).status_code == 400
    stranger = make_user(f'stranger-{uuid.uuid4().hex[:8]}@test.local')
    assert client.post(f'/fleets/{fleetA.id}/trace', json={'uuid': EVENT},
                       headers=auth_headers(stranger)).status_code == 404
    assert client.post(f'/fleets/{fleetA.id}/trace', json={'uuid': EVENT}).status_code == 401
    assert queued == []


def test_a_trace_run_again_stays_with_its_map(app, client, auth_headers, fleets, misp, queued):
    user, fleetA, _, servers = fleets
    import application.models.jobs as jobModel
    job = jobModel.create(user, 'event_trace', list(servers.values()), params={'uuid': EVENT}, title='Trace',
                          fleet=fleetA)
    import application.models.jobRunner as jobRunner
    jobRunner.run(job.id, max_concurrency=2)
    response = client.post(f'/jobs/{job.id}/retry', json={'only_failed': False}, headers=auth_headers(user))
    assert response.status_code == 202
    again = response.get_json()['job']
    assert again['kind'] == 'event_trace' and again['fleet_id'] == fleetA.id and again['params'] == {'uuid': EVENT}
    assert len(again['results']) == 3


def test_traces_are_not_started_through_the_jobs_api(client, auth_headers, fleets, queued):
    user, _, _, servers = fleets
    response = client.post('/jobs', json={'kind': 'event_trace', 'server_ids': [servers['misp-a'].id],
                                          'params': {'uuid': EVENT}}, headers=auth_headers(user))
    assert response.status_code == 400 and queued == []


def test_only_the_owner_sees_the_events_title_and_tags(app, client, auth_headers, fleets, misp, make_user):
    user, _, _, servers = fleets
    a, b = servers['misp-a'], servers['misp-b']
    misp['answers'][(a.url, 'HEAD', f'/events/view/{EVENT}')] = FakeResponse(200)
    misp['answers'][(a.url, 'POST', '/events/index')] = FakeResponse(200, [indexed(tags=[('tlp:red', False)])])
    misp['answers'][(b.url, 'GET', f'/eventBlocklists/index/event_uuid:{EVENT}')] = FakeResponse(200, [{
        'event_uuid': EVENT, 'created': '2026-11-30', 'event_info': 'Phishing wave', 'comment': 'Noise',
        'event_orgc': 'CIRCL'}])
    job = runTrace(user, [a, b])

    def answers(viewer):
        body = client.get(f'/jobs/{job.id}', headers=auth_headers(viewer)).get_json()
        return {result['server_name']: result['response'] for result in body['results']}
    own = answers(user)
    assert own['misp-a']['event']['info'] == 'Phishing wave' and own['misp-a']['event']['tags'] == [
        {'name': 'tlp:red', 'local': False}]
    assert own['misp-b']['blocklisted']['comment'] == 'Noise'
    admin = make_user(f'admin-{uuid.uuid4().hex[:8]}@test.local', is_admin=True)
    seen = answers(admin)
    assert 'info' not in seen['misp-a']['event'] and 'tags' not in seen['misp-a']['event']
    assert seen['misp-a']['event']['locked'] is False and seen['misp-a']['event']['orgc']['name'] == 'CIRCL'
    assert seen['misp-b']['blocklisted'] == {'created': '2026-11-30', 'event_orgc': 'CIRCL'}
