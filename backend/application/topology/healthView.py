"""What the map's findings mean for the health issues of Needs attention.

A cut-off creates no issue of its own: the issue behind each of its causes gains its impact (the broken link's
`sync_link` issue, or the `prio` worker issue of a server that won't forward). A sharing group gap is an issue of the
server holding the group.

Health rules never build the graph (it is built from their issues): they read the **view** derived here from the
latest findings of each fleet, stored when the findings are computed. `view()` derives it from one fleet's graph and
findings; `impact()` merges what the views of an owner's fleets say about one issue."""

import json
from typing import Dict, Iterable, List, Optional, Set

from application.topology.graph import WORKER_STOP_RULES, Graph

# Names spelled out before "and N others"
SHOWN_NAMES = 3


def causeRef(cause: dict) -> dict:
    """Who stands behind a cause: a broken link (its `sync_link` issue when there is one) or a server that won't
    forward, and the issues that carry its impact"""
    if cause['level'] == 'broken':
        linkKey = cause['mechanism'].split(':', 1)[1]   # `push:11:7` and `pull:11:7` are the same link
        return {'ref': cause['issue_id'] or f'link:{linkKey}', 'kind': 'link',
                'issues': [cause['issue_id']] if cause['issue_id'] else []}
    issues = sorted({reason['issue_id'] for reason in cause['reasons']
                     if reason.get('code') in WORKER_STOP_RULES and reason.get('issue_id')})
    return {'ref': f"server:{cause['owner']}", 'kind': 'server', 'issues': issues}


def compactReasons(reasons: Iterable[dict]) -> List[dict]:
    return [{'code': reason.get('code'), 'message': reason.get('message') or ''} for reason in reasons]


def view(graph: Graph, found: dict) -> dict:
    """`{fleet_id, causes{issue id: [entry]}, sg_gaps{server id: [gap]}, labels{node key: label}}`. An entry is one
    cut-off the issue is a cause of: `{finding, targets[], sources[], distributions[], self, others[{ref, kind}]}`"""
    causes: Dict[str, List[dict]] = {}
    used: Set[str] = set()
    for finding in found.get('cutoffs', []):
        byRef: Dict[str, dict] = {}
        for cause in finding['causes']:
            ref = causeRef(cause)
            known = byRef.setdefault(ref['ref'], ref)
            known['issues'] = sorted(set(known['issues']) | set(ref['issues']))
        refs = list(byRef.values())
        targets = [target['node'] for target in finding['targets']]
        for ref in refs:
            for issueId in ref['issues']:
                causes.setdefault(issueId, []).append({
                    'finding': finding['id'],
                    'targets': targets,
                    'sources': list(finding['sources']),
                    'distributions': list(finding['distributions']),
                    'self': ref['ref'],
                    'others': [{'ref': other['ref'], 'kind': other['kind']} for other in refs
                               if other['ref'] != ref['ref']],
                })
        used.update(targets)
        used.update(finding['sources'])

    gaps: Dict[str, List[dict]] = {}
    for gap in found.get('sg_gaps', []):
        used.add(gap['target'])
        for holder in gap['holders']:
            node = graph.nodes.get(holder['node'])
            if node is None or node.serverId is None:
                continue
            group = gap['sharing_group']
            gaps.setdefault(str(node.serverId), []).append({
                'subject': f"{group['uuid']}:{holder['link_id']}",
                'finding': gap['id'],
                'sharing_group': {'uuid': group['uuid'], 'name': group['name']},
                'target': gap['target'],
                'link_id': holder['link_id'],
                'org': holder.get('org'),
                'reasons': compactReasons(holder['reasons']),
            })
    return {
        'fleet_id': graph.selectedFleetId,
        'causes': causes,
        'sg_gaps': gaps,
        'labels': {key: graph.nodes[key].label for key in sorted(used) if key in graph.nodes},
    }


def issueServerId(issueId: str) -> Optional[int]:
    parts = issueId.split(':', 2)
    return int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else None


def byServer(content: Optional[dict]) -> Dict[int, str]:
    """What the view says about each server, as comparable text: the servers whose text differs between two views
    are the ones whose issues changed"""
    if not content:
        return {}
    labels = content.get('labels', {})
    parts: Dict[int, list] = {}
    for issueId, entries in content.get('causes', {}).items():
        serverId = issueServerId(issueId)
        if serverId is not None:
            keys = {key for entry in entries for key in entry['targets'] + entry['sources']}
            parts.setdefault(serverId, []).append([issueId, entries, {key: labels.get(key) for key in sorted(keys)}])
    for serverId, serverGaps in content.get('sg_gaps', {}).items():
        parts.setdefault(int(serverId), []).append(
            [serverGaps, {gap['target']: labels.get(gap['target']) for gap in serverGaps}])
    return {serverId: json.dumps(value, sort_keys=True) for serverId, value in parts.items()}


