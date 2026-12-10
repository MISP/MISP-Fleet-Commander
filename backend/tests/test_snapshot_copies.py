"""The smaller copies stored beside each snapshot (`snapshotCopies`): what they keep, how they are stored, and that
health and the Strategic View's map read the same from the slim copy as from the whole snapshot."""

import copy
import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "snapshot_misp_3.0.0.json"
SNAPSHOT = json.loads(FIXTURE.read_text())
FLEET_ID = 900001


def withSettings(snapshot, settings):
    data = copy.deepcopy(snapshot)
    for entry in data["query_result"]["serverSettings"]["finalSettings"]:
        if entry["setting"] in settings:
            entry["value"] = settings[entry["setting"]]
    return data


def withSection(snapshot, name, value):
    data = copy.deepcopy(snapshot)
    data["query_result"][name] = value
    return data


def okStatus(version="3.0.0"):
    return {"version": version, "_latency": 0.2, "_status_code": 200, "timestamp": int(time.time())}


@pytest.fixture()
def fresh_uuid(app):
    from application import redisModel
    server_uuid = f"copies-{uuid.uuid4().hex}"
    yield server_uuid
    redisModel.deleteServerInfo(server_uuid)


# What a copy keeps

def test_the_slim_copy_cuts_the_diagnostics_and_keeps_every_other_section():
    from application.snapshotCopies import SLIM_SETTING_FIELDS, STATUS_SERVER_SETTINGS, slim
    slimmed = slim(SNAPSHOT)
    assert slimmed["slim"] is True
    assert slimmed["timestamp"] == SNAPSHOT["timestamp"]
    full, cut = SNAPSHOT["query_result"], slimmed["query_result"]
    assert set(cut) == set(full)
    for name in full:
        if name != "serverSettings":
            assert cut[name] == full[name]
    settings = cut["serverSettings"]
    assert set(settings) == {key for key in STATUS_SERVER_SETTINGS if key in full["serverSettings"]} | {
        "finalSettings", "dbSchemaDiagnostics"}
    assert len(settings["finalSettings"]) == len(full["serverSettings"]["finalSettings"])
    for kept, entry in zip(settings["finalSettings"], full["serverSettings"]["finalSettings"]):
        assert kept == {field: entry[field] for field in SLIM_SETTING_FIELDS if field in entry}
    assert len(json.dumps(slimmed)) < len(json.dumps(SNAPSHOT)) / 2
    # The snapshot it was made from is left as it was
    assert SNAPSHOT["query_result"]["serverSettings"]["finalSettings"][0].keys() > {"setting", "value"}


def test_the_slim_copy_keeps_the_state_of_database_updates_only():
    from application.snapshotCopies import slim
    schema = {"actual_db_version": "159", "expected_db_version": "159", "update_locked": True, "remaining_lock_time": 60,
              "update_fail_number_reached": False, "migrations_pending": 1, "migrations_pending_ids": ["m1"],
              "migrations_failed": 0, "migrations_failed_ids": [], "error": "", "migrations_applied": 10,
              "columnPerTable": {"users": ["id"]}, "indexes": {"users": {"id": True}}, "checked_table_column": ["x"],
              "diagnostic": {"galaxies": [{"column_name": "distribution"}]}, "dataSource": "Database/Mysql"}
    kept = slim(withSection(SNAPSHOT, "serverSettings", {"dbSchemaDiagnostics": schema}))
    assert kept["query_result"]["serverSettings"]["dbSchemaDiagnostics"] == {
        key: schema[key] for key in ("actual_db_version", "expected_db_version", "update_locked", "remaining_lock_time",
                                     "update_fail_number_reached", "migrations_pending", "migrations_pending_ids",
                                     "migrations_failed", "migrations_failed_ids", "error")}
    absent = slim(withSection(SNAPSHOT, "serverSettings", {"version": {"current": "v2.5.52"}}))
    assert "dbSchemaDiagnostics" not in absent["query_result"]["serverSettings"]


@pytest.mark.parametrize("answer", [{"error": "Timed out"}, {"_status_code": 500, "message": "Internal error",
                                                                "trace": ["x"]}])
