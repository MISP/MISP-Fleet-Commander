"""What the map points out by itself.

- **Cut-offs:** servers the configuration lets an event reach but current health doesn't (a broken link, a server that
  won't forward on the way). Asked for each server of the fleet as the source and each distribution that travels
  (all communities, connected communities, this community), for an event of its host organisation with no tags.
  One finding per set of causes: the servers they cut off, from which sources, for which distributions.
- **Sharing group gaps:** a sharing group lists a server (in the server list of a server holding it), yet an event
  created in that group on the holder doesn't reach it, even with every link working."""

import hashlib
from typing import Dict, Iterable, List, Optional, Set

from application.topology.flow import STOPS, EventQuery, FlowResult, run
from application.topology.graph import MANAGED, SYNC_ORG, Graph, Mechanism, Org

CUTOFF_DISTRIBUTIONS = (3, 2, 1)


def stoppedByHealth(graph: Graph, mechanism: Mechanism) -> bool:
    """Current health stops this mechanism where the configuration alone lets the event through"""
    if mechanism.level == 'broken':
        return True
    return mechanism.kind == 'push' and graph.nodes[mechanism.source].wontForward == 'stopped'


def downstream(graph: Graph, carrying: Set[str], mechanismId: str) -> Set[str]:
    """The nodes the event went on to through `mechanismId`, following the mechanisms that carried it"""
    start = graph.mechanisms[mechanismId].target
    seen, stack = {start}, [start]
    while stack:
        key = stack.pop()
        for mechanism in graph.outgoing.get(key, ()):
            if mechanism.id in carrying and mechanism.target not in seen:
                seen.add(mechanism.target)
                stack.append(mechanism.target)
    return seen


def upstreamOf(graph: Graph, mechanisms: Iterable[Mechanism]) -> Set[str]:
    """The nodes from which an event can get to one of these mechanisms, whatever its rules"""
    seen = {mechanism.source for mechanism in mechanisms}
    stack = list(seen)
    while stack:
        key = stack.pop()
        for mechanism in graph.incoming.get(key, ()):
            if mechanism.source not in seen:
                seen.add(mechanism.source)
                stack.append(mechanism.source)
    return seen


def causeOf(graph: Graph, mechanismId: str) -> dict:
    mechanism = graph.mechanisms[mechanismId]
    if mechanism.level == 'broken':
        reasons = [reason for reason in mechanism.reasons if reason['level'] == 'broken']
    else:
        source = graph.nodes[mechanism.source]
        reasons = [reason for reason in source.ringReasons if reason['state'] == 'wont_forward']
    return {'mechanism': mechanismId, 'edge': graph.edgeOf(mechanism).id, 'kind': mechanism.kind,
            'owner': mechanism.owner, 'level': mechanism.level, 'reasons': reasons, 'since': mechanism.since,
            'issue_id': mechanism.issueId}


def labels(graph: Graph, keys: List[str], limit: int = 3) -> str:
    """`A, B and C`, or `A, B, C and 4 others`"""
    names = [graph.nodes[key].label for key in keys]
    if len(names) > limit + 1:
        return f'{", ".join(names[:limit])} and {len(names) - limit} others'
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def byLabel(graph: Graph, keys) -> List[str]:
    return sorted(keys, key=lambda key: (graph.nodes[key].label.lower(), key))