def changedServers(old: Optional[dict], new: dict) -> List[int]:
    before, after = byServer(old), byServer(new)
    return sorted(serverId for serverId in set(before) | set(after) if before.get(serverId) != after.get(serverId))


def sameContent(old: Optional[dict], new: dict) -> bool:
    """Whether two views say the same; a first view that says nothing is no change"""
    if old is None:
        return not new.get('causes') and not new.get('sg_gaps')
    fields = ('fleet_id', 'causes', 'sg_gaps', 'labels')
    return all(old.get(name) == new.get(name) for name in fields)


# Reading

def names(labels: List[str], limit: int = SHOWN_NAMES) -> str:
    """`A, B and C`, or `A, B, C and 4 others`"""
    if len(labels) > limit + 1:
        return f'{", ".join(labels[:limit])} and {len(labels) - limit} others'
    return labels[0] if len(labels) == 1 else f'{", ".join(labels[:-1])} and {labels[-1]}'


def plural(count: int, one: str, many: str) -> str:
    return f'{count} {one if count == 1 else many}'


def impactText(targets: List[str], sources: List[str], links: int, servers: int, selfKind: str) -> str:
    text = f'Cuts {names(targets)} off from {names(sources)}'
    extras = []
    if links:
        other = 'other ' if selfKind == 'link' else ''
        extras.append(plural(links, f'{other}broken link', f'{other}broken links'))
    if servers:
        other = 'other ' if selfKind == 'server' else ''
        extras.append(plural(servers, f"{other}server that won't forward", f"{other}servers that won't forward"))
    return f'{text}, with {" and ".join(extras)}' if extras else text


def impact(views: Iterable[dict], issueId: str, ownFleetId: Optional[int]) -> Optional[dict]:
    """What the issue cuts off, over every fleet's view: `{targets[{key, label}], sources[…], distributions[],
    others{links, servers}, findings[{id, fleet_id, targets}], fleet_id, finding, text}`. `finding` is the largest
    finding on the issue's own fleet (None when they are all on other fleets' maps)"""
    targets: Dict[str, str] = {}
    sources: Dict[str, str] = {}
    distributions: Set[int] = set()
    others: Dict[str, str] = {}
    selves: Set[str] = set()
    selfKind = 'link'
    findings: List[dict] = []
    for fleetView in views:
        labels = fleetView.get('labels', {})
        for entry in fleetView.get('causes', {}).get(issueId, []):
            for key in entry['targets']:
                targets.setdefault(key, labels.get(key, key))
            for key in entry['sources']:
                sources.setdefault(key, labels.get(key, key))
            distributions.update(entry['distributions'])
            for other in entry['others']:
                others[other['ref']] = other['kind']
            selves.add(entry['self'])
            selfKind = 'server' if entry['self'].startswith('server:') else 'link'
            if all(known['id'] != entry['finding'] for known in findings):
                findings.append({'id': entry['finding'], 'fleet_id': fleetView.get('fleet_id'),
                                 'targets': len(entry['targets'])})
    if not targets:
        return None
    for ref in selves:
        others.pop(ref, None)
    order = sorted(findings, key=lambda found: (found['fleet_id'] != ownFleetId, -found['targets'], found['id']))
    own = [found for found in order if found['fleet_id'] == ownFleetId]
    targetKeys = sorted(targets, key=lambda key: (targets[key].lower(), key))
    sourceKeys = sorted(sources, key=lambda key: (sources[key].lower(), key))
    links = sum(1 for kind in others.values() if kind == 'link')
    servers = sum(1 for kind in others.values() if kind == 'server')
    return {
        'targets': [{'key': key, 'label': targets[key]} for key in targetKeys],
        'sources': [{'key': key, 'label': sources[key]} for key in sourceKeys],
        'distributions': sorted(distributions, reverse=True),
        'others': {'links': links, 'servers': servers},
        'findings': order,
        'fleet_id': ownFleetId if own else (order[0]['fleet_id'] if order else None),
        'finding': own[0]['id'] if own else None,
        'text': impactText([targets[key] for key in targetKeys], [sources[key] for key in sourceKeys], links, servers,
                           selfKind),
    }


def gapsOf(views: Iterable[dict], serverId: int, fleetId: Optional[int]) -> List[dict]:
    """The sharing group gaps of a server, from its own fleet's view (its holders are that fleet's servers)"""
    found: Dict[str, dict] = {}
    for fleetView in views:
        if fleetView.get('fleet_id') != fleetId:
            continue
        labels = fleetView.get('labels', {})
        for gap in fleetView.get('sg_gaps', {}).get(str(serverId), []):
            found.setdefault(gap['subject'], dict(gap, target_label=labels.get(gap['target'], gap['target']),
                                                  fleet_id=fleetId))
    return [found[subject] for subject in sorted(found, key=lambda subject: (
        found[subject]['sharing_group']['name'].lower(), found[subject]['target_label'].lower(), subject))]
