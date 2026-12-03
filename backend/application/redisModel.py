import json
import time
from typing import Optional, Union

import mispql

from application import redisClient, snapshotCopies

# Snapshots never expire: their freshness is judged by their `timestamp`. Each one has two smaller copies beside it
# (`snapshotCopies`): what lists show, and what health and the Strategic View read
KEY_SERVER_INFO = 'server-info'
KEY_SERVER_INFO_LIGHT = 'server-info-light'
KEY_SERVER_INFO_SLIM = 'server-info-slim'
SNAPSHOT_COPIES = {KEY_SERVER_INFO_LIGHT: snapshotCopies.light, KEY_SERVER_INFO_SLIM: snapshotCopies.slim}
KEY_SERVER_STATUS = 'server-status'
KEY_HEALTH_FIRST_SEEN = 'health-first-seen'
KEY_SERVER_WATCHED = 'server-watched'
KEY_FLEET_MONITORED = 'fleet-monitored'
KEY_FLEET_WATCHED = 'fleet-watched'
# Expire on their own (models/syncActivity.py, models/organisations.py, models/sharingGroups.py)
KEY_SYNC_ACTIVITY = 'sync-activity'
KEY_SERVER_BENCHMARKS = 'server-benchmarks'
KEY_SERVER_ORGANISATIONS = 'server-orgs'
KEY_SERVER_SHARING_GROUPS = 'server-sgs'
# Which organisations each server has, and how they line up across its fleet (models/organisationDigests.py)
KEY_SERVER_ORG_DIGEST = 'server-org-digest'
# Whether the server runs complex queries (models/queryCapability.py): forgotten on refresh and edit, expires
KEY_QUERY_CAPABILITY = 'query-capability'
# A table's fields as the server describes them, `<prefix>:<server id>:<table>`: forgotten with the capability
KEY_QUERY_DESCRIBE = 'query-describe'
# The rows a query run brought back, `<prefix>:<job id>:<server id>` (models/fleetQueries.py): never in the database,
# they expire
KEY_QUERY_ROWS = 'mispql-rows'
KEY_FLEET_ORG_FINDINGS = 'fleet-org-findings'
# The API requests of the sync users' keys over 24 h, per organisation (models/metrics.py): latest only, no expiry
KEY_SERVER_SYNC_ORGS = 'server-sync-orgs'


def saveServerInfo(server_uuid: int, info: dict) -> bool:
    """Store a server's snapshot with its light and slim copies (see `snapshotCopies`), in one transaction"""
    pipe = redisClient.pipeline()
    pipe.set(f"{KEY_SERVER_INFO}:{server_uuid}", json.dumps(info))
    for prefix, makeCopy in SNAPSHOT_COPIES.items():
        pipe.set(f"{prefix}:{server_uuid}", json.dumps(makeCopy(info)))
    return all(pipe.execute())

def getServerInfo(server_uuid: str) -> Union[None, dict]:
    infoText = redisClient.get(f"{KEY_SERVER_INFO}:{server_uuid}")
    if infoText is None:
        return None
    else:
        return json.loads(infoText)


def deleteServerInfo(server_uuid: str) -> None:
    """Forget a server's snapshot and its copies"""
    redisClient.delete(*[f"{prefix}:{server_uuid}" for prefix in (KEY_SERVER_INFO, *SNAPSHOT_COPIES)])


def serverInfoCopies(prefix: str, server_uuids: list) -> list:
    """The light or slim copy of each server's snapshot (None without a snapshot), in one round trip. A missing copy
    (a snapshot stored before copies existed) is made from the snapshot and stored, unless a refresh stored a newer one
    meanwhile"""
    if not server_uuids:
        return []
    texts = redisClient.mget([f"{prefix}:{server_uuid}" for server_uuid in server_uuids])
    copies = [json.loads(text) if text is not None else None for text in texts]
    missing = [index for index, text in enumerate(texts) if text is None]
    if missing:
        pipe = redisClient.pipeline(transaction=False)
        snapshots = getServerInfos([server_uuids[index] for index in missing])
        for index, snapshot in zip(missing, snapshots):
            if snapshot is None:
                continue
            copies[index] = SNAPSHOT_COPIES[prefix](snapshot)
            pipe.set(f"{prefix}:{server_uuids[index]}", json.dumps(copies[index]), nx=True)
        pipe.execute()
    return copies


def getServerInfosLight(server_uuids: list) -> list:
    return serverInfoCopies(KEY_SERVER_INFO_LIGHT, server_uuids)


def getServerInfosSlim(server_uuids: list) -> list:
    return serverInfoCopies(KEY_SERVER_INFO_SLIM, server_uuids)