def test_the_slim_copy_keeps_an_error_answer_as_it_is(answer):
    from application.snapshotCopies import slim
    assert slim(withSection(SNAPSHOT, "serverSettings", answer))["query_result"]["serverSettings"] == answer


@pytest.mark.parametrize("info", [None, "error text", {"timestamp": 1}, {"timestamp": 1, "query_result": "x"}])
def test_a_copy_of_something_that_is_not_a_snapshot_is_that_thing(info):
    from application.snapshotCopies import light, slim
    assert slim(info) == info
    assert light(info) == info


def test_the_light_copy_is_what_lists_send(app):
    from application.marshmallowSchemas import lightServerInfo
    from application.snapshotCopies import light
    lightened = light(SNAPSHOT)
    assert lightened is not None and lightServerInfo is light
    assert lightened["light"] is True
    assert set(lightened["query_result"]) == {"serverUser", "serverUsage", "connectedServers", "serverSettings"}
    assert [entry["setting"] for entry in lightened["query_result"]["serverSettings"]["finalSettings"]] == \
        [entry["setting"] for entry in SNAPSHOT["query_result"]["serverSettings"]["finalSettings"]
         if entry["setting"] in ("MISP.uuid", "MISP.background_jobs")]


# Storing them

def test_a_snapshot_is_stored_with_its_copies(fresh_uuid):
    from application import redisModel
    from application.snapshotCopies import light, slim
    assert redisModel.saveServerInfo(fresh_uuid, SNAPSHOT)
    assert redisModel.getServerInfo(fresh_uuid) == SNAPSHOT
    assert redisModel.getServerInfosLight([fresh_uuid]) == [light(SNAPSHOT)]
    assert redisModel.getServerInfosSlim([fresh_uuid]) == [slim(SNAPSHOT)]
    assert redisModel.getServerInfoSlim(fresh_uuid) == slim(SNAPSHOT)


def test_a_snapshot_stored_before_copies_existed_gets_them_when_read(fresh_uuid):
    from application import redisModel
    from application.snapshotCopies import slim
    redisModel.redisClient.set(f"{redisModel.KEY_SERVER_INFO}:{fresh_uuid}", json.dumps(SNAPSHOT))
    assert redisModel.getServerInfosSlim([fresh_uuid, "no-such-server"]) == [slim(SNAPSHOT), None]
    assert json.loads(redisModel.redisClient.get(f"{redisModel.KEY_SERVER_INFO_SLIM}:{fresh_uuid}")) == slim(SNAPSHOT)
    assert redisModel.redisClient.get(f"{redisModel.KEY_SERVER_INFO_SLIM}:no-such-server") is None


def test_a_refresh_landing_while_a_copy_is_made_is_not_overwritten(fresh_uuid, monkeypatch):
    from application import redisModel
    from application.snapshotCopies import light
    old = SNAPSHOT
    newer = dict(copy.deepcopy(SNAPSHOT), timestamp=SNAPSHOT["timestamp"] + 60)
    redisModel.redisClient.set(f"{redisModel.KEY_SERVER_INFO}:{fresh_uuid}", json.dumps(old))
    readSnapshots = redisModel.getServerInfos

    def refreshMeanwhile(uuids):
        snapshots = readSnapshots(uuids)
        redisModel.saveServerInfo(fresh_uuid, newer)
        return snapshots
    monkeypatch.setattr(redisModel, "getServerInfos", refreshMeanwhile)
    assert redisModel.getServerInfosLight([fresh_uuid]) == [light(old)]
    assert redisModel.getServerInfosLight([fresh_uuid]) == [light(newer)]


