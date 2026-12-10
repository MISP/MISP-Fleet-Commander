"""The taxonomies, galaxies and object templates the toggle plugins offer come from the servers the action targets,
listed when the form opens: merged across the servers, with how many have each item and how many have it enabled"""
import uuid

import pytest


@pytest.fixture(autouse=True)
def _app(app):
    return app


class Server:
    def __init__(self, id, name=None, authkey="k"):
        self.id, self.name, self.authkey = id, name or f"misp-{id}", authkey
        self.url, self.skip_ssl = f"https://misp-{id}.test", False


def taxonomies(*entries):
    return [{"Taxonomy": {"id": i + 1, "namespace": namespace, "enabled": enabled, "description": f"About {namespace}"}}
            for i, (namespace, enabled) in enumerate(entries)]


def galaxies(*entries):
    return [{"Galaxy": {"id": i + 1, "uuid": uuid_, "name": name, "namespace": namespace, "enabled": enabled}}
            for i, (uuid_, name, namespace, enabled) in enumerate(entries)]


def templates(*entries):
    return [{"ObjectTemplate": {"id": i + 1, "uuid": uuid_, "name": name, "meta-category": category,
                                "version": 1, "active": active}}
            for i, (uuid_, name, category, active) in enumerate(entries)]


def fetcher(answers, calls=None):
    """Stands in for `fetchIndexes`: server id → answer"""
    def fetch(servers, url):
        if calls is not None:
            calls.append((url, [server.id for server in servers]))
        return {server.id: answers[server.id] for server in servers if server.id in answers}
    return fetch


def test_items_are_merged_across_the_servers_with_their_coverage():
    from application.models import pluginLists
    servers = [Server(1), Server(2), Server(3)]
    calls = []
    listing = pluginLists.listAcross(servers, "taxonomy", fetcher({
        1: taxonomies(("tlp", True), ("pap", False)),
        2: taxonomies(("tlp", True), ("pap", True)),
        3: taxonomies(("tlp", False), ("Workflow", False)),
    }, calls))
    assert calls == [("/taxonomies/index", [1, 2, 3])]  # One listing per server, all at once
    assert listing.unlisted == []
    options = listing.options()
    assert [option["value"] for option in options] == ["pap", "tlp", "Workflow"]  # By label, case-insensitively
    assert options[1] == {"text": "tlp", "value": "tlp", "description": "About tlp",
                          "coverage": {"present": 3, "on": 2, "total": 3}, "hint": "2/3 enabled"}
    assert "hint_variant" not in options[1]
    assert options[0]["hint"] == "1/3 enabled · missing on 1"
    assert options[0]["hint_variant"] == "warning"  # Acting on it fails where it is missing
    assert options[2]["hint"] == "0/3 enabled · missing on 2"
    assert all("group" not in option for option in options)  # Taxonomies are not grouped


def test_one_server_reads_plainly():
    from application.models import pluginLists
    listing = pluginLists.listAcross([Server(1)], "object_template", fetcher({
        1: templates(("u-1", "file", "file", True), ("u-2", "abuseipdb", "network", False)),
    }))
    options = listing.options()
    assert [(option["group"], option["text"], option["hint"], option.get("hint_variant")) for option in options] == [
        ("file", "file", "active", "success"), ("network", "abuseipdb", "inactive", None)]


def test_galaxies_are_grouped_by_namespace_and_keyed_by_lowercased_uuid():
    from application.models import pluginLists
    listing = pluginLists.listAcross([Server(1), Server(2)], "galaxy", fetcher({
        1: galaxies(("C4E851FA-775F-11E7-8163-B774922098CD", "Attack Pattern", "mitre", True)),
        2: galaxies(("c4e851fa-775f-11e7-8163-b774922098cd", "Attack Pattern", "mitre", False),
                    ("u-custom", "Our own", "", True)),
    }))
    options = listing.options()
    assert [(option["group"], option["text"], option["value"], option["hint"]) for option in options] == [
        ("mitre", "mitre :: Attack Pattern", "c4e851fa-775f-11e7-8163-b774922098cd", "1/2 enabled"),
        ("Other", "Our own", "u-custom", "1/2 enabled · missing on 1"),
    ]
    # Under the group's header the list shows the name alone; a picked one keeps its namespace
    assert [option.get("short") for option in options] == ["Attack Pattern", None]


def test_servers_that_cannot_be_listed_are_reported_and_left_out_of_the_count():
    from application.models import pluginLists
    servers = [Server(1), Server(2, authkey=None), Server(3), Server(4), Server(5), Server(6)]
    calls = []
    listing = pluginLists.listAcross(servers, "taxonomy", fetcher({
        1: taxonomies(("tlp", True)),
        3: {"error": "Timeout Exception (30s)"},
        4: {"name": "Forbidden", "message": "Authentication failed", "_status_code": 403},
        5: "<html>Not MISP</html>",
    }, calls))
    assert calls == [("/taxonomies/index", [1, 3, 4, 5, 6])]  # A server without key is not asked
    assert listing.unlisted == [
        {"server_id": 2, "name": "misp-2", "error": "This server has no API key"},
        {"server_id": 3, "name": "misp-3", "error": "Could not list the taxonomies: Timeout Exception (30s)"},
        {"server_id": 4, "name": "misp-4", "error": "Could not list the taxonomies: HTTP 403: Authentication failed"},
        {"server_id": 5, "name": "misp-5", "error": "Could not list the taxonomies: unexpected answer"},
        {"server_id": 6, "name": "misp-6", "error": "Could not list the taxonomies: No answer"},
    ]
    assert listing.options()[0]["coverage"] == {"present": 1, "on": 1, "total": 1}
    assert listing.parameters([])["listed"] == 1


