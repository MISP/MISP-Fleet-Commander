"""Plugins that could do harm without being asked to: switch Live Mode off on an empty form, wipe the push filters of
sync connections, show the passwords of imported users, offer an update that updated nothing"""
import json

import pytest

from test_plugin_failures import UNREACHABLE, Answer, Server, stub


@pytest.fixture(autouse=True)
def _app(app):
    return app


# Live Mode

@pytest.mark.parametrize("value", [None, "", "maybe", "  "])
def test_live_mode_is_never_switched_off_without_being_asked(monkeypatch, value):
    from application.models import mispOps
    from application.plugins import LiveMode as module
    posted = []
    stub(monkeypatch, mispOps, post=lambda *a: posted.append(a) or Answer(200, {"saved": True}))
    response = module.LiveMode().action(Server(), {"enabled": value}).response()
    assert response["status"] == "error"
    assert response["error"] == ["Choose whether Live Mode must be ON or OFF"]
    assert posted == []


@pytest.mark.parametrize("value, expected", [("0", False), ("1", True), ("on", True), ("OFF", False),
                                             (True, True), (False, False)])
def test_live_mode_reads_what_was_chosen(value, expected):
    from application.plugins.LiveMode import LiveMode
    assert LiveMode.chosenState(value) is expected


# Modify Sync Connection

LINKS = [
    {"Server": {"id": 3, "name": "Central", "url": "https://central.example", "push_rules": '{"orgs": {"OR": ["7"]}}'}},
    {"Server": {"id": 4, "name": "Partner", "url": "https://PARTNER.example", "push_rules": ""}},
    {"Server": {"id": 5, "name": "Lab", "url": "https://lab.test", "push_rules": None}},
]


@pytest.fixture()
def misp(monkeypatch):
    """The sync plugin's MISP: the server index (with the arguments it was read with) and the edits it gets"""
    from application.plugins import ModifySyncConnection as module
    calls = {"get": [], "post": []}

    def get(server, url, *args, **kwargs):
        calls["get"].append((url, kwargs.get("nocache")))
        return [dict(link, Server=dict(link["Server"])) for link in LINKS]

    def post(server, url, data=None, **kwargs):
        calls["post"].append((url, dict(data)))
        return calls.get("answer", Answer(200, {"Server": {"id": 1}}))
    monkeypatch.setattr(module, "mispGetRequest", get)
    monkeypatch.setattr(module, "mispPostRequest", post)
    return calls


def sync(data):
    from application.plugins.ModifySyncConnection import ModifySyncConnection
    return ModifySyncConnection().action(Server(), data).response()


@pytest.mark.parametrize("data, error", [
    ({"url_index_filters": "", "payload": '{"push": 1}'},
     "Give part of the name or URL of the sync connections to change, or `*` for all of them"),
    ({"url_index_filters": "  ", "payload": '{"push": 1}'},
     "Give part of the name or URL of the sync connections to change, or `*` for all of them"),
    ({"url_index_filters": "central", "payload": "{push: 1}"}, None),
    ({"url_index_filters": "central", "payload": "[1]"},
     'The JSON must be an object holding the fields to change, such as {"push": 1}'),
    ({"url_index_filters": "central", "payload": "{}"},
     'The JSON must be an object holding the fields to change, such as {"push": 1}'),
])
def test_sync_changes_need_a_target_and_changes(misp, data, error):
    response = sync(data)
    assert response["status"] == "error"
    if error is not None:
        assert response["error"] == [error]
    else:
        assert response["error"][0].startswith("Invalid JSON")
    assert misp["get"] == [] and misp["post"] == []


def test_each_connection_keeps_its_own_push_filters(misp):
    response = sync({"url_index_filters": "*", "payload": '{"push": 1}'})
    assert misp["get"] == [("/servers/index", True)]  # Every link, never from the cache
    assert misp["post"] == [
        ("/servers/edit/3", {"push": 1, "push_rules": '{"orgs": {"OR": ["7"]}}'}),
        ("/servers/edit/4", {"push": 1, "push_rules": '{"tags": []}'}),
        ("/servers/edit/5", {"push": 1, "push_rules": '{"tags": []}'}),
    ]
    assert response["status"] == "success"
    assert response["data"]["data"]["successes"] == ["Central", "Partner", "Lab"]
    assert response["data"]["message"] == "Successfully changed 3 sync connections."


def test_push_rules_given_are_applied_as_given(misp):
    sync({"url_index_filters": "central", "payload": '{"push_rules": "{\\"tags\\": {\\"OR\\": [\\"tlp:white\\"]}}"}'})
    assert misp["post"] == [("/servers/edit/3", {"push_rules": '{"tags": {"OR": ["tlp:white"]}}'})]


