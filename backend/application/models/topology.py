#!/usr/bin/env python3
"""The Strategic View's data-flow map of a viewer's servers (see `application/topology`): reads what it is built from,
serves it, keeps where its nodes sit, and tells the viewer when it changes.

The map is built from the snapshots, connection tests and health issues of **all** the viewer's servers: a fleet's map
shows its servers and their neighbours, but events flow through the viewer's other fleets too. Nothing here asks a
MISP anything.

Every change of a server's data bumps a counter of its owner. The built graph (in this process), the findings and
what the graph was built from (in Redis) are kept for the counter value they were made at. What it is built from is
small: the part of each snapshot the map reads, and the server's health issues. A process without the graph builds it
from that, without reading and evaluating every snapshot again (most of a snapshot is diagnostics). Changes are also noted per fleet: a worker tells the owner
once the fleet has been quiet for `NOTICE_DELAY` seconds (`TOPOLOGY_CHANGED`), after computing the findings of every
fleet of the owner (a link of one fleet can cut off servers on the map of another). A map opened while a notice is on
its way is the map as last served, flagged pending (see `lastMap`): the view reloads when told.

Whenever a fleet's findings are computed, what they mean for its servers' health issues is stored too (its health
view, see `topology/healthView.py`): Needs attention reads that, and never builds a graph (the graph is built from the
health issues). The servers whose issues it changes get their health sent again."""

import math
import threading
import time
from typing import Dict, Optional, Tuple

from application import db, redisModel
from application.DBModels import Fleet, FleetLayoutPosition, Server, User
from application.health.engine import Context, evaluate_many
from application.topology import boundary as boundaryModule
from application.topology import findings as findingsModule
from application.topology import flow as flowModule
from application.topology import graph as graphModule
from application.topology import healthView as healthViewModule
from application.topology import organisations as organisationsModule
from application.topology import serialize

NOTICE_DELAY = 2
GRAPH_TTL = 60
INPUTS_TTL = 300
GRAPH_CACHE_SIZE = 16
MAX_LAYOUT_POSITIONS = 5000
MAX_NODE_KEY = 255
MAX_TAGS = 50


class TopologyError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def ownedFleet(user, fleet_id: int) -> Fleet:
    fleet = Fleet.query.filter_by(id=fleet_id, user_id=user.id).first()
    if fleet is None:
        raise TopologyError('Unknown fleet', 404)
    return fleet


# Building

def serverInputs(servers, ctx: Context):
    """What the map is built from, for each server: what it reads of its snapshot (from the slim copy, which holds
    everything health and the map read), its health issues and the API volume of its sync organisations"""
    uuids = [server.uuid for server in servers]
    snapshots = redisModel.getServerInfosSlim(uuids)
    statuses = redisModel.getServerStatuses(uuids)
    syncOrgs = redisModel.getServerSyncOrgsMany(uuids)
    inputs = []
    found = evaluate_many(zip(servers, snapshots, statuses), ctx)
    for server, snapshot, orgs in zip(servers, snapshots, syncOrgs):
        issues = [issue.to_dict() for issue in found[server.id]]
        inputs.append(graphModule.ServerInput(id=server.id, name=server.name or server.url or f'#{server.id}',
                                              url=server.url or '', fleet_id=server.fleet_id,
                                              snapshot=graphModule.mapSlice(snapshot), issues=issues, sync_orgs=orgs))
    return inputs


def applyAcks(user, inputs, now: int) -> None:
    """Whether each issue is acknowledged, as of now (`ack`: {} or None)"""
    from application.models.health import ackApplies, acksByIssue
    acks = acksByIssue(user.id, [server.id for server in inputs])
    for server in inputs:
        for issue in server.issues:
            issue['ack'] = {} if ackApplies(acks.get(issue.get('id')), issue, now) else None


INPUT_FIELDS = ('id', 'name', 'url', 'fleet_id', 'snapshot', 'issues', 'sync_orgs')


