"""Rechecking one issue on demand: each rule says what to read again, the recheck reads only that for the issue's
server (a connection test, a full refresh, one sync link, one saved query, the organisations of the servers named),
then answers whether the issue is still there and what the recheck turned up"""
import asyncio
import copy
import json
import time
from pathlib import Path

import pytest

from test_flow_config import EMPTY_FLOW_ANSWERS
from test_fleet_queries import caps, misp, supportAnswer  # noqa: F401
from test_fleet_queries import fleet as query_fleet  # noqa: F401
from test_saved_queries import countAnswer, published, runs, runSaved, watched  # noqa: F401

SNAPSHOT = json.loads((Path(__file__).parent / "fixtures" / "snapshot_misp_3.0.0.json").read_text())
LATEST = "v2.5.51"


@pytest.fixture(autouse=True)
def _latest_release(app, monkeypatch):
    import application.health.versions as versions
    monkeypatch.setattr(versions, "latest_release", lambda *args, **kwargs: LATEST)


def freshSnapshot(now=None, **sections):
    data = copy.deepcopy(SNAPSHOT)
    data["timestamp"] = int(time.time()) if now is None else now
    data["query_result"].update(sections)
    return data


def okStatus():
    return {"version": "3.0.0", "_latency": 0.2, "_status_code": 200, "timestamp": int(time.time())}


@pytest.fixture()
def servers(db, make_user):
    """alice: `down` (unreachable) and `up` (reachable, one pending account request), each alone in a fleet.
    bob: `bobs` (unreachable)"""
    from application import redisModel
    from application.DBModels import Fleet, Server

    alice, bob = make_user(f"recheck-alice-{time.time_ns()}@test.local"), make_user(f"recheck-bob-{time.time_ns()}@test.local")
    made = {}
    fleets = []
    for name, user in (("down", alice), ("up", alice), ("bobs", bob)):
        fleet = Fleet(name=f"Fleet {name}", description="", user_id=user.id, timestamp=1)
        db.session.add(fleet)
        db.session.commit()
        fleets.append(fleet)
        made[name] = Server(name=name, url=f"https://{name}.test", authkey="k" * 40, fleet_id=fleet.id,
                            user_id=user.id)
        db.session.add(made[name])
    db.session.commit()
    registration = [{"id": 1, "uuid": "u", "timestamp": 1, "email": "new@org.test", "org_name": "Org"}]
    for name in made:
        redisModel.saveServerInfo(made[name].uuid, freshSnapshot(userRegistrations=registration))
        redisModel.saveServerStatus(made[name].uuid, okStatus() if name == "up" else
                                    {"error": "Connection refused", "timestamp": int(time.time())})

    class Made:
        pass
    data = Made()
    data.alice, data.bob, data.servers = alice, bob, made
    yield data
    for server in made.values():
        redisModel.deleteServerData(server.uuid, server.id)
        db.session.delete(server)
    db.session.commit()
    for fleet in fleets:
        db.session.delete(fleet)
    db.session.commit()


def recheck(client, auth_headers, user, issue_id):
    answer = client.post("/health/recheck", headers=auth_headers(user), json={"issue_id": issue_id})
    return answer.status_code, answer.get_json()


def fakeMisp(monkeypatch, answers):
    """Every request of connection tests and refreshes answered from `answers` (by URL); returns the URLs asked"""
    import application.models.servers as serverModel
    asked = []

    async def fetcher(server, urls, timeout=300):
        asked.extend(urls)
        return [copy.deepcopy(answers[url]) for url in urls]
    monkeypatch.setattr(serverModel, "asyncFetcher", fetcher)
    return asked


REFRESH_ANSWERS = {
    **EMPTY_FLOW_ANSWERS,
    "/servers/serverSettings/diagnostics/light:1": SNAPSHOT["query_result"]["serverSettings"],
    "/users/view/me": SNAPSHOT["query_result"]["serverUser"],
    "/servers/index": [],
    "/users/registrations": [],
    "/users/statistics": {"stats": {}},
}


# --- What each rule rechecks --------------------------------------------------------------------------------------

def test_every_rule_says_what_a_recheck_reads():
    from application.health.engine import RECHECKS, RULES, ensure_rules_loaded
    ensure_rules_loaded()
    special = {"auth_failed": "connection", "unreachable": "connection", "slow": "connection",
               "outdated": "connection", "sync_link": "link", "saved_query": "saved_query",
               "organisation_mismatch": "organisations", "sg_gap": "map"}
    for registered in RULES:
        if registered.name == "stale":
            assert (registered.recheck_of("connection"), registered.recheck_of("snapshot")) == ("connection", "refresh")
            continue
        assert registered.recheck_of("anything") == special.get(registered.name, "refresh"), registered.name
        assert registered.recheck_of(None) in RECHECKS


