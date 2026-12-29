import asyncio
import hashlib
from uuid import uuid4

from conftest import ORIGIN, PASSWORD

LOGIN = "/api/v1/auth/login"
REGISTER = "/api/v1/auth/register"
ME = "/api/v1/me"


def signup(**overrides):
    return {
        "email": "new@example.com",
        "display_name": "New User",
        "password": PASSWORD,
    } | overrides


async def test_register_signs_in_and_creates_personal_tenant(client, execute):
    response = await client.post(REGISTER, json=signup(email="  New@Example.com "))
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "new@example.com"
    assert body["role"] == "owner"
    assert "password" not in response.text

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=43200" in cookie

    me = await client.get(ME)
    assert me.status_code == 200
    assert me.json()["tenant"] == body["tenant"]

    [user] = await execute("SELECT password_hash FROM users")
    assert user["password_hash"].startswith("$argon2id$")


async def test_only_token_digest_is_stored(register, execute):
    account = await register()
    token = account.client.cookies["algo_session"]
    [row] = await execute("SELECT token_hash FROM auth_sessions")
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()


async def test_duplicate_email_rejected_even_when_concurrent(new_client, execute):
    first, second = new_client(), new_client()
    results = await asyncio.gather(
        first.post(REGISTER, json=signup()),
        second.post(REGISTER, json=signup(email="NEW@example.com")),
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    assert (await execute("SELECT count(*) AS n FROM tenants"))[0]["n"] == 1


async def test_registration_validation_never_echoes_password(client):
    response = await client.post(REGISTER, json=signup(password="tooshort", email="nope"))
    assert response.status_code == 422
    fields = {d["field"] for d in response.json()["error"]["details"]}
    assert fields == {"email", "password"}
    assert "tooshort" not in response.text


async def test_registration_rejects_unusable_names(client):
    for name in ("   ", "bad\x00name", "x" * 81):
        response = await client.post(REGISTER, json=signup(display_name=name))
        assert response.status_code == 422, name


async def test_registration_can_be_disabled(app, client):
    app.state.settings = app.state.settings.model_copy(update={"registration_enabled": False})
    assert (await client.get("/api/v1/auth/config")).json()["registration_enabled"] is False
    response = await client.post(REGISTER, json=signup())
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "registration_disabled"


async def test_login_success_and_identical_failures(register, client, execute):
    await register("known@example.com")
    good = await client.post(LOGIN, json={"email": "Known@example.com", "password": PASSWORD})
    assert good.status_code == 200

    wrong = await client.post(LOGIN, json={"email": "known@example.com", "password": "wrong"})
    missing = await client.post(LOGIN, json={"email": "nobody@example.com", "password": "wrong"})
    for response in (wrong, missing):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_credentials"
    assert wrong.json()["error"]["message"] == missing.json()["error"]["message"]

    events = await execute("SELECT event FROM audit_events ORDER BY created_at")
    assert [e["event"] for e in events] == [
        "auth.registered", "auth.logged_in", "auth.login_failed", "auth.login_failed",
    ]  # fmt: skip


async def test_login_replaces_the_browsers_previous_session(register, execute):
    account = await register("again@example.com")
    old = account.client.cookies["algo_session"]
    await account.client.post(LOGIN, json={"email": "again@example.com", "password": PASSWORD})
    assert account.client.cookies["algo_session"] != old
    assert (await execute("SELECT count(*) AS n FROM auth_sessions"))[0]["n"] == 1


async def test_disabled_user_loses_access_immediately(register, client, execute):
    account = await register("off@example.com")
    await execute("UPDATE users SET is_active = false")
    assert (await account.client.get(ME)).status_code == 401
    response = await client.post(LOGIN, json={"email": "off@example.com", "password": PASSWORD})
    assert response.status_code == 401


async def test_session_expires(register, execute):
    account = await register()
    [row] = await execute(
        "SELECT extract(epoch FROM expires_at - now()) / 3600 AS hours FROM auth_sessions"
    )
    assert 11.9 < row["hours"] <= 12

    await execute("UPDATE auth_sessions SET expires_at = now() - interval '1 second'")
    response = await account.client.get(ME)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_expired"
    assert (await account.send("PATCH", "/me", {"display_name": "Late"})).status_code == 401


async def test_logout_revokes_only_this_session_on_the_server(register, client):
    account = await register("out@example.com")
    await client.post(LOGIN, json={"email": "out@example.com", "password": PASSWORD})
    stolen = account.client.cookies["algo_session"]

    assert (await account.send("POST", "/auth/logout")).status_code == 204
    assert "algo_session" not in account.client.cookies

    # Replaying the old cookie must fail; the other device stays signed in.
    account.client.cookies.set("algo_session", stolen)
    assert (await account.client.get(ME)).status_code == 401
    assert (await client.get(ME)).status_code == 200


async def test_forged_cookie_rejected(client):
    client.cookies.set("algo_session", uuid4().hex)
    assert (await client.get(ME)).status_code == 401


async def test_state_changes_require_this_sessions_csrf_token(register):
    account, other = await register(), await register()
    path, body = "/api/v1/me", {"display_name": "Hacked"}
    for headers in ({}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": other.me["csrf_token"]}):
        response = await account.client.patch(path, json=body, headers=headers)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"
    assert (await account.client.post("/api/v1/auth/logout")).status_code == 403
    assert (await account.client.get(ME)).json()["user"]["display_name"] == "Test User"


async def test_foreign_origin_blocked_on_public_and_private_routes(register, client):
    account = await register("origin@example.com")
    for origin in ("https://evil.example", "null", f"{ORIGIN}.evil.example"):
        login = await client.post(
            LOGIN,
            json={"email": "origin@example.com", "password": PASSWORD},
            headers={"Origin": origin},
        )
        assert login.status_code == 403
        assert "set-cookie" not in login.headers
        update = await account.client.patch(
            "/api/v1/me",
            json={"display_name": "Hacked"},
            headers={"Origin": origin, "X-CSRF-Token": account.me["csrf_token"]},
        )
        assert update.status_code == 403


async def test_login_rate_limited_per_account_and_reset_on_success(app, register, new_client):
    app.state.settings = app.state.settings.model_copy(update={"login_max_attempts_per_account": 3})
    await register("target@example.com")
    client = new_client()

    async def attempt(email: str, password: str) -> int:
        response = await client.post(LOGIN, json={"email": email, "password": password})
        if response.status_code == 429:
            assert int(response.headers["retry-after"]) > 0
        return response.status_code

    assert [await attempt("target@example.com", "bad") for _ in range(2)] == [401, 401]
    assert await attempt("target@example.com", PASSWORD) == 200  # clears the counter
    assert [await attempt("target@example.com", "bad") for _ in range(4)] == [401, 401, 401, 429]
    assert await attempt("target@example.com", PASSWORD) == 429
    assert await attempt("someone-else@example.com", "bad") == 401


async def test_login_rate_limited_per_ip(app, client):
    app.state.settings = app.state.settings.model_copy(update={"login_max_attempts_per_ip": 2})
    codes = [
        (await client.post(LOGIN, json={"email": f"u{i}@example.com", "password": "x"})).status_code
        for i in range(3)
    ]
    assert codes == [401, 401, 429]
