"""Sync links set up from the map, against the lab's MISP instances: the `sync_link` job creates the sync user, its key
and the entry for real, the link test passes, and an event published afterwards travels through it. Then the other
ends: a forced failure rolls back, a wrong URL leaves a red entry that the undo clears, a link the harness made by hand
is removed (its sync user disabled).

Every entry is named with the lab's prefix and every user the jobs create is deleted at the end, so the lab stays as
the flow scenarios expect it."""

import time
import uuid

import pytest

from live_lab import COMMENT, PREFIX

ARRIVAL_TIMEOUT = 180


@pytest.fixture()
def quiet(monkeypatch):
    """The jobs run here, in the test: no queue, no sockets (the link test's events go nowhere)"""
    from application.controllers.websocket import socketEmitter
    from application.models import syncLinkJob
    from application.workers import tasks
    for emitter in (tasks.socketioEmitter, socketEmitter):
        monkeypatch.setattr(emitter.socketio, 'emit', lambda *args, **kwargs: None)
    monkeypatch.setattr(tasks, 'runJob', lambda job_id: None)
    refreshed = []
    monkeypatch.setattr(syncLinkJob, 'queueRefresh', lambda servers: refreshed.append([s.name for s in servers]))
    return refreshed


@pytest.fixture()
def created(lab):
    """Users the jobs created, deleted at the end whatever happened"""
    emails = []
    yield emails
    for name, misp in lab.misp.items():
        for entry in misp.get('/admin/users/index'):
            user = entry.get('User', {})
            if user.get('email') in emails:
                misp.post(f"/admin/users/delete/{user['id']}")
        for entry in misp.get('/servers/index'):
            server = entry.get('Server', entry)
            if str(server.get('name', '')).startswith(f'{PREFIX}sl-'):
                misp.post(f"/servers/delete/{server['id']}")


def run(mfc, call, *args):
    """Queue a job through the model (as the API does) and run it here"""
    from application import db
    from application.DBModels import Job
    from application.models import jobRunner
    job = call(mfc.user, mfc.fleet.id, *args)
    jobRunner.run(job.id)
    db.session.expire_all()
    return db.session.get(Job, job.id)


def steps(job, server):
    row = next(row for row in job.results if row.server_id == server.id)
    return {step['step']: step for step in row.response['steps']}


def entriesTo(lab, owner, remote):
    url = lab.misp[remote].url.rstrip('/')
    return [entry.get('Server', entry) for entry in lab.misp[owner].get('/servers/index')
            if str(entry.get('Server', entry).get('url', '')).rstrip('/') == url]


def publish(lab, instance):
    eventUuid = str(uuid.uuid4())
    misp = lab.misp[instance]
    answer = misp.post('/events/add', {'Event': {
        'uuid': eventUuid, 'info': f'{COMMENT}: sync link', 'distribution': 3, 'threat_level_id': 4, 'analysis': 0,
        'Attribute': [{'type': 'text', 'category': 'Other', 'value': f'sync link {eventUuid}', 'to_ids': False}]}})
    misp.post(f"/events/publish/{answer['Event']['id']}")
    return eventUuid


def arrives(lab, instance, eventUuid) -> bool:
    deadline = time.time() + ARRIVAL_TIMEOUT
    while time.time() < deadline:
        if lab.copy(instance, eventUuid) is not None:
            return True
        time.sleep(5)
    return False


def fresh(lab, mfc):
    lab.reset()
    mfc.refresh()


def test_a_push_is_set_up_and_carries_an_event(lab, mfc, quiet, created):
    from application.models import syncLinks
    fresh(lab, mfc)
    a, b = mfc.servers['a'], mfc.servers['b']
    request = {'source': a.id, 'target': b.id, 'mechanism': 'push', 'name': f'{PREFIX}sl-a-b'}
    plan = syncLinks.plan(mfc.user, mfc.fleet.id, request)
    assert plan['kind'] == 'create' and plan['blockers'] == [], plan['blockers']
    assert mfc.node('b') in {gain['node'] for gain in plan['reach']['gains']}
    created.append(plan['user']['email'])
    job = run(mfc, syncLinks.create, request)
    assert job.status == 'done', [(row.server_name, row.summary) for row in job.results]
    assert steps(job, a)['test']['status'] == 'ok'
    [entry] = entriesTo(lab, 'a', 'b')
    assert entry['push'] and not entry['pull'] and entry['name'] == f'{PREFIX}sl-a-b'
    # The key the entry uses was commented on b, and only the user knows it
    user = next(e['User'] for e in lab.misp['b'].get('/admin/users/index') if e['User']['email'] == plan['user']['email'])
    keys = lab.misp['b'].get(f"/auth_keys/index/{user['id']}")
    assert any('set up by MISP Fleet Commander' in (k.get('AuthKey', k).get('comment') or '') for k in keys)
    # It works: an event published on a now arrives on b
    eventUuid = publish(lab, 'a')
    lab.settle()
    assert arrives(lab, 'b', eventUuid)

    # The undo takes back everything it made
    undo = run(mfc, syncLinks.undo, {'job_id': job.id})
    assert undo.status == 'done', [(row.server_name, row.summary) for row in undo.results]
    assert entriesTo(lab, 'a', 'b') == []
    assert all(e['User']['email'] != plan['user']['email'] for e in lab.misp['b'].get('/admin/users/index'))


