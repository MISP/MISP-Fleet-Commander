"""The sync configuration the Strategic View's data flow reads: sharing groups, blocklists, sync users and the IDs
behind the links' rules, collected with each full refresh and kept in the snapshot"""
import asyncio
import copy
import json

import pytest

from test_drift import SNAPSHOT, checks, fleet, okStatus  # noqa: F401

HOST_ORG = {"id": "1", "uuid": "11111111-1111-4111-8111-111111111111", "name": "Host org"}
PARTNER = {"id": "5", "uuid": "55555555-5555-4555-8555-555555555555", "name": "Partner"}
BLOCKED = {"id": "7", "uuid": "77777777-7777-4777-8777-777777777777", "name": "Blocked org"}
REMOTE_UUID = "abcdefab-cdef-4abc-8def-abcdefabcdef"
OK = {"status": 1, "version": "3.0.0", "local_version": "3.0.0", "mismatch": False, "newer": False, "post": 1,
      "uuid": REMOTE_UUID.upper()}


# What a MISP without sharing groups, blocklists, block rules or sync roles answers: for the full refreshes of other
# tests, merged under their own answers
EMPTY_FLOW_ANSWERS = {
    "/sharing_groups/index/limit:9999": {"response": []},
    "/sharing_groups/index/true/limit:9999": {"response": []},
    "/org_blocklists/index": [],
    "/servers/eventBlockRule": {"value": ""},
    "/roles/index": [],
    "/organisations/index/scope:all": [],
}


@pytest.fixture(autouse=True)
def _app(app):
    """The models need the app (and its fake Redis) first"""


def sgEntry(sgId, uuid, name, active=True, servers=(), orgs=(), roaming=False):
    return {
        "SharingGroup": {"id": str(sgId), "uuid": uuid, "name": name, "active": active,
                         "roaming": roaming, "local": True, "releasability": "", "description": ""},
        "Organisation": {"id": "1", "uuid": HOST_ORG["uuid"], "name": HOST_ORG["name"]},
        "SharingGroupOrg": [{"org_id": org["id"], "extend": False, "Organisation": org} for org in orgs],
        "SharingGroupServer": list(servers),
    }


LOCAL_ROW = {"all_orgs": False, "Server": {"id": None, "name": None}}
SG_ACTIVE = sgEntry(1, "aaaaaaaa-0000-4000-8000-000000000001", "Partners",
                    servers=[LOCAL_ROW, {"all_orgs": True, "Server": {"id": "1", "name": "Remote 1"}}],
                    orgs=[HOST_ORG, PARTNER])
SG_PASSIVE = sgEntry(2, "aaaaaaaa-0000-4000-8000-000000000002", "Dormant", active=False, orgs=[HOST_ORG])


def link(remoteId, url, push=True, pull=False, pushRules=None, pullRules=None):
    return {"Server": {"id": str(remoteId), "name": f"Remote {remoteId}", "url": url, "push": push, "pull": pull,
                       "internal": False, "org_id": "1", "remote_org_id": "5", "authkey": "never-kept",
                       "push_rules": json.dumps(pushRules or {"tags": {"OR": [], "NOT": []},
                                                              "orgs": {"OR": [], "NOT": []}}),
                       "pull_rules": json.dumps(pullRules or {})},
            "RemoteOrg": PARTNER}


def settings(hostOrgId="1", instance="99999999-9999-4999-8999-999999999999"):
    data = copy.deepcopy(SNAPSHOT["query_result"]["serverSettings"])
    for entry in data["finalSettings"]:
        if entry["setting"] == "MISP.host_org_id":
            entry["value"] = hostOrgId
        if entry["setting"] == "MISP.uuid":
            entry["value"] = instance
    return data


def syncUser(userId, org, roleId=5, serverId="1"):
    return {"User": {"id": str(userId), "email": f"sync{userId}@partner.test", "org_id": org["id"],
                     "server_id": serverId, "role_id": str(roleId), "disabled": False, "last_api_access": "1700000000",
                     "authkey": "a" * 40, "gpgkey": "-----BEGIN PGP PUBLIC KEY BLOCK-----", "certif_public": "CERT"},
            "Organisation": {"id": org["id"], "name": org["name"]},
            "Role": {"id": str(roleId), "name": "Sync user", "perm_admin": False, "perm_site_admin": False},
            "Server": {"id": serverId, "name": "Remote 1"}}


