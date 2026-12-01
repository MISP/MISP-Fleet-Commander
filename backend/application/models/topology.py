#!/usr/bin/env python3
"""The Strategic View's data-flow map of a viewer's servers (see `application/topology`): reads what it is built from,
serves it, keeps where its nodes sit, and tells the viewer when it changes.

The map is built from the snapshots, connection tests and health issues of **all** the viewer's servers: a fleet's map
shows its servers and their neighbours, but events flow through the viewer's other fleets too. Nothing here asks a
MISP anything.

Every change of a server's data bumps a counter of its owner. The built graph (in this process) and the findings (in
Redis) are kept for the counter value they were made at. Changes are also noted per fleet: a worker tells the owner
once the fleet has been quiet for `NOTICE_DELAY` seconds (`TOPOLOGY_CHANGED`), after computing its findings."""

import math
import threading
import time
from typing import Dict, Optional, Tuple

from application import db, redisModel
from application.DBModels import Fleet, FleetLayoutPosition, Server, User
from application.health.engine import Context, evaluate_server
from application.topology import boundary as boundaryModule
from application.topology import findings as findingsModule
from application.topology import flow as flowModule
from application.topology import graph as graphModule
from application.topology import serialize

NOTICE_DELAY = 2
GRAPH_TTL = 60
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

def serverInputs(user, servers, ctx: Context):
    """What the map is built from, for each server: its snapshot, health issues (acknowledged or not) and the API
    volume of its sync organisations"""
    from application.models.health import ackApplies, acksByIssue
    uuids = [server.uuid for server in servers]
    snapshots = redisModel.getServerInfos(uuids)
    statuses = redisModel.getServerStatuses(uuids)
    syncOrgs = redisModel.getServerSyncOrgsMany(uuids)
    acks = acksByIssue(user.id, [server.id for server in servers])
    inputs = []
    for server, snapshot, status, orgs in zip(servers, snapshots, statuses, syncOrgs):
        issues = []
        for issue in evaluate_server(server, ctx, snapshot=snapshot, status=status):
            data = issue.to_dict()
            data['ack'] = {} if ackApplies(acks.get(issue.id), issue, ctx.now) else None
            issues.append(data)
        inputs.append(graphModule.ServerInput(id=server.id, name=server.name or server.url or f'#{server.id}',
                                              url=server.url or '', fleet_id=server.fleet_id, snapshot=snapshot,
                                              issues=issues, sync_orgs=orgs))
    return inputs


GRAPHS: Dict[Tuple[int, int], tuple] = {}
GRAPHS_LOCK = threading.Lock()


def build(user, fleet_id: int) -> graphModule.Graph:
    fleets = {fleet.id: fleet.name for fleet in Fleet.query.filter_by(user_id=user.id).all()}
    servers = Server.query.filter_by(user_id=user.id).order_by(Server.id).all()
    ctx = Context.for_user(user)
    return graphModule.build(serverInputs(user, servers, ctx), fleets, fleet_id, ctx.latest_release)


def graphFor(user, fleet_id: int) -> Tuple[graphModule.Graph, int]:
    """The map of the viewer's servers with `fleet_id` selected, and the change counter it reflects"""
    version = redisModel.getTopologyVersion(user.id)
    key = (user.id, fleet_id)
    now = time.time()
    with GRAPHS_LOCK:
        cached = GRAPHS.get(key)
    if cached is not None and cached[0] == version and now - cached[1] < GRAPH_TTL:
        return cached[2], version
    graph = build(user, fleet_id)
    with GRAPHS_LOCK:
        GRAPHS[key] = (version, now, graph)
        while len(GRAPHS) > GRAPH_CACHE_SIZE:
            del GRAPHS[min(GRAPHS, key=lambda known: GRAPHS[known][1])]
    return graph, version


def forgetGraphs(user_id: int) -> None:
    with GRAPHS_LOCK:
        for key in [key for key in GRAPHS if key[0] == user_id]:
            del GRAPHS[key]


def topology(user, fleet_id: int) -> dict:
    fleet = ownedFleet(user, fleet_id)
    graph, version = graphFor(user, fleet.id)
    found = redisModel.getTopologyFindings(fleet.id, version)
    if found is None:
        found = findingsModule.findings(graph)
        redisModel.saveTopologyFindings(fleet.id, version, found)
    return serialize.topologyDict(graph, found, int(time.time()))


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
    if owner is not None:
        try:
            topology(owner, fleet.id)
        except Exception as e:
            print(f'Could not prepare the Strategic View of fleet {fleet_id}: {e}')
    emitter.topology_changed(fleet)
    return True
