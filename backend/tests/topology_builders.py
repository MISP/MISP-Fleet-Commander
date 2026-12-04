"""Snapshots of fake MISP servers for the topology and flow tests: the shapes a full refresh stores"""

import json
from typing import Dict, List, Optional


def org(n: int, name: Optional[str] = None) -> dict:
    return {'id': str(n), 'uuid': f'00000000-0000-4000-8000-{n:012d}', 'name': name or f'Org {n}'}


def instance(n: int) -> str:
    return f'10000000-0000-4000-8000-{n:012d}'


def rules(tagsOr=(), tagsNot=(), orgsOr=(), orgsNot=(), urlParams='', typeNot=()) -> str:
    return json.dumps({'tags': {'OR': list(tagsOr), 'NOT': list(tagsNot)},
                       'orgs': {'OR': list(orgsOr), 'NOT': list(orgsNot)},
                       'type_attributes': {'NOT': list(typeNot)}, 'type_objects': {'NOT': []},
                       'url_params': urlParams})


def connectionTest(status: str = 'ok', remoteUuid: Optional[str] = None, timestamp: int = 1700000000) -> dict:
    if status == 'untested':
        return {}
    if status == 'unreachable':
        return {'connectionTest': {'status': {'message': 'Server unreachable', 'color': 'danger', 'authorized': False,
                                              'code': 2},
                                   'compatibility': {'message': '', 'color': ''},
                                   'post': {'result': '', 'color': 'danger', 'success': False},
                                   'localVersion': '', 'remoteVersion': '', 'uuid': '?', 'timestamp': timestamp}}
    test = {'status': {'message': 'OK', 'color': 'success', 'authorized': True, 'code': 1},
            'compatibility': {'message': 'Compatible', 'color': 'success', 'mismatch': False, 'newer': None},
            'post': {'result': 'Received sent package', 'color': 'success', 'success': True, 'code': 1},
            'localVersion': '2.5.20', 'remoteVersion': '2.5.20', 'uuid': remoteUuid or '?', 'timestamp': timestamp}
    if status == 'pull_only':
        test['compatibility'] = {'message': 'Pull only', 'color': 'warning', 'mismatch': 'minor', 'newer': 'local'}
        test['status']['color'] = 'warning'
    if status == 'push_failed':
        test['post'] = {'result': 'Could not POST message', 'color': 'danger', 'success': False, 'code': 8}
    return {'connectionTest': test}


def link(linkId: int, url: str, *, push=False, pull=False, internal=False, unpublish=False, localOrg=None,
         remoteOrg=None, pushRules=None, pullRules=None, user: Optional[dict] = None, test='ok',
         remoteUuid: Optional[str] = None, extras=(), name: Optional[str] = None) -> dict:
    """A `connectedServers` entry: link `linkId` of the owner to `url`. `localOrg` owns what it pulls, `remoteOrg` is
    the remote's host organisation as known by the owner. `user` = the remote user `{email, org, sync_internal}`; by
    default a sync user of the owner's organisation, as MISP admins set them up"""
    localOrg = localOrg or org(1)
    remoteOrg = remoteOrg or org(2)
    server = {'id': str(linkId), 'name': name or f'Link {linkId}', 'url': url, 'org_id': localOrg['id'],
              'remote_org_id': remoteOrg['id'], 'push': push, 'pull': pull, 'internal': internal,
              'unpublish_event': unpublish, 'push_rules': pushRules or rules(), 'pull_rules': pullRules or rules(),
              'push_sightings': False, 'push_galaxy_clusters': False, 'pull_galaxy_clusters': False,
              'push_analyst_data': False, 'pull_analyst_data': False, 'push_collections': False,
              'pull_collections': False, 'caching_enabled': False}
    for flag in extras:
        server[flag] = True
    entry = {'Server': server, 'Organisation': dict(localOrg), 'RemoteOrg': dict(remoteOrg)}
    entry.update(connectionTest(test, remoteUuid))
    remoteUser = user or {}
    userOrg = remoteUser.get('org') or localOrg
    entry['connectionUser'] = {'email': remoteUser.get('email', f'sync@{linkId}.test') if test != 'untested' else '',
                               'role_name': remoteUser.get('role', 'Sync user'), 'role_color': 'success',
                               'sync_flag': True, 'message': '',
                               'org_name': userOrg['name'], 'org_uuid': userOrg['uuid'],
                               'sync_internal': remoteUser.get('sync_internal', False)}
    if remoteUuid:
        entry['remoteIdentity'] = {'uuid': remoteUuid, 'url': url, 'seen_at': 1700000000}
    return entry