ROLES = [{"Role": {"id": "3", "name": "User", "perm_sync": False}},
         {"Role": {"id": "5", "name": "Sync user", "perm_sync": True, "perm_sync_internal": True, "perm_publish": True,
                   "perm_admin": False, "perm_site_admin": False}},
         {"Role": {"id": "1", "name": "admin", "perm_sync": True, "perm_admin": True, "perm_site_admin": True}}]


def answers():
    return {
        "/servers/serverSettings/diagnostics/light:1": settings(),
        "/users/view/me": {"User": {"email": "fc@host.test"}},
        "/servers/index": [link(1, "https://Remote1.test:443/", pushRules={"tags": {"OR": ["12"], "NOT": []},
                                                                            "orgs": {"OR": [], "NOT": ["7"]}}),
                           link(2, "https://remote2.test", push=False, pull=True,
                                pullRules={"tags": {"OR": ["tlp:clear"]}, "orgs": {"OR": [PARTNER["uuid"]]}})],
        "/users/registrations": [],
        "/sharing_groups/index/limit:9999": {"response": [SG_ACTIVE]},
        "/sharing_groups/index/true/limit:9999": {"response": [SG_PASSIVE, SG_ACTIVE]},
        "/org_blocklists/index": [{"org_uuid": BLOCKED["uuid"].upper(), "org_name": BLOCKED["name"]}],
        "/servers/eventBlockRule": {"value": '{"tags": ["tlp:red"]}', "_status_code": 200},
        "/roles/index": ROLES,
        "/organisations/index/scope:all": [{"Organisation": org} for org in (HOST_ORG, PARTNER, BLOCKED)],
        "/servers/testConnection/1": OK,
        "/servers/testConnection/2": {"status": 2},
        "/servers/getRemoteUser/1": {"User": "sync@host.test", "Organisation name": "Host org",
                                     "Organisation UUID": HOST_ORG["uuid"], "Role name": "Sync user",
                                     "Sync flag": "Yes", "Sync Internal flag": "Yes",
                                     "Sync Authoritative flag": "No"},
        "/users/statistics": {},
        "/admin/users/index/searchrole:5": [syncUser(20, PARTNER), syncUser(21, BLOCKED, serverId="0")],
        "/tags/index/exclude_statistics:1": {"Tag": [{"id": "12", "name": "tlp:clear"}, {"id": "40", "name": "x"}]},
    }


@pytest.fixture()
def misp(monkeypatch):
    import application.models.servers as serverModel
    from application import redisModel
    state = {"answers": answers(), "fetched": []}

    async def fakeFetcher(server, urls, timeout=None):
        state["fetched"].extend(urls)
        return [copy.deepcopy(state["answers"].get(url, {"message": "Not found", "_status_code": 404}))
                for url in urls]
    monkeypatch.setattr(serverModel, "asyncFetcher", fakeFetcher)
    monkeypatch.setattr(redisModel, "setServerWatchedTimestamp", lambda uuid: None)
    return state


def refresh(server):
    import application.models.servers as serverModel
    from application import redisModel
    asyncio.run(serverModel.fetchServerInfoAsync(server, {}))
    return redisModel.getServerInfo(server.uuid)["query_result"]


# --- A full refresh ---------------------------------------------------------------------------------------------------

