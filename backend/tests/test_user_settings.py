"""Reading one setting of a user"""

import uuid


def email(name):
    return f"{name}-{uuid.uuid4().hex[:8]}@test.local"


def get(client, auth_headers, user, url):
    response = client.get(url, headers=auth_headers(user))
    return response.status_code, response.get_json()


def test_a_saved_setting_is_answered(db, client, auth_headers, make_user, enable_plugins):
    alice = make_user(email("alice"))
    enable_plugins(alice, "live-mode")
    status, body = get(client, auth_headers, alice, f"/user-settings/get-for-user/{alice.id}/Plugins.enabled_plugins")
    assert status == 200
    assert body["name"] == "Plugins.enabled_plugins" and body["value"] == ["live-mode"]


def test_a_setting_never_saved_is_not_found(db, client, auth_headers, make_user):
    alice = make_user(email("alice"))
    status, body = get(client, auth_headers, alice, f"/user-settings/get-for-user/{alice.id}/Plugins.enabled_plugins")
    assert status == 404
    assert body == {"error": "Setting `Plugins.enabled_plugins` was never saved for this user"}


def test_an_unknown_setting_is_not_found(db, client, auth_headers, make_user):
    alice = make_user(email("alice"))
    status, body = get(client, auth_headers, alice, f"/user-settings/get-for-user/{alice.id}/Nope.nothing")
    assert status == 404
    assert body == {"error": "Unknown setting `Nope.nothing`"}


def test_the_settings_of_another_user_stay_out_of_reach(db, client, auth_headers, make_user, enable_plugins):
    alice, bob = make_user(email("alice")), make_user(email("bob"))
    enable_plugins(bob, "live-mode")
    status, _ = get(client, auth_headers, alice, f"/user-settings/get-for-user/{bob.id}/Plugins.enabled_plugins")
    assert status == 403
    root = make_user(email("root"), is_admin=True)
    status, body = get(client, auth_headers, root, f"/user-settings/get-for-user/{bob.id}/Plugins.enabled_plugins")
    assert status == 200 and body["value"] == ["live-mode"]
