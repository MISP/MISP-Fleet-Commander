"""Servers can be pinned to the top of their fleet's table: the pin is stored on the server and listed with it"""
import uuid

import pytest


@pytest.fixture()
def owned(db, make_user):
    """A user with a fleet of two servers"""
    from application.DBModels import Fleet, Server

    tag = uuid.uuid4().hex[:8]
    user = make_user(f"pin-{tag}@test.local")
    fleet = Fleet(name=f"Pin fleet {tag}", description="", user_id=user.id, timestamp=1)
    db.session.add(fleet)
    db.session.commit()
    servers = [Server(name=f"pin-{name}-{tag}", url=f"https://{name}.test", authkey="k" * 40, fleet_id=fleet.id,
                      user_id=user.id) for name in ("first", "second")]
    db.session.add_all(servers)
    db.session.commit()
    return user, fleet, servers


def listed(client, auth_headers, user, fleet):
    response = client.get(f"/servers/index/{fleet.id}", headers=auth_headers(user))
    return {server["id"]: server["pinned"] for server in response.get_json()}


def test_servers_are_not_pinned_by_default(client, auth_headers, owned):
    user, fleet, servers = owned
    assert listed(client, auth_headers, user, fleet) == {servers[0].id: False, servers[1].id: False}


def test_pin_and_unpin(client, auth_headers, owned, db):
    from application.DBModels import Server

    user, fleet, servers = owned
    response = client.post(f"/servers/pin/{servers[1].id}", json={"pinned": True}, headers=auth_headers(user))
    assert response.status_code == 200
    assert response.get_json() == {"id": servers[1].id, "pinned": True}
    assert listed(client, auth_headers, user, fleet) == {servers[0].id: False, servers[1].id: True}

    response = client.post(f"/servers/pin/{servers[1].id}", json={"pinned": False}, headers=auth_headers(user))
    assert response.get_json() == {"id": servers[1].id, "pinned": False}
    db.session.expire_all()
    assert db.session.get(Server, servers[1].id).pinned is False


@pytest.mark.parametrize("body", [{}, {"pinned": "yes"}, {"pinned": 1}, {"pinned": None}, None])
def test_pin_needs_a_boolean(client, auth_headers, owned, db, body):
    from application.DBModels import Server

    user, _, servers = owned
    response = client.post(f"/servers/pin/{servers[0].id}", json=body, headers=auth_headers(user))
    assert response.status_code == 400
    db.session.expire_all()
    assert db.session.get(Server, servers[0].id).pinned is False


def test_unknown_server(client, auth_headers, owned):
    user, _, _ = owned
    response = client.post("/servers/pin/999999", json={"pinned": True}, headers=auth_headers(user))
    assert response.status_code == 404


def test_editing_a_server_keeps_its_pin(client, auth_headers, owned, db):
    """The edit modal sends the whole server back: it renames, it does not pin or unpin"""
    from application.DBModels import Server

    user, _, servers = owned
    client.post(f"/servers/pin/{servers[0].id}", json={"pinned": True}, headers=auth_headers(user))
    response = client.post("/servers/edit", json={"id": servers[0].id, "name": "renamed", "pinned": False},
                           headers=auth_headers(user))
    assert response.status_code == 200
    db.session.expire_all()
    server = db.session.get(Server, servers[0].id)
    assert server.name == "renamed" and server.pinned is True