def storedInputs(user, version: int) -> Optional[tuple]:
    """The servers' inputs and the latest release stored at this counter value, acknowledgements as of now"""
    stored = redisModel.getTopologyInputs(user.id, version)
    if stored is None:
        return None
    try:
        inputs = [graphModule.ServerInput(**{name: entry[name] for name in INPUT_FIELDS})
                  for entry in stored['inputs']]
    except (KeyError, TypeError):
        return None
    applyAcks(user, inputs, int(time.time()))
    return inputs, stored.get('latest_release')


GRAPHS: Dict[Tuple[int, int], tuple] = {}
GRAPHS_LOCK = threading.Lock()


def prepare(user, version: Optional[int] = None) -> tuple:
    """What every fleet's map of the viewer is built from: the fleet names, each server's inputs, the latest release.
    Given the change counter they are for, the inputs stored at that value if any, else they are stored for it"""
    fleets = {fleet.id: fleet.name for fleet in Fleet.query.filter_by(user_id=user.id).all()}
    stored = storedInputs(user, version) if version is not None else None
    if stored is not None:
        return (fleets,) + stored
    servers = Server.query.filter_by(user_id=user.id).order_by(Server.id).all()
    ctx = Context.for_user(user)
    # Its health issues read the views as stored: building the map is what brings them up to date
    ctx.topology_views[user.id] = healthViews(user.id, request=False)
    inputs = serverInputs(servers, ctx)
    if version is not None:
        redisModel.saveTopologyInputs(user.id, version, {
            'latest_release': ctx.latest_release,
            'inputs': [{name: getattr(server, name) for name in INPUT_FIELDS} for server in inputs],
        }, INPUTS_TTL)
    applyAcks(user, inputs, ctx.now)
    return fleets, inputs, ctx.latest_release


def build(user, fleet_id: int, prepared: Optional[tuple] = None, version: Optional[int] = None) -> graphModule.Graph:
    fleets, inputs, latestRelease = prepared if prepared is not None else prepare(user, version)
    return graphModule.build(inputs, fleets, fleet_id, latestRelease)


def graphFor(user, fleet_id: int, prepared=None) -> Tuple[graphModule.Graph, int]:
    """The map of the viewer's servers with `fleet_id` selected, and the change counter it reflects. `prepared`: a
    callable giving `prepare(user, version)`, for building several fleets' maps from one read of the servers"""
    version = redisModel.getTopologyVersion(user.id)
    key = (user.id, fleet_id)
    now = time.time()
    with GRAPHS_LOCK:
        cached = GRAPHS.get(key)
    if cached is not None and cached[0] == version and now - cached[1] < GRAPH_TTL:
        return cached[2], version
    graph = build(user, fleet_id, prepared(version) if prepared is not None else None, version)
    with GRAPHS_LOCK:
        GRAPHS[key] = (version, now, graph)
        while len(GRAPHS) > GRAPH_CACHE_SIZE:
            del GRAPHS[min(GRAPHS, key=lambda known: GRAPHS[known][1])]
    return graph, version


def forgetGraphs(user_id: int) -> None:
    with GRAPHS_LOCK:
        for key in [key for key in GRAPHS if key[0] == user_id]:
            del GRAPHS[key]


def findingsFor(fleet_id: int, graph: graphModule.Graph, version: int) -> Tuple[dict, bool]:
    """The fleet's findings at this counter value (computed on a miss), and whether bringing its health view up to
    date changed it"""
    found = redisModel.getTopologyFindings(fleet_id, version)
    if found is None:
        found = findingsModule.findings(graph)
        redisModel.saveTopologyFindings(fleet_id, version, found)
    return found, syncHealthView(fleet_id, graph, found, version)


def topology(user, fleet_id: int) -> dict:
    fleet = ownedFleet(user, fleet_id)
    waiting = lastMap(user, fleet.id)
    if waiting is not None:
        return waiting
    graph, version = graphFor(user, fleet.id)
    found, _ = findingsFor(fleet.id, graph, version)
    built = serialize.topologyDict(graph, found, int(time.time()))
    keepMap(fleet.id, version, built)
    return built