def test_a_full_refresh_keeps_the_sync_configuration(fleet, misp):
    _, _, (beta, _) = fleet
    result = refresh(beta)

    groups = {group["name"]: group for group in result["sharingGroups"]}
    assert set(groups) == {"Partners", "Dormant"}  # Both indexes, each group once
    partners = groups["Partners"]
    assert partners["active"] and not partners["roaming"]
    assert [member["uuid"] for member in partners["members"]] == [HOST_ORG["uuid"], PARTNER["uuid"]]
    assert partners["servers"] == [{"server_id": 0, "name": "Local instance", "all_orgs": False},
                                   {"server_id": 1, "name": "Remote 1", "all_orgs": True}]
    assert not groups["Dormant"]["active"]

    assert result["orgBlocklist"] == [{"uuid": BLOCKED["uuid"], "name": "Blocked org"}]
    assert result["eventBlockRule"] == {"tags": ["tlp:red"]}

    syncUsers = result["syncUsers"]
    assert syncUsers["roles"] == [{"id": 5, "name": "Sync user", "perm_sync_internal": True,
                                   "perm_sync_authoritative": False, "perm_publish": True,
                                   "perm_sharing_group": False, "perm_add": False, "perm_tagger": False,
                                   "perm_sighting": False, "perm_galaxy_editor": False,
                                   "perm_analyst_data": False}]
    assert [(user["id"], user["org"]["uuid"], user["server_id"]) for user in syncUsers["users"]] == [
        (20, PARTNER["uuid"], 1), (21, BLOCKED["uuid"], None)]
    assert syncUsers["users"][0]["email"] == "sync20@partner.test"
    assert syncUsers["users"][0]["last_api_access"] == 1700000000

    refs = result["refs"]
    assert refs["host_org_id"] == 1
    # Host org, the org a push rule names by ID, the sync users' orgs
    assert refs["orgs"] == {"1": {"uuid": HOST_ORG["uuid"], "name": "Host org"},
                            "5": {"uuid": PARTNER["uuid"], "name": "Partner"},
                            "7": {"uuid": BLOCKED["uuid"], "name": "Blocked org"}}
    assert refs["tags"] == {"12": "tlp:clear"} and isinstance(refs["tags_checked_at"], int)

    first, second = result["connectedServers"]
    assert first["connectionUser"]["sync_internal"] is True and first["connectionUser"]["sync_authoritative"] is False
    assert first["connectionUser"]["org_uuid"] == HOST_ORG["uuid"]
    assert first["remoteIdentity"]["uuid"] == REMOTE_UUID
    assert "remoteIdentity" not in second
    assert "/admin/users/index/searchrole:1" not in misp["fetched"]  # Admin roles are not sync roles


def test_secrets_of_the_users_index_are_never_kept(fleet, misp):
    _, _, (beta, _) = fleet
    stored = json.dumps(refresh(beta))
    assert "a" * 40 not in stored and "BEGIN PGP" not in stored and "CERT" not in stored
    assert "never-kept" not in stored


def test_the_tag_index_is_read_only_when_a_push_rule_names_an_unknown_tag(fleet, misp):
    _, _, (beta, _) = fleet
    refresh(beta)
    misp["fetched"].clear()
    refresh(beta)
    assert "/tags/index/exclude_statistics:1" not in misp["fetched"]  # Tag 12 is known

    misp["answers"]["/servers/index"][0]["Server"]["push_rules"] = json.dumps({"tags": {"OR": ["12"], "NOT": [99]}})
    result = refresh(beta)
    assert "/tags/index/exclude_statistics:1" in misp["fetched"]
    assert result["refs"]["tags"] == {"12": "tlp:clear", "99": None}  # Looked up, not found

    misp["fetched"].clear()
    refresh(beta)
    assert "/tags/index/exclude_statistics:1" not in misp["fetched"]  # Not before a day


def test_a_failed_link_test_keeps_the_remote_identity_while_the_url_is_the_same(fleet, misp):
    _, _, (beta, _) = fleet
    refresh(beta)
    misp["answers"]["/servers/testConnection/1"] = {"status": 2}
    result = refresh(beta)
    identity = result["connectedServers"][0]["remoteIdentity"]
    assert identity["uuid"] == REMOTE_UUID and identity["url"] == "https://Remote1.test:443/"

    misp["answers"]["/servers/index"][0]["Server"]["url"] = "https://elsewhere.test"
    result = refresh(beta)
    assert "remoteIdentity" not in result["connectedServers"][0]


def test_a_refresh_that_reached_nothing_keeps_the_sync_users_it_had(fleet, misp):
    _, _, (beta, _) = fleet
    before = refresh(beta)
    misp["answers"] = {url: {"error": "Timeout Exception (65s)"} for url in misp["answers"]}
    misp["fetched"].clear()
    after = refresh(beta)
    assert "/users/statistics" not in misp["fetched"]
    assert after["syncUsers"] == before["syncUsers"] and after["refs"] == before["refs"]
    assert after["sharingGroups"] == {"error": "Timeout Exception (65s)"}


def test_a_link_test_keeps_the_remote_identity(fleet, misp):
    import application.models.servers as serverModel
    _, _, (beta, _) = fleet
    refresh(beta)
    misp["answers"]["/servers/testConnection/1"] = {"status": 4}
    asyncio.run(serverModel.testServerLinksAsync(beta, {}))
    from application import redisModel
    links = redisModel.getServerInfo(beta.uuid)["query_result"]["connectedServers"]
    assert links[0]["remoteIdentity"]["uuid"] == REMOTE_UUID


