"""Organisations the servers of a fleet don't agree on, and the flows where it matters.

MISP matches organisations by UUID. When sync brings a UUID a server doesn't know under a name it already has, the
server creates a second organisation, `<name>_<random>`: the same organisation twice. The disagreements come from the
fleet's organisation findings (`models/organisationDigests.py`, also read by the `organisation_mismatch` health rule);
this module groups them into **conflicts** and finds the flows of the map that carry a conflicting organisation into a
server where its name belongs to another UUID. No new edge is drawn: a conflict between servers that don't exchange
data shows as the servers' variants, not as a line between them.

- A **UUID conflict** is one name under several UUIDs (joined whenever a finding says two UUIDs clash on a name); its
  variants are the UUIDs, each with the servers holding it and the name it has there. A server holding two of them
  holds a **copy**.
- A **name conflict** is one UUID under several names, when that UUID is in no UUID conflict. Sync is not affected
  (it matches UUIDs); its variants are the names.
- A flow A→B **carries** a conflict when an organisation of A would arrive on B and meet its name under another UUID:
  B already holds it as a copy (`copy`), or the first of its events to get there creates one (`would_copy`). Only when
  one of its event-carrying mechanisms lets that organisation's events through, as the flow engine sees it (an event
  created by it, shared with all communities, published; from the configuration, so a broken link still counts). A
  flow whose rules keep them out is listed as **kept out**, with the reasons.
"""

from collections import Counter
from typing import Dict, Iterable, List, Optional, Set, Tuple

from application.health.organisations import looksCaptured
from application.topology.flow import STOPS, Copy, EventQuery, hop
from application.topology.graph import MANAGED, Graph, Org

UUID_KINDS = ('other_uuid', 'split_there', 'split_here')
ALL_COMMUNITIES = 3


def nameKey(name: Optional[str]) -> str:
    """Names compared across servers as the findings compare them: case and runs of whitespace do not matter"""
    return ' '.join(str(name or '').split()).lower()


def serverKey(serverId) -> str:
    return f'server:{serverId}'


class Groups:
    """Union-find over organisation UUIDs"""

    def __init__(self):
        self.parent: Dict[str, str] = {}

    def find(self, uuid: str) -> str:
        self.parent.setdefault(uuid, uuid)
        root = uuid
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[uuid] != root:
            self.parent[uuid], uuid = root, self.parent[uuid]
        return root

    def union(self, a: str, b: str) -> None:
        rootA, rootB = self.find(a), self.find(b)
        if rootA != rootB:
            self.parent[max(rootA, rootB)] = min(rootA, rootB)


def mostCommon(names: Iterable[str]) -> List[str]:
    """Display names, most frequent first (by their compared form), then alphabetically"""
    counts: Counter = Counter()
    display: Dict[str, Counter] = {}
    for name in names:
        key = nameKey(name)
        if not key:
            continue
        counts[key] += 1
        display.setdefault(key, Counter())[name] += 1
    ordered = sorted(counts, key=lambda key: (-counts[key], key))
    return [sorted(display[key].items(), key=lambda item: (-item[1], item[0]))[0][0] for key in ordered]


def holderOrder(holders: List[dict], labels: Dict[str, str]) -> List[dict]:
    return sorted(holders, key=lambda holder: (labels.get(holder['node'], '').lower(), holder['node']))


def conflicts(findings: Dict[int, Dict[str, dict]], labels: Dict[str, str], compared: Set[int]) \
        -> Tuple[List[dict], Dict[str, str]]:
    """The conflicts of the findings (`organisationDigests.computeFindings`' shape, integer server IDs) between the
    `compared` servers, and the conflict of each UUID that is in one"""
    groups = Groups()
    clashNames: Dict[str, List[str]] = {}   # UUID → names it clashes on
    holders: Dict[str, List[dict]] = {}     # UUID → [{node, name}]
    for serverId in sorted(findings):
        for uuid, entry in sorted(findings[serverId].items()):
            holders.setdefault(uuid, []).append({'node': serverKey(serverId), 'name': entry.get('name') or ''})
            for kind in UUID_KINDS:
                for found in entry.get(kind, []):
                    other = found[1] if kind == 'other_uuid' else found[2]
                    if found[0] not in compared or not other or other == uuid:
                        continue
                    groups.union(uuid, other)
                    clash = found[1] if kind == 'split_here' else entry.get('name') or ''
                    clashNames.setdefault(uuid, []).append(clash)
    members: Dict[str, Set[str]] = {}
    for uuid in list(groups.parent):
        members.setdefault(groups.find(uuid), set()).add(uuid)

    found: List[dict] = []
    owner: Dict[str, str] = {}
    for uuids in members.values():
        if len(uuids) < 2:
            continue
        conflictId = f'uuid:{min(uuids)}'
        names = mostCommon(name for uuid in uuids for name in clashNames.get(uuid, []))
        variants = []
        byNode: Dict[str, List[Tuple[str, str]]] = {}
        for uuid in sorted(uuids):
            own = holderOrder(holders.get(uuid, []), labels)
            for holder in own:
                byNode.setdefault(holder['node'], []).append((uuid, holder['name']))
            variants.append({'key': uuid, 'uuid': uuid, 'names': mostCommon(holder['name'] for holder in own),
                             'servers': own})
            owner[uuid] = conflictId
        # The most held variant first: the one a reader compares the others with
        variants.sort(key=lambda variant: (-len(variant['servers']), variant['uuid']))
        copies = []
        for node in sorted(byNode, key=lambda key: (labels.get(key, '').lower(), key)):
            held = byNode[node]
            if len(held) < 2:
                continue
            heldNames = [name for _, name in held]
            copies.append({'node': node, 'uuids': [uuid for uuid, _ in held], 'names': heldNames,
                           'captured': any(looksCaptured(name, other) for name in heldNames for other in heldNames
                                           if name != other)})
        found.append({
            'id': conflictId, 'kind': 'uuid', 'severity': 'warning', 'name': names[0] if names else min(uuids),
            'names': names, 'variants': variants, 'copies': copies,
            'servers': sorted(byNode, key=lambda key: (labels.get(key, '').lower(), key)),
            'edges': [], 'kept': [],
        })

    for uuid in sorted(holders):
        if uuid in owner:
            continue
        own = holderOrder(holders[uuid], labels)
        byName: Dict[str, List[dict]] = {}
        for holder in own:
            byName.setdefault(nameKey(holder['name']), []).append(holder)
        if len(byName) < 2:
            continue
        conflictId = f'name:{uuid}'
        names = mostCommon(holder['name'] for holder in own)
        variants = [{'key': key, 'uuid': uuid, 'names': mostCommon(holder['name'] for holder in byName[key]),
                     'servers': byName[key]}
                    for key in sorted(byName, key=lambda key: (-len(byName[key]), key))]
        found.append({
            'id': conflictId, 'kind': 'name', 'severity': 'info', 'name': names[0], 'names': names,
            'variants': variants, 'copies': [],
            'servers': [holder['node'] for holder in own], 'edges': [], 'kept': [],
        })
        owner[uuid] = conflictId
    return found, owner


