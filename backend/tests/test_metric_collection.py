"""Collecting usage metrics: requests, partial failures, login counting and backfill, samples and state, scheduling"""
import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "metrics_misp_3.0.0.json").read_text())
HOUR = 3600
WIDGETS = {"MispSystemResourceWidget": "system_widget", "MispAdminResourceWidget": "admin_widget",
           "APIActivityWidget": "api_activity_widget"}
GETS = {"/users/statistics": "statistics", "/users/registrations": "registrations",
        "/servers/serverSettings/diagnostics/light:1": "diagnostics", "/users/view/me": "own_account",
        "/roles/index": "roles"}


@pytest.fixture(autouse=True)
def _app(app):
    """The collector imports the models, which need the app (and its fake Redis) first"""


def created(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def logRow(logId, action, ts):
    return {"Log": {"id": str(logId), "action": action, "created": created(ts), "model": "User",
                    "title": "User (1): user@misp.test", "email": "user@misp.test", "ip": "192.0.2.1"}}


class FakeMisp:
    """Answers the metric requests from the MISP 3.0.0 fixture. `overrides` replaces an answer by source name
    (statistics, system_widget, …); `logs(created)` answers the log searches"""

    def __init__(self, overrides=None, logs=None):
        self.answers = copy.deepcopy(FIXTURE)
        self.answers.update(overrides or {})
        self.logs = logs or (lambda created: {"data": [], "_status_code": 200})
        self.calls = []

    def get(self, server, url, data={}, nocache=False, timeout=None, **kwargs):
        self.calls.append(("GET", url))
        return copy.deepcopy(self.answers[GETS[url]])

    def post(self, server, url, data={}, timeout=None, **kwargs):
        if url == "/admin/logs/index":
            assert data["model"] == "User" and data["action"] == ["login", "login_fail"] and data["limit"] == 5000
            self.calls.append(("LOGS", data["created"]))
            return self.logs(data["created"])
        self.calls.append(("POST", data["widget"]))
        return copy.deepcopy(self.answers[WIDGETS[data["widget"]]])

    def install(self, monkeypatch):
        import application.models.metrics as metrics
        monkeypatch.setattr(metrics, "mispGetRequest", self.get)
        monkeypatch.setattr(metrics, "mispPostRequest", self.post)
        return self


def target():
    from application.models.metrics import Target
    return Target(1, "misp", "https://misp.test", "k" * 40, False)


def backfilledState(cursor=None, read_at=None):
    from application.models.metrics import LoginState
    return LoginState(cursor=cursor, backfilled=True, read_at=read_at)


# --- Requests ---------------------------------------------------------------------------------------------------------

def test_every_source_is_read(monkeypatch):
    from application.models.metrics import fetchServerMetrics
    misp = FakeMisp().install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
    assert result["errors"] == []
    values = result["values"]
    assert values["events"] == 4291 and values["pending_registrations"] == 1 and values["queue_default"] == 0
    assert values["load_5"] == 4.869140625 and values["db_size_bytes"] == int(round(8893.8 * 1024 ** 2))
    assert values["api_requests_24h"] == 1998
    # Two admins' keys, six keys MISP does not know
    assert (values["api_requests_users_24h"], values["api_requests_sync_24h"], values["api_requests_unknown_24h"]) \
        == (1777, 0, 221)
    assert values["redis_memory_bytes"] == 42894624  # From the diagnostics, exact, rather than the widget's MB
    assert result["logins"]["counts"] == {"logins": 0, "failed_logins": 0}
    # Fleet Commander's own account once the server answered, the roles for the API activity, the logs last
    assert misp.calls[:-1] == [("GET", "/users/statistics"), ("GET", "/users/view/me"),
                               ("GET", "/users/registrations"), ("GET", "/servers/serverSettings/diagnostics/light:1"),
                               ("POST", "MispSystemResourceWidget"), ("POST", "MispAdminResourceWidget"),
                               ("POST", "APIActivityWidget"), ("GET", "/roles/index")]
    assert misp.calls[-1][0] == "LOGS"


def ownActivity(answers, badge=1500):
    """The fixture's API activity, plus Fleet Commander's own key (its account is `admin@misp.test`, user 16)"""
    widget = copy.deepcopy(answers["api_activity_widget"])
    widget["data"][0]["value"] = f"9 keys · {1998 + badge} requests · 6 unknown"
    widget["data"].insert(1, {"type": "user", "name": "admin@misp.test", "meta": "key kkkk · ORGNAME · admin",
                              "badge": badge, "drilldown": "/auth_keys/view/9"})
    return widget


def test_fleet_commanders_own_requests_are_left_out(monkeypatch):
    from application.models.metrics import fetchServerMetrics
    FakeMisp({"api_activity_widget": ownActivity(FIXTURE)}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
    assert result["errors"] == [] and result["values"]["api_requests_24h"] == 1998


def test_without_its_own_account_the_api_requests_are_not_stored(monkeypatch):
    """A figure counting Fleet Commander's requests this once would be a spike: none rather than a wrong one. The
    other sources and the logins are read as usual"""
    from application.models.metrics import fetchServerMetrics
    now = int(time.time())
    for answer, why in (({"error": "Request timed out"}, "Request timed out"),
                        ({"name": "Forbidden", "_status_code": 403}, "HTTP 403: Forbidden"),
                        ({"_status_code": 200}, "No user in the answer")):
        misp = FakeMisp({"own_account": answer, "api_activity_widget": ownActivity(FIXTURE)},
                        logs=lambda created: {"data": [logRow(5, "login", now - 60)]}).install(monkeypatch)
        result = fetchServerMetrics(target(), backfilledState(read_at=now - 600), 600, now)
        assert "api_requests_24h" not in result["values"] and result["values"]["events"] == 4291
        assert result["errors"] == ["API activity widget: Fleet Commander's own requests could not be told apart, "
                                    f"its account could not be read ({why})"]
        assert result["logins"]["counts"] == {"logins": 1, "failed_logins": 0}
        assert misp.calls.count(("GET", "/users/view/me")) == 1


def test_api_requests_by_who_made_them(monkeypatch):
    """Sync users' keys (a role allowed to sync, not admin), unknown keys, everyone else. Fleet Commander's own key
    is in none of them"""
    from application.models.metrics import fetchServerMetrics
    widget = ownActivity(FIXTURE)
    widget["data"][0]["value"] = "10 keys · 3798 requests · 6 unknown"
    widget["data"].append({"type": "user", "name": "sync@partner.test", "meta": "key ef01 · PARTNER · Sync user",
                           "badge": 300, "drilldown": "/auth_keys/view/10"})
    FakeMisp({"api_activity_widget": widget}).install(monkeypatch)
    values = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)["values"]
    assert values["api_requests_24h"] == 2298
    assert (values["api_requests_users_24h"], values["api_requests_sync_24h"], values["api_requests_unknown_24h"]) \
        == (1777, 300, 221)


def test_sync_requests_per_organisation(monkeypatch):
    """For the Strategic View: the sync users' requests summed per organisation, never a key or an email. Older
    MISPs name the organisation only in `meta`"""
    from application import redisModel
    from application.models.metrics import collect, fetchServerMetrics
    widget = ownActivity(FIXTURE)
    partner = {"id": 5, "name": "PARTNER", "uuid": "55555555-5555-4555-8555-555555555555"}
    widget["data"] += [
        {"type": "user", "name": "sync@partner.test", "meta": "key ef01 · PARTNER · Sync user", "badge": 300,
         "drilldown": "/auth_keys/view/10", "org": partner},
        {"type": "user", "name": "sync2@partner.test", "meta": "key ef02 · PARTNER · Sync user", "badge": 50,
         "drilldown": "/auth_keys/view/11", "org": partner},
        {"type": "user", "name": "sync@old.test", "meta": "key ef03 · OLD ORG · Sync user", "badge": 400,
         "drilldown": "/auth_keys/view/12"},
    ]
    FakeMisp({"api_activity_widget": widget}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
    assert result["sync_orgs"] == [
        {"uuid": None, "name": "OLD ORG", "requests_24h": 400, "keys": 1},
        {"uuid": partner["uuid"], "name": "PARTNER", "requests_24h": 350, "keys": 2}]
    assert "sync@partner.test" not in json.dumps(result["sync_orgs"]) and "ef01" not in json.dumps(result["sync_orgs"])

    class Server:
        id, uuid, fleet_id, name, url, authkey, skip_ssl = 999, "sync-orgs-test", None, "misp", "https://misp.test", \
            "k" * 40, False
    monkeypatch.setattr("application.models.metrics.storeCollection", lambda server_id, result: object())
    collect([Server()], 600, 1)
    assert redisModel.getServerSyncOrgs("sync-orgs-test")["orgs"] == result["sync_orgs"]
    redisModel.deleteServerData("sync-orgs-test")


def test_roles_are_read_only_when_a_key_needs_them(monkeypatch):
    """Only unknown keys and Fleet Commander's own: nothing to sort by role"""
    from application.models.metrics import fetchServerMetrics
    unknownOnly = {"data": [{"type": "header", "value": "2 keys · 60 requests · 1 unknown"},
                            {"type": "user", "name": "admin@misp.test", "meta": "key kkkk · ORGNAME · admin",
                             "badge": 50, "drilldown": "/auth_keys/view/9"},
                            {"type": "user", "glyph": "warn", "name": "zzzzzzzz", "meta": "Unknown key", "badge": 10}],
                   "_status_code": 200}
    misp = FakeMisp({"api_activity_widget": unknownOnly}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
    assert ("GET", "/roles/index") not in misp.calls and result["errors"] == []
    values = result["values"]
    assert (values["api_requests_24h"], values["api_requests_users_24h"], values["api_requests_sync_24h"],
            values["api_requests_unknown_24h"]) == (10, 0, 0, 10)


def test_without_the_roles_the_api_requests_are_not_split(monkeypatch):
    """The total is kept; users would otherwise count the sync users"""
    from application.models.metrics import fetchServerMetrics
    for answer, why in (({"name": "Forbidden", "_status_code": 403}, "HTTP 403: Forbidden"),
                        ({"_status_code": 200}, "Unexpected answer"), ([], "No role in the answer")):
        FakeMisp({"roles": answer}).install(monkeypatch)
        result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
        values = result["values"]
        assert values["api_requests_24h"] == 1998 and "api_requests_users_24h" not in values
        assert "api_requests_sync_24h" not in values and "api_requests_unknown_24h" not in values
        assert result["errors"] == ["API activity widget: sync requests could not be told apart, the roles could not "
                                    f"be read ({why})"]


def test_the_own_account_is_read_once_the_server_answers(monkeypatch):
    """Statistics refused but the server answers: the account is read after the next source"""
    from application.models.metrics import fetchServerMetrics
    misp = FakeMisp({"statistics": {"name": "Forbidden", "_status_code": 403},
                     "api_activity_widget": ownActivity(FIXTURE)}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(read_at=int(time.time()) - 600), 600)
    assert misp.calls[:3] == [("GET", "/users/statistics"), ("GET", "/users/registrations"),
                              ("GET", "/users/view/me")]
    assert result["values"]["api_requests_24h"] == 1998


def test_a_failing_source_leaves_its_keys_out(monkeypatch):
    from application.models.metrics import fetchServerMetrics
    FakeMisp({"system_widget": {"error": "Request timed out"},
              "registrations": {"name": "Not Found", "message": "Not Found", "_status_code": 404},
              "api_activity_widget": {"data": [{"title": "x", "html": "garbage"}], "_status_code": 200}}
             ).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(), 600)
    assert "load_1" not in result["values"] and "pending_registrations" not in result["values"]
    assert "api_requests_24h" not in result["values"]
    assert result["values"]["events"] == 4291 and result["values"]["db_size_bytes"] > 0
    assert result["errors"] == ["Registrations: HTTP 404: Not Found", "System widget: Request timed out",
                                "API activity widget: No request count in the API activity widget"]


def test_an_unreachable_server_is_asked_once(monkeypatch):
    from application.models.metrics import fetchServerMetrics
    misp = FakeMisp({"statistics": {"error": "Server unreachable"}}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(), 600)
    assert misp.calls == [("GET", "/users/statistics")]
    assert result == {"values": {}, "errors": ["Statistics: Server unreachable"], "logins": None}


def test_a_server_refusing_the_key_is_not_asked_its_logs(monkeypatch):
    from application.models.metrics import fetchServerMetrics
    refused = {"error": "Authentication error", "_status_code": 403}
    misp = FakeMisp({name: refused for name in ("statistics", "registrations", "diagnostics", "system_widget",
                                                "admin_widget", "api_activity_widget")}).install(monkeypatch)
    result = fetchServerMetrics(target(), backfilledState(), 600)
    assert result["values"] == {} and result["logins"] is None and len(result["errors"]) == 6
    assert not any(call[0] == "LOGS" for call in misp.calls)


# --- Logins -----------------------------------------------------------------------------------------------------------

def test_logins_above_the_cursor_are_counted(monkeypatch):
    from application.models.metrics import readLogins
    now = int(time.time())
    misp = FakeMisp(logs=lambda created: {"data": [logRow(99, "login", now - 60), logRow(101, "login", now - 50),
                                                   logRow(102, "login_fail", now - 40),
                                                   logRow(103, "login", now - 30)]}).install(monkeypatch)
    result = readLogins(target(), backfilledState(cursor=100, read_at=now - 600), 600, now)
    assert isinstance(result.pop("read_ms"), int)
    assert result == {"counts": {"logins": 2, "failed_logins": 1}, "cursor": 103, "error": None}
    assert misp.calls == [("LOGS", "20m")]  # 10 minutes since the last read, plus the margin


def test_logins_of_fleet_commanders_own_account_are_not_counted(monkeypatch):
    """Someone signing in with the service account: not usage. Failed attempts on it still count, in the backfill
    too"""
    from application.models.metricCatalogue import OwnAccount
    from application.models.metrics import LoginState, readLogins
    now = int(time.time())
    own = OwnAccount(16, "admin@misp.test", "kkkkkkkk")

    def ownRow(logId, action, ts):
        row = logRow(logId, action, ts)
        row["Log"].update({"user_id": "16", "email": "admin@misp.test", "title": "User (16): admin@misp.test"})
        return row
    entries = [logRow(101, "login", now - 50), ownRow(102, "login", now - 40), ownRow(103, "login_fail", now - 30),
               ownRow(104, "login", now - 20)]
    FakeMisp(logs=lambda created: {"data": entries}).install(monkeypatch)
    result = readLogins(target(), backfilledState(cursor=100, read_at=now - 600), 600, now, own)
    assert result["counts"] == {"logins": 1, "failed_logins": 1} and result["cursor"] == 103
    backfill = readLogins(target(), LoginState(), 600, now, own)
    assert backfill["counts"] == {"logins": 1, "failed_logins": 1}
    # Without its account, every login counts
    assert readLogins(target(), backfilledState(cursor=100, read_at=now - 600), 600, now)["counts"] == \
        {"logins": 3, "failed_logins": 1}


def test_login_window(monkeypatch):
    from application.models.metrics import loginWindowMinutes
    now = 1_000_000
    assert loginWindowMinutes(backfilledState(read_at=now - 600), 600, now) == 20
    assert loginWindowMinutes(backfilledState(read_at=now - 601), 600, now) == 21
    assert loginWindowMinutes(backfilledState(), 300, now) == 15  # Never read: the interval
    assert loginWindowMinutes(backfilledState(read_at=now - 7 * 86400), 600, now) == 1440


def test_without_a_cursor_every_entry_counts(monkeypatch):
    from application.models.metrics import readLogins
    now = int(time.time())
    FakeMisp(logs=lambda created: {"data": [logRow(5, "login", now - 60)]}).install(monkeypatch)
    result = readLogins(target(), backfilledState(), 600, now)
    assert result["counts"] == {"logins": 1, "failed_logins": 0} and result["cursor"] == 5


def test_a_full_log_page_is_a_floor(monkeypatch):
    from application.models.metrics import readLogins
    now = int(time.time())
    FakeMisp(logs=lambda created: {"data": [logRow(i, "login", now) for i in range(1, 5001)]}).install(monkeypatch)
    result = readLogins(target(), backfilledState(cursor=0, read_at=now - 600), 600, now)
    assert result["counts"]["logins"] == 5000 and "some were not counted" in result["error"]


def test_unreadable_logs(monkeypatch):
    from application.models.metrics import readLogins
    FakeMisp(logs=lambda created: {"error": "Insufficent permission", "_status_code": 405}).install(monkeypatch)
    result = readLogins(target(), backfilledState(cursor=7), 600, int(time.time()))
    assert isinstance(result.pop("read_ms"), int)  # A failed read is timed too
    assert result == {"counts": None, "error": "Logins: MISP refused to list its logs: the API key needs admin rights"}
    FakeMisp(logs=lambda created: {"name": "Oops", "_status_code": 200}).install(monkeypatch)
    assert readLogins(target(), backfilledState(cursor=7), 600, int(time.time()))["counts"] is None


def test_backfill_steps_down_and_buckets_by_hour(monkeypatch):
    """90 days hit the 5000-entry limit: 30 days are read. Ended hours become hour counts, zero included, the current
    hour goes into the first sample"""
    from application.models.metrics import LoginState, readLogins
    now = int(time.time())
    hourStart = now - now % HOUR
    recent = [logRow(10, "login", hourStart - 2 * HOUR + 5), logRow(11, "login", hourStart - 2 * HOUR + 50),
              logRow(12, "login_fail", hourStart - HOUR + 1), logRow(13, "login", hourStart),
              logRow(14, "login_fail", hourStart + 4 * HOUR)]  # MISP ahead of UTC: counted now
    answers = {"90d": {"data": [logRow(i, "login", now) for i in range(5000)]}, "30d": {"data": recent}}
    misp = FakeMisp(logs=lambda created: answers[created]).install(monkeypatch)
    result = readLogins(target(), LoginState(), 600, now)
    assert misp.calls == [("LOGS", "90d"), ("LOGS", "30d")]
    assert {bucket: counts for bucket, counts in result["hours"].items() if any(counts.values())} == {
        hourStart - 2 * HOUR: {"logins": 2, "failed_logins": 0},
        hourStart - HOUR: {"logins": 0, "failed_logins": 1},
    }
    # Every hour of the 30 days read in full has its row: no login there is known, not missing
    assert len(result["hours"]) == 30 * 24 - 1
    assert result["hours"][hourStart - 3 * HOUR] == {"logins": 0, "failed_logins": 0}
    assert min(result["hours"]) > now - 30 * 24 * HOUR and max(result["hours"]) == hourStart - HOUR
    assert result["counts"] == {"logins": 1, "failed_logins": 1}
    assert result["cursor"] == 14 and result["backfilled"] and result["error"] is None


def test_backfill_with_too_many_entries_keeps_the_last_week(monkeypatch):
    from application.models.metrics import LoginState, readLogins
    now = int(time.time())
    misp = FakeMisp(logs=lambda created: {"data": [logRow(i, "login", now - 2 * HOUR) for i in range(5000)]}
                    ).install(monkeypatch)
    result = readLogins(target(), LoginState(), 600, now)
    assert [call[1] for call in misp.calls] == ["90d", "30d", "14d", "7d"]
    assert sum(hour["logins"] for hour in result["hours"].values()) == 5000
    assert "past 7 days" in result["error"]


def test_a_failed_backfill_is_not_retried(monkeypatch):
    from application.models.metrics import LoginState, readLogins
    FakeMisp(logs=lambda created: {"error": "Request timed out"}).install(monkeypatch)
    result = readLogins(target(), LoginState(), 600, int(time.time()))
    assert result == {"counts": None, "backfilled": True, "error": "Logins: Request timed out"}


# --- Storage ----------------------------------------------------------------------------------------------------------

@pytest.fixture()
def fleets(db, make_user):
    """A monitored fleet with two servers (one without API key) and an unmonitored one, of two users"""
    from application.DBModels import Fleet, Server
    alice, bob = make_user("metrics-alice@test.local"), make_user("metrics-bob@test.local")
    created = {}
    for name, user, monitored in (("monitored", alice, True), ("unmonitored", alice, False), ("bob", bob, True)):
        fleet = Fleet(name=f"metrics-{name}", description="", user_id=user.id, timestamp=1, is_monitored=monitored)
        db.session.add(fleet)
        db.session.commit()
        created[name] = fleet
    servers = {}
    for name, fleet, authkey in (("m1", "monitored", "a" * 40), ("m-nokey", "monitored", None),
                                 ("u1", "unmonitored", "b" * 40), ("b1", "bob", "c" * 40)):
        server = Server(name=f"metrics-{name}", url=f"https://{name}.test", authkey=authkey,
                        fleet_id=created[fleet].id, user_id=created[fleet].user_id)
        db.session.add(server)
        db.session.commit()
        servers[name] = server
    yield created, servers
    for server in servers.values():
        if server in db.session:
            db.session.delete(server)
    for fleet in created.values():
        db.session.delete(fleet)
    db.session.commit()


def samples(server_id, tier=None):
    from application.DBModels import MetricSample
    query = MetricSample.query.filter_by(server_id=server_id)
    if tier is not None:
        query = query.filter_by(tier=tier)
    return query.order_by(MetricSample.ts).all()


def test_first_collection_stores_the_sample_and_the_backfill(fleets):
    from application.models.metrics import storeCollection
    server = fleets[1]["m1"]
    now = int(time.time())
    hourStart = now - now % HOUR
    result = {"values": {"events": 10, "load_1": 0.5}, "errors": [],
              "logins": {"counts": {"logins": 1, "failed_logins": 0}, "cursor": 40, "backfilled": True, "error": None,
                         "hours": {hourStart - HOUR: {"logins": 3, "failed_logins": 2}}}}
    state = storeCollection(server.id, result, now)
    raw, = samples(server.id, "raw")
    assert (raw.ts, raw.values, raw.samples) == (now, {"events": 10, "load_1": 0.5, "logins": 1, "failed_logins": 0}, 1)
    hour, = samples(server.id, "hour")
    assert (hour.ts, hour.values, hour.samples) == (hourStart - HOUR, {"logins": 3, "failed_logins": 2}, 0)
    assert (state.login_cursor, state.logins_backfilled, state.logins_read_at) == (40, True, now)
    assert (state.logins_total, state.failed_logins_total) == (4, 2)
    assert (state.last_attempt, state.last_success, state.last_error) == (now, now, None)

    # Hours that already have a row are merged into, the others are added
    storeCollection(server.id, {"values": {"events": 11}, "errors": [], "logins": {
        "counts": {"logins": 0, "failed_logins": 0}, "cursor": 41, "error": None,
        "hours": {hourStart - HOUR: {"logins": 4, "failed_logins": 2},
                  hourStart - 2 * HOUR: {"logins": 0, "failed_logins": 0}}}}, now + 1)
    assert [(row.ts, row.values) for row in samples(server.id, "hour")] == [
        (hourStart - 2 * HOUR, {"logins": 0, "failed_logins": 0}),
        (hourStart - HOUR, {"logins": 4, "failed_logins": 2}),
    ]


def test_failures_are_recorded(fleets):
    from application.models.metrics import storeCollection
    server = fleets[1]["m1"]
    now = int(time.time())
    storeCollection(server.id, {"values": {"events": 1}, "errors": [], "logins": {"counts": {"logins": 0, "failed_logins": 0}, "cursor": 3, "error": None}}, now - 600)
    state = storeCollection(server.id, {"values": {}, "errors": ["Statistics: Server unreachable"], "logins": None}, now)
    assert len(samples(server.id)) == 1
    assert (state.last_attempt, state.last_success) == (now, now - 600)
    assert state.last_error == "Statistics: Server unreachable" and state.login_cursor == 3
    # Partly failed: the sample is stored and the failures are kept
    state = storeCollection(server.id, {"values": {"events": 2}, "errors": ["System widget: Request timed out"],
                                        "logins": {"counts": None, "error": "Logins: Request timed out"}}, now + 600)
    assert state.last_success == now + 600 and state.login_cursor == 3 and state.logins_read_at == now - 600
    assert state.last_error == "System widget: Request timed out; Logins: Request timed out"
    assert samples(server.id)[-1].values == {"events": 2}  # Logins not read: missing, not 0


def test_due_servers(fleets):
    from application.models import metrics
    from application.models.fleets import indexMonitored
    created, servers = fleets
    candidates = metrics.monitoredServers(indexMonitored())
    ours = {servers["m1"].id, servers["b1"].id}
    assert ours <= {server.id for server in candidates}
    assert servers["m-nokey"].id not in {server.id for server in candidates}
    assert servers["u1"].id not in {server.id for server in candidates}
    now = int(time.time())
    metrics.storeCollection(servers["m1"].id, {"values": {"events": 1}, "errors": [], "logins": None}, now - 120)
    due = {server.id for server in metrics.serversDueForCollection(candidates, 600, now)}
    assert servers["b1"].id in due and servers["m1"].id not in due
    due = {server.id for server in metrics.serversDueForCollection(candidates, 600, now + 460)}
    assert servers["m1"].id in due  # 30 s of slack


def test_deleting_a_server_deletes_its_metrics(db, fleets):
    from application.DBModels import MetricState
    from application.models.metrics import storeCollection
    server = fleets[1]["m1"]
    storeCollection(server.id, {"values": {"events": 1}, "errors": [], "logins": None})
    serverId = server.id
    db.session.delete(server)
    db.session.commit()
    assert samples(serverId) == [] and db.session.get(MetricState, serverId) is None


# --- Task -------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def emitted(monkeypatch):
    import application.workers.tasks as tasks
    events = []
    monkeypatch.setattr(tasks.socketioEmitter.socketio, "emit",
                        lambda event, data=None, **kw: events.append((event, data, kw.get("to"))))
    return events


@pytest.fixture()
def monitoring(monkeypatch):
    import application.models.metrics as metrics
    config = {"enabled": True, "interval": 600, "max_concurrency": 2}
    monkeypatch.setattr(metrics, "monitoringSettings", lambda: dict(config))
    return config


def test_the_task_collects_due_servers_of_monitored_fleets(monkeypatch, fleets, emitted, monitoring):
    import application.workers.tasks as tasks
    from application import redisModel
    created, servers = fleets
    FakeMisp().install(monkeypatch)
    tasks.collectMetrics.call_local()
    for name in ("m1", "b1"):
        raw, = samples(servers[name].id, "raw")
        assert raw.values["events"] == 4291 and raw.values["logins"] == 0
    assert samples(servers["u1"].id) == [] and samples(servers["m-nokey"].id) == []
    updates = {data["fleet_id"]: (data, room) for event, data, room in emitted if event == "FLEET_UPDATE_TIMESTAMPS"}
    data, room = updates[created["monitored"].id]
    assert room == f"user:{created['monitored'].user_id}"
    assert data["monitored_timestamp"] == redisModel.getFleetMonitoredTimestamp(created["monitored"].id)
    assert updates[created["bob"].id][1] == f"user:{created['bob'].user_id}"
    assert created["unmonitored"].id not in updates

    # Not due again right away
    tasks.collectMetrics.call_local()
    assert len(samples(servers["m1"].id, "raw")) == 1


def test_a_server_failing_does_not_stop_the_others(monkeypatch, fleets, monitoring):
    import application.models.metrics as metrics
    import application.workers.tasks as tasks
    servers = fleets[1]
    FakeMisp().install(monkeypatch)
    original = metrics.fetchServerMetrics
    brokenId = servers["m1"].id  # Threads have no app context: models cannot be read there

    def broken(target, logins, interval):
        if target.id == brokenId:
            raise RuntimeError("parser bug")
        return original(target, logins, interval)
    monkeypatch.setattr(metrics, "fetchServerMetrics", broken)
    tasks.collectMetrics.call_local()
    from application.DBModels import MetricState, db
    assert db.session.get(MetricState, servers["m1"].id).last_error == "Collection failed: parser bug"
    assert len(samples(servers["b1"].id, "raw")) == 1


def test_the_task_does_nothing_when_monitoring_is_off(monkeypatch, fleets, monitoring):
    import application.workers.tasks as tasks
    misp = FakeMisp().install(monkeypatch)
    monitoring["enabled"] = False
    assert tasks.collectMetrics.call_local() is None
    assert misp.calls == []


def test_each_run_is_noted_even_while_the_previous_one_goes_on(monkeypatch, fleets, monitoring):
    import application.models.metrics as metrics
    import application.workers.tasks as tasks
    from application import redisModel
    misp = FakeMisp().install(monkeypatch)
    redisModel.redisClient.delete(metrics.COLLECTOR_RUN_KEY)
    redisModel.redisClient.set("metrics-collect-lock", "an earlier run")
    try:
        before = int(time.time())
        assert tasks.collectMetrics.call_local() is None
        assert misp.calls == []
        assert before <= int(redisModel.redisClient.get(metrics.COLLECTOR_RUN_KEY)) <= int(time.time())
    finally:
        redisModel.redisClient.delete("metrics-collect-lock")
    # Monitoring off: still noted (nothing is stalled, the tab says monitoring is off)
    redisModel.redisClient.delete(metrics.COLLECTOR_RUN_KEY)
    monitoring["enabled"] = False
    tasks.collectMetrics.call_local()
    assert redisModel.redisClient.get(metrics.COLLECTOR_RUN_KEY) is not None


def test_the_collector_is_stalled_once_it_has_not_run_for_five_minutes(monkeypatch):
    import application.models.metrics as metrics
    from application import redisModel
    now = 1_800_000_000
    redisModel.redisClient.delete(metrics.COLLECTOR_RUN_KEY)
    # Never seen: counted from when this process started
    monkeypatch.setattr(metrics, "PROCESS_STARTED", now - 300)
    assert metrics.collectorState(now) == {"last_run": None, "stalled": False}
    monkeypatch.setattr(metrics, "PROCESS_STARTED", now - 301)
    assert metrics.collectorState(now) == {"last_run": None, "stalled": True}
    metrics.noteCollectorRun(now - 60)
    assert metrics.collectorState(now) == {"last_run": now - 60, "stalled": False}
    metrics.noteCollectorRun(now - 400)
    assert metrics.collectorState(now) == {"last_run": now - 400, "stalled": True}
    redisModel.redisClient.delete(metrics.COLLECTOR_RUN_KEY)

    class Down:
        def get(self, key):
            raise ConnectionError("Redis is down")

        def set(self, key, value):
            raise ConnectionError("Redis is down")
    monkeypatch.setattr(redisModel, "redisClient", Down())
    metrics.noteCollectorRun(now)  # Does not raise: the collection goes on
    assert metrics.collectorState(now) == {"last_run": None, "stalled": False}


def test_monitoring_settings(monkeypatch):
    import application.models.metrics as metrics
    import application.models.setting as settingModel
    assert settingModel.get("monitoring_enabled")["disabled"] is False
    assert settingModel.get("monitoring_enabled")["error"] is False
    assert settingModel.validate("monitoring_interval", 30) == 30
    for value in (0, 1441):
        with pytest.raises(settingModel.SettingError):
            settingModel.validate("monitoring_interval", value)
    values = {"monitoring_enabled": True, "monitoring_interval": 15, "health_max_concurrency": 4}
    monkeypatch.setattr(settingModel, "getRefreshValue", lambda name: values[name])
    monkeypatch.setattr(settingModel, "getValue", lambda name: values[name])
    assert metrics.monitoringSettings() == {"enabled": True, "interval": 900, "max_concurrency": 4}


# --- Migration --------------------------------------------------------------------------------------------------------

def test_migration_creates_and_drops_the_metric_tables(flask_cli):
    listTables = ("import sqlite3, os; c = sqlite3.connect(os.environ['SQLALCHEMY_DATABASE_URI']);"
                  "print([r[0] for r in c.execute(\"select name from sqlite_master where type='table'\")])")
    flask_cli.upgrade()
    tables = flask_cli.python(listTables).stdout
    assert "metric_samples" in tables and "metric_states" in tables
    downgraded = flask_cli.run("db", "downgrade", "b81c4f2e9a07")
    assert downgraded.returncode == 0, downgraded.stderr
    tables = flask_cli.python(listTables).stdout
    assert "metric_samples" not in tables and "metric_states" not in tables


# --- Login read cadence -----------------------------------------------------------------------------------------------

def test_slow_and_fast_again():
    """2 s or more is slow, under 1 s fast again; in between the server keeps the state it had"""
    from application.models.metrics import slowAfter
    assert slowAfter(False, 2000) and slowAfter(True, 4600)
    assert not slowAfter(True, 999) and not slowAfter(False, 380)
    assert slowAfter(True, 1500) and not slowAfter(False, 1500)


def test_a_slow_log_is_read_every_15_minutes(monkeypatch):
    from application.models.metrics import LoginState, readLogins
    now = int(time.time())
    misp = FakeMisp(logs=lambda created: {"data": [logRow(101, "login", now - 30)]}).install(monkeypatch)

    def slowState(tried_ago):
        return LoginState(cursor=100, backfilled=True, read_at=now - tried_ago, slow=True, tried_at=now - tried_ago)
    assert readLogins(target(), slowState(5 * 60), 60, now) == {"counts": None, "read_ms": None, "error": None}
    assert readLogins(target(), slowState(14 * 60), 60, now)["counts"] is None
    assert misp.calls == []
    # Half a collection interval early is on time: collections don't start on the second
    result = readLogins(target(), slowState(15 * 60 - 30), 60, now)
    assert result["counts"] == {"logins": 1, "failed_logins": 0} and result["cursor"] == 101
    assert misp.calls == [("LOGS", "25m")]  # Covers the time since the previous read
    # Fast servers are read every collection, as are servers never timed
    misp.calls.clear()
    fast = LoginState(cursor=100, backfilled=True, read_at=now - 60, slow=False, tried_at=now - 60)
    readLogins(target(), fast, 60, now)
    readLogins(target(), LoginState(cursor=100, backfilled=True, read_at=now - 60, slow=True), 60, now)
    assert len(misp.calls) == 2


def test_the_regular_read_is_timed(monkeypatch):
    import application.models.metrics as metrics
    from application.models.metrics import LoginState, readLogins
    now = int(time.time())
    FakeMisp().install(monkeypatch)
    clock = iter([10.0, 14.6])
    monkeypatch.setattr(metrics.time, "perf_counter", lambda: next(clock))
    assert readLogins(target(), backfilledState(cursor=1, read_at=now - 60), 60, now)["read_ms"] == 4600
    # The first read (90 days) is not: it is bigger by design
    assert "read_ms" not in readLogins(target(), LoginState(), 60, now)


def test_the_read_time_sets_the_cadence(fleets):
    from application.models.metrics import LoginState, storeCollection
    server = fleets[1]["m1"]
    now = int(time.time())
    zero = {"logins": 0, "failed_logins": 0}

    def store(at, read_ms, counts=None):
        logins = {"counts": counts, "cursor": None, "read_ms": read_ms,
                  "error": None if counts else "Logins: Request timed out"}
        return storeCollection(server.id, {"values": {"events": 1}, "errors": [], "logins": logins}, at)
    state = store(now, 4600, zero)
    assert (state.logins_read_ms, state.logins_tried_at, state.logins_slow, state.logins_read_at) == \
        (4600, now, True, now)
    assert LoginState.of(state).slow and LoginState.of(state).tried_at == now
    # A slow read that fails still counts as tried: it is not retried at the next collection
    state = store(now + 900, 30000)
    assert (state.logins_tried_at, state.logins_slow, state.logins_read_at) == (now + 900, True, now)
    state = store(now + 1800, 1500, zero)
    assert state.logins_slow  # Between the two limits: still slow
    state = store(now + 2700, 380, zero)
    assert not state.logins_slow and state.logins_read_ms == 380
    # A collection that skipped the log leaves the timing alone
    state = storeCollection(server.id, {"values": {"events": 1}, "errors": [],
                                        "logins": {"counts": None, "read_ms": None, "error": None}}, now + 2760)
    assert (state.logins_tried_at, state.logins_read_ms, state.last_error) == (now + 2700, 380, None)


def test_the_usage_state_says_how_often_logins_are_read(fleets):
    from application.DBModels import MetricState
    from application.models.metricSeries import loginReading
    assert loginReading(None, 60) == {"logins_read_ms": None, "logins_slow": False, "logins_every_s": 60}
    slow = MetricState(server_id=fleets[1]["m1"].id, logins_read_ms=4600, logins_slow=True)
    assert loginReading(slow, 60) == {"logins_read_ms": 4600, "logins_slow": True, "logins_every_s": 900}
    assert loginReading(slow, 3600)["logins_every_s"] == 3600  # Collected less often than that anyway