def getServerInfoSlim(server_uuid: str) -> Union[None, dict]:
    return getServerInfosSlim([server_uuid])[0]

# Fields of a connection test (`/servers/getVersion`) worth keeping
SERVER_STATUS_FIELDS = ('version', 'error', 'message', '_latency', '_status_code', 'timestamp')


def saveServerStatus(server_uuid: str, connectionTest) -> Union[dict, None]:
    """Persist the latest connection test of a server, so that it survives restarts and is shared by every client"""
    if isinstance(connectionTest, str):
        connectionTest = {'error': connectionTest[:200] or 'Empty response'}
    if not isinstance(connectionTest, dict):
        return None
    status = {field: connectionTest[field] for field in SERVER_STATUS_FIELDS if field in connectionTest}
    status.setdefault('timestamp', int(time.time()))
    redisClient.set(f"{KEY_SERVER_STATUS}:{server_uuid}", json.dumps(status))
    return status


def getServerStatus(server_uuid: str) -> Union[None, dict]:
    statusText = redisClient.get(f"{KEY_SERVER_STATUS}:{server_uuid}")
    if statusText is None:
        return None
    return json.loads(statusText)


def saveServerSyncOrgs(server_uuid: str, orgs: list, now: Optional[int] = None) -> bool:
    """`{timestamp, orgs}`: see `metricCatalogue.syncOrgActivity`"""
    entry = {'timestamp': int(time.time()) if now is None else now, 'orgs': orgs}
    return redisClient.set(f"{KEY_SERVER_SYNC_ORGS}:{server_uuid}", json.dumps(entry))


def getServerSyncOrgs(server_uuid: str) -> Union[None, dict]:
    text = redisClient.get(f"{KEY_SERVER_SYNC_ORGS}:{server_uuid}")
    return json.loads(text) if text is not None else None


def manyJson(prefix: str, ids: list) -> list:
    """One `prefix:<id>` value per ID, decoded (None when missing), in one round trip"""
    if not ids:
        return []
    return [json.loads(text) if text is not None else None
            for text in redisClient.mget([f"{prefix}:{itemId}" for itemId in ids])]


def getServerInfos(server_uuids: list) -> list:
    return manyJson(KEY_SERVER_INFO, server_uuids)


def getServerStatuses(server_uuids: list) -> list:
    return manyJson(KEY_SERVER_STATUS, server_uuids)


def getServerSyncOrgsMany(server_uuids: list) -> list:
    return manyJson(KEY_SERVER_SYNC_ORGS, server_uuids)


# Strategic View (models/topology.py): a counter per owner, bumped by every change of their servers' data; the
# findings computed for a fleet at some value of it; a fleet's map as last served, at some value of it; what the
# owner's maps were last built from, at some value of it; the time of a fleet's last change and whether its notice is
# scheduled
KEY_TOPOLOGY_VERSION = 'topology-version'
KEY_TOPOLOGY_FINDINGS = 'topology-findings'
KEY_TOPOLOGY_MAP = 'topology-map'
KEY_TOPOLOGY_COMPUTING = 'topology-computing'
KEY_TOPOLOGY_INPUTS = 'topology-inputs'
KEY_TOPOLOGY_CHANGED = 'topology-changed'
KEY_TOPOLOGY_NOTICE = 'topology-notice'
TOPOLOGY_FINDINGS_TTL = 3600
TOPOLOGY_NOTICE_TTL = 60


def bumpTopologyVersion(user_id: int) -> int:
    return int(redisClient.incr(f"{KEY_TOPOLOGY_VERSION}:{user_id}"))


def getTopologyVersion(user_id: int) -> int:
    value = redisClient.get(f"{KEY_TOPOLOGY_VERSION}:{user_id}")
    return int(value) if value is not None else 0


def saveTopologyFindings(fleet_id: int, version: int, findings: dict) -> None:
    redisClient.set(f"{KEY_TOPOLOGY_FINDINGS}:{fleet_id}", json.dumps({'version': version, 'findings': findings}),
                    ex=TOPOLOGY_FINDINGS_TTL)


def getTopologyFindings(fleet_id: int, version: int) -> Optional[dict]:
    """The findings stored for the fleet, if computed at this version"""
    text = redisClient.get(f"{KEY_TOPOLOGY_FINDINGS}:{fleet_id}")
    entry = json.loads(text) if text is not None else None
    return entry['findings'] if isinstance(entry, dict) and entry.get('version') == version else None


def saveTopologyMap(fleet_id: int, version: int, topology: dict) -> None:
    """The fleet's map as last served, with the counter value it was built at"""
    key = f"{KEY_TOPOLOGY_MAP}:{fleet_id}"
    pipe = redisClient.pipeline()
    pipe.hset(key, mapping={'version': version, 'map': json.dumps(topology)})
    pipe.expire(key, TOPOLOGY_FINDINGS_TTL)
    pipe.execute()