def test_an_unknown_recheck_is_refused():
    from application.health.engine import RULES, rule
    with pytest.raises(ValueError):
        rule("recheck_test_rule", "config", recheck="reboot")
    assert not any(registered.name == "recheck_test_rule" for registered in RULES)


def test_issues_say_how_they_are_rechecked(client, auth_headers, servers):
    issues = client.get("/health/issues", headers=auth_headers(servers.alice)).get_json()
    byID = {issue["id"]: issue for issue in issues}
    assert byID[f"unreachable:{servers.servers['down'].id}"]["recheck"] == "connection"
    assert byID[f"pending_registrations:{servers.servers['up'].id}"]["recheck"] == "refresh"
    assert byID[f"sync_link:{servers.servers['up'].id}:1"]["recheck"] == "link"


# --- Requests -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [None, {}, {"issue_id": 3}, {"issue_id": ["a"]}])
def test_a_recheck_needs_an_issue(client, auth_headers, servers, payload):
    answer = client.post("/health/recheck", headers=auth_headers(servers.alice), json=payload)
    assert answer.status_code == 400
    assert answer.get_json()["message"] == "`issue_id` is required"


def test_a_recheck_needs_authentication(client, servers):
    assert client.post("/health/recheck", json={"issue_id": "x"}).status_code == 401


@pytest.mark.parametrize("issue", ["nothing", "unreachable:", "unreachable:999999", "bobs"])
def test_unknown_issues_and_other_users_issues_are_not_rechecked(client, auth_headers, servers, monkeypatch, issue):
    asked = fakeMisp(monkeypatch, {})
    issue_id = f"unreachable:{servers.servers['bobs'].id}" if issue == "bobs" else issue
    status, answer = recheck(client, auth_headers, servers.alice, issue_id)
    assert (status, answer["message"]) == (404, "Unknown issue")
    assert asked == []


def test_an_issue_that_cleared_already_is_not_rechecked(client, auth_headers, servers, monkeypatch):
    asked = fakeMisp(monkeypatch, {})
    status, answer = recheck(client, auth_headers, servers.alice, f"slow:{servers.servers['up'].id}")
    assert status == 404 and "not current" in answer["message"]
    assert asked == []


def test_one_recheck_at_a_time_per_server_and_kind(client, auth_headers, servers, monkeypatch):
    from application import redisModel
    from application.models.healthRecheck import lockKey
    asked = fakeMisp(monkeypatch, {"/servers/getVersion": {"version": "3.0.0", "_status_code": 200}})
    down = servers.servers["down"]
    redisModel.redisClient.set(lockKey(down.id, "connection"), "someone else", ex=60)
    try:
        status, answer = recheck(client, auth_headers, servers.alice, f"unreachable:{down.id}")
        assert status == 409 and "already being rechecked" in answer["message"]
        assert asked == []
    finally:
        redisModel.redisClient.delete(lockKey(down.id, "connection"))
    status, _ = recheck(client, auth_headers, servers.alice, f"unreachable:{down.id}")
    assert status == 200
    assert redisModel.redisClient.get(lockKey(down.id, "connection")) is None, "Released once over"


# --- Connection test ----------------------------------------------------------------------------------------------

def test_a_connection_recheck_clears_an_unreachable_server(client, auth_headers, servers, monkeypatch):
    from application import redisModel
    down = servers.servers["down"]
    before = {issue["id"] for issue in client.get("/health/issues", headers=auth_headers(servers.alice),
                                                     query_string={"server_id": down.id}).get_json()}
    asked = fakeMisp(monkeypatch, {"/servers/getVersion": {"version": "3.0.0", "_latency": 0.1, "_status_code": 200}})

    status, answer = recheck(client, auth_headers, servers.alice, f"unreachable:{down.id}")

    assert status == 200, answer
    assert asked == ["/servers/getVersion"], "Only the connection test, no refresh"
    assert (answer["check"], answer["outcome"], answer["issue"], answer["server_id"]) == \
        ("connection", "cleared", None, down.id)
    assert redisModel.getServerStatus(down.uuid)["version"] == "3.0.0"
    now = {issue["id"] for issue in answer["issues"]}
    assert f"unreachable:{down.id}" not in now
    # What the unreachable server hid shows again: the recheck says so
    assert {issue["id"] for issue in answer["appeared"]} == now - before
    assert f"pending_registrations:{down.id}" in now - before
    assert all(issue["server_name"] == "down" for issue in answer["issues"])