def keepMap(fleet_id: int, version: int, built: dict) -> None:
    """Keep the fleet's map as served at this counter value (see `lastMap`), unless kept at it already"""
    if redisModel.topologyMapVersion(fleet_id) != version:
        redisModel.saveTopologyMap(fleet_id, version, built)


def lastMap(user, fleet_id: int) -> Optional[dict]:
    """The fleet's map as last served, flagged `pending`, while a change notice is on its way: the findings at the
    current counter value are not computed yet, and computing them is the notice's work (about a second on a hundred
    servers), which tells the view to reload. One moment's map, nodes and findings alike. None when the findings are
    ready (the map is quick to build), when no notice is pending (nothing would bring the map up to date: a notice
    scheduled more than `TOPOLOGY_NOTICE_TTL` ago is forgotten), or when no earlier map is kept"""
    version = redisModel.getTopologyVersion(user.id)
    if redisModel.getTopologyFindings(fleet_id, version) is not None:
        return None
    # The notice of any fleet of the owner computes the findings of all of them: scheduled, or computing them now
    fleetIds = [fleetId for (fleetId,) in db.session.query(Fleet.id).filter_by(user_id=user.id)]
    if not (redisModel.topologyComputing(user.id) or redisModel.topologyNoticePending(fleetIds)):
        return None
    kept = redisModel.getTopologyMap(fleet_id)
    if kept is None or kept[0] >= version:
        return None
    return dict(kept[1], pending=True)


# Health (Needs attention)

def syncHealthView(fleet_id: int, graph: graphModule.Graph, found: dict, version: int) -> bool:
    """Store what the fleet's findings mean for health issues, unless already stored at this counter value, and send
    the health of the servers whose issues it changes. True when its content changed"""
    old = redisModel.getTopologyHealth(fleet_id)
    if old is not None and old.get('version') == version:
        return False
    view = healthViewModule.view(graph, found)
    redisModel.saveTopologyHealth(fleet_id, dict(view, version=version, computed_at=int(time.time())))
    if healthViewModule.sameContent(old, view):
        return False
    serverIds = healthViewModule.changedServers(old, view)
    if serverIds:
        from application.models.health import publishServerHealth
        for server in Server.query.filter(Server.id.in_(serverIds)).all():
            publishServerHealth(server)
    return True


def refreshFleets(user) -> list:
    """Compute the findings and health views of every fleet of the user (from one read of their servers). The fleets
    whose health view changed"""
    shared = []

    def prepared(version):
        if not shared:
            shared.append(prepare(user, version))
        return shared[0]
    changedFleets = []
    now = int(time.time())
    for fleet in Fleet.query.filter_by(user_id=user.id).order_by(Fleet.id).all():
        graph, version = graphFor(user, fleet.id, prepared)
        found, changedView = findingsFor(fleet.id, graph, version)
        # The map a view opened before the next notice is shown meanwhile
        keepMap(fleet.id, version, serialize.topologyDict(graph, found, now))
        if changedView:
            changedFleets.append(fleet)
    return changedFleets


def healthViews(user_id: Optional[int], request: bool = True) -> list:
    """The stored health views of the user's fleets. A fleet without one (first run, Redis emptied) gets them all
    computed in the background (unless `request` is False): its issues show once they are ready"""
    if user_id is None:
        return []
    fleetIds = [fleetId for (fleetId,) in db.session.query(Fleet.id).filter_by(user_id=user_id).order_by(Fleet.id)]
    views = redisModel.getTopologyHealthMany(fleetIds)
    missing = [fleetId for fleetId, found in zip(fleetIds, views) if found is None]
    if missing and request and redisModel.requestTopologyHealth(user_id):
        try:
            if redisModel.markTopologyChanged(missing[0], time.time()):
                scheduleNotice(missing[0])
        except Exception as e:
            print(f'Could not ask for the health views of the fleets of user {user_id}: {e}')
    return [found for found in views if found is not None]


