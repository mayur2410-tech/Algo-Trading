from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

PUBLIC = {
    ("GET", "/api/v1/auth/config"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/register"),
    ("GET", "/health/live"),
    ("GET", "/health/ready"),
}


async def test_every_non_public_route_requires_a_session(app, client):
    operations = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    assert operations >= PUBLIC
    protected = operations - PUBLIC
    assert len(protected) >= 8
    for method, path in protected:
        url = path.replace("{preference_id}", str(uuid4()))
        response = await client.request(method, url, json={"value": "x"})
        assert response.status_code == 401, (method, path)


async def test_cannot_read_or_change_another_tenants_record_by_id(register):
    a, b = await register(), await register()
    theirs = (await b.send("GET", "/preferences")).json()[0]

    read = await a.send("GET", f"/preferences/{theirs['id']}")
    write = await a.send("PATCH", f"/preferences/{theirs['id']}", {"value": "dark"})
    missing = await a.send("GET", f"/preferences/{uuid4()}")
    assert read.status_code == write.status_code == missing.status_code == 404
    # Indistinguishable from a record that does not exist.
    assert read.json()["error"]["message"] == missing.json()["error"]["message"]
    assert (await b.send("GET", f"/preferences/{theirs['id']}")).json() == theirs


async def test_lists_contain_only_own_records_despite_manipulated_input(register):
    a, b = await register(), await register()
    b_tenant = b.me["tenant"]["id"]
    b_ids = {p["id"] for p in (await b.send("GET", "/preferences")).json()}

    response = await a.client.get(
        f"/api/v1/preferences?tenant_id={b_tenant}", headers={"X-Tenant-ID": b_tenant}
    )
    assert len(response.json()) == 2
    assert not b_ids & {p["id"] for p in response.json()}

    members = (await a.send("GET", f"/tenants/current/members?tenant_id={b_tenant}")).json()
    assert [m["id"] for m in members] == [a.me["user"]["id"]]


async def test_tenant_id_in_payload_is_rejected(register):
    a, b = await register(), await register()
    smuggled = {"tenant_id": b.me["tenant"]["id"]}
    own = (await a.send("GET", "/preferences")).json()[0]
    for path, body in (
        ("/me", {"display_name": "x"}),
        ("/tenants/current", {"name": "Taken over"}),
        (f"/preferences/{own['id']}", {"value": "dark"}),
    ):
        assert (await a.send("PATCH", path, body | smuggled)).status_code == 422
    assert (await b.client.get("/api/v1/me")).json()["tenant"]["name"] == "Personal workspace"


async def test_same_tenant_members_cannot_see_each_others_preferences(register, execute):
    owner, member = await register(), await register()
    ids = {"t": owner.me["tenant"]["id"], "u": member.me["user"]["id"]}
    await execute("INSERT INTO tenant_memberships VALUES (:t, :u, 'member')", **ids)
    await execute("UPDATE auth_sessions SET tenant_id = :t WHERE user_id = :u", **ids)

    owners = (await owner.send("GET", "/preferences")).json()
    assert (await member.send("GET", "/preferences")).json() == []
    assert (await member.send("GET", f"/preferences/{owners[0]['id']}")).status_code == 404

    # The member role is enforced, and read live from the database.
    assert (await member.send("GET", "/tenants/current/members")).status_code == 403
    assert (await member.send("PATCH", "/tenants/current", {"name": "Mine"})).status_code == 403
    assert (await owner.send("GET", "/tenants/current/members")).status_code == 200


async def test_removed_member_loses_session_at_once(register, execute):
    account = await register()
    await execute("DELETE FROM tenant_memberships")
    assert (await account.client.get("/api/v1/me")).status_code == 401


async def test_database_refuses_rows_for_non_members(register, execute):
    a, b = await register(), await register()
    with pytest.raises(IntegrityError):
        await execute(
            "INSERT INTO preferences (id, tenant_id, user_id, key, value)"
            " VALUES (gen_random_uuid(), :t, :u, 'theme', 'dark')",
            t=a.me["tenant"]["id"],
            u=b.me["user"]["id"],
        )


async def test_owner_updates_profile_tenant_and_preferences(register):
    account = await register()
    assert (await account.send("PATCH", "/me", {"display_name": " Asha "})).json()["user"][
        "display_name"
    ] == "Asha"
    assert (await account.send("PATCH", "/tenants/current", {"name": "Desk"})).status_code == 200
    prefs = {p["key"]: p for p in (await account.send("GET", "/preferences")).json()}
    assert prefs["timezone"]["value"] == "Asia/Kolkata"

    url = f"/preferences/{prefs['theme']['id']}"
    assert (await account.send("PATCH", url, {"value": "dark"})).json()["value"] == "dark"
    assert (await account.send("PATCH", url, {"value": "Asia/Kolkata"})).status_code == 422
    assert (await account.client.get("/api/v1/me")).json()["tenant"]["name"] == "Desk"