def test_a_connection_recheck_that_still_fails_keeps_the_issue(client, auth_headers, servers, monkeypatch):
    down = servers.servers["down"]
    fakeMisp(monkeypatch, {"/servers/getVersion": {"error": "No route to host"}})
    status, answer = recheck(client, auth_headers, servers.alice, f"unreachable:{down.id}")
    assert status == 200
    assert answer["outcome"] == "remains" and answer["appeared"] == []
    assert answer["issue"]["id"] == f"unreachable:{down.id}" and answer["issue"]["detail"] == "No route to host"


def test_a_recheck_publishes_the_servers_health(client, auth_headers, servers, monkeypatch):
    from application.models import health
    publishedIds = []
    monkeypatch.setattr(health, "publishServerHealth", lambda server: publishedIds.append(server.id))
    fakeMisp(monkeypatch, {"/servers/getVersion": {"version": "3.0.0", "_status_code": 200}})
    recheck(client, auth_headers, servers.alice, f"unreachable:{servers.servers['down'].id}")
    assert publishedIds == [servers.servers["down"].id]


# --- Full refresh -------------------------------------------------------------------------------------------------

def test_a_refresh_recheck_clears_what_was_fixed(client, auth_headers, servers, monkeypatch):
    up = servers.servers["up"]
    asked = fakeMisp(monkeypatch, REFRESH_ANSWERS)
    status, answer = recheck(client, auth_headers, servers.alice, f"pending_registrations:{up.id}")
    assert status == 200, answer
    assert "/users/registrations" in asked and "/servers/getVersion" not in asked
    assert (answer["check"], answer["outcome"], answer["appeared"]) == ("refresh", "cleared", [])


def test_a_refresh_that_could_not_read_says_what_appeared(client, auth_headers, servers, monkeypatch):
    """The issue went away because its data could not be read, not because it was fixed"""
    up = servers.servers["up"]
    answers = dict(REFRESH_ANSWERS, **{"/servers/serverSettings/diagnostics/light:1": {"error": "Read timed out"}})
    fakeMisp(monkeypatch, answers)
    status, answer = recheck(client, auth_headers, servers.alice, f"modules:{up.id}:AI")
    assert status == 200
    assert answer["outcome"] == "cleared"
    assert [issue["id"] for issue in answer["appeared"]] == [f"fetch_error:{up.id}:serverSettings"]


# --- One sync link ------------------------------------------------------------------------------------------------

def test_a_link_recheck_tests_that_link_only(client, auth_headers, servers, monkeypatch):
    import application.models.servers as serverModel
    up = servers.servers["up"]
    calls = []

    def testLinks(targets, callbacks, remote_server_id=None, max_concurrency=10):
        calls.append(([target.id for target in targets], remote_server_id))
        for target in targets:
            callbacks["link_test_done"](target, {"tested": 1})
    monkeypatch.setattr(serverModel, "testLinks", testLinks)

    status, answer = recheck(client, auth_headers, servers.alice, f"sync_link:{up.id}:3")
    assert status == 200, answer
    assert calls == [([up.id], 3)]
    assert (answer["check"], answer["outcome"]) == ("link", "remains")


def test_a_link_recheck_waits_for_a_link_test_in_progress(client, auth_headers, servers, monkeypatch):
    import application.models.servers as serverModel
    from application import redisModel
    up = servers.servers["up"]
    monkeypatch.setattr(serverModel, "testLinks", lambda *args, **kwargs: pytest.fail("No second test"))
    redisModel.redisClient.set(f"link-test-lock:{up.id}", "busy", ex=60)
    try:
        status, answer = recheck(client, auth_headers, servers.alice, f"sync_link:{up.id}:3")
    finally:
        redisModel.redisClient.delete(f"link-test-lock:{up.id}")
    assert status == 409 and "being tested" in answer["message"]


# --- Saved query --------------------------------------------------------------------------------------------------

def test_a_saved_query_recheck_runs_it_on_that_server_only(db, client, auth_headers, query_fleet, misp, runs,
                                                           published):
    from application.DBModels import Job
    user, fleetRow, fleetServers = query_fleet
    saved = watched(user, fleetRow)
    misp["answers"][(None, "POST", "/attributes/restSearch")] = countAnswer(0)
    misp["answers"][(fleetServers[1].url, "POST", "/attributes/restSearch")] = countAnswer(4)
    runSaved(saved)
    db.session.refresh(saved)
    lastRunAt, lastJobId = saved.last_run_at, saved.last_job_id
    target = fleetServers[1]
    issue_id = f"saved_query:{target.id}:{saved.id}"

    misp["requests"].clear()
    misp["answers"][(target.url, "POST", "/attributes/restSearch")] = countAnswer(0)  # Fixed on that server
    status, answer = recheck(client, auth_headers, user, issue_id)

    assert status == 200, answer
    assert (answer["check"], answer["outcome"], answer["appeared"]) == ("saved_query", "cleared", [])
    assert len(runs) == 1, "Run in the request, never queued"
    assert {request[0] for request in misp["requests"]} == {target.url}, "Only that server is asked"
    db.session.refresh(saved)
    assert (saved.last_run_at, saved.last_job_id) == (lastRunAt, lastJobId), "Its schedule does not move"
    rerun = Job.query.filter(Job.user_id == user.id, Job.id != lastJobId).order_by(Job.created.desc()).first()
    assert rerun.title == f"Recheck of saved query “{saved.name}” on {target.name}"
    assert (rerun.status, [result.server_id for result in rerun.results]) == ("done", [target.id])
    assert {result.server_id: result.value for result in saved.results}[target.id] == 0


