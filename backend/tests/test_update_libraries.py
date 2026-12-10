"""Update Libraries: one MISP update per library, never forced, with MISP's messages summarised per library"""
import pytest

from test_plugin_failures import UNREACHABLE, Answer, Server, stub


@pytest.fixture(autouse=True)
def _app(app):
    return app


def saved(message):
    """MISP's `saveSuccessResponse`"""
    return Answer(200, {"saved": True, "success": True, "name": message, "message": message, "url": "/x"})


def templates(versions):
    return Answer(200, [{"ObjectTemplate": {"id": str(i + 1), "uuid": uuid, "name": uuid, "version": str(version),
                                            "active": True}}
                        for i, (uuid, version) in enumerate(versions.items())])


class FakeMisp:
    def __init__(self, answers, templatesBefore=None, templatesAfter=None):
        self.answers, self.posted, self.timeouts = answers, [], []
        self.templates = [templatesBefore or {"u1": 1}, templatesAfter or templatesBefore or {"u1": 1}]

    def get(self, server, url, *rest):
        assert url == "/objectTemplates/index/all"
        return templates(self.templates[0] if not any(u == "/objectTemplates/update" for u in self.posted)
                         else self.templates[1])

    def post(self, server, url, data):
        self.posted.append(url)
        answer = self.answers.get(url, saved("done"))
        return answer(url) if callable(answer) else answer


def raw(answer):
    """What `mispRawRequest` gives: a response (redirects not followed) or an error dict"""
    if not isinstance(answer, dict):
        answer.is_redirect = 300 <= answer.status_code < 400
    return answer


def run(monkeypatch, misp, libraries=None):
    from application.models import mispOps
    from application.plugins.UpdateLibraries import UpdateLibraries
    stub(monkeypatch, mispOps, get=misp.get)
    monkeypatch.setattr(mispOps, "mispRawRequest",
                        lambda server, method, url, data=None, **k: raw(misp.post(server, url, data)))
    data = {"libraries": libraries} if libraries is not None else {}
    return UpdateLibraries().action(Server(), data).response()


ALL = ["taxonomies", "galaxies", "object_templates", "warninglists", "noticelists"]


def test_each_library_is_updated_in_order_and_summarised(monkeypatch):
    misp = FakeMisp({
        "/taxonomies/update": saved("Successfully updated 3 taxonomy libraries."),
        "/galaxies/update": saved("Galaxies updated."),
        # The object templates answer with a redirect to their index, not followed: counted from the templates
        "/objectTemplates/update": Answer(302, None, "Found"),
        "/warninglists/update": saved("All warninglists are up to date already."),
        "/noticelists/update": saved("Successfully updated 1 noticelists."),
    }, templatesBefore={"u1": 1, "u3": 1}, templatesAfter={"u1": 2, "u2": 1, "u3": 1})
    response = run(monkeypatch, misp, ALL)
    assert misp.posted == ["/taxonomies/update", "/galaxies/update", "/objectTemplates/update",
                           "/warninglists/update", "/noticelists/update"]  # Never with force
    assert response["status"] == "success" and "error" not in response
    assert response["data"]["message"] == ("Taxonomies: 3 updated · Galaxies: updated · Object templates: 2 updated · "
                                           "Warninglists: up to date · Noticelists: 1 updated")


def test_only_the_chosen_libraries_are_updated(monkeypatch):
    misp = FakeMisp({})
    run(monkeypatch, misp, ["noticelists", "taxonomies", "unknown"])
    assert misp.posted == ["/taxonomies/update", "/noticelists/update"]


def test_partial_and_complete_failures_are_errors(monkeypatch):
    misp = FakeMisp({
        "/taxonomies/update": saved("Successfully updated 2 taxonomy libraries. However, could not update 1 taxonomy libraries."),
        "/warninglists/update": saved("Could not update any of the warning lists"),
        "/noticelists/update": Answer(403, {"message": "You do not have permission"}, "Forbidden"),
    })
    response = run(monkeypatch, misp, ["taxonomies", "warninglists", "noticelists"])
    assert response["status"] == "success"  # With errors: a failed result for the job
    assert response["data"]["message"] == "Taxonomies: 2 updated"
    assert response["error"] == ["Taxonomies - 1 not updated",
                                 "Warninglists - Could not update any of the warning lists",
                                 "Noticelists - HTTP 403 Forbidden: You do not have permission"]


def test_a_server_that_does_not_answer_is_not_asked_again(monkeypatch):
    misp = FakeMisp({"/taxonomies/update": UNREACHABLE})
    response = run(monkeypatch, misp, ["taxonomies", "galaxies", "warninglists"])
    assert misp.posted == ["/taxonomies/update"]
    assert response["status"] == "fail"
    assert response["data"]["message"] == "Could not update any library."
    assert response["error"] == ["Taxonomies - Server unreachable",
                                 "Galaxies - Not tried: the server did not answer",
                                 "Warninglists - Not tried: the server did not answer"]


def test_updates_wait_longer_and_do_not_follow_redirects(monkeypatch):
    """MISP redirects to its own base URL, which MFC may not reach under that name: seen as unreachable when followed"""
    from application.models import mispOps
    seen = []
    monkeypatch.setattr(mispOps, "mispRawRequest", lambda server, method, url, data=None, **k: seen.append(
        (method, url, k.get("timeout"), k.get("allow_redirects"))) or raw(saved("x")))
    from application.plugins.UpdateLibraries import UpdateLibraries
    UpdateLibraries().action(Server(), {"libraries": ["galaxies"]})
    assert seen == [("POST", "/galaxies/update", mispOps.LIBRARY_UPDATE_TIMEOUT, False)]
    assert mispOps.LIBRARY_UPDATE_TIMEOUT[1] >= 600


@pytest.mark.parametrize("data", [{}, {"libraries": []}, {"libraries": ["nope"]}, {"libraries": "taxonomies"}])
def test_a_form_without_a_library_is_refused(monkeypatch, data):
    from application.plugins.UpdateLibraries import UpdateLibraries
    response = UpdateLibraries().action(Server(), data).response()
    assert (response["status"], response["error"]) == ("error", ["Choose at least one library to update"])


def test_every_library_is_ticked_by_default():
    from application.plugins.UpdateLibraries import UpdateLibraries
    [parameter] = UpdateLibraries.action_parameters
    assert parameter["type"] == "checkbox" and parameter["default_value"] == ALL