def test_the_filter_is_encoded_and_matched_without_case(misp):
    response = sync({"url_index_filters": "partner.EXAMPLE", "payload": '{"pull": 0}'})
    assert misp["get"] == [("/servers/index/search:partner.EXAMPLE", True)]
    assert [url for url, data in misp["post"]] == ["/servers/edit/4"]
    assert response["data"]["data"]["successes"] == ["Partner"]

    misp["get"].clear()
    sync({"url_index_filters": "a b/c", "payload": '{"pull": 0}'})
    assert misp["get"] == [("/servers/index/search:a%20b%2Fc", True)]


def test_no_matching_connection_changes_nothing(misp):
    response = sync({"url_index_filters": "nowhere", "payload": '{"pull": 0}'})
    assert response["status"] == "success"
    assert response["data"]["message"] == "No sync connection matches `nowhere`: nothing changed."
    assert misp["post"] == []


def test_a_refused_change_names_its_connection(misp):
    misp["answer"] = Answer(200, {"saved": False, "errors": {"url": ["Invalid URL"]}})
    response = sync({"url_index_filters": "lab", "payload": '{"url": "nope"}'})
    assert response["status"] == "fail"
    assert response["error"] == ["Lab - url: Invalid URL"]


# Mass User Import

def users(payload, notify="0"):
    from application.plugins.MassUserImport import MassUserImport
    return MassUserImport().action(Server(), {"payload": payload, "notify": notify}).response()


@pytest.fixture()
def directory(monkeypatch):
    """A server with two organisations and two roles, recording what is listed and the users created"""
    from application.models import mispOps
    from application.plugins import MassUserImport as module
    calls = {"listed": [], "created": []}

    def get(server, url, *rest):
        calls["listed"].append(url)
        if url.startswith("/organisations/index"):
            return Answer(200, [{"Organisation": {"id": "1", "uuid": "AAAA-1", "name": "CIRCL"}},
                                {"Organisation": {"id": "8", "uuid": "bbbb-2", "name": "Partner CERT"}}])
        return Answer(200, [{"Role": {"id": "3", "name": "User"}}, {"Role": {"id": "4", "name": "Org Admin"}}])
    stub(monkeypatch, mispOps, get=get)
    monkeypatch.setattr(module, "mispPostRequest",
                        lambda server, url, data=None, **kwargs: calls["created"].append(data) or Answer(200, {"User": {"id": 9}}))
    return calls


def test_organisations_and_roles_are_found_by_name_or_uuid_on_each_server(directory):
    response = users("email,password,organisation,role\n"
                     "\n"
                     "a@x.test,Secret-Password-1234,circl,org admin\n"
                     "b@x.test,,BBBB-2,3\n"
                     "c@x.test\n")
    assert response["status"] == "success"
    assert response["data"]["data"]["successes"] == ["a@x.test", "b@x.test", "c@x.test"]
    assert directory["created"] == [
        {"email": "a@x.test", "password": "Secret-Password-1234", "change_pw": 0, "org_id": 1, "role_id": 4},
        {"email": "b@x.test", "org_id": 8, "role_id": 3},  # No password: MISP generates one
        {"email": "c@x.test"},  # MISP's defaults
    ]
    assert directory["listed"] == ["/organisations/index/scope:all", "/roles/index"]


def test_ids_alone_list_nothing_and_notify_is_passed(directory):
    response = users("a@x.test,,12,3", notify="1")
    assert response["status"] == "success"
    assert directory["listed"] == []
    assert directory["created"] == [{"email": "a@x.test", "org_id": 12, "role_id": 3, "notify": 1}]


def test_bad_lines_are_reported_without_quoting_them(directory):
    response = users("not-an-email,Secret-Password-1234,CIRCL,User\n"
                     "d@x.test,Secret-Password-1234,Nowhere,User\n"
                     "e@x.test,p,CIRCL,User,extra\n"
                     "f@x.test,,CIRCL,Nobody\n"
                     "g@x.test,,CIRCL,User\n")
    assert response["status"] == "success"
    assert response["data"]["data"]["successes"] == ["g@x.test"]
    assert response["error"] == [
        "Line 1 - The first value must be an email address",
        "Line 3 - 5 values, expected at most 4: email,password,organisation,role",
        "d@x.test - No organisation `Nowhere` on this server",
        "f@x.test - No role `Nobody` on this server",
    ]
    assert "Secret-Password-1234" not in json.dumps(response)


