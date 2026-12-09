"""A plugin runs only for the users who enabled it, however it is asked for: the plugin routes, the jobs API, a retry,
or a job that runs after the plugin was turned off"""

import uuid

import pytest

NOT_ENABLED = "Plugin `Fake` is not enabled: enable it on the Plugins page first"


class FakePlugin:
    def __init__(self):
        self.calls = []

    def action(self, server, data):
        from application.models.plugins import SuccessPluginResponse
        self.calls.append(("action", server.id))
        return SuccessPluginResponse({"message": "acted"})

    def quickAction(self, server, data):
        from application.models.plugins import SuccessPluginResponse
        self.calls.append(("quick", server.id))
        return SuccessPluginResponse({"message": "quick"})

    def index(self, server):
        from application.models.plugins import SuccessPluginResponse
        return SuccessPluginResponse({"value": "fake"})

    def view(self, server):
        from application.models.plugins import SuccessPluginResponse
        return SuccessPluginResponse({"value": "fake"})

    def notifications(self, server):
        from application.models.plugins import SuccessPluginResponse
        return SuccessPluginResponse([])

    def actionParameters(self, servers):
        return {"action_parameters": [], "listed": len(servers), "unlisted": []}


def entry(pluginId, name, instance):
    features = {"action": True, "quickAction": True, "index": True, "view": True, "notifications": True,
                "dynamicParameters": True}
    return {"id": pluginId, "name": name, "description": "", "icon": "", "action_parameters": [], "filename": name,
            "features": features, "instance": instance, "quickActionMeta": {"quickActionName": f"{name} now",
                                                                            "quickActionIcon": "", "quickActionVariant": ""}}


@pytest.fixture()
def plugins(monkeypatch):
    import application
    fake, other = FakePlugin(), FakePlugin()
    monkeypatch.setattr(application, "loadedPlugins", [entry("fake", "Fake", fake), entry("other", "Other", other)])
    return fake, other


@pytest.fixture()
def owner(db, make_user):
    from application.DBModels import Fleet, Server
    user = make_user(f"enabling-{uuid.uuid4().hex[:8]}@test.test")
    fleet = Fleet(name="Enabling", description="", user_id=user.id, timestamp=1)
    db.session.add(fleet)
    db.session.commit()
    servers = []
    for i in range(2):
        server = Server(name=f"enabling-{i}", url=f"https://enabling-{i}.test", user_id=user.id, fleet_id=fleet.id)
        server.authkey = "key"
        db.session.add(server)
        servers.append(server)
    db.session.commit()
    return user, fleet, servers


@pytest.fixture()
def queued(monkeypatch):
    from application.workers import tasks
    calls = []
    monkeypatch.setattr(tasks, "runJob", lambda job_id: calls.append(job_id))
    return calls


def jobsOf(user):
    from application.DBModels import Job
    return Job.query.filter_by(user_id=user.id).all()


# The plugin routes

@pytest.mark.parametrize("route", ["doAction", "doQuickAction"])
def test_a_plugin_the_user_did_not_enable_does_not_run(db, client, auth_headers, owner, plugins, enable_plugins,
                                                        route):
    user, fleet, servers = owner
    fake, other = plugins
    enable_plugins(user, "other")
    response = client.post(f"/plugins/{route}/{servers[0].id}/fake", json={}, headers=auth_headers(user))
    assert response.status_code == 403
    assert response.get_json() == {"status": "fail", "data": {}, "error": [NOT_ENABLED]}
    assert fake.calls == [] and jobsOf(user) == []

    enable_plugins(user, "fake")
    response = client.post(f"/plugins/{route}/{servers[0].id}/fake", json={}, headers=auth_headers(user))
    assert response.status_code == 200 and response.get_json()["status"] == "success"
    assert len(fake.calls) == 1 and len(jobsOf(user)) == 1


