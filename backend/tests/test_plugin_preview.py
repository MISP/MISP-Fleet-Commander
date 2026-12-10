"""The preview of a plugin's action: the model helpers, the route, `previewToggle` and the toggle plugins' previews
and their actions following the picks of a preview (`preview_selection`)"""

import uuid

import pytest

from test_plugin_enabling import entry, jobsOf, owner, FakePlugin  # noqa: F401  (owner is a fixture)


@pytest.fixture(autouse=True)
def _app(app):
    return app


class Srv:
    def __init__(self, id, name=None, authkey="k"):
        self.id, self.name, self.authkey = id, name or f"misp-{id}", authkey
        self.url, self.skip_ssl = f"https://misp-{id}.test", False


def fetcher(answers):
    def fetch(servers, url):
        return {server.id: answers[server.id] for server in servers if server.id in answers}
    return fetch


def taxonomies(*entries):
    return [{"Taxonomy": {"id": i + 1, "namespace": ns, "enabled": enabled, "description": ""}}
            for i, (ns, enabled) in enumerate(entries)]


def galaxies(*entries):
    return [{"Galaxy": {"id": i + 1, "uuid": u, "name": name, "namespace": "ns", "enabled": enabled}}
            for i, (u, name, enabled) in enumerate(entries)]


def warninglists(*entries):
    return [{"Warninglist": {"id": i + 1, "name": name, "enabled": enabled, "category": "known"}}
            for i, (name, enabled) in enumerate(entries)]


def templates(*entries):
    return [{"ObjectTemplate": {"id": i + 1, "uuid": u, "name": name, "meta-category": "file", "version": 1,
                                "active": active}} for i, (u, name, active) in enumerate(entries)]


# The model helpers

def test_preview_item_carries_only_what_is_set():
    from application.models.plugins import previewItem
    assert previewItem(5, "Label") == {"key": "5", "label": "Label", "detail": ""}
    assert previewItem("k", "L", "d", optional=True, flag="sync account", action="disable") == {
        "key": "k", "label": "L", "detail": "d", "optional": True, "flag": "sync account", "action": "disable"}
    assert "optional" not in previewItem("k", "L", optional=False)


def test_preview_entry_shape():
    from application.models.plugins import previewEntry, previewItem
    assert previewEntry(Srv(3, "x")) == {"server_id": 3, "name": "x", "change": [], "unchanged": [], "impossible": []}
    item = previewItem("a", "A")
    entry_ = previewEntry(Srv(3, "x"), [item], error="boom")
    assert entry_["change"] == [item] and entry_["error"] == "boom"


def test_selection_for_reads_the_picks_of_the_server():
    from application.models.plugins import selectionFor
    server = Srv(7)
    assert selectionFor(server, None) is None
    assert selectionFor(server, {}) is None
    assert selectionFor(server, {"preview_selection": "nope"}) is None
    assert selectionFor(server, {"preview_selection": {"7": ["a", 2]}}) == ["a", "2"]
    assert selectionFor(server, {"preview_selection": {7: ["a"]}}) == ["a"]
    # A selection with nothing for this server: nothing picked, not "no preview"
    assert selectionFor(server, {"preview_selection": {"8": ["a"]}}) == []
    assert selectionFor(server, {"preview_selection": {"7": "a"}}) == []


def test_selected_only():
    from application.models.plugins import selectedOnly
    server = Srv(7)
    values = ["a", " b ", "c", 5]
    assert selectedOnly(values, server, {}) == values
    assert selectedOnly(values, server, {"preview_selection": {"7": ["a", "b"]}}) == ["a", " b "]
    assert selectedOnly(values, server, {"preview_selection": {"8": ["a"]}}) == []
    assert selectedOnly("junk", server, {"preview_selection": {"7": ["a"]}}) == []
    assert selectedOnly(None, server, None) == []


def test_introspection_flags_preview_only_for_plugins_defining_it():
    from application.models.plugins import BasePlugin
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    from application.plugins.OffboardPerson import OffboardPerson
    assert BasePlugin().introspection()["preview"] is False
    assert ToggleTaxonomy().introspection()["preview"] is True
    assert OffboardPerson().introspection()["preview"] is True


def test_get_preview_calls_the_plugin():
    from application.models import plugins as pluginsModel

    class P:
        def preview(self, servers, data):
            return {"servers": [len(servers), data]}
    assert pluginsModel.getPreview({"instance": P()}, [1, 2], {"a": 1}) == {"servers": [2, {"a": 1}]}