def test_a_pull_both_ways_is_one_entry_and_a_user(lab, mfc, quiet, created):
    from application.models import syncLinks
    fresh(lab, mfc)
    a, c = mfc.servers['a'], mfc.servers['c']
    email = f'sync-sl-c@{PREFIX}a.test'
    created.append(email)
    request = {'source': a.id, 'target': c.id, 'mechanism': 'pull', 'both': True, 'email': email,
               'name': f'{PREFIX}sl-c-a'}
    job = run(mfc, syncLinks.create, request)
    assert job.status == 'done', [(row.server_name, row.summary) for row in job.results]
    [entry] = entriesTo(lab, 'c', 'a')
    assert entry['push'] and entry['pull']
    # c pulls what a published
    eventUuid = publish(lab, 'a')
    lab.settle()
    lab.misp['c'].post(f"/servers/pull/{entry['id']}/full")
    lab.settle()
    assert arrives(lab, 'c', eventUuid)


def test_a_failure_before_the_entry_rolls_back(lab, mfc, quiet, created, monkeypatch):
    from application.models import syncLinkMisp, syncLinks
    from application.models.mispOps import MispOpError
    fresh(lab, mfc)
    a, b = mfc.servers['a'], mfc.servers['b']
    email = f'sync-sl-fail@{PREFIX}b.test'
    created.append(email)

    def refused(*args, **kwargs):
        raise MispOpError('HTTP 403: forced by the live test')
    monkeypatch.setattr(syncLinkMisp, 'addServer', refused)
    job = run(mfc, syncLinks.create, {'source': a.id, 'target': b.id, 'mechanism': 'push', 'email': email,
                                      'name': f'{PREFIX}sl-fail'})
    assert job.status == 'failed'
    assert steps(job, b)['rollback']['status'] == 'ok'
    assert all(e['User']['email'] != email for e in lab.misp['b'].get('/admin/users/index'))
    assert entriesTo(lab, 'a', 'b') == []


def test_a_wrong_url_leaves_a_red_entry_that_the_undo_clears(lab, mfc, quiet, created):
    from application.models import syncLinks
    fresh(lab, mfc)
    a, b = mfc.servers['a'], mfc.servers['b']
    email = f'sync-sl-url@{PREFIX}b.test'
    created.append(email)
    wrong = lab.misp['b'].url.replace(':8443', ':9443')
    job = run(mfc, syncLinks.create, {'source': a.id, 'target': b.id, 'mechanism': 'push', 'email': email,
                                      'url': wrong, 'name': f'{PREFIX}sl-wrong'})
    assert job.status == 'partial'
    assert steps(job, a)['test']['status'] == 'error'
    holder = next(row for row in job.results if row.server_id == a.id)
    assert 'test failed' in holder.summary
    assert len([e for e in lab.misp['a'].get('/servers/index') if e['Server']['url'] == wrong]) == 1
    undo = run(mfc, syncLinks.undo, {'job_id': job.id})
    assert undo.status == 'done'
    assert [e for e in lab.misp['a'].get('/servers/index') if e['Server']['url'] == wrong] == []
    assert all(e['User']['email'] != email for e in lab.misp['b'].get('/admin/users/index'))


def test_removing_a_link_made_by_hand_disables_its_sync_user(lab, mfc, quiet):
    from application.models import syncLinks
    from live_wirings import WIRINGS
    lab.reset()
    wiring = next(w for w in WIRINGS if w.key == 'push-chain')
    lab.apply(wiring)
    mfc.refresh()
    owner, remote = wiring.links[0].key
    [entry] = [e for e in entriesTo(lab, owner, remote) if str(e['name']).startswith(PREFIX)]
    mechanism = f"push:{mfc.server_id(owner)}:{entry['id']}"
    plan = syncLinks.removePlan(mfc.user, mfc.fleet.id, {'mechanism': mechanism})
    assert plan['kind'] == 'delete' and plan['user']['action'] == 'disable', plan['user']
    job = run(mfc, syncLinks.remove, {'mechanism': mechanism})
    assert job.status == 'done', [(row.server_name, row.summary) for row in job.results]
    assert entriesTo(lab, owner, remote) == []
    user = next(e['User'] for e in lab.misp[remote].get('/admin/users/index')
                if e['User']['email'] == plan['user']['email'])
    assert user['disabled'] in (True, 1, '1')
