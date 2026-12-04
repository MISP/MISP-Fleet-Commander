"""What a sync link would change before it exists, and what removing one would stop: the flow engine run on a copy of
the map with mechanisms added or taken away. The map itself is shared between requests and is never changed: the copy
shares its nodes and copies only the lists a change touches.

- **Reach diff** (a link to create): every server we manage whose events can get to where the new mechanisms start is
  taken as a source. An event it creates (its host organisation, all communities, published) is run on the map as it
  is and with the new link, from the configuration (a broken link elsewhere still counts, as for a sharing group gap).
  Servers the event reaches only with the link *newly receive* that source's events; servers and organisations we don't
  manage among them are where the link *opens a path out*. For the link's own sender, what happens to its events of
  lower distributions is told hop by hop (pushed or not, stored as what).
- **Loss diff** (a link to remove): the same the other way round. Servers reached now and not without the link *stop
  receiving*; servers the link brings events to that another path still reaches are *still reached*, with the servers
  they then get them from.
- **Conflicts** a new link would carry: the fleet's organisation conflicts (P12) found on the new mechanisms."""

from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Optional, Set

from application.topology import organisations as organisationsModule
from application.topology.findings import downstream
from application.topology.flow import Copy, EventQuery, FlowResult, hop, run
from application.topology.graph import EXTERNAL, SERVER_KINDS, SYNC_ORG, Edge, Graph, Link, Mechanism, Org, \
    RemoteUser, Rules, SyncUser, edgeId

ALL_COMMUNITIES = 3
LOWER_DISTRIBUTIONS = (2, 1, 0)
NEW_ENTRY_ID = 'new'
STATUS_RANK = {'source': 0, 'reached': 1, 'maybe': 2, 'unreached': 3}


@dataclass
class Proposal:
    """A sync entry that doesn't exist yet: on `holder`, pointing at `remote`, used with a new sync user on the remote.
    `localOrg` owns what the entry pulls (the organisation of the holder's admin creating it); `remoteOrg` is the
    remote's host organisation as the entry's remote organisation"""
    holder: str
    remote: str
    push: bool
    pull: bool
    localOrg: Org
    localOrgId: Optional[int]
    remoteOrg: Org
    remoteOrgId: Optional[int]
    userEmail: str
    userOrg: Org
    userRole: Optional[dict] = None
    internal: bool = False
    unpublishEvent: bool = False
    name: str = ''
    url: str = ''
    outExtras: List[str] = field(default_factory=list)
    inExtras: List[str] = field(default_factory=list)
    # An entry that exists, with `push` / `pull` turned on: its ID, rules and sync user stay
    existing: Optional[Link] = None

    def link(self) -> Link:
        if self.existing is not None:
            return replace(self.existing, push=self.existing.push or self.push,
                           pull=self.existing.pull or self.pull)
        role = self.userRole or {}
        return Link(id=NEW_ENTRY_ID, name=self.name, url=self.url, push=self.push, pull=self.pull,
                    outExtras=list(self.outExtras), inExtras=list(self.inExtras), internal=self.internal,
                    unpublishEvent=self.unpublishEvent, orgId=self.localOrgId, org=self.localOrg,
                    remoteOrgId=self.remoteOrgId, remoteOrg=self.remoteOrg, pushRulesRaw={}, pushRules=Rules(),
                    pullRules=Rules(),
                    remoteUser=RemoteUser(email=self.userEmail, org=self.userOrg,
                                          syncInternal=bool(role.get('perm_sync_internal')),
                                          roleName=str(role.get('name') or '')),
                    health={}, target=self.remote)

    def user(self) -> SyncUser:
        """The sync user the setup creates on the remote"""
        return SyncUser(id=0, email=self.userEmail, org=self.userOrg, serverId=None, role=self.userRole,
                        disabled=False, lastApiAccess=None)


def proposedId(kind: str, holder: str) -> str:
    return f'new:{kind}:{holder}'


def proposedMechanisms(proposal: Proposal) -> List[Mechanism]:
    link = proposal.link()
    common = dict(owner=proposal.holder, link=link, level='ok', reasons=[])
    mechanisms = []
    if proposal.push:
        mechanisms.append(Mechanism(id=proposedId('push', proposal.holder), kind='push', source=proposal.holder,
                                    target=proposal.remote, events=True, also=list(proposal.outExtras), **common))
    if proposal.pull:
        mechanisms.append(Mechanism(id=proposedId('pull', proposal.holder), kind='pull', source=proposal.remote,
                                    target=proposal.holder, events=True, also=list(proposal.inExtras), **common))
    return mechanisms