def test_pickedValues():
    from application.models.pluginLists import pickedValues
    assert pickedValues([" a ", "b", "a", "", "  ", 3, None, "b "]) == ["a", "b"]
    assert pickedValues("a") == [] and pickedValues(None) == []


# previewToggle

def test_preview_toggle_classifies_each_server():
    from application.models import pluginLists
    servers = [Srv(1), Srv(2), Srv(3), Srv(4, authkey=None)]
    fetch = fetcher({
        1: taxonomies(("tlp", False), ("pap", True)),
        2: taxonomies(("tlp", True)),
        3: {"error": "connection refused"},
    })
    result = pluginLists.previewToggle(servers, "taxonomy", ["tlp", "pap"], True, str.strip, fetch=fetch)
    entries = result["servers"]
    assert [e["server_id"] for e in entries] == [1, 2, 3, 4]  # The order given
    assert [i["key"] for i in entries[0]["change"]] == ["tlp"]
    assert entries[0]["change"][0]["detail"] == "disabled → enabled"
    assert [i["key"] for i in entries[0]["unchanged"]] == ["pap"]
    assert entries[0]["unchanged"][0]["detail"] == "already enabled"
    assert entries[0]["impossible"] == []
    assert [i["key"] for i in entries[1]["unchanged"]] == ["tlp"]
    assert entries[1]["impossible"] == [{"key": "pap", "label": "pap", "detail": "not on this server"}]
    assert "connection refused" in entries[2]["error"] and entries[2]["change"] == []
    assert entries[3]["error"] == "This server has no API key"


def test_preview_toggle_disabling_words_and_object_templates():
    from application.models import pluginLists
    fetch = fetcher({1: templates(("u-1", "file", True), ("u-2", "ip", False))})
    entries = pluginLists.previewToggle([Srv(1)], "object_template", ["u-1", "u-2"], False,
                                        lambda v: v.strip().lower(), fetch=fetch)["servers"]
    assert entries[0]["change"][0]["detail"] == "active → inactive"
    assert entries[0]["unchanged"][0]["detail"] == "already inactive"


def test_preview_toggle_keeps_the_picked_order_and_normalises_galaxy_uuids():
    from application.models import mispOps, pluginLists
    fetch = fetcher({1: galaxies(("AAAAAAAA-0000-0000-0000-000000000001", "One", False),
                                 ("bbbbbbbb-0000-0000-0000-000000000002", "Two", False))})
    picked = ["BBBBBBBB-0000-0000-0000-000000000002", " aaaaaaaa-0000-0000-0000-000000000001 "]
    entries = pluginLists.previewToggle([Srv(1)], "galaxy", picked, True, mispOps.uuidKey, fetch=fetch)["servers"]
    assert [i["key"] for i in entries[0]["change"]] == picked
    assert entries[0]["impossible"] == []


def test_preview_toggle_warninglist_names_are_case_insensitive():
    from application.models import mispOps, pluginLists
    fetch = fetcher({1: warninglists(("List of RFC 1918 CIDR blocks", False))})
    entries = pluginLists.previewToggle([Srv(1)], "warninglist", ["list of rfc 1918 cidr blocks"], True,
                                        mispOps.warninglistKey, fetch=fetch)["servers"]
    assert len(entries[0]["change"]) == 1 and entries[0]["impossible"] == []
    assert entries[0]["change"][0]["label"] == "List of RFC 1918 CIDR blocks"


def test_taxonomy_namespaces_are_case_sensitive():
    from application.models import pluginLists
    fetch = fetcher({1: taxonomies(("tlp", False))})
    entries = pluginLists.previewToggle([Srv(1)], "taxonomy", ["TLP"], True, str.strip, fetch=fetch)["servers"]
    assert [i["key"] for i in entries[0]["impossible"]] == ["TLP"]


# The toggle plugins' previews

@pytest.mark.parametrize("plugin,data", [
    ("ToggleTaxonomy", {"taxonomies_uuid": ["a"]}),
    ("ToggleGalaxy", {"galaxies_uuid": ["a"]}),
    ("ToggleObject", {"template_uuids": ["a"]}),
    ("ToggleWarninglist", {"warninglists": ["a"]}),
])
def test_toggle_previews_need_a_state(plugin, data):
    import importlib
    from application.models.plugins import PreviewError
    instance = getattr(importlib.import_module(f"application.plugins.{plugin}"), plugin)()
    with pytest.raises(PreviewError):
        instance.preview([Srv(1)], dict(data))
    with pytest.raises(PreviewError):
        instance.preview([Srv(1)], dict(data, enabled="2", active="x"))