def test_nothing_to_import(directory):
    assert users("")["error"] == ["No user to import: one per line, email,password,organisation,role"]
    assert users("email,password,organisation,role\n")["status"] == "error"
    assert directory["created"] == []


def test_a_server_whose_organisations_cannot_be_listed_fails(monkeypatch):
    from application.models import mispOps
    stub(monkeypatch, mispOps, get=UNREACHABLE)
    response = users("a@x.test,,CIRCL,")
    assert response["status"] == "fail"
    assert response["error"] == ["Could not list the organisations: Server unreachable"]


def test_passwords_are_hidden_from_the_job_but_kept_to_run_it(monkeypatch):
    import application
    from application.models import jobs
    from application.plugins.MassUserImport import MassUserImport
    plugin = MassUserImport()
    monkeypatch.setattr(application, "loadedPlugins", [{"id": plugin.id, "instance": plugin}])
    payload = 'email,password,organisation,role\na@x.test,"Pass,word-1234",CIRCL,User\nb@x.test,,CIRCL,User\n'
    params = {"plugin_id": plugin.id, "data": {"payload": payload, "notify": "0"}}
    shown = jobs.shownParams("plugin_action", params)
    assert shown["data"]["payload"] == "email,password,organisation,role\na@x.test,***,CIRCL,User\nb@x.test,,CIRCL,User\n"
    assert params["data"]["payload"] == payload  # What the job runs with is untouched

    # A plugin without its own secrets is shown as redacted by field name only
    assert jobs.shownParams("plugin_action", {"plugin_id": "other", "data": {"authkey": "k", "x": 1}}) == \
        {"plugin_id": "other", "data": {"authkey": "***", "x": 1}}


def test_a_hidden_password_is_not_set_as_the_password(directory):
    response = users("a@x.test,***,CIRCL,User")
    assert response["status"] == "fail"
    assert response["error"] == ["a@x.test - Its password was not kept: give it again"]
    assert response["data"]["message"] == "Could not create any users. 1 users could not be created"
    assert directory["created"] == []


# Up-To-Date

class Known(Server):
    uuid = "u-1"


def test_up_to_date_offers_no_update_and_asks_no_server(monkeypatch):
    from application import redisModel
    from application.plugins import UpToDate as module
    plugin = module.UpToDate()
    assert plugin.introspection()["quickAction"] is False

    monkeypatch.setattr(redisModel, "getServerStatus", lambda uuid: {"version": "2.5.1"} if uuid == "u-1" else None)
    monkeypatch.setattr(module, "latest_release", lambda: "v2.5.2")
    view = plugin.index(Known()).response()
    assert view["data"]["text"] == "2.5.1" and view["data"]["variant"] == "danger"

    monkeypatch.setattr(redisModel, "getServerStatus", lambda uuid: None)
    assert plugin.index(Known()).response()["data"]["variant"] == "secondary"  # Never tested yet


# Object templates: MISP only flips them

def test_a_template_flipped_the_wrong_way_is_reported(monkeypatch):
    from application.models import mispOps as ops
    from test_misp_ops import TEMPLATES
    stub(monkeypatch, ops, get=TEMPLATES, post=Answer(200, {"saved": True, "success": "Template disabled."}))
    with pytest.raises(ops.MispOpError) as error:
        ops.setObjectTemplateActive(Server(), "u-inactive", True)
    assert error.value.message == "MISP reports the template inactive: it changed in the meantime, run the action again"

    stub(monkeypatch, ops, get=TEMPLATES, post=Answer(200, {"saved": True, "success": "Template activated."}))
    assert ops.setObjectTemplateActive(Server(), "u-inactive", True) is True


# Galaxy Import, Query Organisation

@pytest.mark.parametrize("payload", ["", "not json", "{}", "[]", "3"])
def test_galaxy_import_needs_clusters(monkeypatch, payload):
    from application.plugins import GalaxyImport as module
    posted = []
    stub(monkeypatch, module, post=lambda *a: posted.append(a))
    assert module.GalaxyImport().action(Server(), {"payload": payload}).response()["status"] == "error"
    assert posted == []


def test_query_organisation_encodes_the_name(monkeypatch):
    from application.plugins import QueryOrganisation as module
    asked = []
    stub(monkeypatch, module, get=lambda server, url, *rest: asked.append(url) or Answer(200, {"Organisation": {"name": "A/B"}}))
    module.QueryOrganisation().action(Server(), {"org_name_or_uuid": " A/B CERT "})
    assert asked == ["/organisations/view/A%2FB%20CERT"]