def test_action_parameters_of_a_plugin_not_enabled_are_refused(db, client, auth_headers, owner, plugins,
                                                               enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user)
    response = client.post("/plugins/actionParameters/fake", json={"server_ids": [servers[0].id]},
                           headers=auth_headers(user))
    assert (response.status_code, response.get_json()) == (403, {"error": NOT_ENABLED})
    # An unknown plugin stays a 404
    assert client.post("/plugins/actionParameters/nope", json={"server_ids": [servers[0].id]},
                       headers=auth_headers(user)).status_code == 404

    enable_plugins(user, "fake")
    response = client.post("/plugins/actionParameters/fake", json={"server_ids": [servers[0].id]},
                           headers=auth_headers(user))
    assert response.status_code == 200 and response.get_json()["listed"] == 1


def test_values_and_notifications_come_from_enabled_plugins_only(db, client, auth_headers, owner, plugins,
                                                                 enable_plugins):
    user, fleet, servers = owner
    enable_plugins(user, "other")
    headers = auth_headers(user)
    indexValues = client.get(f"/plugins/indexValues/{fleet.id}", headers=headers).get_json()
    assert {pluginId for values in indexValues.values() for pluginId in values} == {"other"}
    assert set(client.get(f"/plugins/viewValues/{servers[0].id}", headers=headers).get_json()) == {"other"}
    assert set(client.get(f"/plugins/notifications/{servers[0].id}", headers=headers).get_json()) == {"other"}
    # The Plugins page still lists every plugin, so that the user can enable them
    assert {plugin["id"] for plugin in client.get("/plugins/index", headers=headers).get_json()} == {"fake", "other"}


# The jobs API

def test_a_job_of_a_plugin_not_enabled_is_refused(db, client, auth_headers, owner, plugins, enable_plugins, queued):
    user, fleet, servers = owner
    enable_plugins(user)
    for kind in ("plugin_action", "plugin_quick_action"):
        response = client.post("/jobs", json={"kind": kind, "server_ids": [servers[0].id],
                                              "params": {"plugin_id": "fake"}}, headers=auth_headers(user))
        assert response.status_code == 403 and response.get_json()["message"] == NOT_ENABLED
    assert jobsOf(user) == [] and queued == []


def test_a_retry_after_the_plugin_was_turned_off_is_refused(db, client, auth_headers, owner, plugins, enable_plugins,
                                                            queued):
    import application.models.jobs as jobModel
    user, fleet, servers = owner
    job = jobModel.create(user, "plugin_action", servers, params={"plugin_id": "fake", "data": {}}, title="Fake")
    jobModel.recordResult(job.results[0], "error")
    jobModel.recordResult(job.results[1], "ok")
    jobModel.finish(job)
    enable_plugins(user)
    response = client.post(f"/jobs/{job.id}/retry", headers=auth_headers(user))
    assert response.status_code == 403 and response.get_json()["message"] == NOT_ENABLED

    enable_plugins(user, "fake")
    assert client.post(f"/jobs/{job.id}/retry", headers=auth_headers(user)).status_code == 202


def test_a_job_that_runs_after_the_plugin_was_turned_off_fails_without_running_it(db, owner, plugins,
                                                                                 enable_plugins):
    import application.models.jobUnits as jobUnits
    user, fleet, servers = owner
    fake, other = plugins
    enable_plugins(user, "other")
    for unit in (jobUnits.pluginActionUnit, jobUnits.pluginQuickActionUnit):
        result = unit(servers[0], {"plugin_id": "fake", "data": {}})
        assert (result.ok, result.summary) == (False, NOT_ENABLED)
    assert fake.calls == []


# Enabling

def test_only_loaded_plugins_can_be_enabled(db, client, auth_headers, owner, plugins, enable_plugins):
    user, fleet, servers = owner
    headers = auth_headers(user)
    enable_plugins(user)
    assert client.post("/user-settings/toggle-plugin/nope", headers=headers).status_code == 404
    response = client.post("/user-settings/toggle-plugin/fake", headers=headers)
    assert (response.status_code, response.get_json()) == (200, ["fake"])

    # A plugin removed since the user enabled it can still be turned off
    enable_plugins(user, "fake", "removed")
    response = client.post("/user-settings/toggle-plugin/removed", headers=headers)
    assert (response.status_code, response.get_json()) == (200, ["fake"])
