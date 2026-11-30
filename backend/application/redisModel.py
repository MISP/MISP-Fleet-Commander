import json
import time
from typing import Optional, Union

import mispql

from application import redisClient

# Snapshots never expire: their freshness is judged by their `timestamp`
KEY_SERVER_INFO = 'server-info'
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
    infoText = json.dumps(info)
    return redisClient.set(f"{KEY_SERVER_INFO}:{server_uuid}", infoText)

def getServerInfo(server_uuid: str) -> Union[None, dict]:
    infoText = redisClient.get(f"{KEY_SERVER_INFO}:{server_uuid}")
    if infoText is None:
        return None
    else:
        return json.loads(infoText)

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


def deleteServerData(server_uuid: str, server_id: Union[int, None] = None) -> None:
    """Forget everything cached about a server: needed now that snapshots no longer expire"""
    keys = [f"{key}:{server_uuid}" for key in (
        KEY_SERVER_INFO, KEY_SERVER_STATUS, KEY_SERVER_WATCHED,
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
    key = f"{KEY_HEALTH_FIRST_SEEN}:{server_id}"
    known = redisClient.hgetall(key)
    current = set(issue_ids)
    cleared = [issue_id for issue_id in known if issue_id not in current]
    new = {issue_id: now for issue_id in current if issue_id not in known}
    pipeline = redisClient.pipeline()
    if cleared:
        pipeline.hdel(key, *cleared)
    if new:
        pipeline.hset(key, mapping=new)
    pipeline.execute()
    firstSeen = {issue_id: int(ts) for issue_id, ts in known.items() if issue_id in current}
    firstSeen.update(new)
    return firstSeen


def getServerWatchedTimestamp(server_uuid: str) -> Union[int, None]:
    lastMonitoredTS = redisClient.get(f"{KEY_SERVER_WATCHED}:{server_uuid}")
    if lastMonitoredTS is not None:
        return int(lastMonitoredTS)
    return None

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
