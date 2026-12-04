"""The lab's MISP instances: checked, configured per wiring, then watched while events travel"""

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from live_compare import Row, rowsFor
from live_misp import Misp, MispError
from live_wirings import INSTANCES, ORGS, Event, Wiring

PREFIX = 'lab-'
COMMENT = 'MFC live harness'
TAGS = ('lab:share', 'lab:stop', 'lab:pull', 'lab:private', 'lab:blocked')
# Roles the harness adds: MISP's "Sync user" with other rights. `permission` sets perm_add / modify / modify_org /
# publish (2: everything but publishing, 3: publishing too)
ROLES = {
    'sync_no_publish': {'permission': '2', 'perm_sync_internal': False},
    'sync_internal': {'permission': '3', 'perm_sync_internal': True},
}
DERIVED_PERMS = ('perm_add', 'perm_modify', 'perm_modify_org', 'perm_publish')
SETTLE_POLL = 2
SETTLE_TIMEOUT = 300
WATCHED_QUEUES = ('default', 'prio')


def emptyRules() -> dict:
    return {'tags': {'OR': [], 'NOT': []}, 'orgs': {'OR': [], 'NOT': []},
            'type_attributes': {'NOT': []}, 'type_objects': {'NOT': []}, 'url_params': ''}


@dataclass
class Run:
    wiring: Wiring
    rows: List[Row] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


