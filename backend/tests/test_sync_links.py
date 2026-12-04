"""Sync links set up from the Strategic View: the plan (from stored data only), the `sync_link` job that writes it on
two MISP servers (checked again first, rolled back on failure, never keeping the key), removing a link and undoing a
setup. The MISP servers are fakes that keep their organisations, users, keys and sync entries like MISP does
(answers as in MISP's REST code: `{"User": …}`, `{"Server": …}` with the key, 403 `{saved: false, errors}` …)."""

import json
import logging
import re
import uuid
from urllib.parse import unquote

import pytest

from topology_builders import connectionTest, instance, link, org, snapshot, url

ROLE = {'id': 5, 'name': 'Sync user', 'perm_sync_internal': False, 'perm_sync_authoritative': False,
        'perm_publish': True, 'perm_sharing_group': True, 'perm_add': True, 'perm_tagger': True,
        'perm_sighting': True, 'perm_galaxy_editor': True, 'perm_analyst_data': True}
KEY_RE = re.compile(r'[A-Za-z0-9]{40}')


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.content = json.dumps(body).encode()
        self.headers = {'Content-Type': 'application/json'}


def refused(name, errors, status=403):
    return FakeResponse(status, {'saved': False, 'name': name, 'message': name, 'url': '', 'errors': errors})