def test_a_saved_query_that_cannot_run_any_more_says_so(db, client, auth_headers, query_fleet, misp, runs,
                                                        published):
    user, fleetRow, fleetServers = query_fleet
    saved = watched(user, fleetRow)
    misp["answers"][(None, "POST", "/attributes/restSearch")] = countAnswer(4)
    runSaved(saved)
    target = fleetServers[0]
    misp["answers"][(target.url, "GET", "/attributes/queryDescribe")] = supportAnswer("not_supported")
    status, answer = recheck(client, auth_headers, user, f"saved_query:{target.id}:{saved.id}")
    assert status == 200
    assert answer["outcome"] == "cleared"
    assert [issue["id"] for issue in answer["appeared"]] == [f"saved_query:{target.id}:{saved.id}:unchecked"]


# --- Organisations ------------------------------------------------------------------------------------------------

U1 = "11111111-0000-4000-8000-0000000000a1"
U3 = "11111111-0000-4000-8000-0000000000a3"


@pytest.fixture()
def orgFleet(db, make_user):
    """alpha, beta, gamma in one fleet: alpha knows CIRCL as U1, beta as U3, gamma does not know it"""
    from application import redisClient, redisModel
    from application.DBModels import Fleet, Server
    from application.models import organisationDigests
    user = make_user(f"recheck-orgs-{time.time_ns()}@test.local")
    fleet = Fleet(name="orgs", description="", user_id=user.id, timestamp=1)
    db.session.add(fleet)
    db.session.commit()
    made = [Server(name=name, url=f"https://{name}.test", authkey="K" * 40, fleet_id=fleet.id, user_id=user.id)
            for name in ("alpha", "beta", "gamma")]
    db.session.add_all(made)
    db.session.commit()
    for server, organisations in zip(made, ([{"uuid": U1, "name": "CIRCL"}], [{"uuid": U3, "name": "CIRCL"}], [])):
        redisModel.saveServerInfo(server.uuid, freshSnapshot())
        redisModel.saveServerStatus(server.uuid, okStatus())
        organisationDigests.remember(server, organisations, publish_self=False)
    yield user, made
    for server in made:
        redisModel.deleteServerData(server.uuid, server.id)
        db.session.delete(server)
    redisClient.delete(f"fleet-org-findings:{fleet.id}")
    db.session.commit()
    db.session.delete(fleet)
    db.session.commit()


def test_an_organisation_recheck_lists_the_servers_it_names_again(client, auth_headers, orgFleet, monkeypatch):
    from application.models import organisations
    user, (alpha, beta, gamma) = orgFleet
    listed = []

    def listFromMisp(server):
        listed.append(server.name)
        return [{"uuid": U1, "name": "CIRCL"}] if server.name in ("alpha", "beta") else []
    monkeypatch.setattr(organisations, "listFromMisp", listFromMisp)

    status, answer = recheck(client, auth_headers, user, f"organisation_mismatch:{alpha.id}:{U1}")

    assert status == 200, answer
    assert sorted(listed) == ["alpha", "beta"], "gamma is not part of the mismatch"
    assert (answer["check"], answer["outcome"], answer["failed"]) == ("organisations", "cleared", [])


def test_an_organisation_recheck_names_the_servers_it_could_not_read(client, auth_headers, orgFleet, monkeypatch):
    from application.models import mispOps, organisations
    user, (alpha, beta, gamma) = orgFleet

    def listFromMisp(server):
        if server.name == "beta":
            raise mispOps.MispOpError("MISP did not answer")
        return [{"uuid": U1, "name": "CIRCL"}]
    monkeypatch.setattr(organisations, "listFromMisp", listFromMisp)

    status, answer = recheck(client, auth_headers, user, f"organisation_mismatch:{alpha.id}:{U1}")

    assert status == 200
    assert answer["outcome"] == "remains"
    assert answer["failed"] == [{"server_id": beta.id, "server_name": "beta", "error": "MISP did not answer"}]