# Flow

def text(value, what: str, limit: int = 255) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise TopologyError(f'Invalid {what}')
    return value.strip()


def parseQuery(graph: graphModule.Graph, body) -> flowModule.EventQuery:
    """`{source, org?, distribution, sharing_group?, tags?, mode?}`"""
    if not isinstance(body, dict):
        raise TopologyError('Expected a JSON object')
    source = body.get('source')
    if isinstance(source, bool) or not isinstance(source, int):
        raise TopologyError('`source` must be the ID of one of your servers')
    node = graph.server(source)
    if node is None:
        raise TopologyError('Unknown source server', 404)
    distribution = body.get('distribution')
    if isinstance(distribution, bool) or distribution not in flowModule.DISTRIBUTIONS:
        raise TopologyError('`distribution` must be 0 to 4')
    org = node.config.hostOrg or graphModule.Org(None)
    if body.get('org') is not None:
        uuid = graphModule.orgKey(body.get('org'))
        if uuid is None:
            raise TopologyError('`org` must be an organisation UUID')
        org = graphModule.Org(uuid, graph.orgName(uuid))
    sharingGroup = None
    if distribution == 4:
        sharingGroup = graphModule.orgKey(body.get('sharing_group'))  # Same format: a UUID
        if sharingGroup is None:
            raise TopologyError('`sharing_group` must be the UUID of a sharing group of the source')
    tags = body.get('tags') or []
    if not isinstance(tags, list) or len(tags) > MAX_TAGS:
        raise TopologyError(f'`tags` must be a list of at most {MAX_TAGS} tag names')
    mode = body.get('mode', 'health')
    if mode not in ('health', 'config'):
        raise TopologyError('`mode` must be `health` or `config`')
    return flowModule.EventQuery(node.key, org, distribution, sharingGroup,
                                 tuple(text(tag, 'tag') for tag in tags), mode == 'health')


def flow(user, fleet_id: int, body) -> dict:
    fleet = ownedFleet(user, fleet_id)
    graph, _ = graphFor(user, fleet.id)
    query = parseQuery(graph, body)
    try:
        result = flowModule.run(graph, query)
    except flowModule.FlowError as e:
        raise TopologyError(e.message, e.status)
    return result.to_dict(graph.onMap())


# Boundary

def boundary(user, fleet_id: int) -> dict:
    """What crosses the edge of the servers the viewer manages, on this fleet's map"""
    fleet = ownedFleet(user, fleet_id)
    graph, _ = graphFor(user, fleet.id)
    return boundaryModule.boundary(graph)


# Organisations

def organisations(user, fleet_id: int) -> dict:
    """The organisations the fleet's servers don't agree on, and the flows of its map that carry them (from the
    fleet's stored organisation findings, the ones Needs attention reads: nothing is asked from the servers)"""
    from application.models import organisationDigests
    fleet = ownedFleet(user, fleet_id)
    graph, _ = graphFor(user, fleet.id)
    return organisationsModule.organisations(graph, organisationDigests.fleetFindings(fleet.id, user.id))


# Layout

def layout(user, fleet_id: int) -> dict:
    fleet = ownedFleet(user, fleet_id)
    rows = FleetLayoutPosition.query.filter_by(fleet_id=fleet.id).all()
    return {'positions': {row.node_key: {'x': row.x, 'y': row.y} for row in rows}}