class Lab:
    def __init__(self, config: dict):
        self.misp: Dict[str, Misp] = {name: Misp(name, instance['url'], instance['key'])
                                      for name, instance in config['instances'].items()}
        if set(self.misp) != set(INSTANCES):
            raise ValueError(f'The lab needs the instances {INSTANCES}, the config has {sorted(self.misp)}')
        self.orgs = {name: dict(instance['org']) for name, instance in config['instances'].items()}
        self.orgs.update({name: dict(org) for name, org in config.get('extra_orgs', {}).items()})
        if set(self.orgs) != set(ORGS):
            raise ValueError(f'The lab needs the organisations {ORGS}, the config has {sorted(self.orgs)}')
        self.orgIds: Dict[Tuple[str, str], int] = {}        # (instance, org) → local organisation ID
        self.roleIds: Dict[Tuple[str, str], int] = {}       # (instance, role) → role ID
        self.tagIds: Dict[Tuple[str, str], int] = {}        # (instance, tag name) → tag ID
        self.users: Dict[Tuple[str, str], Tuple[int, str]] = {}   # (instance, email) → (user ID, API key)
        self.versions: Dict[str, str] = {}

    # Checks and preparation (once per session)

    def wait_ready(self) -> None:
        for name, misp in self.misp.items():
            self.versions[name] = misp.wait_ready()

    def guard(self) -> None:
        """Refuse an instance that is not the lab's: another organisation, or a sync link the harness did not make
        (the events it publishes would leave the lab through it)"""
        problems = []
        for name, misp in self.misp.items():
            org = misp.get('/users/view/me').get('Organisation') or {}
            if (org.get('uuid') or '').lower() != self.orgs[name]['uuid'].lower():
                problems.append(f"{name} ({misp.url}): its site admin belongs to {org.get('name')!r}, "
                                f"not to {self.orgs[name]['name']!r}")
            for entry in misp.get('/servers/index'):
                server = entry.get('Server', entry)
                if not str(server.get('name', '')).startswith(PREFIX):
                    problems.append(f"{name} ({misp.url}) has a sync link the harness did not make: "
                                    f"{server.get('name')!r} → {server.get('url')}")
            advanced = misp.get('/servers/serverSettingsEdit/Security.advanced_authkeys')
            if advanced.get('Security.advanced_authkeys') is not True:
                problems.append(f'{name} ({misp.url}): the harness needs Security.advanced_authkeys')
        if problems:
            raise RuntimeError('Not the lab, refusing to touch it:\n' + '\n'.join(problems))

    def prepare(self) -> None:
        for name, misp in self.misp.items():
            for org in ORGS:
                self.orgIds[name, org] = self.ensureOrg(misp, org)
            roles = {entry['Role']['name']: entry['Role'] for entry in misp.get('/roles/index')}
            self.roleIds[name, 'sync'] = int(roles['Sync user']['id'])
            self.roleIds[name, 'publisher'] = int(roles['Publisher']['id'])
            self.roleIds[name, 'admin'] = int(roles['admin']['id'])
            for role, rights in ROLES.items():
                roleName = f'{PREFIX}{role}'
                if roleName not in roles:
                    perms = {key: value for key, value in roles['Sync user'].items()
                             if key.startswith('perm_') and key not in DERIVED_PERMS}
                    answer = misp.post('/admin/roles/add', dict(perms, name=roleName, perm_auth=True, **rights))
                    roles[roleName] = answer['Role']
                self.roleIds[name, role] = int(roles[roleName]['id'])
            known = {tag['name']: int(tag['id']) for tag in misp.get('/tags/index').get('Tag', [])}
            for tag in TAGS:
                if tag not in known:
                    known[tag] = int(misp.post('/tags/add', {'name': tag, 'exportable': True})['Tag']['id'])
                self.tagIds[name, tag] = known[tag]

    def ensureOrg(self, misp: Misp, org: str) -> int:
        wanted = self.orgs[org]
        for entry in misp.get('/organisations/index/scope:all'):
            if entry['Organisation']['uuid'].lower() == wanted['uuid'].lower():
                return int(entry['Organisation']['id'])
        answer = misp.post('/admin/organisations/add', {'name': wanted['name'], 'uuid': wanted['uuid'], 'local': True})
        return int(answer['Organisation']['id'])

    def ensureUser(self, instance: str, email: str, org: str, role: str, serverId: int = 0) -> Tuple[int, str]:
        """The user, in that organisation with that role (and tied to that Server entry), and an API key of it"""
        misp = self.misp[instance]
        known = self.users.get((instance, email))
        if known is None:
            found = [entry['User'] for entry in misp.get('/admin/users/index')
                     if entry.get('User', {}).get('email') == email]
            if found:
                userId = int(found[0]['id'])
                key = misp.post(f'/auth_keys/add/{userId}', {'comment': COMMENT})['AuthKey']['authkey_raw']
            else:
                answer = misp.post('/admin/users/add', {
                    'email': email, 'org_id': self.orgIds[instance, org], 'role_id': self.roleIds[instance, role],
                    'change_pw': False, 'termsaccepted': True, 'notify': False, 'server_id': serverId})
                userId, key = int(answer['User']['id']), answer['User']['authkey']
            known = self.users[instance, email] = (userId, key)
        misp.post(f'/admin/users/edit/{known[0]}', {'org_id': self.orgIds[instance, org],
                                                     'role_id': self.roleIds[instance, role], 'disabled': False,
                                                     'server_id': serverId})
        return known

    def adminKey(self, wiring: Wiring, instance: str) -> Optional[str]:
        """The key to configure `instance` with: its site admin, or a site admin of the organisation it runs as in
        this wiring (MISP gives a Server entry its creator's organisation)"""
        org = wiring.host_org(instance)
        if org == instance:
            return None
        return self.ensureUser(instance, f'admin-{org}@{PREFIX}{instance}.test', org, 'admin')[1]

    # Per wiring

    def reset(self) -> None:
        """Undo what an earlier wiring configured. Events stay: every run uses new ones"""
        for name, misp in self.misp.items():
            for entry in misp.get('/servers/index'):
                server = entry.get('Server', entry)
                if str(server.get('name', '')).startswith(PREFIX):
                    misp.post(f"/servers/delete/{server['id']}")
            for entry in misp.get('/org_blocklists/index'):
                row = entry.get('OrgBlocklist', entry)
                if row.get('comment') == COMMENT:
                    misp.post(f"/org_blocklists/delete/{row['id']}")
            # An enabled sync user no link explains is a peer MFC infers (it may sync with us through it): the
            # wiring's own users are enabled again as it sets them up
            for entry in misp.get('/admin/users/index'):
                user = entry.get('User', {})
                if str(user.get('email', '')).startswith('sync-') and not user.get('disabled'):
                    misp.post(f"/admin/users/edit/{user['id']}", {'disabled': True})
            misp.post('/servers/serverSettingsEdit/MISP.host_org_id', {'value': self.orgIds[name, name]})
            misp.post('/servers/eventBlockRule', {'value': ''})

    @staticmethod
    def syncUserEmail(owner: str, remote: str) -> str:
        """The sync user `owner`'s link logs in as on `remote`"""
        return f'sync-{owner}@{PREFIX}{remote}.test'

    def rules(self, instance: str, rules: Optional[dict], push: bool) -> str:
        """MISP's rules of a Server entry: push rules name tags by local ID, pull rules by name; organisations by
        UUID"""
        result = emptyRules()
        for section, values in (rules or {}).items():
            for branch, items in values.items():
                if section == 'tags':
                    result['tags'][branch] = [str(self.tagIds[instance, tag]) if push else tag for tag in items]
                elif section == 'orgs':
                    result['orgs'][branch] = [self.orgs[org]['uuid'] for org in items]
        return json.dumps(result)

    def apply(self, wiring: Wiring) -> dict:
        """Configure the wiring; returns the Server entry IDs and the sharing groups"""
        state = {'entries': {}, 'groups': {}}
        for name, org in wiring.host_orgs.items():
            self.misp[name].post('/servers/serverSettingsEdit/MISP.host_org_id', {'value': self.orgIds[name, org]})
        for link in wiring.links:
            remote = self.misp[link.remote]
            _, key = self.ensureUser(link.remote, self.syncUserEmail(link.owner, link.remote),
                                     wiring.host_org(link.owner), link.role)
            server = self.addServer(link.owner, wiring, {
                'name': f'{PREFIX}{link.remote}', 'url': remote.url,
                'authkey': ('0' * 40) if link.bad_key else key,
                'remote_org_id': self.orgIds[link.owner, wiring.host_org(link.remote)],
                'push': link.push, 'pull': link.pull, 'internal': link.internal,
                'unpublish_event': link.unpublish_event, 'self_signed': True,
                'push_sightings': False, 'push_galaxy_clusters': False, 'pull_galaxy_clusters': False,
                'push_analyst_data': False, 'pull_analyst_data': False, 'caching_enabled': False,
                'push_rules': self.rules(link.owner, link.push_rules, True),
                'pull_rules': self.rules(link.owner, link.pull_rules, False)})
            if bool(server.get('internal')) != link.internal:
                raise RuntimeError(f'{link.owner}→{link.remote}: MISP set internal={server.get("internal")}')
            state['entries'][link.key] = int(server['id'])
        for link in wiring.links:
            if link.tie:
                back = wiring.link(link.remote, link.owner)
                self.ensureUser(link.owner, self.syncUserEmail(link.remote, link.owner), wiring.host_org(link.remote),
                                back.role if back is not None else 'sync', serverId=state['entries'][link.key])
        for group in wiring.groups:
            state['groups'][group.key] = self.createGroup(wiring, group, state)
        for name, orgs in wiring.org_blocklist.items():
            for org in orgs:
                self.misp[name].post('/org_blocklists/add', {'OrgBlocklist': {
                    'uuids': [self.orgs[org]['uuid']], 'org_name': self.orgs[org]['name'], 'comment': COMMENT}})
        for name, tags in wiring.block_rule_tags.items():
            self.misp[name].post('/servers/eventBlockRule', {'value': json.dumps({'tags': list(tags)})})
        return state

    def addServer(self, instance: str, wiring: Wiring, body: dict) -> dict:
        """Add a Server entry and return it as `/servers/index` lists it. MISP saves it, but its answer may fail (500)
        when it tries to encode the encrypted key it includes"""
        misp = self.misp[instance]
        misp.post('/servers/add', body, accept=(200, 500), key=self.adminKey(wiring, instance))
        found = [entry['Server'] for entry in misp.get('/servers/index') if entry['Server']['name'] == body['name']]
        if len(found) != 1:
            raise RuntimeError(f"{instance}: the Server entry {body['name']!r} was not saved ({len(found)} found)")
        return found[0]

    def createGroup(self, wiring: Wiring, group, state: dict) -> dict:
        misp = self.misp[group.on]
        groupUuid = str(uuid.uuid4())
        misp.post('/sharing_groups/add', {
            'uuid': groupUuid, 'name': f'{PREFIX}{wiring.key}-{group.key}-{groupUuid[:8]}',
            'releasability': COMMENT, 'description': '', 'roaming': group.roaming, 'active': True})
        groupId = int(misp.get(f'/sharing_groups/view/{groupUuid}')['SharingGroup']['id'])
        for org in group.orgs:
            try:
                misp.post(f'/sharing_groups/addOrg/{groupId}/{self.orgIds[group.on, org]}')
            except MispError as e:
                if 'already' not in str(e.answer):
                    raise
        for remote in group.servers:
            misp.post(f"/sharing_groups/addServer/{groupId}/{state['entries'][group.on, remote]}")
        return {'id': groupId, 'uuid': groupUuid}

    # Events

    def creatorKey(self, wiring: Wiring, event: Event) -> Optional[str]:
        """The key to create the event with: MISP makes the caller's organisation the creator (and owner)"""
        creator = event.creator or wiring.host_org(event.source)
        if creator == event.source:
            return None
        return self.ensureUser(event.source, f'publisher-{creator}@{PREFIX}{event.source}.test', creator,
                               'publisher')[1]

    def publish(self, wiring: Wiring, event: Event, eventUuid: str, state: dict) -> None:
        misp = self.misp[event.source]
        key = self.creatorKey(wiring, event)
        body = {'uuid': eventUuid, 'info': f'{COMMENT}: {wiring.key} / {event.key}',
                'distribution': event.distribution, 'threat_level_id': 4, 'analysis': 0,
                'Tag': [{'name': tag} for tag in event.tags],
                'Attribute': [{'type': 'text', 'category': 'Other', 'value': f'{wiring.key} {event.key} {eventUuid}',
                               'distribution': 5, 'to_ids': False}]}
        if event.distribution == 4:
            body['sharing_group_id'] = state['groups'][event.group]['id']
        answer = misp.post('/events/add', {'Event': body}, key=key)
        misp.post(f"/events/publish/{answer['Event']['id']}", key=key)

    def copy(self, instance: str, eventUuid: str) -> Optional[dict]:
        try:
            event = self.misp[instance].get(f'/events/view/{eventUuid}')['Event']
        except MispError as e:
            if e.status in (403, 404):
                return None
            raise
        distribution = int(event['distribution'])
        group = event.get('SharingGroup') or {}
        return {'distribution': distribution,
                'sharing_group': (group.get('uuid') or '').lower() or None if distribution == 4 else None,
                'published': bool(event.get('published')),
                'owner': ((event.get('Org') or {}).get('uuid') or '').lower() or None}

    # Waiting

    def busy(self) -> List[str]:
        found = []
        for name, misp in self.misp.items():
            workers = misp.get('/servers/getWorkers')
            for queue in WATCHED_QUEUES:
                count = (workers.get(queue) or {}).get('jobCount')
                if count:
                    found.append(f'{name}:{queue}={count}')
            for entry in misp.get('/jobs/index/limit:30'):
                job = entry.get('Job', entry)
                if job.get('worker') in WATCHED_QUEUES and str(job.get('status')) in ('1', '2'):
                    found.append(f"{name}:job {job.get('id')} {job.get('job_type')}")
        return found

    def settle(self) -> None:
        deadline = time.time() + SETTLE_TIMEOUT
        quiet = 0
        busy = []
        while time.time() < deadline:
            busy = self.busy()
            quiet = quiet + 1 if not busy else 0
            if quiet >= 2:
                return
            time.sleep(SETTLE_POLL)
        raise TimeoutError(f'The lab did not settle within {SETTLE_TIMEOUT} s: {busy}')

    @staticmethod
    def pullOrder(wiring: Wiring) -> List[Tuple[str, str]]:
        """The pulls of one round: X←Y runs before Y←Z, so what Y gets in this round reaches X in the next one only
        (as with one scheduled pull each)"""
        remaining = [link.key for link in wiring.links if link.pull]
        ordered = []
        while remaining:
            ready = [pull for pull in remaining if not any(other[1] == pull[0] for other in remaining if other != pull)]
            chosen = ready[0] if ready else remaining[0]
            ordered.append(chosen)
            remaining.remove(chosen)
        return ordered

    # A whole wiring

    def run(self, wiring: Wiring, mfc) -> Run:
        run = Run(wiring)
        self.reset()
        state = self.apply(wiring)
        mfc.refresh()
        topology = mfc.topology()
        edges = {edge['id']: edge for edge in topology['edges']}
        run.notes += self.linkNotes(wiring, topology, mfc, run)
        self.checkCutoffs(wiring, topology, mfc, run)

        events = []
        for event in wiring.events:
            eventUuid = str(uuid.uuid4())
            body = {'source': mfc.server_id(event.source),
                    'org': self.orgs[event.creator or wiring.host_org(event.source)]['uuid'],
                    'distribution': event.distribution, 'tags': list(event.tags)}
            if event.distribution == 4:
                body['sharing_group'] = state['groups'][event.group]['uuid']
            events.append((event, eventUuid, mfc.predict(body, 'health'), mfc.predict(body, 'config')))

        for event, eventUuid, _, _ in events:
            self.publish(wiring, event, eventUuid, state)
        self.settle()
        actual = {eventUuid: {} for _, eventUuid, _, _ in events}
        self.record(actual, 0)

        pulls = self.pullOrder(wiring)
        predictedRounds = max([node.get('pulls') or 0 for _, _, prediction, _ in events
                               for node in prediction['nodes'].values() if node.get('status') == 'reached'] or [0])
        roundNumber = 0
        while pulls and roundNumber <= predictedRounds:
            roundNumber += 1
            for owner, remote in pulls:
                self.misp[owner].post(f"/servers/pull/{state['entries'][owner, remote]}/full")
                self.settle()
            arrived = self.record(actual, roundNumber)
            run.notes.append(f'pull round {roundNumber}: {"arrivals" if arrived else "nothing new"}')

        orgNames = {org['uuid'].lower(): org['name'] for org in self.orgs.values()}
        for event, eventUuid, health, config in events:
            run.rows += rowsFor(wiring.key, event.key, health, actual[eventUuid], mfc, edges, orgNames)
            if not wiring.cutoffs and config['nodes'] != health['nodes']:
                run.notes.append(f'{event.key}: the config-only prediction differs from the current-health one')
        return run

    def record(self, actual: Dict[str, Dict[str, Optional[dict]]], roundNumber: int) -> bool:
        """Note where each event is now (and since which round); True when something arrived"""
        arrived = False
        for eventUuid, where in actual.items():
            for name in self.misp:
                copy = self.copy(name, eventUuid)
                if copy is None:
                    where.setdefault(name, None)
                    continue
                previous = where.get(name)
                copy['round'] = previous['round'] if previous is not None else roundNumber
                arrived = arrived or previous is None
                where[name] = copy
        return arrived

    def linkNotes(self, wiring: Wiring, topology: dict, mfc, run: Run) -> List[str]:
        """The health MFC sees on each lab link. A link meant to work that MFC does not see working is a problem of
        the lab (or of the collection), not of the engine: the run says so"""
        notes = []
        names = {mfc.node(name): name for name in INSTANCES}
        for edge in topology['edges']:
            for mechanism in edge['mechanisms']:
                if mechanism.get('kind') not in ('push', 'pull'):
                    continue
                owner = names.get(edge['from'] if mechanism['kind'] == 'push' else edge['to'])
                remote = names.get(edge['to'] if mechanism['kind'] == 'push' else edge['from'])
                link = wiring.link(owner, remote) if owner and remote else None
                text = f"{owner}→{remote} {mechanism['kind']}: {mechanism.get('level')} " \
                       f"{[reason.get('code') for reason in mechanism.get('reasons') or []]}"
                notes.append(text)
                meantToWork = link is not None and (link.push or link.pull) and not link.bad_key
                if meantToWork and mechanism.get('level') not in ('ok', 'degraded'):
                    run.problems.append(f'Lab link not working in MFC: {text}')
        return notes

    def checkCutoffs(self, wiring: Wiring, topology: dict, mfc, run: Run) -> None:
        found = set()
        for cutoff in topology['findings']['cutoffs']:
            for target in cutoff['targets']:
                for sources in target['by_distribution'].values():
                    for source in sources:
                        found.add((mfc.name(target['node']), mfc.name(source)))
        for pair in wiring.cutoffs:
            if pair not in found:
                run.problems.append(f'Cut-off not reported: {pair[0]} from {pair[1]} (found {sorted(found)})')