def topologyMapVersion(fleet_id: int) -> Optional[int]:
    value = redisClient.hget(f"{KEY_TOPOLOGY_MAP}:{fleet_id}", 'version')
    return int(value) if value is not None else None


def getTopologyMap(fleet_id: int) -> Optional[tuple]:
    """`(version, map)` of the map kept for the fleet, or None"""
    version, text = redisClient.hmget(f"{KEY_TOPOLOGY_MAP}:{fleet_id}", ['version', 'map'])
    if version is None or text is None:
        return None
    return int(version), json.loads(text)


def markTopologyComputing(user_id: int) -> None:
    """A notice is computing the findings of this user's fleets (its own notice key is cleared first, so that a change
    meanwhile schedules the next one)"""
    redisClient.set(f"{KEY_TOPOLOGY_COMPUTING}:{user_id}", '1', ex=TOPOLOGY_NOTICE_TTL)


def clearTopologyComputing(user_id: int) -> None:
    redisClient.delete(f"{KEY_TOPOLOGY_COMPUTING}:{user_id}")


def topologyComputing(user_id: int) -> bool:
    return redisClient.exists(f"{KEY_TOPOLOGY_COMPUTING}:{user_id}") > 0


def topologyNoticePending(fleet_ids: list) -> bool:
    """Whether a change notice is scheduled for one of these fleets"""
    if not fleet_ids:
        return False
    return any(value is not None for value in redisClient.mget([f"{KEY_TOPOLOGY_NOTICE}:{fleetId}"
                                                                 for fleetId in fleet_ids]))


def saveTopologyInputs(user_id: int, version: int, inputs: dict, ttl: int) -> None:
    redisClient.set(f"{KEY_TOPOLOGY_INPUTS}:{user_id}", json.dumps(dict(inputs, version=version)), ex=ttl)


def getTopologyInputs(user_id: int, version: int) -> Optional[dict]:
    """What the user's maps were built from, if stored at this version"""
    text = redisClient.get(f"{KEY_TOPOLOGY_INPUTS}:{user_id}")
    entry = json.loads(text) if text is not None else None
    return entry if isinstance(entry, dict) and entry.get('version') == version else None


# What the latest findings of a fleet mean for its servers' health issues (`topology/healthView.py`). Kept without
# expiry: health issues read from it must not clear because a cache expired (they would lose their first-seen time
# and their acknowledgement). `topology-health-requested:<user>` stops a missing view being asked for again and again
KEY_TOPOLOGY_HEALTH = 'topology-health'
KEY_TOPOLOGY_HEALTH_REQUESTED = 'topology-health-requested'
TOPOLOGY_HEALTH_REQUEST_TTL = 300


def saveTopologyHealth(fleet_id: int, view: dict) -> None:
    redisClient.set(f"{KEY_TOPOLOGY_HEALTH}:{fleet_id}", json.dumps(view))


def getTopologyHealth(fleet_id: int) -> Optional[dict]:
    text = redisClient.get(f"{KEY_TOPOLOGY_HEALTH}:{fleet_id}")
    return json.loads(text) if text is not None else None


def getTopologyHealthMany(fleet_ids: list) -> list:
    return manyJson(KEY_TOPOLOGY_HEALTH, fleet_ids)


def deleteTopologyHealth(fleet_id: int) -> None:
    redisClient.delete(f"{KEY_TOPOLOGY_HEALTH}:{fleet_id}")


def requestTopologyHealth(user_id: int) -> bool:
    """True when the views of this user's fleets were not asked for recently (the caller asks for them)"""
    return bool(redisClient.set(f"{KEY_TOPOLOGY_HEALTH_REQUESTED}:{user_id}", '1', nx=True,
                                ex=TOPOLOGY_HEALTH_REQUEST_TTL))


def markTopologyChanged(fleet_id: int, now: float) -> bool:
    """Record a change of the fleet; True when no notice is scheduled yet (the caller schedules one)"""
    redisClient.set(f"{KEY_TOPOLOGY_CHANGED}:{fleet_id}", repr(float(now)))
    return bool(redisClient.set(f"{KEY_TOPOLOGY_NOTICE}:{fleet_id}", '1', nx=True, ex=TOPOLOGY_NOTICE_TTL))


def topologyChangedAt(fleet_id: int) -> Optional[float]:
    value = redisClient.get(f"{KEY_TOPOLOGY_CHANGED}:{fleet_id}")
    return float(value) if value is not None else None