def test_the_synchronous_refresh_keeps_the_sections_it_does_not_read(fleet, misp, monkeypatch):
    import application.models.servers as serverModel
    _, _, (beta, _) = fleet
    before = refresh(beta)

    def fakeGet(server, url, *args, **kwargs):
        return copy.deepcopy(misp["answers"].get(url, {"message": "Not found", "_status_code": 404}))
    monkeypatch.setattr(serverModel, "mispGetRequest", fakeGet)
    monkeypatch.setattr(serverModel, "attachConnectedServerStatus", lambda server, links: links)
    serverModel.fetchServerInfo(beta)
    from application import redisModel
    after = redisModel.getServerInfo(beta.uuid)["query_result"]
    for section in ("sharingGroups", "orgBlocklist", "eventBlockRule", "syncUsers", "refs"):
        assert after[section] == before[section]


# --- Answers ------------------------------------------------------------------------------------------------------------

def test_sharing_groups_without_their_passive_index_and_errors():
    from application.models.flowConfig import parseSharingGroups
    groups = parseSharingGroups({"response": [SG_ACTIVE]}, {"message": "Not found", "_status_code": 404})
    assert [group["name"] for group in groups] == ["Partners"]
    assert parseSharingGroups({"message": "Forbidden", "_status_code": 403}, None) == \
        {"error": "Forbidden", "_status_code": 403}
    assert "error" in parseSharingGroups({"response": [{"nope": 1}]}, None)


@pytest.mark.parametrize("value, expected", [
    ("", {"tags": []}),
    (None, {"tags": []}),
    ('{"tags": "tlp:red"}', {"tags": ["tlp:red"]}),
    ('{"tags": ["a", "", "b"]}', {"tags": ["a", "b"]}),
    ('{"orgs": ["x"]}', {"tags": []}),
    ("not json", {"tags": [], "invalid": True}),
])
def test_event_block_rules_mirror_how_misp_reads_them(value, expected):
    from application.models.flowConfig import parseEventBlockRule
    assert parseEventBlockRule({"value": value}) == expected


def test_an_old_misp_without_event_block_rules():
    from application.models.flowConfig import parseEventBlockRule
    assert parseEventBlockRule({"message": "Not Found", "_status_code": 404}) == \
        {"error": "Not Found", "_status_code": 404}


def test_org_blocklist_entries_are_unique_and_need_a_uuid():
    from application.models.flowConfig import parseOrgBlocklist
    answer = [{"org_uuid": BLOCKED["uuid"], "org_name": "B"}, {"org_uuid": BLOCKED["uuid"].upper(), "org_name": "B"},
              {"org_uuid": "not-a-uuid", "org_name": "C"}, {"OrgBlocklist": {"org_uuid": PARTNER["uuid"],
                                                                             "org_name": "A"}}]
    assert parseOrgBlocklist(answer) == [{"uuid": PARTNER["uuid"], "name": "A"}, {"uuid": BLOCKED["uuid"], "name": "B"}]
    assert "error" in parseOrgBlocklist({"unexpected": True})


def test_sync_roles_are_allowed_to_sync_and_not_admins():
    from application.models.flowConfig import parseSyncRoles
    roles = parseSyncRoles(ROLES + [{"Role": {"id": "8", "name": "Org admin sync", "perm_sync": "1",
                                              "perm_admin": "1"}}])
    assert [role["id"] for role in roles] == [5]


def test_sync_users_of_several_roles_are_listed_once():
    from application.models.flowConfig import parseSyncUsers
    users = parseSyncUsers([[syncUser(20, PARTNER)], [syncUser(20, PARTNER, roleId=6)]],
                           {5: {"uuid": PARTNER["uuid"], "name": "Partner"}})
    assert len(users) == 1 and users[0]["org"] == {"id": 5, "uuid": PARTNER["uuid"], "name": "Partner"}
    assert parseSyncUsers([[syncUser(20, PARTNER)], {"error": "Timeout"}]) is None


def test_rule_ids_that_need_a_lookup():
    from application.models.flowConfig import pushRuleTagIds, ruleOrgIds
    links = [link(1, "https://a.test", pushRules={"tags": {"OR": ["12", 13], "NOT": ["tlp:red"]},
                                                  "orgs": {"OR": [PARTNER["uuid"], "8"], "NOT": []}},
                  pullRules={"orgs": {"OR": ["9", "Some org"]}}),
             link(2, "https://b.test", push=False, pushRules={"tags": {"OR": ["50"]}})]
    links.append({"Server": {"id": "3", "push": "1", "push_rules": "not json"}})
    assert pushRuleTagIds(links) == {12, 13, 50}  # Link 2 does not push: a sync user may be tied to it
    assert ruleOrgIds(links) == {8, 9}


