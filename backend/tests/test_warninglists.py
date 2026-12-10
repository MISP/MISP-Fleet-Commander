"""Toggle Warninglist: the lists come from the servers acted on (keyed by name, as they have no UUID), and a change is
read back from MISP, which says it saved the lists as soon as one of them was saved"""
import pytest

from test_plugin_failures import UNREACHABLE, Answer, Server, stub
from test_plugin_lists import Server as ListedServer, fetcher


@pytest.fixture(autouse=True)
def _app(app):
    return app


def warninglists(*entries):
    """MISP wraps this index, unlike the others"""
    return {"Warninglists": [
        {"Warninglist": {"id": str(i + 1), "name": name, "category": category, "enabled": enabled, "type": "cidr",
                         "default": True, "version": "3", "description": f"About {name}",
                         "warninglist_entry_count": "12"}}
        for i, (name, category, enabled) in enumerate(entries)]}


class FakeMisp:
    """A server's warninglists: `toggleEnable` saves what it is sent, except the ids in `refuse`"""
    def __init__(self, *entries, refuse=(), saved=True):
        self.entries = [list(entry) for entry in entries]
        self.refuse, self.saved = set(refuse), saved
        self.posted = []

    def get(self, server, url, *rest):
        assert url == "/warninglists/index"
        return Answer(200, warninglists(*[tuple(entry) for entry in self.entries]))

    def post(self, server, url, data):
        assert url == "/warninglists/toggleEnable"
        self.posted.append(data)
        if not self.saved:
            return Answer(200, {"saved": False, "errors": "Warninglist(s) not found."})
        for i, entry in enumerate(self.entries):
            if i + 1 in data["id"] and i + 1 not in self.refuse:
                entry[2] = data["enabled"]
        return Answer(200, {"saved": True, "success": f"{len(data['id'])} warninglist(s) enabled"})


def run(monkeypatch, misp, data):
    from application.models import mispOps
    from application.plugins.ToggleWarninglist import ToggleWarninglist
    stub(monkeypatch, mispOps, get=misp.get, post=misp.post)
    return ToggleWarninglist().action(Server(), data).response()


def test_the_index_is_unwrapped_and_keyed_by_name(monkeypatch):
    from application.models import mispOps
    stub(monkeypatch, mispOps, get=Answer(200, warninglists(("List of RFC 1918 CIDR blocks", "false_positive", True))))
    assert mispOps.warninglists(Server()) == {"list of rfc 1918 cidr blocks": {
        "id": 1, "name": "List of RFC 1918 CIDR blocks", "enabled": True, "category": "false_positive", "type": "cidr",
        "default": True, "description": "About List of RFC 1918 CIDR blocks", "version": 3, "entries": 12}}


def test_the_picker_groups_lists_by_category_with_their_coverage():
    from application.models import pluginLists
    listing = pluginLists.listAcross([ListedServer(1), ListedServer(2)], "warninglist", fetcher({
        1: warninglists(("RFC 1918", "false_positive", True), ("Google DNS", "known", False),
                        ("Our partners", "false_positive", True)),
        2: warninglists(("rfc 1918", "false_positive", True), ("Google DNS", "known", True)),
    }))
    options = listing.options()
    assert [(option["group"], option["value"], option["hint"]) for option in options] == [
        ("False positives", "our partners", "1/2 enabled · missing on 1"),
        ("False positives", "rfc 1918", "2/2 enabled"),
        ("Known identifiers", "google dns", "1/2 enabled"),
    ]
    assert options[1]["text"] == "RFC 1918"  # As the first server names it


def test_only_the_lists_not_yet_as_asked_are_sent_by_id_and_read_back(monkeypatch):
    misp = FakeMisp(("RFC 1918", "false_positive", True), ("Google_DNS", "known", False),
                    ("Google-DNS", "known", False))
    response = run(monkeypatch, misp, {"enabled": "1", "warninglists": ["rfc 1918", "Google_DNS", "nope"]})
    # By id: MISP matches `name` with LIKE, where `_` would match Google-DNS too
    assert misp.posted == [{"id": [2], "enabled": True}]
    assert misp.entries[2][2] is False
    assert response["status"] == "success"
    assert response["data"]["data"] == {"successes": ["RFC 1918", "Google_DNS"],
                                        "errors": ["nope - Could not find warninglist `nope`"]}
    assert response["data"]["message"] == "Successfully enabled 2 warninglists. 1 warninglists could not be enabled"


def test_nothing_is_sent_when_every_list_is_already_as_asked(monkeypatch):
    misp = FakeMisp(("RFC 1918", "false_positive", False))
    response = run(monkeypatch, misp, {"enabled": "0", "warninglists": ["RFC 1918"]})
    assert misp.posted == [] and response["status"] == "success" and "error" not in response


def test_a_list_misp_did_not_change_is_reported(monkeypatch):
    misp = FakeMisp(("A", "known", False), ("B", "known", False), refuse={2})
    response = run(monkeypatch, misp, {"enabled": "1", "warninglists": ["a", "b"]})
    assert misp.posted == [{"id": [1, 2], "enabled": True}]
    assert response["status"] == "success"  # A success with errors: a failed result for the job
    assert response["error"] == ["B - MISP did not enable it"]


def test_a_refusal_fails_every_list_sent(monkeypatch):
    misp = FakeMisp(("A", "known", False), ("B", "known", True), saved=False)
    response = run(monkeypatch, misp, {"enabled": "1", "warninglists": ["a", "b"]})
    assert response["status"] == "success" and response["data"]["data"]["successes"] == ["B"]
    assert response["error"] == ["A - Warninglist(s) not found."]

    misp = FakeMisp(("A", "known", False), saved=False)
    assert run(monkeypatch, misp, {"enabled": "1", "warninglists": ["a"]})["status"] == "fail"


def test_an_unreachable_server_fails(monkeypatch):
    from application.models import mispOps
    from application.plugins.ToggleWarninglist import ToggleWarninglist
    stub(monkeypatch, mispOps, get=UNREACHABLE)
    response = ToggleWarninglist().action(Server(), {"enabled": "1", "warninglists": ["a"]}).response()
    assert (response["status"], response["error"]) == ("fail", ["Could not list the warninglists: Server unreachable"])


@pytest.mark.parametrize("data, error", [
    ({"warninglists": ["a"]}, "Choose whether the warninglists must be enabled or disabled"),
    ({"enabled": "maybe", "warninglists": ["a"]}, "Choose whether the warninglists must be enabled or disabled"),
    ({"enabled": "1"}, "Choose at least one warninglist"),
    ({"enabled": "1", "warninglists": ["", "  "]}, "Choose at least one warninglist"),
    ({"enabled": "1", "warninglists": "a"}, "Choose at least one warninglist"),
])
def test_incomplete_forms_are_refused_before_asking_misp(monkeypatch, data, error):
    misp = FakeMisp(("A", "known", False))
    response = run(monkeypatch, misp, data)
    assert (response["status"], response["error"]) == ("error", [error])
    assert misp.posted == []