def group(uuid: str, name: str, members: List[dict], servers=(), roaming=False, localAllOrgs=False,
          creator: Optional[dict] = None) -> dict:
    """`servers`: `(link id, all_orgs)`; the instance itself (server_id 0) is always listed"""
    return {'id': 1, 'uuid': uuid, 'name': name, 'active': True, 'roaming': roaming, 'local': True,
            'creator': {'uuid': (creator or members[0])['uuid'], 'name': (creator or members[0])['name']},
            'members': [{'id': member['id'], 'uuid': member['uuid'], 'name': member['name']} for member in members],
            'servers': [{'server_id': 0, 'name': 'Local instance', 'all_orgs': localAllOrgs}]
            + [{'server_id': linkId, 'name': f'Link {linkId}', 'all_orgs': allOrgs} for linkId, allOrgs in servers]}


def syncUser(userId: int, email: str, userOrg: dict, serverId: Optional[int] = None, roleId: int = 5,
             disabled=False) -> dict:
    return {'id': userId, 'email': email, 'org': {'id': int(userOrg['id']), 'uuid': userOrg['uuid'],
                                                   'name': userOrg['name']},
            'server_id': serverId, 'role_id': roleId, 'disabled': disabled, 'last_api_access': 1700000000}


SYNC_ROLE = {'id': 5, 'name': 'Sync user', 'perm_sync_internal': False, 'perm_sync_authoritative': False,
             'perm_publish': True, 'perm_sharing_group': True}


def snapshot(n: int, *, hostOrg: Optional[dict] = None, links=(), groups=(), blocklist=(), blockTags=(),
             users=(), roles=(SYNC_ROLE,), tags: Optional[Dict[int, str]] = None, orgs=(), settings=None,
             timestamp: int = 1700000000, omit=()) -> dict:
    hostOrg = hostOrg or org(1)
    final = [{'setting': 'MISP.uuid', 'value': instance(n)}, {'setting': 'MISP.host_org_id', 'value': hostOrg['id']}]
    for name, value in (settings or {}).items():
        final.append({'setting': name, 'value': value})
    refOrgs = {hostOrg['id']: {'uuid': hostOrg['uuid'], 'name': hostOrg['name']}}
    for known in orgs:
        refOrgs[known['id']] = {'uuid': known['uuid'], 'name': known['name']}
    result = {
        'serverSettings': {'finalSettings': final},
        'connectedServers': list(links),
        'sharingGroups': list(groups),
        'orgBlocklist': [{'uuid': blocked['uuid'], 'name': blocked['name']} for blocked in blocklist],
        'eventBlockRule': {'tags': list(blockTags)},
        'syncUsers': {'roles': list(roles), 'users': list(users)},
        'refs': {'host_org_id': int(hostOrg['id']), 'orgs': refOrgs,
                 'tags': {str(tagId): name for tagId, name in (tags or {}).items()}, 'tags_checked_at': timestamp},
    }
    for section in omit:
        result[section] = {'error': 'Timeout'}
    return {'timestamp': timestamp, 'query_result': result}


def url(n: int) -> str:
    return f'https://misp{n}.test'


def server(n: int, fleet: int = 1, issues=(), syncOrgs=None, name: Optional[str] = None, **kwargs):
    from application.topology.graph import ServerInput
    return ServerInput(id=n, name=name or f'MISP {n}', url=url(n), fleet_id=fleet, snapshot=snapshot(n, **kwargs),
                       issues=list(issues), sync_orgs=syncOrgs)


def build(*servers, fleets=None, selected: int = 1):
    from application.topology import graph
    return graph.build(servers, fleets or {1: 'Fleet 1', 2: 'Fleet 2'}, selected)


def flow(g, source: int, distribution: int = 3, orgOf: Optional[dict] = None, tags=(), sharingGroup=None,
         health=True):
    from application.topology import flow as flowModule
    from application.topology.graph import Org
    creator = orgOf or org(1)
    query = flowModule.EventQuery(f'server:{source}', Org(creator['uuid'], creator['name']), distribution,
                                  sharingGroup, tuple(tags), health)
    return flowModule.run(g, query)