@pytest.mark.parametrize("url, expected", [
    ("https://MISP.example.org/", "misp.example.org"),
    ("https://misp.example.org:443", "misp.example.org"),
    ("http://misp.example.org:80/", "misp.example.org"),
    ("http://misp.example.org", "misp.example.org"),
    ("https://misp.example.org:8443/", "misp.example.org:8443"),
    ("https://example.org/misp/", "example.org/misp"),
    ("misp.example.org", "misp.example.org"),
    ("", ""),
    (None, ""),
])
def test_urls_are_normalised_into_one_key_per_misp(url, expected):
    from application.models.flowConfig import normaliseUrl
    assert normaliseUrl(url) == expected


def test_remote_identity_keys():
    from application.models.flowConfig import remoteIdentityKey
    assert remoteIdentityKey({"remoteIdentity": {"uuid": REMOTE_UUID}, "Server": {"url": "https://a.test"}}) == \
        f"uuid:{REMOTE_UUID}"
    assert remoteIdentityKey({"Server": {"url": "https://A.test/"}}) == "url:a.test"


def test_remote_identity_from_a_snapshot_taken_before_it_was_kept():
    """The previous snapshot has the UUID in its last test only"""
    from application.models.flowConfig import carryRemoteIdentity
    old = {"Server": {"id": "1", "url": "https://a.test"}, "connectionTest": {"uuid": REMOTE_UUID, "timestamp": 5}}
    new = {"Server": {"id": "1", "url": "https://a.test/"}, "connectionTest": {"uuid": "?"}}
    carryRemoteIdentity([new], [old])
    assert new["remoteIdentity"] == {"uuid": REMOTE_UUID, "url": "https://a.test", "seen_at": 5}


def test_host_org_and_instance_uuid_from_the_diagnostics():
    from application.models.flowConfig import hostOrgId, instanceUuid
    assert hostOrgId(settings("3")) == 3
    assert hostOrgId(settings("")) is None and hostOrgId({"error": "x"}) is None
    assert instanceUuid(settings(instance="99999999-9999-4999-8999-99999999999A")) == \
        "99999999-9999-4999-8999-99999999999a"


def test_a_tag_not_found_is_looked_up_again_after_a_day():
    from application.models.flowConfig import TAG_RETRY_SECONDS, Collection
    links = [link(1, "https://a.test", pushRules={"tags": {"OR": ["99"]}})]
    previous = {"refs": {"tags": {"99": None}, "tags_checked_at": 1_000_000}}
    for now, due in ((1_000_000 + TAG_RETRY_SECONDS - 1, False), (1_000_000 + TAG_RETRY_SECONDS, True)):
        collection = Collection(previous, now=now)
        collection.readFirstRound(lambda url: answers().get(url), settings(), links)
        assert ("/tags/index/exclude_statistics:1" in collection.secondRoundUrls()) is due


def test_without_the_roles_the_sync_users_say_why():
    from application.models.flowConfig import Collection
    collection = Collection({})
    collection.readFirstRound(lambda url: {"message": "Forbidden", "_status_code": 403} if url == "/roles/index"
                              else answers().get(url), settings(), [])
    assert collection.secondRoundUrls() == []
    sections = collection.readSecondRound(lambda url: None)
    assert sections["syncUsers"] == {"error": "Forbidden", "_status_code": 403}


def test_the_remote_user_answer_of_an_old_misp():
    from application.models.servers import parseMISPUserConnectionOutput
    parsed = parseMISPUserConnectionOutput({"User": "s@r.test", "Role name": "Sync user", "Sync flag": "Yes",
                                            "Sync Internal flag": "Unknown, outdated instance"})
    assert parsed["sync_internal"] is None and parsed["sync_authoritative"] is None and parsed["org_uuid"] is None
    assert parseMISPUserConnectionOutput({})["sync_internal"] is None


def test_deleting_a_server_forgets_its_sync_volume():
    from application import redisModel
    redisModel.saveServerSyncOrgs("uuid-x", [{"uuid": None, "name": "P", "requests_24h": 1, "keys": 1}], now=5)
    assert redisModel.getServerSyncOrgs("uuid-x") == {"timestamp": 5, "orgs": [
        {"uuid": None, "name": "P", "requests_24h": 1, "keys": 1}]}
    redisModel.deleteServerData("uuid-x")
    assert redisModel.getServerSyncOrgs("uuid-x") is None