class FakeMisp:
    """One MISP server's sync-related tables"""

    def __init__(self, n, advanced=True):
        self.n = n
        self.advanced = advanced
        host = org(n)
        self.orgs = {n: {'id': str(n), 'uuid': host['uuid'], 'name': host['name'], 'local': True, 'type': 'CSIRT',
                         'sector': 'Security', 'nationality': 'LU'}}
        self.roles = {5: {'id': '5', 'name': 'Sync user', 'perm_sync': True, 'perm_admin': False,
                          'perm_site_admin': False, 'perm_add': True, 'perm_tagger': True, 'perm_publish': True}}
        self.users, self.keys, self.entries = {}, {}, {}
        self.nextId = 100
        self.fail = {}       # (method, path prefix) → FakeResponse
        self.requests = []   # (method, path, body)

    def newId(self):
        self.nextId += 1
        return self.nextId

    def handle(self, method, path, data):
        self.requests.append((method, path, data))
        for (failMethod, prefix), answer in self.fail.items():
            if failMethod == method and path.startswith(prefix):
                return answer
        parts = path.strip('/').split('/')
        route = (method, '/'.join(parts[:2]))
        last = parts[-1]
        if route == ('GET', 'servers/index'):
            return FakeResponse(200, [{'Server': {k: v for k, v in entry.items() if k != 'authkey'},
                                       'RemoteOrg': self.orgRecord(entry['remote_org_id'])}
                                      for entry in self.entries.values()])
        if route == ('GET', 'admin/users'):
            wanted = unquote(last.split(':', 1)[1]).lower()
            return FakeResponse(200, [{'User': user} for user in self.users.values() if wanted in user['email']])
        if route == ('GET', 'roles/index'):
            return FakeResponse(200, [{'Role': role} for role in self.roles.values()])
        if route == ('GET', 'organisations/index'):
            return FakeResponse(200, [{'Organisation': o} for o in self.orgs.values()])
        if route == ('POST', 'admin/organisations') and parts[2] == 'add':
            fields = data['Organisation']
            if any(o['name'].lower() == fields['name'].lower() for o in self.orgs.values()):
                return refused('Could not add Organisation', {'name': ['Organisation name already in use']})
            orgId = self.newId()
            self.orgs[orgId] = dict(fields, id=str(orgId))
            return FakeResponse(200, {'Organisation': self.orgs[orgId]})
        if route == ('POST', 'admin/organisations') and parts[2] == 'delete':
            orgId = int(last)
            if orgId not in self.orgs:
                return FakeResponse(404, {'name': 'Not found'})
            if any(int(user['org_id']) == orgId for user in self.users.values()):
                return refused('Could not delete Organisation', 'Organisation could not be deleted.')
            del self.orgs[orgId]
            return FakeResponse(200, {'saved': True, 'success': True, 'name': 'Organisation deleted.'})
        if route == ('POST', 'admin/users') and parts[2] == 'add':
            if any(user['email'] == data['email'] for user in self.users.values()):
                return refused('Could not add User', {'email': ['An account with this email address already exists.']})
            userId = self.newId()
            key = uuid.uuid4().hex + uuid.uuid4().hex[:8]
            self.users[userId] = {'id': str(userId), 'email': data['email'], 'org_id': str(data['org_id']),
                                  'role_id': str(data['role_id']), 'disabled': False}
            if self.advanced:
                keyId = self.newId()
                self.keys[keyId] = {'id': str(keyId), 'user_id': str(userId), 'authkey_start': key[:4],
                                    'authkey_end': key[-4:], 'comment': '', 'raw': key}
            else:
                self.users[userId]['authkey'] = key
            return FakeResponse(200, {'User': dict(self.users[userId], authkey=key, password='******')})
        if route == ('POST', 'admin/users') and parts[2] == 'edit':
            userId = int(last)
            if userId not in self.users:
                return FakeResponse(404, {'name': 'Not found'})
            self.users[userId]['disabled'] = bool(data.get('disabled'))
            return FakeResponse(200, {'User': self.users[userId]})
        if route == ('POST', 'admin/users') and parts[2] == 'delete':
            userId = int(last)
            if self.users.pop(userId, None) is None:
                return FakeResponse(404, {'name': 'Not found'})
            for keyId in [k for k, v in self.keys.items() if v['user_id'] == str(userId)]:
                del self.keys[keyId]
            return FakeResponse(200, {'saved': True, 'success': True, 'name': 'User deleted.'})
        if route == ('GET', 'auth_keys/index'):
            return FakeResponse(200, [{'AuthKey': {k: v for k, v in key.items() if k != 'raw'}}
                                      for key in self.keys.values() if key['user_id'] == last])
        if route == ('POST', 'auth_keys/edit'):
            self.keys[int(last)]['comment'] = data['comment']
            return FakeResponse(200, {'AuthKey': {'id': last}})
        if route == ('POST', 'auth_keys/add'):
            keyId, key = self.newId(), uuid.uuid4().hex + uuid.uuid4().hex[:8]
            self.keys[keyId] = {'id': str(keyId), 'user_id': last, 'authkey_start': key[:4], 'authkey_end': key[-4:],
                                'comment': data.get('comment', ''), 'raw': key}
            return FakeResponse(200, {'AuthKey': {'id': str(keyId), 'authkey_raw': key}})
        if route == ('POST', 'servers/add'):
            if not KEY_RE.fullmatch(str(data.get('authkey', ''))):
                return refused('Could not add Server', {'authkey': ['A authkey of a length of 40 is required.']})
            entryId = self.newId()
            entry = {name: value for name, value in data.items()}
            entry.update(id=str(entryId), org_id=str(self.n))
            entry.pop('push_collections', None) if getattr(self, 'old', False) else None
            self.entries[entryId] = entry
            if getattr(self, 'encrypts', False):
                return FakeResponse(500, {'name': 'An Internal Error Has Occurred.', 'message': 'An Internal Error Has '
                                                                                                'Occurred.'})
            return FakeResponse(200, {'Server': dict(entry)})
        if route == ('POST', 'servers/edit'):
            entryId = int(last)
            if entryId not in self.entries:
                return FakeResponse(404, {'name': 'Not found'})
            self.entries[entryId].update(data['Server'])
            return FakeResponse(200, {'Server': {k: v for k, v in self.entries[entryId].items() if k != 'authkey'}})
        if route == ('POST', 'servers/delete'):
            if self.entries.pop(int(last), None) is None:
                return FakeResponse(404, {'name': 'Not found'})
            return FakeResponse(200, {'saved': True, 'success': True, 'name': 'Server deleted'})
        return FakeResponse(404, {'name': 'Not Found', 'message': f'{method} {path}'})

    def orgRecord(self, orgId):
        o = self.orgs.get(int(orgId)) if str(orgId).isdigit() else None
        return {'id': o['id'], 'uuid': o['uuid'], 'name': o['name']} if o else {}

    def orgByUuid(self, uuid_):
        return next((o for o in self.orgs.values() if o['uuid'] == uuid_), None)

    def writes(self):
        return [(method, path) for method, path, _ in self.requests if method == 'POST']