def clearTopologyNotice(fleet_id: int) -> None:
    redisClient.delete(f"{KEY_TOPOLOGY_NOTICE}:{fleet_id}")


def deleteServerData(server_uuid: str, server_id: Union[int, None] = None) -> None:
    """Forget everything cached about a server: needed now that snapshots no longer expire"""
    keys = [f"{key}:{server_uuid}" for key in (
        KEY_SERVER_INFO, KEY_SERVER_INFO_LIGHT, KEY_SERVER_INFO_SLIM, KEY_SERVER_STATUS, KEY_SERVER_WATCHED,
        KEY_SERVER_ORGANISATIONS, KEY_SERVER_SHARING_GROUPS, KEY_SERVER_ORG_DIGEST, KEY_SERVER_SYNC_ORGS,
    )]
    if server_id is not None:
        keys.append(f"{KEY_HEALTH_FIRST_SEEN}:{server_id}")
        keys.append(f"{KEY_SYNC_ACTIVITY}:{server_id}")
        keys.append(f"{KEY_SERVER_BENCHMARKS}:{server_id}")
        keys.append(f"{KEY_QUERY_CAPABILITY}:{server_id}")
        keys.extend(f"{KEY_QUERY_DESCRIBE}:{server_id}:{table}" for table in mispql.TABLES)
    redisClient.delete(*keys)


def syncHealthFirstSeen(server_id: int, issue_ids: list, now: int) -> dict:
    """Keep `health-first-seen:<server_id>` ({issue id: timestamp}) in line with the server's current issues: new
    issues are stamped with `now`, cleared ones are dropped. Returns the timestamps of the current issues"""
    return syncHealthFirstSeenMany({server_id: issue_ids}, now)[server_id]


def syncHealthFirstSeenMany(issue_ids_by_server: dict, now: int) -> dict:
    """`syncHealthFirstSeen` for several servers in two round trips: server ID → its current issues' timestamps"""
    serverIds = list(issue_ids_by_server)
    if not serverIds:
        return {}
    reads = redisClient.pipeline(transaction=False)
    for server_id in serverIds:
        reads.hgetall(f"{KEY_HEALTH_FIRST_SEEN}:{server_id}")
    writes = redisClient.pipeline()
    found = {}
    for server_id, known in zip(serverIds, reads.execute()):
        key = f"{KEY_HEALTH_FIRST_SEEN}:{server_id}"
        current = set(issue_ids_by_server[server_id])
        cleared = [issue_id for issue_id in known if issue_id not in current]
        new = {issue_id: now for issue_id in current if issue_id not in known}
        if cleared:
            writes.hdel(key, *cleared)
        if new:
            writes.hset(key, mapping=new)
        firstSeen = {issue_id: int(ts) for issue_id, ts in known.items() if issue_id in current}
        firstSeen.update(new)
        found[server_id] = firstSeen
    writes.execute()
    return found


def getServerWatchedTimestamp(server_uuid: str) -> Union[int, None]:
    lastMonitoredTS = redisClient.get(f"{KEY_SERVER_WATCHED}:{server_uuid}")
    if lastMonitoredTS is not None:
        return int(lastMonitoredTS)
    return None

def getServerWatchedTimestamps(server_uuids: list) -> list:
    if not server_uuids:
        return []
    return [int(value) if value is not None else None
            for value in redisClient.mget([f"{KEY_SERVER_WATCHED}:{server_uuid}" for server_uuid in server_uuids])]

def setServerWatchedTimestamp(server_uuid: str) -> bool:
    now = int(time.time())
    return redisClient.set(f"{KEY_SERVER_WATCHED}:{server_uuid}", now)

def getFleetMonitoredTimestamp(fleet_id: int) -> Union[int, None]:
    lastMonitoredTS = redisClient.get(f"{KEY_FLEET_MONITORED}:{fleet_id}")
    if lastMonitoredTS is not None:
        return int(lastMonitoredTS)
    return None

def setFleetMonitoredTimestamp(fleet_id: int) -> Union[int, None]:
    now = int(time.time())
    success = redisClient.set(f"{KEY_FLEET_MONITORED}:{fleet_id}", now)
    if success:
        return now
    return None


def getFleetWatchedTimestamp(fleet_id: int) -> Union[int, None]:
    lastMonitoredTS = redisClient.get(f"{KEY_FLEET_WATCHED}:{fleet_id}")
    if lastMonitoredTS is not None:
        return int(lastMonitoredTS)
    return None

def setFleetWatchedTimestamp(fleet_id: int) -> Union[int, None]:
    now = int(time.time())
    success = redisClient.set(f"{KEY_FLEET_WATCHED}:{fleet_id}", now)
    if success:
        return now
    return None