@pytest.mark.parametrize("plugin,state,key", [
    ("ToggleTaxonomy", "enabled", "taxonomies_uuid"),
    ("ToggleGalaxy", "enabled", "galaxies_uuid"),
    ("ToggleObject", "active", "template_uuids"),
    ("ToggleWarninglist", "enabled", "warninglists"),
])
def test_toggle_previews_need_picks(plugin, state, key):
    import importlib
    from application.models.plugins import PreviewError
    instance = getattr(importlib.import_module(f"application.plugins.{plugin}"), plugin)()
    for picks in ([], ["", "  "], None, "a"):
        with pytest.raises(PreviewError):
            instance.preview([Srv(1)], {state: "1", key: picks})


def patchListing(monkeypatch, answers):
    from application.models import pluginLists
    monkeypatch.setattr(pluginLists, "fetchIndexes", lambda servers, url: fetcher(answers)(servers, url))


def test_taxonomy_preview_end_to_end(monkeypatch):
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    patchListing(monkeypatch, {1: taxonomies(("tlp", False)), 2: taxonomies(("tlp", True))})
    result = ToggleTaxonomy().preview([Srv(1), Srv(2)], {"enabled": "1", "taxonomies_uuid": ["tlp", "tlp", " tlp"]})
    assert [len(e["change"]) for e in result["servers"]] == [1, 0]
    assert [len(e["unchanged"]) for e in result["servers"]] == [0, 1]


def test_galaxy_preview_disable_with_uppercase_pick(monkeypatch):
    from application.plugins.ToggleGalaxy import ToggleGalaxy
    patchListing(monkeypatch, {1: galaxies(("c4e851fa-775f-11e7-8163-b774922098cd", "AP", True))})
    result = ToggleGalaxy().preview([Srv(1)], {"enabled": "0", "galaxies_uuid": ["C4E851FA-775F-11E7-8163-B774922098CD"]})
    assert result["servers"][0]["change"][0]["detail"] == "enabled → disabled"


def test_warninglist_and_object_previews(monkeypatch):
    from application.plugins.ToggleObject import ToggleObject
    from application.plugins.ToggleWarninglist import ToggleWarninglist
    patchListing(monkeypatch, {1: templates(("U-1", "file", False))})
    result = ToggleObject().preview([Srv(1)], {"active": "1", "template_uuids": ["u-1"]})
    assert len(result["servers"][0]["change"]) == 1
    patchListing(monkeypatch, {1: warninglists(("Alpha", True))})
    result = ToggleWarninglist().preview([Srv(1)], {"enabled": "1", "warninglists": ["ALPHA"]})
    assert len(result["servers"][0]["unchanged"]) == 1


# The toggle actions follow the preview's picks

@pytest.fixture()
def acting(monkeypatch):
    """Stands for the mispOps calls the toggle plugins make: records what is set"""
    from application.models import mispOps

    class Acting:
        set = []
    acting = Acting()
    acting.set = []
    server_taxonomies = {"tlp": {"id": 1, "enabled": False}, "pap": {"id": 2, "enabled": False}}
    server_galaxies = {"aaa": {"id": 1, "enabled": False}, "bbb": {"id": 2, "enabled": False}}
    server_templates = {"aaa": {"id": 1, "active": False}, "bbb": {"id": 2, "active": False}}
    wl = {"alpha": {"id": 1, "name": "Alpha", "enabled": False}, "beta": {"id": 2, "name": "Beta", "enabled": False}}
    monkeypatch.setattr(mispOps, "taxonomies", lambda server: server_taxonomies)
    monkeypatch.setattr(mispOps, "setTaxonomyEnabled", lambda s, i, e: acting.set.append(("tax", i, e)))
    monkeypatch.setattr(mispOps, "galaxies", lambda server: server_galaxies)
    monkeypatch.setattr(mispOps, "setGalaxyEnabled", lambda s, i, e: acting.set.append(("gal", i, e)))
    monkeypatch.setattr(mispOps, "objectTemplates", lambda server: server_templates)
    monkeypatch.setattr(mispOps, "setObjectTemplateActive", lambda s, u, a, t=None: acting.set.append(("obj", u, a)))

    def setWl(server, ids, enabled):
        acting.set.append(("wl", tuple(ids), enabled))
        for w in wl.values():
            if w["id"] in ids:
                w["enabled"] = enabled
        return "ok"
    monkeypatch.setattr(mispOps, "warninglists", lambda server: {k: dict(v) for k, v in wl.items()})
    monkeypatch.setattr(mispOps, "setWarninglistsEnabled", setWl)
    return acting