def test_forgetting_a_snapshot_forgets_its_copies(fresh_uuid):
    from application import redisModel
    redisModel.saveServerInfo(fresh_uuid, SNAPSHOT)
    redisModel.deleteServerInfo(fresh_uuid)
    assert redisModel.getServerInfo(fresh_uuid) is None
    assert redisModel.getServerInfosSlim([fresh_uuid]) == [None]
    assert redisModel.getServerInfosLight([fresh_uuid]) == [None]
    redisModel.saveServerInfo(fresh_uuid, SNAPSHOT)
    redisModel.deleteServerData(fresh_uuid)
    for prefix in (redisModel.KEY_SERVER_INFO, redisModel.KEY_SERVER_INFO_LIGHT, redisModel.KEY_SERVER_INFO_SLIM):
        assert redisModel.redisClient.get(f"{prefix}:{fresh_uuid}") is None


# Health and the map read the same from the slim copy

def baselineRules():
    def rule(id, type, key="", expected=True, comparator="eq"):
        return {"id": id, "type": type, "key": key, "expected": expected, "comparator": comparator,
                "severity": "warning", "label": "", "note": ""}
    return [
        rule(1, "setting", "MISP.live", False),
        rule(2, "setting", "MISP.correlation_limit", 30, "gte"),
        rule(3, "setting", "Session.timeout", 60, "lte"),
        rule(4, "setting", "Plugin.Not_reported", "x"),
        rule(5, "setting", "MISP.redis_password", "x"),
        rule(6, "version_min", "", "3.1.0"),
        rule(7, "taxonomy_enabled", "tlp", True),
        rule(8, "galaxy_enabled", "5165f976-6b17-4131-bcfc-652d1b11cc01", True),
    ]


def healthOf(snapshot, status, latest_release):
    from application.health.engine import Context, ServerState, evaluate_state
    server = SimpleNamespace(id=1, uuid="u", fleet_id=FLEET_ID, user_id=None, name="misp", url="https://misp.test")
    ctx = Context(now=int(time.time()), latest_release=latest_release)
    ctx.baseline_rules[FLEET_ID] = baselineRules()
    ctx.organisation_findings[FLEET_ID] = {"servers": {}, "compared": [], "findings": {}}
    return [issue.to_dict() for issue in evaluate_state(ServerState(server, snapshot, status), ctx)]


SNAPSHOTS = {
    "as fetched": SNAPSHOT,
    "settings that raise issues": withSettings(SNAPSHOT, {"MISP.background_jobs": False,
                                                          "MISP.correlation_limit": 10}),
    "diagnostics failed": withSection(SNAPSHOT, "serverSettings", {"error": "Timed out"}),
    "diagnostics answered 500": withSection(SNAPSHOT, "serverSettings", {"_status_code": 500, "message": "Oops"}),
    "sync links failed": withSection(SNAPSHOT, "connectedServers", {"error": "Forbidden"}),
    "no baseline content": withSection(SNAPSHOT, "baselineState", None),
}


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
@pytest.mark.parametrize("status, latest_release", [(okStatus(), "v3.0.1"), (okStatus("2.5.20"), None),
                                                    ({"error": "Connection refused"}, "v3.0.1")])
def test_health_reads_the_same_from_the_slim_copy(app, name, status, latest_release):
    from application.snapshotCopies import slim
    snapshot = SNAPSHOTS[name]
    full = healthOf(snapshot, status, latest_release)
    assert healthOf(slim(snapshot), status, latest_release) == full
    if name == "settings that raise issues" and "error" not in status:
        assert {issue["rule"] for issue in full} >= {"baseline_drift"}


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_the_map_reads_the_same_from_the_slim_copy(name):
    from application.snapshotCopies import slim
    from application.topology import findings as findingsModule
    from application.topology import graph as graphModule
    from application.topology import serialize

    def mapOf(snapshot):
        inputs = [graphModule.ServerInput(id=1, name="misp", url="https://misp.test", fleet_id=FLEET_ID,
                                          snapshot=graphModule.mapSlice(snapshot))]
        graph = graphModule.build(inputs, {FLEET_ID: "Fleet"}, FLEET_ID, "v3.0.1")
        return serialize.topologyDict(graph, findingsModule.findings(graph), 0)
    snapshot = SNAPSHOTS[name]
    built = mapOf(snapshot)
    assert mapOf(slim(snapshot)) == built
    if name == "as fetched":
        assert len(built["nodes"]) > 1
