"""The map as the API returns it: the selected fleet's servers and their direct neighbours"""

from typing import Optional, Set

from application.topology.graph import EXTERNAL, SERVER_KINDS, SYNC_ORG, Edge, Graph, Mechanism, Node


def nodeDict(graph: Graph, node: Node) -> dict:
    data = {'key': node.key, 'kind': node.kind, 'label': node.label}
    if node.kind in SERVER_KINDS:
        config = node.config
        data.update({
            'server_id': node.serverId,
            'fleet_id': node.fleetId,
            'fleet_name': graph.fleets.get(node.fleetId, ''),
            'url': node.url,
            'instance_uuid': node.instanceUuid,
            'host_org': config.hostOrg.to_dict() if config.hostOrg is not None else None,
            'ring': node.ring,
            'ring_reasons': node.ringReasons,
            'issues': node.issueCounts,
            'snapshot_at': node.snapshotAt,
            'sharing_groups': sorted(({'uuid': group.uuid, 'name': group.name, 'roaming': group.roaming}
                                      for group in (config.sharingGroups or {}).values()),
                                     key=lambda group: (group['name'].lower(), group['uuid'])),
        })
    elif node.kind == EXTERNAL:
        data.update({
            'identity': node.identity,
            'names': node.names,
            'urls': node.urls,
            'orgs': sorted((org.to_dict() for org in node.orgs.values()), key=lambda org: org['name'].lower()),
            'linked_from': sorted(node.linkedFrom),
        })
    elif node.kind == SYNC_ORG:
        data.update({'org': node.org.to_dict(), 'users': node.users})
    return data


def mechanismDict(mechanism: Mechanism) -> dict:
    data = {
        'id': mechanism.id,
        'kind': mechanism.kind,
        'owner': mechanism.owner,
        'events': mechanism.events,
        'also': mechanism.also,
        'level': mechanism.level,
        'reasons': mechanism.reasons,
        'inferred': mechanism.inferred,
        'issue_id': mechanism.issueId,
        'since': mechanism.since,
    }
    link = mechanism.link
    if link is not None:
        serverId = mechanism.owner.split(':', 1)[1]
        data.update({
            'link_id': link.id,
            'vid': f'{serverId}-{link.id}',
            'link_name': link.name,
            'link_url': link.url,
            'internal': link.internal,
            'unpublish_event': link.unpublishEvent,
            'disabled': link.disabled,
            'rules': (link.pushRules if mechanism.kind == 'push' else link.pullRules).to_dict(),
            'remote_user': link.remoteUser.to_dict(),
            'remote_org': link.remoteOrg.to_dict(),
            'tested_at': link.health.get('tested_at'),
        })
    if mechanism.user is not None:
        user = mechanism.user
        data.update({
            'direction': 'in' if mechanism.target == mechanism.owner else 'out',
            'user': {'id': user.id, 'email': user.email, 'org': user.org.to_dict()},
            'matched_by': mechanism.matchedBy,
            'activity': mechanism.activity,
        })
    return data


def edgeDict(edge: Edge) -> dict:
    return {
        'id': edge.id,
        'from': edge.source,
        'to': edge.target,
        'events': edge.events,
        'level': edge.level,
        'redundancy_degraded': edge.redundancyDegraded,
        'immediate': any(mechanism.events and mechanism.kind == 'push' for mechanism in edge.mechanisms),
        'inferred': all(mechanism.inferred for mechanism in edge.mechanisms),
        'mechanisms': [mechanismDict(mechanism) for mechanism in edge.mechanisms],
    }


def topologyDict(graph: Graph, findings: dict, generatedAt: int, shown: Optional[Set[str]] = None) -> dict:
    shown = graph.onMap() if shown is None else shown
    return {
        'fleet_id': graph.selectedFleetId,
        'generated_at': generatedAt,
        'nodes': [nodeDict(graph, graph.nodes[key]) for key in sorted(shown)],
        'edges': [edgeDict(edge) for key, edge in sorted(graph.edges.items())
                  if edge.source in shown and edge.target in shown],
        'findings': findings,
        'fleets': {str(fleetId): name for fleetId, name in sorted(graph.fleets.items())},
    }