def test_taxonomy_action_acts_only_on_the_picks(acting):
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    server = Srv(1)
    data = {"enabled": "1", "taxonomies_uuid": ["tlp", "pap"], "preview_selection": {"1": ["pap"]}}
    response = ToggleTaxonomy().action(server, data)
    assert acting.set == [("tax", 2, True)] and response.status == "success"
    acting.set.clear()
    ToggleTaxonomy().action(server, {"enabled": "1", "taxonomies_uuid": ["tlp", "pap"]})
    assert acting.set == [("tax", 1, True), ("tax", 2, True)]


def test_taxonomy_action_with_an_empty_selection_does_nothing(acting):
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    ToggleTaxonomy().action(Srv(1), {"enabled": "1", "taxonomies_uuid": ["tlp"], "preview_selection": {"2": ["tlp"]}})
    assert acting.set == []


def test_selection_never_adds_what_was_not_asked(acting):
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    ToggleTaxonomy().action(Srv(1), {"enabled": "1", "taxonomies_uuid": ["tlp"],
                                     "preview_selection": {"1": ["tlp", "pap"]}})
    assert acting.set == [("tax", 1, True)]


def test_galaxy_action_follows_the_selection(acting):
    from application.plugins.ToggleGalaxy import ToggleGalaxy
    server = Srv(1)
    ToggleGalaxy().action(server, {"enabled": "1", "galaxies_uuid": ["AAA", "bbb"], "preview_selection": {"1": ["bbb"]}})
    assert acting.set == [("gal", 2, True)]
    acting.set.clear()
    ToggleGalaxy().action(server, {"enabled": "0", "galaxies_uuid": ["AAA", "bbb"]})
    assert acting.set == [("gal", 1, False), ("gal", 2, False)]


def test_object_action_follows_the_selection(acting):
    from application.plugins.ToggleObject import ToggleObject
    server = Srv(1)
    ToggleObject().action(server, {"active": "1", "template_uuids": ["aaa", "bbb"], "preview_selection": {"1": ["aaa"]}})
    assert acting.set == [("obj", "aaa", True)]
    acting.set.clear()
    ToggleObject().action(server, {"active": "1", "template_uuids": ["aaa", "bbb"]})
    assert [s[1] for s in acting.set] == ["aaa", "bbb"]


def test_warninglist_action_follows_the_selection(acting):
    from application.plugins.ToggleWarninglist import ToggleWarninglist
    server = Srv(1)
    response = ToggleWarninglist().action(server, {"enabled": "1", "warninglists": ["Alpha", "Beta"],
                                                   "preview_selection": {"1": ["Beta"]}})
    assert acting.set == [("wl", (2,), True)] and response.status == "success"
    acting.set.clear()
    ToggleWarninglist().action(server, {"enabled": "1", "warninglists": ["Alpha", "Beta"]})
    # Beta was enabled by the first run (the fake keeps state): only Alpha is left to change
    assert acting.set == [("wl", (1,), True)]


def test_warninglist_action_with_nothing_selected_asks_for_a_pick(acting):
    from application.plugins.ToggleWarninglist import ToggleWarninglist
    response = ToggleWarninglist().action(Srv(1), {"enabled": "1", "warninglists": ["Alpha"],
                                                   "preview_selection": {"1": []}})
    assert acting.set == [] and response.status != "success"


# The route

@pytest.fixture()
def previewing(monkeypatch):
    import application

    class Previewable(FakePlugin):
        def __init__(self):
            super().__init__()
            self.seen = []
            self.raises = None

        def preview(self, servers, data):
            self.seen.append(([s.id for s in servers], data))
            if self.raises:
                raise self.raises
            from application.models.plugins import previewEntry
            return {"servers": [previewEntry(s) for s in servers]}

    previewable = Previewable()
    entries = [entry("plain", "Plain", FakePlugin()), entry("prev", "Prev", previewable),
               entry("noact", "Noact", FakePlugin())]
    entries[0]["features"] = dict(entries[0]["features"], preview=False)
    entries[1]["features"] = dict(entries[1]["features"], preview=True)
    entries[2]["features"] = dict(entries[2]["features"], preview=True, action=False)
    monkeypatch.setattr(application, "loadedPlugins", entries)
    return previewable


def post(client, auth_headers, user, plugin, body):
    return client.post(f"/plugins/preview/{plugin}", json=body, headers=auth_headers(user))


def test_route_happy_path(db, client, auth_headers, owner, previewing, enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[1].id, servers[0].id],
                                                         "data": {"x": 1}})
    assert response.status_code == 200
    assert [e["server_id"] for e in response.get_json()["servers"]] == [servers[1].id, servers[0].id]
    assert previewing.seen == [([servers[1].id, servers[0].id], {"x": 1})]
    assert jobsOf(user) == []  # A preview makes no job


