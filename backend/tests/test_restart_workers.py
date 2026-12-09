"""Dead workers can be fixed from MFC: the issue offers the Restart Dead Workers plugin, which asks MISP to restart them
and checks that they run again"""
import copy

import pytest

from test_health import SNAPSHOT, evaluate, queueWith, snapshot
from test_plugin_failures import UNREACHABLE, Answer, Server, stub


@pytest.fixture(autouse=True)
def _app(app):
    return app


def workers(**queues):
    """MISP's `/servers/getWorkers`: every watched queue with one live worker, unless given"""
    answer = {name: queueWith(1, 0, 0) for name in ("cache", "default", "prio", "update", "email")}
    answer.update(controls=1, proc_accessible=True, scheduler=queueWith(1, 0, 0))
    answer.update({name: queueWith(total, dead, 0) for name, (total, dead) in queues.items()})
    return Answer(200, answer)


class FakeMisp:
    """Answers the workers as listed in `readings`, one per read; the last one stays"""
    def __init__(self, *readings, restart=None):
        self.readings, self.posted = list(readings), []
        self.restart = restart or Answer(200, {"saved": True, "success": True, "message": "Restarting workers."})

    def get(self, server, url, *rest):
        assert url == "/servers/getWorkers"
        return self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]

    def post(self, server, url, data):
        self.posted.append(url)
        return self.restart


@pytest.fixture()
def plugin(monkeypatch):
    from application.plugins import RestartDeadWorkers as module
    now = [0.0]
    monkeypatch.setattr(module, "clock", lambda: now[0])
    monkeypatch.setattr(module, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    return module


def run(monkeypatch, plugin, misp, quick=True):
    from application.models import mispOps
    stub(monkeypatch, mispOps, get=misp.get, post=misp.post)
    instance = plugin.RestartDeadWorkers()
    return (instance.quickAction if quick else instance.action)(Server(), {}).response()


def test_dead_workers_are_restarted_and_checked(monkeypatch, plugin):
    misp = FakeMisp(workers(default=(2, 2), prio=(1, 1)), workers(default=(2, 1)), workers())
    response = run(monkeypatch, plugin, misp)
    assert misp.posted == ["/servers/restartDeadWorkers"]
    assert response["status"] == "success" and "error" not in response
    assert response["data"]["message"] == "Restarted 3 dead workers: default, prio."


def test_nothing_is_restarted_without_dead_workers(monkeypatch, plugin):
    # The scheduler is not a queue the health rule watches
    misp = FakeMisp(workers(scheduler=(1, 1)))
    response = run(monkeypatch, plugin, misp, quick=False)
    assert misp.posted == []
    assert (response["status"], response["data"]["message"]) == ("success", "No dead worker: nothing to restart.")


def test_workers_still_dead_after_the_wait_are_reported(monkeypatch, plugin):
    misp = FakeMisp(workers(default=(2, 2), email=(1, 1)), workers(default=(2, 1)))
    response = run(monkeypatch, plugin, misp)
    assert response["status"] == "success"  # With an error: a failed result for the job
    assert response["data"]["message"] == "Restarted 2 of 3 dead workers."
    assert response["error"] == ["Still dead after 20 s: default (1)"]

    misp = FakeMisp(workers(default=(1, 1)))
    response = run(monkeypatch, plugin, misp)
    assert response["status"] == "fail" and response["data"]["message"] == "None of the 1 dead worker restarted."


def test_failures_are_reported(monkeypatch, plugin):
    off = FakeMisp(Answer(200, ["Background jobs not enabled"]))
    response = run(monkeypatch, plugin, off)
    assert response["error"] == ["Background jobs not enabled: MISP has no workers to restart"] and off.posted == []

    refused = FakeMisp(workers(default=(1, 1)), restart=Answer(403, {"message": "Not allowed"}, "Forbidden"))
    response = run(monkeypatch, plugin, refused)
    assert response["error"] == ["Could not restart the workers: HTTP 403 Forbidden: Not allowed"]

    gone = FakeMisp(workers(default=(1, 1)), UNREACHABLE)
    response = run(monkeypatch, plugin, gone)
    assert response["status"] == "fail"
    assert response["error"] == ["Could not check that they run again: Could not read the workers: Server unreachable"]


# The issue offers the fix

def deadDefault():
    data = copy.deepcopy(SNAPSHOT["query_result"]["serverSettings"]["workers"])
    data["default"] = queueWith(2, 1, 0)
    return snapshot(workers=data)


def test_a_dead_worker_issue_offers_the_restart_when_the_plugin_is_loaded(monkeypatch, app):
    import application
    from application.plugins.RestartDeadWorkers import RestartDeadWorkers
    plugin = RestartDeadWorkers()
    monkeypatch.setattr(application, "loadedPlugins", [{"id": plugin.id, "name": plugin.name, "instance": plugin,
                                                        "features": plugin.introspection()}])
    [issue] = [i for i in evaluate(deadDefault()) if i.rule == "workers_dead"]
    assert issue.fix == {"plugin": "restart-dead-workers", "plugin_name": "Restart Dead Workers",
                         "label": "Restart dead workers"}
    assert issue.action == {"kind": "open_tab", "target": "diagnostic"}  # Still there to look first
    assert issue.to_dict()["fix"] == issue.fix

    monkeypatch.setattr(application, "loadedPlugins", [])
    [issue] = [i for i in evaluate(deadDefault()) if i.rule == "workers_dead"]
    assert issue.fix is None