def coordinate(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise TopologyError(f'Invalid {what}')
    return float(value)


def saveLayout(user, fleet_id: int, body) -> dict:
    """`{positions: {node key: {x, y}}, replace?}`: moves the given nodes, or replaces the whole layout"""
    fleet = ownedFleet(user, fleet_id)
    if not isinstance(body, dict) or not isinstance(body.get('positions'), dict):
        raise TopologyError('Expected `{positions: {<node>: {x, y}}}`')
    positions = {}
    for key, position in body['positions'].items():
        if not isinstance(key, str) or not key or len(key) > MAX_NODE_KEY:
            raise TopologyError('Invalid node key')
        if not isinstance(position, dict):
            raise TopologyError(f'Invalid position of {key}')
        positions[key] = (coordinate(position.get('x'), f'x of {key}'), coordinate(position.get('y'), f'y of {key}'))
    replace = body.get('replace') is True
    existing = {} if replace else {row.node_key: row for row in
                                   FleetLayoutPosition.query.filter_by(fleet_id=fleet.id).all()}
    if len(set(existing) | set(positions)) > MAX_LAYOUT_POSITIONS:
        raise TopologyError(f'A layout holds at most {MAX_LAYOUT_POSITIONS} positions')
    now = int(time.time())
    if replace:
        FleetLayoutPosition.query.filter_by(fleet_id=fleet.id).delete()
    for key, (x, y) in positions.items():
        row = existing.get(key)
        if row is None:
            db.session.add(FleetLayoutPosition(fleet_id=fleet.id, node_key=key, x=x, y=y, updated=now))
        else:
            row.x, row.y, row.updated = x, y, now
    db.session.commit()
    return layout(user, fleet.id)


# Changes

def scheduleNotice(fleet_id: int, delay: float = NOTICE_DELAY) -> None:
    from application.workers.tasks import topologyNoticeTask
    topologyNoticeTask.schedule(args=(fleet_id,), delay=delay)


def changed(user_id: Optional[int], fleet_id: Optional[int] = None, now: Optional[float] = None) -> None:
    """The data of a server of `user_id` changed (in `fleet_id`, when given: its owner is told after a while)"""
    if user_id is None:
        return
    redisModel.bumpTopologyVersion(user_id)
    forgetGraphs(user_id)
    if fleet_id is not None and redisModel.markTopologyChanged(fleet_id, time.time() if now is None else now):
        scheduleNotice(fleet_id)


def changedSafely(user_id: Optional[int], fleet_id: Optional[int] = None) -> None:
    """For callers that must not fail because of it (saving a snapshot, a database flush)"""
    try:
        changed(user_id, fleet_id)
    except Exception as e:
        print(f'Could not note a change of the Strategic View of fleet {fleet_id}: {e}')


def serverChanged(server) -> None:
    changedSafely(getattr(server, 'user_id', None), getattr(server, 'fleet_id', None))


def reachable(status) -> bool:
    return isinstance(status, dict) and bool(status.get('version')) and status.get('error') is None


def notice(fleet_id: int, emitter, now: Optional[float] = None) -> bool:
    """Run by a worker after a change: tell the owner once the fleet has been quiet for `NOTICE_DELAY` seconds, its
    findings computed first so that the map it reloads is ready. Otherwise look again later. True when told"""
    now = time.time() if now is None else now
    last = redisModel.topologyChangedAt(fleet_id)
    if last is not None and now - last < NOTICE_DELAY:
        scheduleNotice(fleet_id, NOTICE_DELAY - (now - last))
        return False
    redisModel.clearTopologyNotice(fleet_id)
    fleet = db.session.get(Fleet, fleet_id)
    if fleet is None:
        return False
    owner = db.session.get(User, fleet.user_id)
    others = []
    if owner is not None:
        # A map opened meanwhile is the last one, pending, rather than the same findings computed twice at once
        redisModel.markTopologyComputing(owner.id)
        try:
            others = [changed for changed in refreshFleets(owner) if changed.id != fleet.id]
        except Exception as e:
            print(f'Could not prepare the Strategic View of fleet {fleet_id}: {e}')
        finally:
            redisModel.clearTopologyComputing(owner.id)
    emitter.topology_changed(fleet)
    # A map of another fleet whose findings changed with it reloads them
    for other in others:
        emitter.topology_changed(other)
    return True