@pytest.fixture()
def lab(db, make_user, monkeypatch):
    """One user; fleet A: misp-a (201) and misp-b (202); fleet B: misp-c (203), which misp-b pushes to. Each server
    has a fake MISP; MFC's key is a site admin everywhere"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    from application.health import versions
    from application.models import syncLinkJob, syncLinkMisp
    from application.models import topology as topologyModel
    from application.workers import tasks
    monkeypatch.setattr(versions, 'latest_release', lambda *args, **kwargs: 'v2.5.20')
    user = make_user(f'sync-{uuid.uuid4().hex[:8]}@test.local')
    fleetA = Fleet(name='Fleet A', description='', user_id=user.id, timestamp=1)
    fleetB = Fleet(name='Fleet B', description='', user_id=user.id, timestamp=1)
    db.session.add_all([fleetA, fleetB])
    db.session.commit()
    servers, fakes = {}, {}
    for n, name, fleet in ((201, 'misp-a', fleetA), (202, 'misp-b', fleetA), (203, 'misp-c', fleetB)):
        server = Server(name=name, url=url(n), user_id=user.id, fleet_id=fleet.id, skip_ssl=(n == 202))
        server.authkey = f'{n}' * 13 + 'x'
        db.session.add(server)
        servers[n] = server
        fakes[url(n)] = FakeMisp(n)
    db.session.commit()

    state = {'tests': {}, 'refreshed': [], 'tested': []}

    def save(n, links=(), users=(), role=ROLE, siteAdmin=True, advanced=True, hostOrg=True, **kwargs):
        data = snapshot(n, hostOrg=org(n), links=list(links), users=list(users), roles=(role,) if role else (),
                        settings={'MISP.baseurl': f'https://misp{n}.example', 'MISP.external_baseurl': '',
                                  'Security.advanced_authkeys': advanced}, **kwargs)
        if not hostOrg:
            data['query_result']['refs']['host_org_id'] = None
            data['query_result']['serverSettings']['finalSettings'] = [
                entry for entry in data['query_result']['serverSettings']['finalSettings']
                if entry['setting'] != 'MISP.host_org_id']
        data['query_result']['serverUser'] = {'User': {'id': '1', 'email': 'admin@test'},
                                              'Role': {'id': '1', 'perm_site_admin': siteAdmin},
                                              'Organisation': {'id': str(n), 'uuid': org(n)['uuid'],
                                                               'name': org(n)['name']}}
        redisModel.saveServerInfo(servers[n].uuid, data)
        redisModel.saveServerStatus(servers[n].uuid, {'version': '2.5.20', 'timestamp': 1700000000})
        topologyModel.serverChanged(servers[n])

    def to(a, b, **kwargs):
        return link(kwargs.pop('linkId', b), url(b), localOrg=org(a), remoteOrg=org(b), remoteUuid=instance(b),
                    **kwargs)

    save(201)
    save(202)
    save(203)

    def fake(server, method, path, data=None, timeout=None, max_bytes=None):
        return fakes[server.url].handle(method, path, data)

    def linkTest(holder, entryId):
        state['tested'].append((holder.id, entryId))
        outcome = state['tests'].get(holder.id, 'ok')
        return {'Server': {'id': str(entryId), 'push': True, 'pull': False, 'caching_enabled': False},
                **connectionTest(outcome)}

    monkeypatch.setattr(syncLinkMisp, 'mispRawRequest', fake)
    monkeypatch.setattr(syncLinkJob, 'runLinkTest', linkTest)
    monkeypatch.setattr(syncLinkJob, 'queueRefresh', lambda servers_: state['refreshed'].append(
        sorted(server.id for server in servers_)))
    monkeypatch.setattr(tasks, 'runJob', lambda job_id: None)
    yield {'user': user, 'fleetA': fleetA, 'fleetB': fleetB, 'servers': servers, 'fakes': fakes, 'save': save,
           'to': to, 'state': state}
    for server in servers.values():
        redisModel.deleteServerData(server.uuid, server.id)
        redisModel.redisClient.delete(f'sync-link-lock:{server.id}')


@pytest.fixture()
def api(client, auth_headers):
    def call(user, method, path, body=None):
        return getattr(client, method)(path, json=body, headers=auth_headers(user))
    return call


def fakeOf(lab, n):
    return lab['fakes'][url(n)]


def planOf(api, lab, **body):
    body.setdefault('mechanism', 'push')
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links/plan", body)
    assert answer.status_code == 200, answer.json
    return answer.json


def ids(lab, a, b):
    return {'source': lab['servers'][a].id, 'target': lab['servers'][b].id}


def key(lab, n):
    return f"server:{lab['servers'][n].id}"


def runQueued(api, lab, path, body):
    from application.models import jobRunner
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links{path}", body)
    assert answer.status_code == 202, answer.json
    jobRunner.run(answer.json['job_id'])
    from application.DBModels import Job, db
    db.session.expire_all()
    return db.session.get(Job, answer.json['job_id'])


def steps(job, n_server):
    row = next(row for row in job.results if row.server_id == n_server.id)
    return [(step['step'], step['status']) for step in row.response['steps']]


# Ends

def test_ends_say_which_nodes_can_be_joined(api, lab):
    lab['save'](202, links=[lab['to'](202, 203, push=True)], siteAdmin=False)
    answer = api(lab['user'], 'get', f"/fleets/{lab['fleetA'].id}/sync-links/ends")
    nodes = answer.json['nodes']
    assert nodes[key(lab, 201)] == {'ok': True, 'reason': None}
    assert not nodes[key(lab, 202)]['ok'] and 'site admin' in nodes[key(lab, 202)]['reason']
    # Another fleet's server shown on this map can be an end
    assert nodes[key(lab, 203)]['ok']


def test_an_external_server_is_not_an_end(api, lab):
    partner = link(9, 'https://partner.example', push=True, localOrg=org(201), remoteOrg=org(9, 'Partner'),
                   remoteUuid='20000000-0000-4000-8000-000000000009')
    lab['save'](201, links=[partner])
    nodes = api(lab['user'], 'get', f"/fleets/{lab['fleetA'].id}/sync-links/ends").json['nodes']
    external = nodes['uuid:20000000-0000-4000-8000-000000000009']
    assert not external['ok'] and "don't manage" in external['reason']


# Plans

def test_a_push_to_a_fresh_server(api, lab):
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['kind'] == 'create' and plan['blockers'] == [] and plan['title'] == 'misp-a pushes to misp-b'
    assert plan['holder'] == key(lab, 201) and plan['remote'] == key(lab, 202)
    assert plan['user']['email'] == 'sync@misp201.example' and plan['user']['role']['name'] == 'Sync user'
    assert plan['user']['org'] == {'uuid': org(201)['uuid'], 'name': 'Org 201'}
    assert plan['key'] == {'advanced': True, 'validity_days': None}
    entry = plan['entry']
    assert entry['name'] == 'misp-b' and entry['url'] == 'https://misp202.example'
    assert [choice['source'] for choice in entry['urls']] == ['baseurl', 'mfc']
    # MFC skips the certificate check of misp-b: so does the entry
    assert entry['self_signed'] is True and entry['internal'] == {'on': False, 'offered': False,
                                                                  'reason': 'Only between servers of the same host '
                                                                            'organisation'}
    assert all(extra['on'] for extra in entry['extras'].values())
    assert plan['flags'] == {'push': True, 'pull': False, 'push_sightings': True, 'push_galaxy_clusters': True,
                             'push_analyst_data': True, 'push_collections': True, 'pull_galaxy_clusters': False,
                             'pull_analyst_data': False, 'pull_collections': False}
    # Organisations: not listed lately, checked when the job runs
    assert [(o['server'], o['name'], o['local'], o['state']) for o in plan['organisations']] == \
        [(key(lab, 202), 'Org 201', True, 'unknown'), (key(lab, 201), 'Org 202', False, 'unknown')]
    writes = {w['server']: [(line['action'], line['text']) for line in w['lines']] for w in plan['writes']}
    assert writes[key(lab, 202)] == [('create', 'Create the organisation Org 201 if it is missing'),
                                     ('create', 'Create the sync user sync@misp201.example'),
                                     ('create', 'Create its API key')]
    assert writes[key(lab, 201)] == [('create', 'Create the organisation Org 202 if it is missing'),
                                     ('create', 'Create the entry "misp-b"'), ('test', 'Test the link')]
    entryLine = plan['writes'][1]['lines'][1]
    assert entryLine['detail'] == 'To https://misp202.example. Pushes events, with sightings, galaxy clusters, analyst ' \
                                  'data and collections'
    paused = planOf(api, lab, paused=True, **ids(lab, 201, 202))
    assert paused['writes'][1]['lines'][1]['detail'] == 'To https://misp202.example. Created paused: push off until ' \
                                                        'you turn it on'
    both = planOf(api, lab, both=True, options={'caching_enabled': True}, **ids(lab, 201, 202))
    assert both['writes'][1]['lines'][1]['detail'].startswith('To https://misp202.example. Pushes and pulls events, with ')
    assert both['writes'][1]['lines'][1]['detail'].endswith('. Also: caching')
    assert {g['node']: g['sources'] for g in plan['reach']['gains']} == {key(lab, 202): [key(lab, 201)]}
    assert [line['text'] for line in plan['lower']] == \
        ['"Connected communities" stored as "This community only"; "This community only" not sent; '
         '"Your organisation only" not sent']


def test_a_pull_is_planned_from_the_other_side(api, lab):
    plan = planOf(api, lab, mechanism='pull', **ids(lab, 201, 202))
    assert plan['title'] == 'misp-b pulls from misp-a' and plan['holder'] == key(lab, 202)
    assert plan['user']['email'] == 'sync@misp202.example'
    assert plan['entry']['extras']['sightings'] == {'on': True, 'available': False,
                                                    'reason': 'A pull always brings sightings'}
    assert plan['flags']['pull'] and not plan['flags']['push'] and plan['flags']['pull_collections']


def test_a_push_that_already_exists(api, lab):
    lab['save'](201, links=[lab['to'](201, 202, push=True)])
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['kind'] == 'linked' and plan['open'] == f"push:{lab['servers'][201].id}:202"


def test_an_entry_with_push_off_is_turned_on(api, lab):
    lab['save'](201, links=[lab['to'](201, 202, pull=True)])
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['kind'] == 'edit' and plan['entry']['turn_on'] == ['push']
    assert plan['writes'][0]['lines'][0] == {'action': 'change', 'text': 'Turn push on in the entry "Link 202"',
                                             'detail': 'Its other settings stay as they are'}
    assert plan['writes'][1]['lines'] == [{'action': 'none', 'text': 'Nothing changes here', 'detail': ''}]
    assert {g['node'] for g in plan['reach']['gains']} == {key(lab, 202)}


def test_the_other_sides_entry_is_offered(api, lab):
    lab['save'](202, links=[lab['to'](202, 201)])
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['kind'] == 'create'
    [alternative] = plan['alternatives']
    assert alternative['mechanism'] == 'pull' and alternative['kind'] == 'edit'
    assert "misp-b's existing entry" in alternative['message']


def test_blockers(api, lab):
    lab['save'](202, siteAdmin=False)
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert [b['code'] for b in plan['blockers']] == ['end'] and 'site admin' in plan['blockers'][0]['message']
    lab['save'](202, hostOrg=False)
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert 'host organisation' in plan['blockers'][0]['message']
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links/plan",
                 {'mechanism': 'push', **ids(lab, 201, 201)})
    assert answer.status_code == 400


def test_an_organisation_name_held_by_another_uuid_blocks(api, lab):
    from application.models import organisations
    other = {'uuid': str(uuid.uuid4()), 'name': 'Org 201'}
    organisations.store(lab['servers'][202], [dict(other, id=7, local=True)])
    plan = planOf(api, lab, **ids(lab, 201, 202))
    [blocker] = plan['blockers']
    assert blocker['code'] == 'org_clash' and blocker['holder_uuid'] == other['uuid']
    assert plan['organisations'][0]['state'] == 'clash'
    assert plan['writes'][0]['lines'][0] == {'action': 'blocked', 'text': "Can't use the organisation Org 201",
                                             'detail': 'Its name belongs to another organisation on misp-b'}


def test_a_taken_email_gets_the_next_one(api, lab):
    from topology_builders import syncUser
    lab['save'](202, users=[syncUser(30, 'sync@misp201.example', org(201))])
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['user']['email'] == 'sync+2@misp201.example'
    assert any('this link gets its own' in note['message'] for note in plan['notes'])
    plan = planOf(api, lab, email='sync@misp201.example', **ids(lab, 201, 202))
    assert plan['blockers'][0]['code'] == 'email_taken'


def test_a_role_that_may_not_add_sightings(api, lab):
    lab['save'](202, role=dict(ROLE, perm_sighting=False))
    plan = planOf(api, lab, **ids(lab, 201, 202))
    assert plan['entry']['extras']['sightings']['available'] is False
    assert plan['flags']['push_sightings'] is False
    plan = planOf(api, lab, both=True, **ids(lab, 201, 202))
    assert plan['flags']['pull'] and plan['entry']['extras']['galaxy_clusters']['on']


def test_no_sync_role_blocks(api, lab):
    lab['save'](202, role=None)
    assert planOf(api, lab, **ids(lab, 201, 202))['blockers'][0]['code'] == 'no_sync_role'


# The job

def test_a_push_is_set_up(api, lab, caplog):
    caplog.set_level(logging.DEBUG)
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    a, b = fakeOf(lab, 201), fakeOf(lab, 202)
    assert job.status == 'done' and job.kind == 'sync_link' and job.title == 'Set up sync: misp-a pushes to misp-b'
    assert job.fleet_id == lab['fleetA'].id
    # misp-b: the organisation of misp-a (local), the sync user in it, its key commented
    created = b.orgByUuid(org(201)['uuid'])
    assert created['local'] is True and created['type'] == 'CSIRT'
    [user] = b.users.values()
    assert user['email'] == 'sync@misp201.example' and user['org_id'] == created['id'] and user['role_id'] == '5'
    [keyRow] = b.keys.values()
    assert keyRow['comment'].startswith('Sync from misp-a, set up by MISP Fleet Commander')
    # misp-a: misp-b's organisation (external), the entry with that key
    assert a.orgByUuid(org(202)['uuid'])['local'] is False
    [entry] = a.entries.values()
    assert entry['authkey'] == keyRow['raw'] and entry['remote_org_id'] == int(a.orgByUuid(org(202)['uuid'])['id'])
    assert entry['push'] is True and entry['pull'] is False and entry['push_collections'] is True
    assert entry['self_signed'] is True and entry['url'] == 'https://misp202.example'
    assert steps(job, lab['servers'][202]) == [('check', 'ok'), ('organisation', 'ok'), ('user', 'ok'), ('key', 'ok')]
    assert steps(job, lab['servers'][201]) == [('check', 'ok'), ('organisation', 'ok'), ('entry', 'ok'),
                                               ('read_back', 'ok'), ('test', 'ok'), ('refresh', 'ok')]
    holderRow = next(row for row in job.results if row.server_id == lab['servers'][201].id)
    assert holderRow.summary.startswith(f"Entry #{entry['id']} created and tested. New publications on misp-a")
    assert lab['state']['refreshed'] == [sorted([lab['servers'][201].id, lab['servers'][202].id])]
    # The key is nowhere but in the entry
    from application.models import jobs as jobModel
    stored = json.dumps([jobModel.serializeJob(job, withResults=True), job.secret_params])
    assert keyRow['raw'] not in stored and keyRow['raw'] not in caplog.text
    assert lab['servers'][201].authkey not in stored


def test_an_answer_failing_after_saving_the_entry_still_sets_it_up(api, lab):
    # MISP with `Security.encryption_key` saves the entry, then can't encode the encrypted key in its answer
    fakeOf(lab, 201).encrypts = True
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    [entryId] = fakeOf(lab, 201).entries
    assert job.status == 'done' and ('entry', 'ok') in steps(job, lab['servers'][201])
    entryStep = next(step for step in next(row for row in job.results if row.server_id == lab['servers'][201].id)
                     .response['steps'] if step['step'] == 'entry')
    assert entryStep['id'] == entryId


def test_without_advanced_keys_the_users_key_is_used(api, lab):
    fakeOf(lab, 202).advanced = False
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    [user] = fakeOf(lab, 202).users.values()
    [entry] = fakeOf(lab, 201).entries.values()
    assert job.status == 'done' and entry['authkey'] == user['authkey']
    assert ('GET', '/auth_keys/index/' + user['id'], None) in fakeOf(lab, 202).requests


def test_a_pull_both_ways_is_one_entry(api, lab):
    job = runQueued(api, lab, '', {'mechanism': 'pull', 'both': True, **ids(lab, 201, 202)})
    [entry] = fakeOf(lab, 202).entries.values()
    assert job.status == 'done' and entry['push'] and entry['pull'] and entry['url'] == 'https://misp201.example'
    assert fakeOf(lab, 201).users and not fakeOf(lab, 201).entries


def test_what_changed_since_the_plan_stops_it_before_any_write(api, lab):
    fakeOf(lab, 202).handle('POST', '/admin/users/add', {'email': 'sync@misp201.example', 'org_id': 202,
                                                         'role_id': 5})
    fakeOf(lab, 202).requests.clear()
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert job.status == 'failed'
    assert fakeOf(lab, 202).writes() == [] and fakeOf(lab, 201).writes() == []
    row = next(row for row in job.results if row.server_id == lab['servers'][202].id)
    assert row.summary.startswith('Nothing written: sync@misp201.example already exists there')


def test_an_existing_entry_stops_it(api, lab):
    fakeOf(lab, 201).entries[5] = {'id': '5', 'name': 'old', 'url': 'https://misp202.test/', 'remote_org_id': '201'}
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert job.status == 'failed' and fakeOf(lab, 202).writes() == []
    assert 'already has an entry for misp-b' in next(row.summary for row in job.results
                                                     if row.server_id == lab['servers'][201].id)


def test_a_refused_entry_rolls_back_what_the_job_created(api, lab):
    a, b = fakeOf(lab, 201), fakeOf(lab, 202)
    a.fail[('POST', '/servers/add')] = refused('Could not add Server', {'url': ['Invalid URL']})
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert job.status == 'failed'
    # Newest first: misp-a's organisation, then the user (its key goes with it), then misp-b's organisation
    assert b.users == {} and b.keys == {} and b.orgByUuid(org(201)['uuid']) is None
    assert a.orgByUuid(org(202)['uuid']) is None and a.entries == {}
    holderRow = next(row for row in job.results if row.server_id == lab['servers'][201].id)
    assert holderRow.summary == 'Failed: HTTP 403: Could not add Server - url: Invalid URL; what this job created ' \
                                'was removed'
    assert ('rollback', 'ok') in steps(job, lab['servers'][202])
    assert lab['state']['refreshed'] == []


def test_an_organisation_that_was_there_is_never_removed(api, lab):
    a, b = fakeOf(lab, 201), fakeOf(lab, 202)
    b.handle('POST', '/admin/organisations/add', {'Organisation': {'uuid': org(201)['uuid'], 'name': 'Org 201'}})
    a.fail[('POST', '/servers/add')] = refused('Could not add Server', {'url': ['Invalid URL']})
    runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert b.orgByUuid(org(201)['uuid']) is not None and b.users == {}


def test_a_failed_test_keeps_the_entry_and_offers_undo(api, lab):
    lab['state']['tests'][lab['servers'][201].id] = 'unreachable'
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert job.status == 'partial'
    holderRow = next(row for row in job.results if row.server_id == lab['servers'][201].id)
    assert holderRow.summary.startswith('Created (#') and 'test failed: Server unreachable' in holderRow.summary
    assert fakeOf(lab, 201).entries
    plan = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links/undo-plan", {'job_id': job.id}).json
    assert [item['object'] for item in plan['setup']['objects']] == ['entry', 'organisation', 'user', 'organisation']
    undo = runQueued(api, lab, '/undo', {'job_id': job.id})
    a, b = fakeOf(lab, 201), fakeOf(lab, 202)
    assert undo.status == 'done' and a.entries == {} and b.users == {} and b.keys == {}
    assert a.orgByUuid(org(202)['uuid']) is None and b.orgByUuid(org(201)['uuid']) is None
    assert undo.title == f'Undo: {job.title}'


def test_a_setup_runs_again_on_both_servers(api, lab):
    from application.models import userJobs
    a = fakeOf(lab, 201)
    a.fail[('POST', '/servers/add')] = refused('Could not add Server', {'url': ['Invalid URL']})
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    a.fail.clear()
    retried = userJobs.retry(lab['user'], job.id)
    assert sorted(row.server_id for row in retried.results) == sorted([lab['servers'][201].id,
                                                                       lab['servers'][202].id])
    assert retried.fleet_id == lab['fleetA'].id
    from application.models import jobRunner
    jobRunner.run(retried.id)
    assert retried.status == 'done' and len(a.entries) == 1


def test_a_running_setup_of_the_pair_is_not_raced(api, lab):
    from application.models import syncLinkJob
    token = syncLinkJob.acquire([lab['servers'][201].id, lab['servers'][202].id])
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links",
                 {'mechanism': 'push', **ids(lab, 201, 202)})
    assert answer.status_code == 409
    syncLinkJob.release([lab['servers'][201].id, lab['servers'][202].id], token)


def test_a_blocked_plan_is_not_started(api, lab):
    lab['save'](202, siteAdmin=False)
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links",
                 {'mechanism': 'push', **ids(lab, 201, 202)})
    assert answer.status_code == 409 and 'site admin' in answer.json['error']


def test_turning_push_on_in_an_existing_entry(api, lab):
    lab['save'](201, links=[lab['to'](201, 202, pull=True)])
    fakeOf(lab, 201).entries[202] = {'id': '202', 'name': 'Link 202', 'url': url(202), 'push': False, 'pull': True}
    job = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    assert job.status == 'done' and job.title == 'Turn push on: misp-a pushes to misp-b'
    assert fakeOf(lab, 201).entries[202]['push'] is True and fakeOf(lab, 202).writes() == []
    assert steps(job, lab['servers'][201]) == [('edit_entry', 'ok'), ('test', 'ok')]


# Removing a link

def removePlanOf(api, lab, mechanism):
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links/remove-plan", {'mechanism': mechanism})
    assert answer.status_code == 200, answer.json
    return answer.json


def test_removing_a_link_says_what_stops_first(api, lab):
    from topology_builders import syncUser
    lab['save'](201, links=[lab['to'](201, 202, push=True, user={'email': 'sync@a.test', 'org': org(201)},
                                      pushRules='{"tags": {"OR": ["tlp:green"], "NOT": []}, "orgs": {"OR": [], '
                                                '"NOT": []}}')])
    lab['save'](202, links=[lab['to'](202, 203, push=True)], users=[syncUser(31, 'sync@a.test', org(201))])
    mechanism = f"push:{lab['servers'][201].id}:202"
    plan = removePlanOf(api, lab, mechanism)
    assert plan['kind'] == 'delete' and plan['soft'] is None
    assert {entry['node']: entry['sources'] for entry in plan['impact']['stops']} == \
        {key(lab, 202): [key(lab, 201)], key(lab, 203): [key(lab, 201)]}
    assert plan['entry']['rules'] == ['push rules: 1 tag'] and plan['entry']['settings'] == ['push']
    assert plan['user'] == {'action': 'disable', 'id': 31, 'email': 'sync@a.test', 'server': key(lab, 202),
                            'message': 'sync@a.test is disabled on misp-b (it can be enabled again)'}
    assert plan['confirm'] == 'Delete entry and disable sync@a.test'
    fakeOf(lab, 201).entries[202] = {'id': '202', 'name': 'Link 202', 'url': url(202)}
    fakeOf(lab, 202).users[31] = {'id': '31', 'email': 'sync@a.test', 'org_id': '201', 'role_id': '5',
                                  'disabled': False}
    job = runQueued(api, lab, '/remove', {'mechanism': mechanism})
    assert job.status == 'done' and fakeOf(lab, 201).entries == {}
    assert fakeOf(lab, 202).users[31]['disabled'] is True


def test_a_user_another_entry_uses_is_left_enabled(api, lab):
    from topology_builders import syncUser
    user = {'email': 'sync@a.test', 'org': org(201)}
    lab['save'](201, links=[lab['to'](201, 202, push=True, user=user)])
    lab['save'](203, links=[lab['to'](203, 202, push=True, user=user)])
    lab['save'](202, users=[syncUser(31, 'sync@a.test', org(201))])
    plan = removePlanOf(api, lab, f"push:{lab['servers'][201].id}:202")
    assert plan['user']['action'] == 'none' and plan['user']['reason'] == 'shared'
    assert plan['confirm'] == 'Delete entry'


def test_an_entry_carrying_both_ways_can_turn_one_off(api, lab):
    lab['save'](201, links=[lab['to'](201, 202, push=True, pull=True)])
    mechanism = f"pull:{lab['servers'][201].id}:202"
    plan = removePlanOf(api, lab, mechanism)
    assert plan['soft']['flag'] == 'pull' and [o['kind'] for o in plan['others']] == ['push']
    fakeOf(lab, 201).entries[202] = {'id': '202', 'name': 'Link 202', 'url': url(202), 'push': True, 'pull': True}
    job = runQueued(api, lab, '/remove', {'mechanism': mechanism, 'mode': 'turn_off'})
    assert job.status == 'done' and fakeOf(lab, 201).entries[202]['pull'] is False


def test_a_link_made_by_a_setup_is_undone(api, lab):
    setup = runQueued(api, lab, '', {'mechanism': 'push', **ids(lab, 201, 202)})
    [entryId] = fakeOf(lab, 201).entries
    lab['save'](201, links=[lab['to'](201, 202, push=True, linkId=entryId)])
    plan = removePlanOf(api, lab, f"push:{lab['servers'][201].id}:{entryId}")
    assert plan['kind'] == 'undo' and plan['setup']['job_id'] == setup.id and plan['confirm'] == 'Undo this setup'
    job = runQueued(api, lab, '/remove', {'mechanism': f"push:{lab['servers'][201].id}:{entryId}"})
    assert job.status == 'done' and fakeOf(lab, 201).entries == {} and fakeOf(lab, 202).users == {}
    # Undone: it no longer counts as the setup of a link
    lab['save'](201, links=[lab['to'](201, 202, push=True, linkId=entryId)])
    assert removePlanOf(api, lab, f"push:{lab['servers'][201].id}:{entryId}")['kind'] == 'delete'


def test_a_sync_user_mechanism_is_not_removed_here(api, lab):
    from topology_builders import syncUser
    lab['save'](201, users=[syncUser(40, 'peer@x.test', org(9, 'Peer'))])
    answer = api(lab['user'], 'post', f"/fleets/{lab['fleetA'].id}/sync-links/remove-plan",
                 {'mechanism': f"user:{lab['servers'][201].id}:40:in"})
    assert answer.status_code == 400 and 'Remote administration' in answer.json['error']


# Edits of a connection

def test_the_edit_connection_job_is_titled_with_the_entry_name(api, lab, monkeypatch):
    from application.DBModels import Job
    from application.models import jobUnits, servers as serverModel
    from application.models.jobs import UnitResult
    monkeypatch.setattr(jobUnits, 'editConnectionUnit', lambda server, params: UnitResult(True, summary='Done'))
    monkeypatch.setitem(jobUnits.EXECUTORS, 'edit_connection', lambda server, params: UnitResult(True))
    monkeypatch.setattr(serverModel, 'refreshServerConnectionList', lambda *args: [])
    answer = api(lab['user'], 'post', f"/servers/editConnection/{lab['servers'][201].id}/7",
                 {'Server': {'name': 'misp-b', 'url': 'https://elsewhere.example'}})
    assert answer.status_code == 200
    job = Job.query.filter_by(kind='edit_connection', user_id=lab['user'].id).order_by(Job.created.desc()).first()
    assert job.title == 'Edit the sync connection to misp-b on misp-a'


def test_sync_roles_keep_what_their_users_may_store():
    from application.models.flowConfig import parseSyncRoles
    [role] = parseSyncRoles([{'Role': {'id': '5', 'name': 'Sync user', 'perm_sync': '1', 'perm_add': '1',
                                       'perm_tagger': '1', 'perm_sighting': '0', 'perm_galaxy_editor': '1'}}])
    assert role['perm_add'] and role['perm_tagger'] and not role['perm_sighting'] and role['perm_galaxy_editor']
    assert role['perm_analyst_data'] is False
