"""A synthetic fleet for the Strategic View's performance checks (see README.md).

About a hundred managed servers with their sync links, sharing groups, sync users and a few faults (broken links, a
server whose `prio` workers are dead, stale and unreachable servers), written where a refresh writes a real fleet:
the database for the servers, Redis for their snapshots, connection tests and sync users' volumes. The map is then
built by the code that builds a real one: snapshots read and decoded, health issues evaluated, the graph, findings and
flows computed.

Each snapshot is a copy of a template (by default the anonymised MISP 3.0.0 snapshot of the test fixtures; pass a
real one, as stored, for the worst case: diagnostics make most of its size) with the sections the map reads replaced.

Every server is on the reserved `synthetic.test` domain, where nothing answers. An instance serving the fleet must
keep its own background tasks off these servers (connection tests and refreshes would replace the snapshots with
errors); a link test asked from the map will fail the same way: run `create` again to start over.

    cd backend
    python tests/perf/synthetic.py create --owner admin@admin.test [--servers 100] [--template snapshot.json]
    python tests/perf/synthetic.py remove --owner admin@admin.test

Both run against the database and Redis the environment configures (`SQLALCHEMY_DATABASE_URI`, `REDIS_DB`, ...):
use an instance of your own, never a production one."""

import argparse
import json
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[2]
TESTS_DIR = Path(__file__).resolve().parents[1]
for path in (str(BACKEND_DIR), str(TESTS_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import topology_builders as b  # noqa: E402

DOMAIN = 'synthetic.test'
FLEET_NAME = 'Synthetic fleet'
DEFAULT_TEMPLATE = TESTS_DIR / 'fixtures' / 'snapshot_misp_3.0.0.json'
SECTORS = ('National', 'Finance', 'Energy', 'Health', 'Transport', 'Telecom', 'Water', 'Defence')
TAGS = {1: 'tlp:clear', 2: 'tlp:green', 3: 'tlp:amber', 4: 'type:OSINT'}
PARTNER_BASE = 500
SYNC_ONLY_BASE = 700


@dataclass
class Planned:
    """One managed server of the fleet: `n` numbers its instance UUID and host organisation (`topology_builders`)"""
    n: int
    name: str
    slug: str
    host_org: dict
    links: List[dict] = field(default_factory=list)
    groups: List[dict] = field(default_factory=list)
    users: List[dict] = field(default_factory=list)
    sync_orgs: List[dict] = field(default_factory=list)
    stale: bool = False
    dead_prio: bool = False
    unreachable: bool = False

    @property
    def url(self) -> str:
        return serverUrl(self.slug)


def serverUrl(slug: str) -> str:
    return f'https://{slug}.{DOMAIN}'


def plan(count: int = 100, hubs: int = 5, extra: int = 40, partners: int = 30, groups: int = 10,
         broken: float = 0.03, seed: int = 7) -> List[Planned]:
    """The fleet, the same for the same arguments: `hubs` servers sync with each other (push), every other server
    pushes to its hub and pulls from it, `extra` pushes join servers of different hubs, the hubs push to `partners`
    external servers (a third of which they also pull from, a half through tag filters), `groups` sharing groups made
    on the hubs; a link in `broken` (share) fails its test"""
    if count < hubs + 1 or hubs < 1 or hubs > len(SECTORS):
        raise ValueError(f'Need 1 to {len(SECTORS)} hubs and more servers than hubs')
    rnd = random.Random(seed)
    servers: Dict[int, Planned] = {}
    sectorOf = {}
    for n in range(1, count + 1):
        sector = SECTORS[(n - 1) % hubs] if n <= hubs else SECTORS[n % hubs]
        sectorOf[n] = sector
        if n <= hubs:
            name, orgName = f'{sector.lower()}-hub', f'{sector} {"CSIRT" if n == 1 else "ISAC"}'
        else:
            name, orgName = f'{sector.lower()}-{n:03d}', f'{sector} member {n:03d}'
        servers[n] = Planned(n=n, name=name, slug=name, host_org=b.org(n, orgName))
    hubOf = {n: (n if n <= hubs else n % hubs + 1) for n in servers}
    nextLink = {n: 0 for n in servers}

    def add(a: int, target_url: str, remote_org: dict, remote_uuid: Optional[str], name: str, **kwargs) -> int:
        nextLink[a] += 1
        test = 'unreachable' if rnd.random() < broken else 'ok'
        servers[a].links.append(b.link(nextLink[a], target_url, localOrg=servers[a].host_org, remoteOrg=remote_org,
                                       remoteUuid=remote_uuid if test == 'ok' else None, test=test, name=name,
                                       **kwargs))
        return nextLink[a]

    def toServer(a: int, target: int, **kwargs) -> int:
        return add(a, servers[target].url, servers[target].host_org, b.instance(target),
                   name=servers[target].name, **kwargs)

    hubLinks: Dict[int, Dict[int, int]] = {hub: {} for hub in range(1, hubs + 1)}
    for a in range(1, hubs + 1):
        for target in range(1, hubs + 1):
            if a != target:
                hubLinks[a][target] = toServer(a, target, push=True)
    for spoke in range(hubs + 1, count + 1):
        hub = hubOf[spoke]
        toServer(spoke, hub, push=True)
        toServer(spoke, hub, pull=True)
    spokes = list(range(hubs + 1, count + 1))
    for _ in range(extra):
        a, target = rnd.sample(spokes, 2)
        if hubOf[a] != hubOf[target]:
            toServer(a, target, push=True)
    partnerOrgs = []
    for e in range(partners):
        hub = e % hubs + 1
        partner = b.org(PARTNER_BASE + e, f'Partner CERT {e + 1:02d}')
        partnerOrgs.append(partner)
        filters = b.rules(tagsOr=['1', '2']) if e % 2 else None
        add(hub, serverUrl(f'partner-{e + 1:02d}'), partner, f'20000000-0000-4000-8000-{e:012d}', push=True,
            pushRules=filters, name=f'Partner {e + 1:02d}')
        if e % 3 == 0:
            add(hub, serverUrl(f'partner-{e + 1:02d}'), partner, f'20000000-0000-4000-8000-{e:012d}', pull=True,
                name=f'Partner {e + 1:02d} (pull)')
    for g in range(groups):
        hub = g % hubs + 1
        members = [servers[m].host_org for m in rnd.sample(range(1, count + 1), min(12, count))]
        if servers[hub].host_org not in members:
            members.append(servers[hub].host_org)
        listed = [(linkId, False) for linkId in hubLinks[hub].values() if rnd.random() < 0.5]
        uuid = f'30000000-0000-4000-8000-{g:012d}'
        name = f'{sectorOf[hub]} circle {g // hubs + 1}'
        servers[hub].groups.append(b.group(uuid, name, members, servers=listed, creator=servers[hub].host_org))
        for member in members:
            n = int(member['id'])
            if n in servers and n != hub:
                servers[n].groups.append(b.group(uuid, name, members, creator=servers[hub].host_org))
    # Sync users: partners that also push to the hub linked to them (matched to that link), and organisations known
    # only that way, on any server
    userId = 100
    for index in range(8):
        userId += 1
        if index % 2 == 0 and index < len(partnerOrgs):
            n, userOrg = index % hubs + 1, partnerOrgs[index]
        else:
            n, userOrg = rnd.choice(spokes), b.org(SYNC_ONLY_BASE + index, f'Sector peer {index:02d}')
        slug = userOrg['name'].lower().replace(' ', '-')
        servers[n].users.append(b.syncUser(userId, f'sync@{slug}.{DOMAIN}', userOrg))
        servers[n].sync_orgs.append({'uuid': userOrg['uuid'], 'name': userOrg['name'],
                                     'requests_24h': rnd.randint(40, 4000), 'keys': 1})
    faults = rnd.sample(spokes, 4)
    servers[faults[0]].dead_prio = True
    servers[faults[1]].stale = True
    servers[faults[2]].stale = True
    servers[faults[3]].unreachable = True
    return [servers[n] for n in sorted(servers)]


def snapshotOf(planned: Planned, template_text: str, server_id: int, now: int) -> dict:
    """The template with what the map reads replaced by the planned server's own"""
    snapshot = json.loads(template_text)
    timestamp = now - 3 * 86400 if planned.stale else now
    result = snapshot.setdefault('query_result', {})
    sections = b.snapshot(planned.n, hostOrg=planned.host_org, links=planned.links, groups=planned.groups,
                          users=planned.users, tags=TAGS, timestamp=timestamp)['query_result']
    for section in ('connectedServers', 'sharingGroups', 'orgBlocklist', 'eventBlockRule', 'syncUsers', 'refs'):
        result[section] = sections[section]
    version = templateVersion(snapshot)
    for entry in result['connectedServers']:
        entry['vid'] = f"{server_id}-{entry['Server']['id']}"
        test = entry.get('connectionTest') or {}
        if test:
            test['timestamp'] = timestamp  # Tested at the refresh
        if test.get('localVersion'):
            # Every server runs the template's version: links aren't flagged for versions that differ or lag
            test['localVersion'] = test['remoteVersion'] = version
        if entry.get('remoteIdentity'):
            entry['remoteIdentity']['seen_at'] = timestamp
    settings = result.setdefault('serverSettings', {})
    if not isinstance(settings, dict):
        settings = result['serverSettings'] = {}
    values = {'MISP.uuid': b.instance(planned.n), 'MISP.host_org_id': int(planned.host_org['id']),
              'MISP.baseurl': planned.url, 'MISP.external_baseurl': planned.url}
    final = [entry for entry in settings.get('finalSettings') or [] if entry.get('setting') not in values]
    final += [{'setting': name, 'value': value} for name, value in values.items()]
    settings['finalSettings'] = final
    workers = settings.get('workers')
    if planned.dead_prio and isinstance(workers, dict) and isinstance(workers.get('prio'), dict):
        for worker in workers['prio'].get('workers') or []:
            worker.update(alive=False, ok=False)
        workers['prio']['ok'] = False
    user = result.get('serverUser')
    if isinstance(user, dict) and isinstance(user.get('Organisation'), dict):
        user['Organisation'].update(id=planned.host_org['id'], uuid=planned.host_org['uuid'],
                                    name=planned.host_org['name'])
    snapshot['timestamp'] = timestamp
    return snapshot


def templateVersion(template: dict) -> str:
    settings = (template.get('query_result') or {}).get('serverSettings')
    version = settings.get('version') if isinstance(settings, dict) else None
    current = version.get('current') if isinstance(version, dict) else None
    return current if isinstance(current, str) and current else '3.0.0'


def statusOf(planned: Planned, template: dict, now: int) -> dict:
    if planned.unreachable:
        return {'error': 'Server unreachable', 'timestamp': now}
    return {'version': templateVersion(template), '_latency': 0.2, '_status_code': 200, 'timestamp': now}


def owner(email: str):
    from application.DBModels import User
    user = User.query.filter_by(email=email).first()
    if user is None:
        raise SystemExit(f'No user {email}')
    return user


def write(db, user, planned: List[Planned], template_text: str, name: str = FLEET_NAME,
          now: Optional[int] = None):
    """The fleet `name` of `user` with the planned servers, their snapshots and connection tests: the fleet is
    replaced when it exists"""
    from application import redisModel
    from application.DBModels import Fleet, Server
    from application.models import topology as topologyModel
    now = int(time.time()) if now is None else now
    remove(db, user, name)
    template = json.loads(template_text)
    fleet = Fleet(name=name, description='Generated for performance checks: nothing answers on its servers',
                  user_id=user.id, timestamp=now)
    db.session.add(fleet)
    db.session.commit()
    rows = []
    for server in planned:
        row = Server(name=server.name, url=server.url, comment=f'Synthetic ({DOMAIN})', skip_ssl=False,
                     user_id=user.id, fleet_id=fleet.id)
        row.authkey = 'S' * 40
        db.session.add(row)
        rows.append(row)
    db.session.commit()
    for server, row in zip(planned, rows):
        redisModel.saveServerInfo(row.uuid, snapshotOf(server, template_text, row.id, now))
        redisModel.saveServerStatus(row.uuid, statusOf(server, template, now))
        if server.sync_orgs:
            redisModel.saveServerSyncOrgs(row.uuid, server.sync_orgs, now)
    topologyModel.changed(user.id, fleet.id)
    return fleet


def remove(db, user, name: str = FLEET_NAME) -> int:
    """The fleet `name` of `user`, its servers (only those on the synthetic domain) and what Redis keeps of them"""
    from application import redisModel
    from application.DBModels import Fleet, FleetLayoutPosition, Server
    from application.models import topology as topologyModel
    removed = 0
    for fleet in Fleet.query.filter_by(user_id=user.id, name=name).all():
        servers = Server.query.filter_by(fleet_id=fleet.id).all()
        if any(not (server.url or '').endswith(f'.{DOMAIN}') for server in servers):
            raise SystemExit(f'Fleet {fleet.id} "{name}" has servers outside {DOMAIN}: not removing it')
        for server in servers:
            redisModel.redisClient.delete(f'{redisModel.KEY_SERVER_INFO}:{server.uuid}',
                                          f'{redisModel.KEY_SERVER_STATUS}:{server.uuid}',
                                          f'{redisModel.KEY_SERVER_SYNC_ORGS}:{server.uuid}')
            db.session.delete(server)
            removed += 1
        FleetLayoutPosition.query.filter_by(fleet_id=fleet.id).delete()
        db.session.delete(fleet)
        db.session.commit()
        topologyModel.changed(user.id)
    return removed


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description='Write or remove the synthetic fleet (see this module)')
    parser.add_argument('action', choices=('create', 'remove'))
    parser.add_argument('--owner', required=True, help='Email of the user the fleet belongs to')
    parser.add_argument('--name', default=FLEET_NAME)
    parser.add_argument('--servers', type=int, default=100)
    parser.add_argument('--hubs', type=int, default=5)
    parser.add_argument('--broken', type=float, default=0.03, help='Share of links whose test fails')
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--template', type=Path, default=DEFAULT_TEMPLATE,
                        help='A stored snapshot to copy (default: the MISP 3.0.0 fixture)')
    args = parser.parse_args(argv)
    import application
    app = application.create_app()
    db = application.db  # Set by create_app
    with app.app_context():
        user = owner(args.owner)
        if args.action == 'remove':
            print(f'Removed {remove(db, user, args.name)} servers')
            return
        planned = plan(args.servers, hubs=args.hubs, broken=args.broken, seed=args.seed)
        fleet = write(db, user, planned, args.template.read_text(), args.name)
        links = sum(len(server.links) for server in planned)
        print(f'Fleet {fleet.id} "{fleet.name}": {len(planned)} servers, {links} sync links')


if __name__ == '__main__':
    main()