def withUser(graph: Graph, key: str, user: SyncUser) -> None:
    """Give the overlay's node `key` a sync user its original doesn't have (the node is replaced, never changed)"""
    node = graph.nodes.get(key)
    if node is None or node.config is None:
        return
    config = replace(node.config, syncUsers=list(node.config.syncUsers or []) + [user],
                     usersByEmail={**node.config.usersByEmail, user.email.lower(): user})
    graph.nodes[key] = replace(node, config=config)


def overlay(graph: Graph, add: Iterable[Proposal] = (), remove: Iterable[str] = ()) -> Graph:
    """A copy of the map with the proposals' mechanisms added and the mechanisms `remove` (IDs) taken away"""
    copy = Graph(graph.fleets, graph.selectedFleetId)
    copy.nodes = dict(graph.nodes)
    copy.orgNames = graph.orgNames
    copy.mechanisms = dict(graph.mechanisms)
    copy.edges = dict(graph.edges)
    copy.outgoing = {key: list(listed) for key, listed in graph.outgoing.items()}
    copy.incoming = {key: list(listed) for key, listed in graph.incoming.items()}
    copied: Set[str] = set()

    def ownEdge(key: str) -> Optional[Edge]:
        edge = copy.edges.get(key)
        if edge is not None and key not in copied:
            edge = copy.edges[key] = Edge(edge.id, edge.source, edge.target, list(edge.mechanisms))
            copied.add(key)
        return edge

    for mechanismId in remove:
        mechanism = copy.mechanisms.pop(mechanismId, None)
        if mechanism is None:
            continue
        key = edgeId(mechanism.source, mechanism.target)
        edge = ownEdge(key)
        if edge is not None:
            edge.mechanisms = [known for known in edge.mechanisms if known.id != mechanismId]
            if not edge.mechanisms:
                del copy.edges[key]
        for index in (copy.outgoing.get(mechanism.source), copy.incoming.get(mechanism.target)):
            if index is not None:
                index[:] = [known for known in index if known.id != mechanismId]
    for proposal in add:
        if proposal.existing is None:
            withUser(copy, proposal.remote, proposal.user())
        for mechanism in proposedMechanisms(proposal):
            ownEdge(edgeId(mechanism.source, mechanism.target))
            copy.add(mechanism)
    return copy


# Runs

def upstream(graph: Graph, starts: Set[str]) -> Set[str]:
    """The nodes from which an event can get to one of `starts` (them included), whatever the rules"""
    seen, stack = set(starts), list(starts)
    while stack:
        key = stack.pop()
        for mechanism in graph.incoming.get(key, ()):
            if mechanism.source not in seen:
                seen.add(mechanism.source)
                stack.append(mechanism.source)
    return seen


def creatorOf(graph: Graph, key: str) -> Org:
    node = graph.nodes[key]
    return (node.config.hostOrg if node.config is not None else None) or Org(None)


def sourceQuery(graph: Graph, key: str, distribution: int = ALL_COMMUNITIES) -> EventQuery:
    return EventQuery(key, creatorOf(graph, key), distribution, health=False)


def managedSources(graph: Graph, starts: Set[str]) -> List[str]:
    return sorted(key for key in upstream(graph, starts) if graph.nodes[key].kind in SERVER_KINDS)


def nodeEntry(graph: Graph, key: str) -> dict:
    node = graph.nodes[key]
    return {'node': key, 'label': node.label, 'kind': node.kind, 'fleet_id': node.fleetId}


def byLabel(graph: Graph, keys: Iterable[str]) -> List[str]:
    return sorted(keys, key=lambda key: (graph.nodes[key].label.lower(), key))


def entries(graph: Graph, found: Dict[str, Dict[str, str]], extra=None) -> List[dict]:
    """`found`: node → source → status. Most sources first, then by name"""
    listed = []
    for key, sources in found.items():
        entry = nodeEntry(graph, key)
        entry['status'] = min(sources.values(), key=STATUS_RANK.__getitem__)
        entry['sources'] = byLabel(graph, sources)
        if extra is not None:
            entry.update(extra(key))
        listed.append(entry)
    return sorted(listed, key=lambda entry: (entry['kind'] not in SERVER_KINDS, -len(entry['sources']),
                                             entry['label'].lower(), entry['node']))


def lowerDistributions(after: Graph, mechanisms: List[Mechanism], memo: dict) -> List[dict]:
    """What a new mechanism does with its sender's own events of the lower distributions"""
    found = []
    for mechanism in mechanisms:
        sender = mechanism.source
        org = creatorOf(after, sender)
        for distribution in LOWER_DISTRIBUTIONS:
            query = EventQuery(sender, org, distribution, health=False)
            outcome = hop(after, mechanism, Copy(distribution, None, True, org.uuid, True), query, memo)
            found.append({
                'mechanism': mechanism.id, 'distribution': distribution, 'result': outcome.result,
                'stored': sorted({copy.distribution for copy in outcome.copies}, reverse=True),
                'reasons': [reason for reason in outcome.reasons if reason['level'] in ('stop', 'note')],
            })
    return found


