"""Offboarding a person: the model (`application.models.offboarding`) and the `offboard-person` plugin. MISP is faked:
`offboarding.request` answers from a table of calls, `survey` reads from a fake fetch"""

import pytest

from application.models.mispOps import MispOpError


@pytest.fixture(autouse=True)
def _app(app):
    return app


class Srv:
    def __init__(self, id, name=None, authkey="k"):
        self.id, self.name, self.authkey = id, name or f"misp-{id}", authkey
        self.url = f"https://misp-{id}.test"
        self.skip_ssl = False


class Resp:
    def __init__(self, status_code):
        self.status_code = status_code


def refused(message, status):
    return MispOpError(message, Resp(status))


def user(id, email, role_id=2, disabled=False, **extra):
    return {"User": dict({"id": str(id), "email": email, "role_id": str(role_id), "disabled": disabled}, **extra),
            "Organisation": {"id": "1", "name": "ORG"}, "Role": {"id": str(role_id), "name": f"role{role_id}"}}


ROLES = [{"Role": {"id": "1", "name": "Admin", "perm_sync": False, "perm_site_admin": True}},
         {"Role": {"id": "2", "name": "User", "perm_sync": False}},
         {"Role": {"id": "5", "name": "Sync user", "perm_sync": True}}]


class Calls:
    """Replaces `offboarding.request`: `answers` maps (method, path) → body or exception to raise"""

    def __init__(self, monkeypatch, answers=None):
        from application.models import offboarding
        self.answers, self.calls = answers or {}, []
        monkeypatch.setattr(offboarding, "request", self)

    def __call__(self, server, method, path, data=None):
        self.calls.append((method, path, data))
        answer = self.answers.get((method, path), {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def paths(self):
        return [(m, p) for m, p, _ in self.calls]


# Emails and urls

@pytest.mark.parametrize("value,expected", [
    ("a@b.c", "a@b.c"), ("  a@b.c \n", "a@b.c"), ("", None), ("   ", None), (None, None), (5, None),
    ("a b@c.d", None), ("a@@b.c", None), ("a@b@c.d", None), ("@b.c", None), ("a@", None), ("nodomain", None),
    ("a@" + "b" * 260, None),
])
def test_normalised_email(value, expected):
    from application.models.offboarding import normalisedEmail
    assert normalisedEmail(value) == expected


def test_normalised_email_keeps_its_case():
    from application.models.offboarding import normalisedEmail
    assert normalisedEmail("Jane.Doe@Example.ORG") == "Jane.Doe@Example.ORG"


def test_search_url_quotes_everything_but_the_at():
    from application.models.offboarding import searchUrl
    assert searchUrl("a@b.c") == "/admin/users/index/searchemail:a@b.c"
    url = searchUrl("a+b/c%d@b.c")
    assert url == "/admin/users/index/searchemail:a%2Bb%2Fc%25d@b.c"
    assert "/" not in url.split("searchemail:")[1]
    assert "?" not in searchUrl("a?x=1@b.c") and "#" not in searchUrl("a#b@b.c")


# Reading the accounts

def test_sync_role_ids_reads_perm_sync_either_shape():
    from application.models.offboarding import syncRoleIds
    assert syncRoleIds([r for r in ROLES]) == {5}
    assert syncRoleIds([{"id": "7", "perm_sync": "1"}, {"id": 8, "perm_sync": "0"}, {"id": 9, "perm_sync": True},
                        "junk", None, {"Role": {"id": 3}}]) == {7, 9}
    assert syncRoleIds([]) == set()


def test_own_account_id():
    from application.models.offboarding import ownAccountId
    assert ownAccountId({"User": {"id": "12"}}) == 12
    assert ownAccountId({"User": {}}) == 0
    assert ownAccountId({"User": "x"}) == 0 and ownAccountId(None) == 0 and ownAccountId([]) == 0
    assert ownAccountId({"User": {"id": "abc"}}) == 0


def test_exact_accounts_drops_near_matches_and_ignores_case():
    from application.models.offboarding import exactAccounts
    records = [user(3, "Jane@Example.org"), user(1, "jane@example.org"),
               user(4, "xjane@example.org"), user(5, "jane@example.org.evil"), user(6, "jane@example.or"),
               user(7, "jane+1@example.org"), user(8, "j_ne@example.org"), "junk", None]
    accounts = exactAccounts(records, "JANE@example.org", set())
    assert [a["id"] for a in accounts] == [1, 3]  # Sorted by id
    assert accounts[1]["email"] == "Jane@Example.org"


def test_exact_accounts_fields_and_flags():
    from application.models.offboarding import exactAccounts
    record = user(9, "a@b.c", role_id=5, disabled="1", last_login="100", current_login="300", last_api_access="200")
    record["Role"]["perm_site_admin"] = "1"
    (account,) = exactAccounts([record], "a@b.c", {5})
    assert account == {"id": 9, "email": "a@b.c", "org": "ORG", "role": "role5", "disabled": True, "last_seen": 300,
                       "sync": True, "site_admin": True}
    (plain,) = exactAccounts([user(2, "a@b.c")], "a@b.c", {5})
    assert plain["sync"] is False and plain["disabled"] is False and plain["last_seen"] == 0


def test_exact_accounts_skips_rows_without_an_id_and_reads_flat_rows():
    from application.models.offboarding import exactAccounts
    assert exactAccounts([{"User": {"email": "a@b.c"}}, {"User": {"id": 0, "email": "a@b.c"}}], "a@b.c", set()) == []
    (account,) = exactAccounts([{"id": 4, "email": "a@b.c", "role_id": 5}], "a@b.c", {5})
    assert account["id"] == 4 and account["sync"] is True


def test_accounts_on(monkeypatch):
    from application.models import offboarding
    calls = Calls(monkeypatch, {
        ("GET", "/admin/users/index/searchemail:a@b.c"): [user(2, "a@b.c"), user(3, "aa@b.c"), user(5, "A@b.c", 5)],
        ("GET", "/roles/index"): ROLES,
        ("GET", "/users/view/me"): {"User": {"id": "99"}},
    })
    accounts, ownId = offboarding.accountsOn(Srv(1), "a@b.c")
    assert [(a["id"], a["sync"]) for a in accounts] == [(2, False), (5, True)] and ownId == 99
    assert all(method == "GET" for method, _ in calls.paths())


def test_accounts_on_refuses_an_unexpected_listing(monkeypatch):
    from application.models import offboarding
    Calls(monkeypatch, {("GET", "/admin/users/index/searchemail:a@b.c"): {"message": "nope"}})
    with pytest.raises(MispOpError):
        offboarding.accountsOn(Srv(1), "a@b.c")


# survey

def fetcher(per_url, calls=None):
    """per_url: url → {server id → answer}"""
    def fetch(servers, url):
        if calls is not None:
            calls.append((url, [s.id for s in servers]))
        return {s.id: per_url[url][s.id] for s in servers if s.id in per_url.get(url, {})}
    return fetch


def surveyFetch(users=None, roles=None, own=None, calls=None):
    from application.models.offboarding import OWN_ACCOUNT_URL, ROLES_URL, searchUrl
    return fetcher({searchUrl("a@b.c"): users or {}, ROLES_URL: roles or {}, OWN_ACCOUNT_URL: own or {}}, calls)


def test_survey_happy_path_and_one_call_per_url():
    from application.models import offboarding
    servers = [Srv(1), Srv(2)]
    calls = []
    fetch = surveyFetch(
        users={1: [user(2, "a@b.c"), user(3, "ab@b.c"), user(4, "A@B.C", 5)], 2: []},
        roles={1: ROLES, 2: ROLES},
        own={1: {"User": {"id": "9"}}, 2: {"User": {"id": "8"}}}, calls=calls)
    result = offboarding.survey(servers, "a@b.c", fetch=fetch)
    assert len(calls) == 3 and all(ids == [1, 2] for _, ids in calls)
    assert [(a["id"], a["sync"]) for a in result[1]["accounts"]] == [(2, False), (4, True)]
    assert result[1]["own_id"] == 9
    assert result[2] == {"accounts": [], "own_id": 8}


def test_survey_server_without_a_key_is_reported_and_not_fetched():
    from application.models import offboarding
    calls = []
    fetch = surveyFetch(users={1: []}, roles={1: ROLES}, own={1: {"User": {"id": "9"}}}, calls=calls)
    result = offboarding.survey([Srv(1), Srv(2, authkey=None)], "a@b.c", fetch=fetch)
    assert result[2] == {"error": "This server has no API key"} and "accounts" in result[1]
    assert all(ids == [1] for _, ids in calls)


def test_survey_with_no_reachable_server_fetches_nothing():
    from application.models import offboarding

    def fetch(servers, url):
        raise AssertionError("no fetch expected")
    result = offboarding.survey([Srv(1, authkey=None)], "a@b.c", fetch=fetch)
    assert list(result[1]) == ["error"]


@pytest.mark.parametrize("users", [
    {"error": "connection refused"}, {"_status_code": 403, "message": "Forbidden"}, {"unexpected": True}, "text"])
def test_survey_listing_errors_become_server_errors(users):
    from application.models import offboarding
    fetch = surveyFetch(users={1: users}, roles={1: ROLES}, own={1: {"User": {"id": "9"}}})
    result = offboarding.survey([Srv(1)], "a@b.c", fetch=fetch)
    assert list(result[1]) == ["error"]


def test_survey_missing_answers_are_errors():
    from application.models import offboarding
    result = offboarding.survey([Srv(1)], "a@b.c", fetch=surveyFetch())
    assert "error" in result[1]
    result = offboarding.survey([Srv(1)], "a@b.c", fetch=surveyFetch(users={1: []}))
    assert "error" in result[1]  # No roles
    result = offboarding.survey([Srv(1)], "a@b.c", fetch=surveyFetch(users={1: []}, roles={1: ROLES}))
    assert "own account" in result[1]["error"]


@pytest.mark.parametrize("own", [
    {"error": "timeout"}, {"_status_code": 403, "User": {"id": "9"}}, {"_status_code": 500}, "text", None])
def test_survey_own_account_failures(own):
    from application.models import offboarding
    fetch = surveyFetch(users={1: []}, roles={1: ROLES}, own={1: own})
    result = offboarding.survey([Srv(1)], "a@b.c", fetch=fetch)
    assert "Could not read MFC's own account" in result[1]["error"]


def test_survey_own_account_http_status_is_in_the_reason():
    from application.models import offboarding
    fetch = surveyFetch(users={1: []}, roles={1: ROLES}, own={1: {"_status_code": 403}})
    assert "HTTP 403" in offboarding.survey([Srv(1)], "a@b.c", fetch=fetch)[1]["error"]


def test_survey_a_status_under_400_is_fine():
    from application.models import offboarding
    fetch = surveyFetch(users={1: []}, roles={1: ROLES}, own={1: {"_status_code": 200, "User": {"id": "9"}}})
    assert offboarding.survey([Srv(1)], "a@b.c", fetch=fetch)[1]["own_id"] == 9


def test_survey_one_failing_server_does_not_hide_the_others():
    from application.models import offboarding
    fetch = surveyFetch(users={1: {"error": "boom"}, 2: [user(2, "a@b.c")]}, roles={1: ROLES, 2: ROLES},
                        own={1: {"User": {"id": "9"}}, 2: {"User": {"id": "9"}}})
    result = offboarding.survey([Srv(1), Srv(2)], "a@b.c", fetch=fetch)
    assert "error" in result[1] and len(result[2]["accounts"]) == 1


# Keys

def test_active_keys_filters_by_expiration(monkeypatch):
    from application.models import offboarding
    calls = Calls(monkeypatch, {("GET", "/auth_keys/index/7"): [
        {"AuthKey": {"id": 1, "user_id": 7, "expiration": 0, "authkey_end": "aaaa"}},
        {"AuthKey": {"id": 2, "user_id": 7, "expiration": "2000", "authkey_end": "bbbb"}},
        {"AuthKey": {"id": 3, "user_id": 7, "expiration": 1000, "authkey_end": "cccc"}},   # Expires now: gone
        {"AuthKey": {"id": 4, "user_id": 7, "expiration": 10, "authkey_end": "dddd"}},
        {"AuthKey": {"id": 5, "user_id": 8, "expiration": 0, "authkey_end": "eeee"}},      # Someone else's
        {"AuthKey": {"id": 6, "expiration": 0, "authkey_end": "ffff"}},                    # No owner given
    ]})
    keys = offboarding.activeKeys(Srv(1), 7, now=1000)
    assert keys == [{"id": 1, "end": "aaaa"}, {"id": 2, "end": "bbbb"}, {"id": 6, "end": "ffff"}]
    assert calls.paths() == [("GET", "/auth_keys/index/7")]


def test_active_keys_uses_the_clock_by_default(monkeypatch):
    import time
    from application.models import offboarding
    Calls(monkeypatch, {("GET", "/auth_keys/index/7"): [
        {"AuthKey": {"id": 1, "user_id": 7, "expiration": int(time.time()) - 5}},
        {"AuthKey": {"id": 2, "user_id": 7, "expiration": int(time.time()) + 500}}]})
    assert [k["id"] for k in offboarding.activeKeys(Srv(1), 7)] == [2]


def test_active_keys_unexpected_answer(monkeypatch):
    from application.models import offboarding
    Calls(monkeypatch, {("GET", "/auth_keys/index/7"): {"message": "x"}})
    with pytest.raises(MispOpError):
        offboarding.activeKeys(Srv(1), 7)


def test_revoke_key_plain(monkeypatch):
    from application.models import offboarding
    calls = Calls(monkeypatch)
    offboarding.revokeKey(Srv(1), 12)
    assert calls.paths() == [("POST", "/auth_keys/revoke/12")]


@pytest.mark.parametrize("status", [403, 404, 405])
def test_revoke_key_falls_back_to_the_edit_form(monkeypatch, status):
    import time
    from application.models import offboarding
    calls = Calls(monkeypatch, {("POST", "/auth_keys/revoke/12"): refused("HTTP", status)})
    before = int(time.time())
    offboarding.revokeKey(Srv(1), 12)
    assert calls.paths() == [("POST", "/auth_keys/revoke/12"), ("POST", "/auth_keys/edit/12")]
    expiration = calls.calls[1][2]["expiration"]
    assert isinstance(expiration, int) and before - 120 <= expiration <= before  # A timestamp, in the past


@pytest.mark.parametrize("error", [refused("HTTP 500", 500), refused("HTTP 401", 401), MispOpError("No answer")])
def test_revoke_key_other_failures_are_raised(monkeypatch, error):
    from application.models import offboarding
    calls = Calls(monkeypatch, {("POST", "/auth_keys/revoke/12"): error})
    with pytest.raises(MispOpError):
        offboarding.revokeKey(Srv(1), 12)
    assert calls.paths() == [("POST", "/auth_keys/revoke/12")]


@pytest.mark.parametrize("status", [None, 200, 403])
def test_revoke_key_already_expired_counts_as_done(monkeypatch, status):
    from application.models import offboarding
    error = MispOpError("The key is Already Expired", Resp(status) if status else None)
    calls = Calls(monkeypatch, {("POST", "/auth_keys/revoke/12"): error})
    offboarding.revokeKey(Srv(1), 12)
    assert calls.paths() == [("POST", "/auth_keys/revoke/12")]  # No fallback


def test_revoke_key_fallback_failure_is_raised(monkeypatch):
    from application.models import offboarding
    Calls(monkeypatch, {("POST", "/auth_keys/revoke/12"): refused("x", 404),
                        ("POST", "/auth_keys/edit/12"): refused("denied", 403)})
    with pytest.raises(MispOpError):
        offboarding.revokeKey(Srv(1), 12)


# endSessions: without an id MISP ends EVERY user's sessions

@pytest.mark.parametrize("bad", [0, -1, -42, "0", "-3", False, True])
def test_end_sessions_refuses_a_missing_or_negative_id_and_never_calls_misp(monkeypatch, bad):
    from application.models import offboarding
    calls = Calls(monkeypatch)
    with pytest.raises(MispOpError):
        offboarding.endSessions(Srv(1), bad)
    assert calls.calls == []


@pytest.mark.parametrize("bad", [None, "", "abc", "1; DROP", [], {}])
def test_end_sessions_refuses_a_non_number_and_never_calls_misp(monkeypatch, bad):
    from application.models import offboarding
    calls = Calls(monkeypatch)
    with pytest.raises(MispOpError):
        offboarding.endSessions(Srv(1), bad)
    assert calls.calls == []


@pytest.mark.parametrize("good,expected", [(5, 5), ("7", 7), (123456, 123456)])
def test_end_sessions_path_ends_with_the_positive_id(monkeypatch, good, expected):
    from application.models import offboarding
    calls = Calls(monkeypatch)
    offboarding.endSessions(Srv(1), good)
    assert calls.paths() == [("POST", f"/admin/users/destroy/{expected}")]
    assert calls.calls[0][1].rsplit("/", 1)[1] == str(expected) and expected > 0


def test_end_sessions_misp_failure_is_raised(monkeypatch):
    from application.models import offboarding
    Calls(monkeypatch, {("POST", "/admin/users/destroy/5"): MispOpError("boom")})
    with pytest.raises(MispOpError):
        offboarding.endSessions(Srv(1), 5)


def test_no_offboarding_call_ever_hits_destroy_without_an_id(monkeypatch):
    """Whatever the account, every request `offboard` makes to /admin/users/destroy names the account"""
    from application.models import offboarding
    calls = Calls(monkeypatch, {("GET", "/auth_keys/index/5"): []})
    monkeypatch.setattr(offboarding, "disableUser", lambda server, userId: calls.calls.append(("POST", "disable", userId)))
    offboarding.offboard(Srv(1), {"id": 5, "disabled": False})
    destroy = [p for m, p, _ in calls.calls if isinstance(p, str) and "destroy" in p]
    assert destroy == ["/admin/users/destroy/5"]
    calls.calls.clear()
    offboarding.offboard(Srv(1), {"id": 0, "disabled": True})  # A broken account record: refused, no destroy call
    assert [p for m, p, _ in calls.calls if isinstance(p, str) and "destroy" in p] == []


# plan and describe

def account(**kw):
    return dict({"id": 5, "email": "a@b.c", "org": "ORG", "role": "User", "disabled": False, "last_seen": 0,
                 "sync": False, "site_admin": False}, **kw)


def test_plan():
    from application.models.offboarding import plan
    assert plan(account(), 0) == "disable · end sessions"
    assert plan(account(), None) == "disable · end sessions"
    assert plan(account(), 1) == "disable · revoke 1 API key · end sessions"
    assert plan(account(), 3) == "disable · revoke 3 API keys · end sessions"
    assert plan(account(disabled=True), 2) == "revoke 2 API keys · end sessions"
    assert plan(account(disabled=True), 0) == "end sessions"


def test_describe():
    from application.models.offboarding import describe
    assert describe(account(), 2) == "ORG · User · active · never seen · 2 active API keys"
    assert describe(account(disabled=True, last_seen=86400), 1) == "ORG · User · disabled · last seen 1970-01-02 · 1 active API key"
    assert describe(account(org="", role=""), 0) == "active · never seen · no active API key"
    assert describe(account(), None, "HTTP 403").endswith("API keys not listed: HTTP 403")
    assert describe(account(), None) == "ORG · User · active · never seen"


def test_account_label():
    from application.models.offboarding import accountLabel
    assert accountLabel(account()) == "a@b.c (#5)"


# offboard

@pytest.fixture()
def steps(monkeypatch):
    """`offboarding.disableUser`, `activeKeys`, `revokeKey` and `endSessions` replaced, to fail on demand"""
    from application.models import offboarding

    class Steps:
        def __init__(self):
            self.log, self.fail, self.keys = [], {}, []

        def make(self, name, result=None):
            def fn(server, *args, **kw):
                self.log.append((name, *args))
                error = self.fail.get((name, args[0]) if name == "revoke" else name)
                if error:
                    raise MispOpError(error)
                return result() if callable(result) else result
            return fn
    s = Steps()
    monkeypatch.setattr(offboarding, "disableUser", s.make("disable"))
    monkeypatch.setattr(offboarding, "activeKeys", s.make("keys", lambda: list(s.keys)))
    monkeypatch.setattr(offboarding, "revokeKey", s.make("revoke"))
    monkeypatch.setattr(offboarding, "endSessions", s.make("end"))
    return s


def test_offboard_everything_works(steps):
    from application.models import offboarding
    steps.keys = [{"id": 1, "end": "aaaa"}, {"id": 2, "end": "bbbb"}]
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert done == ["disabled", "2 API keys revoked", "sessions ended"] and errors == [] and notes == []
    assert [entry[0] for entry in steps.log] == ["disable", "keys", "revoke", "revoke", "end"]


def test_offboard_no_keys_and_already_disabled(steps):
    from application.models import offboarding
    done, errors, notes = offboarding.offboard(Srv(1), account(disabled=True))
    assert done == ["already disabled", "sessions ended"] and errors == [] and notes == []
    assert "disable" not in [entry[0] for entry in steps.log]


def test_offboard_one_key(steps):
    from application.models import offboarding
    steps.keys = [{"id": 1, "end": "aaaa"}]
    assert offboarding.offboard(Srv(1), account())[0][1] == "1 API key revoked"


def test_offboard_session_failure_is_a_note_not_an_error(steps):
    from application.models import offboarding
    steps.fail["end"] = "no destroy"
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert done == ["disabled"] and errors == [] and notes == ["sessions not ended (no destroy)"]


def test_offboard_disable_failure_is_an_error_and_the_rest_still_runs(steps):
    from application.models import offboarding
    steps.fail["disable"] = "refused"
    steps.keys = [{"id": 1, "end": "aaaa"}]
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert errors == ["not disabled: refused"]
    assert done == ["1 API key revoked", "sessions ended"]


def test_offboard_key_listing_failure_is_an_error(steps):
    from application.models import offboarding
    steps.fail["keys"] = "HTTP 500"
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert errors == ["API keys not listed: HTTP 500"] and done == ["disabled", "sessions ended"]


def test_offboard_key_revoke_failure_is_an_error_naming_the_key(steps):
    from application.models import offboarding
    steps.keys = [{"id": 1, "end": "aaaa"}, {"id": 2, "end": "bbbb"}]
    steps.fail[("revoke", 1)] = "denied"
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert errors == ["API key …aaaa not revoked: denied"]
    assert "1 API key revoked" in done


def test_offboard_all_keys_failing_reports_zero_revoked(steps):
    from application.models import offboarding
    steps.keys = [{"id": 1, "end": "aaaa"}]
    steps.fail[("revoke", 1)] = "denied"
    done, errors, notes = offboarding.offboard(Srv(1), account())
    assert "0 API keys revoked" in done and len(errors) == 1


# The plugin

@pytest.fixture()
def plugin():
    from application.plugins.OffboardPerson import OffboardPerson
    return OffboardPerson()


def test_plugin_registration(plugin):
    assert plugin.introspection()["preview"] is True and plugin.introspection()["action"] is True
    assert plugin.category == "Users & organisations"


# picked

def test_picked_without_selection_takes_every_account_but_sync_and_own():
    from application.plugins.OffboardPerson import picked
    accounts = [account(id=1), account(id=2, sync=True), account(id=3), account(id=9)]
    targets, skipped, errors = picked(accounts, 9, None)
    assert [a["id"] for a in targets] == [1, 3] and errors == []
    assert len(skipped) == 2
    assert any("sync account, not picked" in s and "#2" in s for s in skipped)
    assert any("own account" in s and "#9" in s for s in skipped)


def test_picked_with_selection_takes_only_the_picked():
    from application.plugins.OffboardPerson import picked
    accounts = [account(id=1), account(id=2, sync=True), account(id=3)]
    targets, skipped, errors = picked(accounts, 99, ["2", "3"])
    assert [a["id"] for a in targets] == [2, 3]  # A sync account is acted on when selected
    assert errors == [] and len(skipped) == 1 and "#1" in skipped[0] and skipped[0].endswith("not picked")


def test_picked_skipped_sync_account_with_a_selection_says_so():
    from application.plugins.OffboardPerson import picked
    targets, skipped, errors = picked([account(id=2, sync=True)], 99, [])
    assert targets == [] and skipped == ["a@b.c (#2): sync account, not picked"]


def test_picked_never_targets_the_own_account_even_when_selected():
    from application.plugins.OffboardPerson import picked
    targets, skipped, errors = picked([account(id=9), account(id=1)], 9, ["9", "1"])
    assert [a["id"] for a in targets] == [1]
    assert len(skipped) == 1 and "own account" in skipped[0] and errors == []


def test_picked_selection_with_an_id_whose_email_no_longer_matches_is_an_error_and_not_acted_on():
    from application.plugins.OffboardPerson import picked
    targets, skipped, errors = picked([account(id=1)], 99, ["1", "77"])
    assert [a["id"] for a in targets] == [1]
    assert errors == ["#77 - no account with this email any more"]
    assert all(a["id"] != 77 for a in targets)


def test_picked_selection_of_only_stale_ids_acts_on_nothing():
    from application.plugins.OffboardPerson import picked
    targets, skipped, errors = picked([], 99, ["5"])
    assert targets == [] and len(errors) == 1
    targets, skipped, errors = picked([account(id=1)], 99, ["5"])
    assert targets == [] and len(errors) == 1 and len(skipped) == 1


def test_picked_with_no_accounts_and_no_selection():
    from application.plugins.OffboardPerson import picked
    assert picked([], 1, None) == ([], [], [])


# confirmDisabled

def test_confirm_disabled(monkeypatch):
    from application.models import offboarding
    from application.plugins.OffboardPerson import confirmDisabled
    assert confirmDisabled(Srv(1), "a@b.c", []) == []
    after = [account(id=1, disabled=True), account(id=2, disabled=False)]
    monkeypatch.setattr(offboarding, "accountsOn", lambda server, email: (after, 99))
    targets = [account(id=1), account(id=2), account(id=3)]
    errors = confirmDisabled(Srv(1), "a@b.c", targets)
    assert errors == ["a@b.c (#2) - MISP did not disable it"]  # #3 is gone: nothing to complain about


def test_confirm_disabled_read_back_failure(monkeypatch):
    from application.models import offboarding
    from application.plugins.OffboardPerson import confirmDisabled

    def boom(server, email):
        raise MispOpError("HTTP 500")
    monkeypatch.setattr(offboarding, "accountsOn", boom)
    assert confirmDisabled(Srv(1), "a@b.c", [account()]) == ["Could not read the accounts back: HTTP 500"]


# action

@pytest.fixture()
def acting(monkeypatch):
    from application.models import offboarding

    class Acting:
        def __init__(self):
            self.before = [account(id=1), account(id=2, sync=True), account(id=9)]
            self.after = None  # None: the read-back shows what was disabled
            self.own = 9
            self.offboarded, self.outcomes, self.reads = [], {}, 0
            self.readError = None
    state = Acting()

    def accountsOn(server, email):
        state.reads += 1
        if state.readError and state.reads > 1:
            raise MispOpError(state.readError)
        if state.readError == "first":
            raise MispOpError("HTTP 500")
        if state.reads == 1:
            return state.before, state.own
        if state.after is not None:
            return state.after, state.own
        return [dict(a, disabled=True) for a in state.before], state.own

    def offboard(server, acct):
        state.offboarded.append(acct["id"])
        return state.outcomes.get(acct["id"], (["disabled", "sessions ended"], [], []))
    monkeypatch.setattr(offboarding, "accountsOn", accountsOn)
    monkeypatch.setattr(offboarding, "offboard", offboard)
    return state


def test_action_without_a_valid_email_is_an_error(plugin, acting):
    for data in (None, {}, {"email": "nope"}, {"email": "a b@c.d"}):
        response = plugin.action(Srv(1), data)
        assert response.status == "error" and acting.offboarded == []


def test_action_listing_failure_is_a_fail(plugin, acting):
    acting.readError = "first"
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "fail" and response.errors == ["HTTP 500"] and acting.offboarded == []


def test_action_without_an_account_is_a_success(plugin, acting):
    acting.before = []
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "success"
    assert response.data["message"] == "No account with this email on this server"
    assert response.data["data"] == {"successes": [], "errors": []}


def test_action_without_selection_skips_sync_and_own(plugin, acting):
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert acting.offboarded == [1] and response.status == "success"
    assert response.data["message"] == "Offboarded 1 account, 2 left as is"
    assert response.data["data"]["successes"] == ["a@b.c (#1): disabled, sessions ended"]
    assert len(response.data["data"]["skipped"]) == 2


def test_action_with_selection_acts_on_the_picked_sync_account(plugin, acting):
    server = Srv(4)
    response = plugin.action(server, {"email": "a@b.c", "preview_selection": {"4": ["2", "1"]}})
    assert acting.offboarded == [1, 2] and response.status == "success"
    assert response.data["message"] == "Offboarded 2 accounts, 1 left as is"


def test_action_with_a_stale_selection_does_not_act_on_it(plugin, acting):
    response = plugin.action(Srv(4), {"email": "a@b.c", "preview_selection": {"4": ["1", "55"]}})
    assert acting.offboarded == [1]
    assert response.status == "fail" and "#55 - no account with this email any more" in response.errors


def test_action_selection_for_another_server_acts_on_nothing(plugin, acting):
    response = plugin.action(Srv(4), {"email": "a@b.c", "preview_selection": {"5": ["1"]}})
    assert acting.offboarded == [] and response.status == "success"
    assert response.data["message"] == "Offboarded 0 accounts, 3 left as is"


def test_action_never_offboards_the_own_account(plugin, acting):
    plugin.action(Srv(4), {"email": "a@b.c", "preview_selection": {"4": ["9"]}})
    assert acting.offboarded == []


def test_action_errors_make_it_fail(plugin, acting):
    acting.outcomes[1] = (["sessions ended"], ["not disabled: refused"], [])
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "fail"
    assert "a@b.c (#1) - not disabled: refused" in response.errors
    assert response.data["message"].endswith(". 1 error")
    assert response.data["data"]["successes"] == ["a@b.c (#1): sessions ended"]  # What was done is still reported


def test_action_notes_go_in_the_success_line(plugin, acting):
    acting.outcomes[1] = (["disabled"], [], ["sessions not ended (nope)"])
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "success"
    assert response.data["data"]["successes"] == ["a@b.c (#1): disabled (sessions not ended (nope))"]


def test_action_nothing_done_and_failed_is_not_listed_as_success(plugin, acting):
    acting.outcomes[1] = ([], ["not disabled: refused"], [])
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.data["data"]["successes"] == [] and response.status == "fail"


def test_action_disable_read_back_shows_it_still_enabled(plugin, acting):
    acting.after = [account(id=1, disabled=False)]
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "fail"
    assert response.errors == ["a@b.c (#1) - MISP did not disable it"]


def test_action_read_back_failure_is_an_error(plugin, acting):
    acting.readError = "HTTP 502"
    response = plugin.action(Srv(1), {"email": "a@b.c"})
    assert response.status == "fail" and response.errors == ["Could not read the accounts back: HTTP 502"]
    assert acting.offboarded == [1]


def test_action_does_not_read_back_when_nothing_was_disabled(plugin, acting):
    acting.outcomes[1] = (["already disabled", "sessions ended"], [], [])
    plugin.action(Srv(1), {"email": "a@b.c"})
    assert acting.reads == 1


def test_action_matches_the_email_with_whitespace_stripped(plugin, acting):
    response = plugin.action(Srv(1), {"email": "  a@b.c "})
    assert response.status == "success" and acting.offboarded == [1]


# preview

@pytest.fixture()
def previewing(monkeypatch):
    from application.models import offboarding

    class Previewing:
        def __init__(self):
            self.found, self.keys = {}, {}
    state = Previewing()
    monkeypatch.setattr(offboarding, "survey", lambda servers, email, fetch=None: state.found)

    def activeKeys(server, userId, now=None):
        answer = state.keys.get(userId, [])
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(offboarding, "activeKeys", activeKeys)
    return state


@pytest.mark.parametrize("data", [{}, {"email": ""}, {"email": "x"}, {"email": None}])
def test_preview_needs_an_email(plugin, previewing, data):
    from application.models.plugins import PreviewError
    with pytest.raises(PreviewError):
        plugin.preview([Srv(1)], data)


def test_preview_classification(plugin, previewing):
    previewing.found = {
        1: {"accounts": [
            account(id=1),                                   # Active, no key: change
            account(id=2, disabled=True),                    # Disabled, no key: unchanged
            account(id=3, disabled=True),                    # Disabled, one key: change (revoke)
            account(id=4, sync=True, role="Sync user"),      # Sync: optional change
            account(id=5, site_admin=True),                  # Site admin flag
            account(id=9),                                   # MFC's own: impossible
            account(id=6),                                   # Keys listing fails
        ], "own_id": 9},
        2: {"error": "This server has no API key"},
        3: {"accounts": [], "own_id": 9},
    }
    previewing.keys = {3: [{"id": 1, "end": "x"}], 6: MispOpError("HTTP 500")}
    result = plugin.preview([Srv(1), Srv(2), Srv(3)], {"email": "a@b.c"})
    first, second, third = result["servers"]
    assert [e["server_id"] for e in result["servers"]] == [1, 2, 3]
    byKey = {item["key"]: item for item in first["change"]}
    assert sorted(byKey) == ["1", "3", "4", "5", "6"]
    assert [item["key"] for item in first["unchanged"]] == ["2"]
    assert [item["key"] for item in first["impossible"]] == ["9"]
    assert "cut MFC off" in first["impossible"][0]["detail"]
    assert byKey["1"]["action"] == "disable · end sessions" and "optional" not in byKey["1"] and "flag" not in byKey["1"]
    assert byKey["3"]["action"] == "revoke 1 API key · end sessions"
    assert byKey["4"]["optional"] is True and byKey["4"]["flag"] == "sync account"
    assert byKey["5"].get("flag") == "site admin" and "optional" not in byKey["5"]
    assert "API keys not listed: HTTP 500" in byKey["6"]["detail"]
    assert byKey["1"]["label"] == "a@b.c (#1)"
    assert second["error"] == "This server has no API key" and second["change"] == []
    assert third["change"] == third["unchanged"] == third["impossible"] == []


def test_preview_disabled_account_with_a_failing_keys_listing_is_a_change_with_the_error(plugin, previewing):
    previewing.found = {1: {"accounts": [account(id=2, disabled=True)], "own_id": 9}}
    previewing.keys = {2: MispOpError("HTTP 500")}
    (entry,) = plugin.preview([Srv(1)], {"email": "a@b.c"})["servers"]
    assert entry["unchanged"] == [] and len(entry["change"]) == 1
    assert "API keys not listed: HTTP 500" in entry["change"][0]["detail"]


def test_preview_sync_account_disabled_with_no_key_is_unchanged_not_optional(plugin, previewing):
    previewing.found = {1: {"accounts": [account(id=4, sync=True, disabled=True)], "own_id": 9}}
    (entry,) = plugin.preview([Srv(1)], {"email": "a@b.c"})["servers"]
    assert len(entry["unchanged"]) == 1 and entry["change"] == []


def test_preview_sync_flag_wins_over_site_admin(plugin, previewing):
    previewing.found = {1: {"accounts": [account(id=4, sync=True, site_admin=True)], "own_id": 9}}
    (entry,) = plugin.preview([Srv(1)], {"email": "a@b.c"})["servers"]
    assert entry["change"][0]["flag"] == "sync account"


def test_preview_server_missing_from_the_survey_is_an_error(plugin, previewing):
    previewing.found = {}
    (entry,) = plugin.preview([Srv(1)], {"email": "a@b.c"})["servers"]
    assert entry["error"] == "Not listed"


def test_preview_then_action_agree_on_the_keys(plugin, previewing, acting):
    """The keys a preview lists are the account ids the action then follows"""
    previewing.found = {1: {"accounts": [account(id=1), account(id=2, sync=True)], "own_id": 9}}
    (entry,) = plugin.preview([Srv(1)], {"email": "a@b.c"})["servers"]
    picks = [item["key"] for item in entry["change"] if not item.get("optional")]
    assert picks == ["1"]
    plugin.action(Srv(1), {"email": "a@b.c", "preview_selection": {"1": picks}})
    assert acting.offboarded == [1]