def cutoffs(graph: Graph, shown: Set[str], memo: Optional[dict] = None) -> List[dict]:
    """One finding per set of causes (the failing mechanisms behind it): the servers it cuts off, each with the
    sources it no longer gets events from, per distribution"""
    failing = [mechanism for mechanism in graph.mechanisms.values()
               if mechanism.events and stoppedByHealth(graph, mechanism)]
    if not failing:
        return []
    # Only events that can get to a failing mechanism can be cut off
    exposed = upstreamOf(graph, failing)
    sources = sorted(key for key, node in graph.nodes.items() if node.kind == MANAGED and key in exposed)
    targets = sorted(key for key in shown if graph.nodes[key].kind != SYNC_ORG)
    memo = {} if memo is None else memo
    cut: Dict[tuple, Dict[int, Set[str]]] = {}   # (target, causes) → distribution → sources
    for source in sources:
        node = graph.nodes[source]
        org = node.config.hostOrg or Org(None)
        for distribution in CUTOFF_DISTRIBUTIONS:
            configRun = run(graph, EventQuery(source, org, distribution, health=False), memo=memo)
            carrying = configRun.carrying()
            crossed = [mechanismId for mechanismId in carrying
                       if stoppedByHealth(graph, graph.mechanisms[mechanismId])]
            if not crossed:
                if distribution == CUTOFF_DISTRIBUTIONS[0]:
                    break  # What carries a lower distribution carries "all communities" too: nothing to see
                continue
            healthRun = run(graph, EventQuery(source, org, distribution, health=True), memo=memo)
            behind = {mechanismId: downstream(graph, carrying, mechanismId) for mechanismId in crossed}
            for target in targets:
                # Only what the configuration surely delivers: a path through a server we don't manage, or a filter
                # we can't evaluate, is no ground for saying something stopped arriving
                if target == source or configRun.status(target) != 'reached' or \
                        healthRun.status(target) != 'unreached':
                    continue
                causes = frozenset(mechanismId for mechanismId, reached in behind.items() if target in reached)
                cut.setdefault((target, causes), {}).setdefault(distribution, set()).add(source)

    byCauses: Dict[frozenset, list] = {}
    for (target, causes), perDistribution in cut.items():
        byCauses.setdefault(causes, []).append((target, perDistribution))
    findings = []
    for causes, entries in byCauses.items():
        cutOff = byLabel(graph, [target for target, _ in entries])
        perTarget = dict(entries)
        allSources = byLabel(graph, {source for _, perDistribution in entries
                                     for listed in perDistribution.values() for source in listed})
        sinces = [graph.mechanisms[mechanismId].since for mechanismId in causes
                  if graph.mechanisms[mechanismId].since is not None]
        findings.append({
            'id': f'cutoff:{hashlib.sha1(repr(sorted(causes)).encode()).hexdigest()[:12]}',
            'kind': 'cutoff',
            'targets': [{'node': target,
                         'by_distribution': {str(distribution): byLabel(graph, listed) for distribution, listed
                                             in sorted(perTarget[target].items(), reverse=True)}}
                        for target in cutOff],
            'sources': allSources,
            'distributions': sorted({distribution for _, perDistribution in entries
                                     for distribution in perDistribution}, reverse=True),
            'causes': [causeOf(graph, mechanismId) for mechanismId in sorted(causes)],
            'since': min(sinces) if sinces else None,
            'title': f'{labels(graph, cutOff)} {"is" if len(cutOff) == 1 else "are"} cut off from '
                     f'{labels(graph, allSources)}',
        })
    return sorted(findings, key=lambda finding: (-len(finding['targets']), -len(finding['sources']),
                                                 finding['title'].lower(), finding['id']))


def stopReasons(graph: Graph, result: FlowResult, target: str) -> List[dict]:
    """Why the event did not get to `target`: what stopped it on the mechanisms leading there"""
    reasons = []
    for mechanism in graph.incoming.get(target, ()):
        outcome = result.mechanisms.get(mechanism.id)
        if outcome is None or outcome.result != STOPS:
            continue
        for reason in outcome.reasons.get(STOPS, []):
            if reason['level'] == 'stop':
                entry = dict(reason, mechanism=mechanism.id, edge=graph.edgeOf(mechanism).id)
                if entry not in reasons:
                    reasons.append(entry)
    if not reasons:
        reasons.append({'level': 'stop', 'code': 'no_path', 'mechanism': None, 'edge': None,
                        'message': f'No server the event reaches sends events to {graph.nodes[target].label}'})
    return reasons


def creatorFor(holder, group) -> Org:
    """Who creates the event: the holder's host organisation when it is in the group, else the group's creator"""
    hostOrg = holder.config.hostOrg
    if hostOrg is not None and hostOrg.uuid in group.members:
        return hostOrg
    return group.creator or hostOrg or Org(None)


def sharingGroupGaps(graph: Graph, memo: Optional[dict] = None) -> List[dict]:
    gaps: Dict[tuple, dict] = {}
    for key in sorted(key for key, node in graph.nodes.items() if node.kind == MANAGED):
        holder = graph.nodes[key]
        config = holder.config
        for group in (config.sharingGroups or {}).values():
            if group.roaming:
                continue
            listed: Dict[str, str] = {}
            for linkId in sorted(group.servers):
                link = config.linksById.get(linkId)
                if link is not None and link.target and link.target != key and link.target in graph.nodes:
                    listed.setdefault(link.target, linkId)
            if not listed:
                continue
            creator = creatorFor(holder, group)
            result = run(graph, EventQuery(key, creator, 4, group.uuid, health=False), targets=set(listed), memo=memo)
            # The creator the gap was found with, so the same event can be traced again
            creatorDict = {'uuid': creator.uuid, 'name': creator.name or graph.orgName(creator.uuid) or ''}
            for target, linkId in listed.items():
                if result.status(target) != 'unreached':
                    continue
                gap = gaps.setdefault((group.uuid, target), {
                    'id': f'sg_gap:{group.uuid}:{target}',
                    'kind': 'sg_gap',
                    'sharing_group': {'uuid': group.uuid, 'name': group.name},
                    'target': target,
                    'holders': [],
                    'title': f'"{group.name}" lists {graph.nodes[target].label}, but its events don\'t get there',
                })
                gap['holders'].append({'node': key, 'link_id': linkId, 'org': creatorDict,
                                       'reasons': stopReasons(graph, result, target)})
    return sorted(gaps.values(), key=lambda gap: (gap['sharing_group']['name'].lower(),
                                                  graph.nodes[gap['target']].label.lower(), gap['id']))


def findings(graph: Graph, shown: Optional[Set[str]] = None) -> dict:
    shown = graph.onMap() if shown is None else shown
    memo = {}
    return {'cutoffs': cutoffs(graph, shown, memo), 'sg_gaps': sharingGroupGaps(graph, memo)}