def reachDiff(base: Graph, after: Graph, newIds: Set[str]) -> dict:
    """What the new mechanisms `newIds` (in `after`) bring: `gains` (servers newly receiving events, with the sources
    they now get them from), `outside` (nodes we don't manage among them), `lower` (the sender's lower distributions
    over each new mechanism), `sources` (the sources run)"""
    newMechanisms = [after.mechanisms[mechanismId] for mechanismId in sorted(newIds) if mechanismId in after.mechanisms]
    starts = {mechanism.source for mechanism in newMechanisms}
    memo: dict = {}
    gains: Dict[str, Dict[str, str]] = {}
    ran = []
    for source in managedSources(after, starts):
        query = sourceQuery(after, source)
        before = run(base, query, memo=memo)
        if source not in starts and all(before.status(start) == 'unreached' for start in starts):
            continue  # Its events never get to the new link
        ran.append(source)
        withLink = run(after, query, memo=memo)
        if not withLink.carrying() & newIds:
            continue
        for key in withLink.nodes:
            if key == source:
                continue
            now, then = withLink.status(key), before.status(key)
            if STATUS_RANK[now] < STATUS_RANK[then]:
                gains.setdefault(key, {})[source] = now
    gained = entries(after, gains)
    return {
        'gains': [entry for entry in gained if entry['kind'] in SERVER_KINDS],
        'outside': [entry for entry in gained if entry['kind'] in (EXTERNAL, SYNC_ORG)],
        'lower': lowerDistributions(after, newMechanisms, memo),
        'sources': byLabel(after, ran),
    }


def throughOf(result: FlowResult, graph: Graph, key: str) -> Set[str]:
    """The nodes `key` gets the event from in this run"""
    reach = result.nodes.get(key)
    return {graph.mechanisms[mechanismId].source for mechanismId in (reach.via if reach is not None else ())
            if mechanismId in graph.mechanisms}


def lossDiff(base: Graph, after: Graph, removedIds: Set[str]) -> dict:
    """What removing `removedIds` (mechanisms of `base`) stops: `stops` (servers that no longer receive events from
    some sources, or not surely), `outside` (nodes we don't manage among them), `still` (servers the removed
    mechanisms bring events to that another path still reaches, with the servers it comes through)"""
    removed = [base.mechanisms[mechanismId] for mechanismId in sorted(removedIds) if mechanismId in base.mechanisms]
    starts = {mechanism.source for mechanism in removed}
    memo: dict = {}
    stops: Dict[str, Dict[str, str]] = {}
    still: Dict[str, Dict[str, str]] = {}
    through: Dict[str, Set[str]] = {}
    ran = []
    for source in managedSources(base, starts):
        query = sourceQuery(base, source)
        before = run(base, query, memo=memo)
        crossed = before.carrying() & removedIds
        if not crossed:
            continue
        ran.append(source)
        without = run(after, query, memo=memo)
        behind = set().union(*(downstream(base, before.carrying(), mechanismId) for mechanismId in crossed))
        for key in before.nodes:
            if key == source:
                continue
            then, now = before.status(key), without.status(key)
            if then == 'unreached':
                continue
            if STATUS_RANK[now] > STATUS_RANK[then]:
                stops.setdefault(key, {})[source] = now
            elif key in behind:
                still.setdefault(key, {})[source] = now
                through.setdefault(key, set()).update(throughOf(without, after, key))
    stopped = entries(base, stops)
    return {
        'stops': [entry for entry in stopped if entry['kind'] in SERVER_KINDS],
        'outside': [entry for entry in stopped if entry['kind'] in (EXTERNAL, SYNC_ORG)],
        'still': [entry for entry in entries(base, still,
                                             lambda key: {'through': byLabel(base, through.get(key, ()))})
                  if entry['kind'] in SERVER_KINDS],
        'sources': byLabel(base, ran),
    }


def conflictsCarried(after: Graph, fleetFindings: dict, newIds: Set[str]) -> List[dict]:
    """The organisation conflicts the new mechanisms would carry into a server where the organisation's name belongs
    to another UUID (`organisations.organisations` run on the map with the new link)"""
    found = []
    for conflict in organisationsModule.organisations(after, fleetFindings)['conflicts']:
        for edge in conflict['edges']:
            mechanisms = sorted(set(edge['mechanisms']) & newIds)
            if not mechanisms:
                continue
            found.append({'conflict': conflict['id'], 'name': conflict['name'], 'uuid': edge['uuid'],
                          'source': edge['source'], 'target': edge['target'], 'state': edge['state'],
                          'there': edge['there'], 'mechanisms': mechanisms})
    return found