def test_route_data_defaults_to_an_empty_object(db, client, auth_headers, owner, previewing, enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    assert post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id]}).status_code == 200
    assert post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id], "data": None}).status_code == 200
    assert previewing.seen[0][1] == {} and previewing.seen[1][1] == {}


def test_route_unknown_or_unpreviewable_plugins_are_404(db, client, auth_headers, owner, previewing, enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user, "prev", "plain", "noact")
    for plugin in ("nope", "plain", "noact"):
        assert post(client, auth_headers, user, plugin, {"server_ids": [servers[0].id]}).status_code == 404


def test_route_needs_the_plugin_enabled(db, client, auth_headers, owner, previewing, enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user)
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id]})
    assert response.status_code == 403 and previewing.seen == []


def test_route_needs_a_token(db, client, previewing):
    assert client.post("/plugins/preview/prev", json={"server_ids": [1]}).status_code in (401, 403)


@pytest.mark.parametrize("data", ["text", [1], 5])
def test_route_data_must_be_an_object(db, client, auth_headers, owner, previewing, enable_plugins, data):
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id], "data": data})
    assert response.status_code == 400 and previewing.seen == []


@pytest.mark.parametrize("ids", [None, [], "1", [True], ["1"], [1.5]])
def test_route_bad_server_ids_are_400(db, client, auth_headers, owner, previewing, enable_plugins, ids):
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    body = {"data": {}} if ids is None else {"server_ids": ids, "data": {}}
    assert post(client, auth_headers, user, "prev", body).status_code == 400


def test_route_refuses_servers_of_another_user_and_unknown_ones(db, client, auth_headers, owner, previewing,
                                                                enable_plugins, make_user):
    from application.DBModels import Fleet, Server
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    other = make_user(f"other-{uuid.uuid4().hex[:8]}@test.test")
    otherFleet = Fleet(name="O", description="", user_id=other.id, timestamp=1)
    db.session.add(otherFleet)
    db.session.commit()
    theirs = Server(name="theirs", url="https://theirs.test", user_id=other.id, fleet_id=otherFleet.id)
    theirs.authkey = "k"
    db.session.add(theirs)
    db.session.commit()
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id, theirs.id]})
    assert response.status_code == 404 and previewing.seen == []
    assert post(client, auth_headers, user, "prev", {"server_ids": [999999]}).status_code == 404


def test_route_preview_error_is_400_with_its_message(db, client, auth_headers, owner, previewing, enable_plugins):
    from application.models.plugins import PreviewError
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    previewing.raises = PreviewError("Fill the form")
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id]})
    assert (response.status_code, response.get_json()) == (400, {"error": "Fill the form"})


def test_route_unexpected_exception_is_500(db, client, auth_headers, owner, previewing, enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user, "prev")
    previewing.raises = RuntimeError("kaboom")
    response = post(client, auth_headers, user, "prev", {"server_ids": [servers[0].id]})
    assert response.status_code == 500 and "kaboom" in response.get_json()["error"]


def test_route_with_a_toggle_plugin_and_a_faked_listing(db, client, auth_headers, owner, enable_plugins, monkeypatch):
    import application
    from application.models import pluginLists
    from application.plugins.ToggleTaxonomy import ToggleTaxonomy
    user, fleet, servers = owner
    enable_plugins(user, "toggle-taxonomy")
    instance = ToggleTaxonomy()
    item = {"id": "toggle-taxonomy", "name": "Toggle Taxonomy", "description": "", "icon": "", "action_parameters": [],
            "filename": "ToggleTaxonomy", "features": instance.introspection(), "instance": instance}
    monkeypatch.setattr(application, "loadedPlugins", [item])
    answers = {servers[0].id: taxonomies(("tlp", False)), servers[1].id: taxonomies(("pap", False))}
    monkeypatch.setattr(pluginLists, "fetchIndexes", lambda srv, url: fetcher(answers)(srv, url))
    body = {"server_ids": [s.id for s in servers], "data": {"enabled": "1", "taxonomies_uuid": ["tlp"]}}
    response = post(client, auth_headers, user, "toggle-taxonomy", body)
    assert response.status_code == 200
    first, second = response.get_json()["servers"]
    assert len(first["change"]) == 1 and len(second["impossible"]) == 1
    body["data"] = {"taxonomies_uuid": ["tlp"]}
    assert post(client, auth_headers, user, "toggle-taxonomy", body).status_code == 400