def test_no_server_listed_offers_nothing():
    from application.models import pluginLists
    listing = pluginLists.listAcross([Server(1, authkey="")], "galaxy", fetcher({}))
    assert listing.options() == []
    assert listing.parameters([]) == {"action_parameters": [], "listed": 0, "unlisted": [
        {"server_id": 1, "name": "misp-1", "error": "This server has no API key"}]}


@pytest.mark.parametrize("module_name, kind, key, answer", [
    ("ToggleTaxonomy", "taxonomy", "taxonomies_uuid", taxonomies(("tlp", True))),
    ("ToggleGalaxy", "galaxy", "galaxies_uuid", galaxies(("u-1", "Android", "misp", True))),
    ("ToggleObject", "object_template", "template_uuids", templates(("u-1", "file", "file", True))),
])
def test_the_toggle_plugins_list_their_choices_from_the_servers(monkeypatch, module_name, kind, key, answer):
    import importlib
    from application.models import pluginLists
    module = importlib.import_module(f"application.plugins.{module_name}")
    plugin = getattr(module, module_name)()
    assert not hasattr(module, "ALL_TAXONOMIES") and not hasattr(module, "ALL_GALAXIES") \
        and not hasattr(module, "ALL_TEMPLATES")
    assert plugin.introspection()["dynamicParameters"] is True
    # What the plugin index serves holds no list: it is asked for when the form opens
    assert [param for param in plugin.action_parameters if param["key"] == key][0]["options"] == []

    monkeypatch.setattr(pluginLists, "fetchIndexes", fetcher({1: answer}))
    answer = plugin.actionParameters([Server(1)])
    picker = [param for param in answer["action_parameters"] if param["key"] == key][0]
    assert picker["type"] == "picker"
    assert [option["value"] for option in picker["options"]] == ["tlp" if kind == "taxonomy" else "u-1"]
    assert answer["listed"] == 1 and answer["unlisted"] == []


def test_plugins_with_fixed_parameters_say_so():
    from application.plugins.LiveMode import LiveMode
    plugin = LiveMode()
    assert plugin.introspection()["dynamicParameters"] is False
    assert plugin.actionParameters([Server(1)]) == {"action_parameters": plugin.action_parameters, "listed": 1,
                                                    "unlisted": []}


# The route

@pytest.fixture()
def fleet(db, make_user):
    from application.DBModels import Fleet, Server as ServerModel
    users, servers = [], []
    for who in ("owner", "other"):
        user = make_user(f"lists-{who}-{uuid.uuid4().hex[:8]}@test.test")
        fleet = Fleet(name=f"Fleet {who}", description="", user_id=user.id, timestamp=1)
        db.session.add(fleet)
        db.session.commit()
        server = ServerModel(name=f"lists-{who}", url=f"https://lists-{who}.test", user_id=user.id, fleet_id=fleet.id)
        server.authkey = "key"
        db.session.add(server)
        db.session.commit()
        users.append(user)
        servers.append(server)
    return users, servers


@pytest.fixture()
def loaded(monkeypatch, fleet, enable_plugins):
    import application
    from application.plugins.LiveMode import LiveMode
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    (owner, other), servers = fleet
    enable_plugins(owner, "toggle-taxonomy")

    def entry(plugin):
        return {"id": plugin.id, "name": plugin.name, "features": plugin.introspection(), "instance": plugin,
                "action_parameters": plugin.action_parameters}
    monkeypatch.setattr(application, "loadedPlugins", [entry(ToggleTaxonomy()), entry(LiveMode())])


def test_the_route_lists_for_the_users_own_servers(monkeypatch, client, auth_headers, fleet, loaded):
    from application.models import pluginLists
    (owner, other), (mine, theirs) = fleet
    calls = []
    monkeypatch.setattr(pluginLists, "fetchIndexes", fetcher({mine.id: taxonomies(("tlp", False))}, calls))

    response = client.post("/plugins/actionParameters/toggle-taxonomy", json={"server_ids": [mine.id]},
                           headers=auth_headers(owner))
    assert response.status_code == 200
    body = response.get_json()
    assert body["listed"] == 1 and body["unlisted"] == []
    assert body["action_parameters"][1]["options"][0]["value"] == "tlp"
    assert calls == [("/taxonomies/index", [mine.id])]

    # Another user's server is refused like an unknown one, and nothing is fetched
    calls.clear()
    response = client.post("/plugins/actionParameters/toggle-taxonomy", json={"server_ids": [mine.id, theirs.id]},
                           headers=auth_headers(owner))
    assert response.status_code == 404
    assert response.get_json() == {"error": f"Unknown server: {theirs.id}"}
    assert calls == []


@pytest.mark.parametrize("path, body, status", [
    ("/plugins/actionParameters/toggle-taxonomy", {}, 400),
    ("/plugins/actionParameters/toggle-taxonomy", {"server_ids": []}, 400),
    ("/plugins/actionParameters/toggle-taxonomy", {"server_ids": ["1"]}, 400),
    ("/plugins/actionParameters/no-such-plugin", {"server_ids": [1]}, 404),
])
def test_the_route_refuses_what_it_cannot_answer(client, auth_headers, fleet, loaded, path, body, status):
    (owner, other), servers = fleet
    response = client.post(path, json=body, headers=auth_headers(owner))
    assert response.status_code == status
    assert "error" in response.get_json()


def test_the_route_needs_a_token(client, fleet, loaded):
    (owner, other), (mine, theirs) = fleet
    response = client.post("/plugins/actionParameters/toggle-taxonomy", json={"server_ids": [mine.id]})
    assert response.status_code == 401