def carried(graph: Graph, edge, uuid: str, name: str, memo: dict) -> Tuple[List[str], List[dict]]:
    """The mechanisms of the edge that carry the events of organisation `uuid` (created by it, shared with all
    communities, published; configuration only), and why the others don't"""
    query = EventQuery(edge.source, Org(uuid, name), ALL_COMMUNITIES, health=False)
    start = Copy(ALL_COMMUNITIES, None, True, uuid, True)
    carrying, reasons = [], []
    for mechanism in edge.mechanisms:
        if not mechanism.events:
            continue
        outcome = hop(graph, mechanism, start, query, memo)
        if outcome.result != STOPS:
            carrying.append(mechanism.id)
        else:
            for reason in outcome.reasons:
                if reason['level'] == 'stop' and all(known['message'] != reason['message'] for known in reasons):
                    reasons.append({'code': reason['code'], 'message': reason['message']})
    return carrying, reasons


def organisations(graph: Graph, fleet: dict) -> dict:
    """The fleet's organisation conflicts on its map. `fleet` = `organisationDigests.fleetFindings`:
    `{servers{id: name}, compared[ids], findings{server id: {uuid: entry}}}`"""
    managed = {node.serverId: node for node in graph.nodes.values()
               if node.kind == MANAGED and node.serverId is not None}
    compared = [serverId for serverId in fleet.get('compared', []) if serverId in managed]
    comparedSet = set(compared)
    labels = {node.key: node.label for node in managed.values()}
    findings = {serverId: found for serverId, found in fleet.get('findings', {}).items() if serverId in comparedSet}
    found, owner = conflicts(findings, labels, comparedSet)
    byId = {conflict['id']: conflict for conflict in found}

    memo: dict = {}
    edges: Dict[str, List[dict]] = {}
    for edge in sorted(graph.edges.values(), key=lambda edge: edge.id):
        source, target = graph.nodes[edge.source], graph.nodes[edge.target]
        if source.serverId not in comparedSet or target.serverId not in comparedSet \
                or source.kind != MANAGED or target.kind != MANAGED or not edge.events:
            continue
        for uuid, entry in sorted(findings.get(source.serverId, {}).items()):
            conflictId = owner.get(uuid)
            if conflictId is None or not conflictId.startswith('uuid:'):
                continue
            there = None
            for other, theirName, holder in entry.get('split_there', []):
                if other == target.serverId:
                    there = ('copy', {'name': theirName, 'holder': holder})
            for other, holder in entry.get('other_uuid', []):
                if other == target.serverId:
                    there = ('would_copy', {'name': None, 'holder': holder})
            if there is None:
                continue
            name = entry.get('name') or ''
            carrying, reasons = carried(graph, edge, uuid, name, memo)
            conflict = byId[conflictId]
            if carrying:
                state, place = there
                conflict['edges'].append({
                    'edge': edge.id, 'source': edge.source, 'target': edge.target, 'uuid': uuid, 'name': name,
                    'state': state, 'there': place, 'mechanisms': carrying,
                    'broken': all(graph.mechanisms[mechanismId].level == 'broken' for mechanismId in carrying),
                })
                edges.setdefault(edge.id, []).append({'conflict': conflictId, 'uuid': uuid, 'state': state})
            else:
                conflict['kept'].append({'edge': edge.id, 'source': edge.source, 'target': edge.target,
                                         'uuid': uuid, 'name': name, 'reasons': reasons})

    found.sort(key=lambda conflict: (conflict['kind'] != 'uuid', not conflict['edges'], not conflict['copies'],
                                     conflict['name'].lower(), conflict['id']))
    return {
        'compared': [serverKey(serverId) for serverId in sorted(compared)],
        'not_compared': sorted(node.key for node in managed.values() if node.serverId not in comparedSet),
        'conflicts': found,
        'edges': edges,
    }
