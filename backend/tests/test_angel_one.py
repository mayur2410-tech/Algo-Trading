"""Angel One login and stock list. Every response here is made up from the documentation."""

import asyncio
import io
import json
import logging
import traceback
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from cryptography.fernet import Fernet

from app.market_data.angel_one import __main__ as cli
from app.market_data.angel_one import instruments
from app.market_data.angel_one.client import (
    AngelOneClient,
    BlockedRequest,
    Endpoint,
    Pacer,
    Refused,
    UnexpectedResponse,
)
from app.market_data.angel_one.instruments import (
    DecisionNeeded,
    UnusableFile,
    list_followed,
    parse_file,
    set_followed,
    sync_instruments,
)
from app.market_data.angel_one.session import AngelOneSession, LoginRefused, TokenStore
from app.market_data.angel_one.settings import AngelOneSettings
from app.market_data.clock import SimulatedClock
from app.market_data.provider import (
    AuthenticationExpired,
    NotConnected,
    ProviderUnavailable,
    RateLimited,
)
from app.market_data.sources import SOURCES

NOW = datetime(2026, 12, 29, 3, 0, tzinfo=UTC)  # 08:30 in India
MIDNIGHT = datetime(2026, 12, 29, 18, 30, tzinfo=UTC)
PIN, CODE = "7391", "482615"
SECRETS = {
    "api_key": "apikey-SECRET", "client_code": "CLIENT-SECRET", "pin": PIN, "code": CODE,
    "jwt": "jwt-SECRET", "refresh": "refresh-SECRET", "feed": "feed-SECRET",
}  # fmt: skip
TOKENS = {
    "jwtToken": SECRETS["jwt"], "refreshToken": SECRETS["refresh"], "feedToken": SECRETS["feed"],
}  # fmt: skip


def ok(data) -> httpx.Response:
    return httpx.Response(
        200, json={"status": True, "message": "SUCCESS", "errorcode": "", "data": data}
    )


def refused(code: str) -> httpx.Response:
    # The documentation shows "false" as text for failures.
    return httpx.Response(
        200, json={"status": "false", "message": "no", "errorcode": code, "data": "null"}
    )


class FakeAngelOne(httpx.MockTransport):
    """Answers in order per endpoint; the last answer repeats. Remembers each request."""

    def __init__(self, **answers) -> None:
        self.answers = {
            name: list(value) if isinstance(value, list) else [value]
            for name, value in ({
                "LOGIN": ok(TOKENS), "PROFILE": ok({"exchanges": ["NSE", "BSE"]}),
                "LOGOUT": ok(""), "REFRESH": ok(TOKENS | {"jwtToken": "jwt-SECRET-2"}),
            } | answers).items()
        }  # fmt: skip
        self.requests: list[httpx.Request] = []
        super().__init__(self.answer)

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        name = next(e.name for e in Endpoint if e.path == request.url.path)
        queue = self.answers[name]
        found = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(found, Exception):
            raise found
        return httpx.Response(found.status_code, content=found.content, headers=found.headers)

    @property
    def names(self) -> list[str]:
        return [next(e.name for e in Endpoint if e.path == r.url.path) for r in self.requests]


@pytest.fixture
def credentials() -> AngelOneSettings:
    return AngelOneSettings(
        live_enabled=True,
        api_key=SECRETS["api_key"],
        client_code=SECRETS["client_code"],
        encryption_key=Fernet.generate_key().decode(),
        local_ip="192.0.2.1",
        public_ip="198.51.100.1",
        mac_address="02:00:00:00:00:01",
    )


@pytest.fixture
def connect(app, credentials):
    def do(fake: FakeAngelOne, clock=None, credentials=credentials) -> AngelOneSession:
        clock = clock or SimulatedClock(NOW)
        client = AngelOneClient(credentials, clock, fake)
        return AngelOneSession(
            client, TokenStore(app.state.engine, credentials), credentials, clock
        )

    return do


def client_for(credentials, fake, clock=None) -> AngelOneClient:
    return AngelOneClient(credentials, clock or SimulatedClock(NOW), fake)


# --- Only market data addresses can be reached ---

ORDER_ADDRESSES = [
    ("POST", f"https://{host}/rest/secure/angelbroking/{path}")
    for host in ("apiconnect.angelone.in", "apiconnect-v2.angelone.in")
    for path in (
        "order/v1/placeOrder", "order/v1/modifyOrder", "order/v1/cancelOrder",
        "order/v1/convertPosition", "gtt/v1/createRule", "gtt/v1/modifyRule",
        "gtt/v1/cancelRule", "edis/v1/verifyDis", "edis/v1/generateTPIN",
    )
]  # fmt: skip


@pytest.mark.parametrize(
    ("method", "url"),
    [
        *ORDER_ADDRESSES,
        ("GET", Endpoint.LOGIN.url),
        ("GET", Endpoint.PROFILE.url.replace("https", "http")),
        ("GET", Endpoint.PROFILE.url + "?next=x"),
        ("GET", Endpoint.PROFILE.url.replace(".in/", ".in:8443/")),
        ("GET", Endpoint.PROFILE.url.replace("getProfile", "%67etProfile")),
        ("GET", Endpoint.PROFILE.url.replace("angelone.in", "angelone.in.example.com")),
        (
            "POST",
            Endpoint.LOGOUT.url.replace("logout", "../../order/v1/placeOrder"),
        ),
    ],
)
async def test_everything_else_is_blocked_before_it_leaves(credentials, method, url):
    fake = FakeAngelOne()
    client = client_for(credentials, fake)
    with pytest.raises(BlockedRequest):
        await client._http.request(method, url)
    assert fake.requests == []


def test_the_list_of_addresses_only_changes_on_purpose():
    assert {e.name for e in Endpoint} == {"LOGIN", "REFRESH", "PROFILE", "LOGOUT", "INSTRUMENTS"}
    for endpoint in Endpoint:
        assert not any(
            word in endpoint.path.lower() for word in ("order", "gtt", "edis", "position")
        )


async def test_redirects_are_not_followed(credentials):
    fake = FakeAngelOne(PROFILE=httpx.Response(302, headers={"Location": "https://example.com"}))
    with pytest.raises(UnexpectedResponse, match="302"):
        await client_for(credentials, fake).call(Endpoint.PROFILE, jwt="x")
    assert len(fake.requests) == 1


# --- Pacing ---


async def test_requests_stay_within_the_published_limits():
    clock = SimulatedClock(NOW)
    second, minute = timedelta(seconds=1), timedelta(minutes=1)
    rules = {Endpoint.PROFILE: ((2, second), (5, minute))}
    pacer, sent = Pacer(clock, rules), []
    for _ in range(12):
        await pacer.wait(Endpoint.PROFILE)
        sent.append(clock.now())
    for count, period in rules[Endpoint.PROFILE]:
        assert all(b - a >= period for a, b in zip(sent, sent[count:], strict=False))
    assert sent[-1] - sent[0] <= 2 * minute + second  # no slower than needed


# --- Answers ---


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (refused("AG8001"), AuthenticationExpired),
        (refused("AG8002"), AuthenticationExpired),
        (httpx.Response(401), AuthenticationExpired),
        (httpx.Response(403, text="Access denied because of exceeding rate limit"), RateLimited),
        (httpx.Response(429), RateLimited),
        (httpx.Response(403, text="Forbidden"), UnexpectedResponse),
        (httpx.Response(502, text="<html>"), ProviderUnavailable),
        (refused("AB2001"), ProviderUnavailable),
        (refused("AB1006"), Refused),
        (refused("<script>"), Refused),
        (httpx.Response(200, text="<html>maintenance</html>"), UnexpectedResponse),
        (httpx.Response(200, json=[1]), UnexpectedResponse),
        (httpx.Response(200, json={}), UnexpectedResponse),
        (httpx.Response(200, content=b" " * 1_100_000), UnexpectedResponse),
        (httpx.ReadTimeout("slow"), ProviderUnavailable),
        (httpx.ConnectError("down"), ProviderUnavailable),
    ],
)
async def test_problems_become_known_errors(credentials, answer, error):
    with pytest.raises(error) as caught:
        await client_for(credentials, FakeAngelOne(PROFILE=answer)).call(Endpoint.PROFILE, jwt="x")
    assert "script" not in str(caught.value)


# --- Session ---


async def test_login_sends_what_is_documented_and_stores_only_encrypted_tokens(connect, execute):
    fake = FakeAngelOne()
    session = connect(fake)
    assert await session.login(PIN, CODE) == MIDNIGHT
    request = fake.requests[0]
    assert json.loads(request.content) == {
        "clientcode": SECRETS["client_code"], "password": PIN, "totp": CODE,
    }  # fmt: skip
    assert request.headers["X-PrivateKey"] == SECRETS["api_key"]
    assert request.headers["X-UserType"] == "USER" and request.headers["X-SourceID"] == "WEB"
    assert request.headers["X-ClientPublicIP"] == "198.51.100.1"
    assert "Authorization" not in request.headers

    row = (await execute("SELECT * FROM provider_sessions"))[0]
    assert row["expires_at"] == MIDNIGHT
    stored = bytes(row["encrypted_tokens"])
    assert not any(secret.encode() in stored for secret in SECRETS.values())

    tokens = await session.tokens()
    assert (tokens.jwt, tokens.feed) == (SECRETS["jwt"], SECRETS["feed"])
    assert "SECRET" not in repr(tokens)
    assert await session.exchanges() == "NSE, BSE"
    assert fake.requests[-1].headers["Authorization"] == f"Bearer {SECRETS['jwt']}"


@pytest.mark.parametrize("answer", [refused("AB1007"), refused("AG8001"), refused("AB1000")])
async def test_a_refused_login_is_sent_once(connect, execute, answer):
    fake = FakeAngelOne(LOGIN=answer)
    with pytest.raises(LoginRefused):
        await connect(fake).login(PIN, CODE)
    assert fake.names == ["LOGIN"]
    assert await execute("SELECT * FROM provider_sessions") == []


@pytest.mark.parametrize("answer", [httpx.ReadTimeout("slow"), httpx.Response(503)])
async def test_an_unanswered_login_is_not_repeated_either(connect, answer):
    fake = FakeAngelOne(LOGIN=answer)
    with pytest.raises(ProviderUnavailable):
        await connect(fake).login(PIN, CODE)
    assert fake.names == ["LOGIN"]


@pytest.mark.parametrize(
    ("pin", "code"), [("", CODE), ("12a4", CODE), (PIN, "12345"), (PIN, "12345x"), (PIN, "")]
)
async def test_mistyped_codes_are_not_sent(connect, pin, code):
    fake = FakeAngelOne()
    with pytest.raises(LoginRefused, match="nothing was sent"):
        await connect(fake).login(pin, code)
    assert fake.requests == []


@pytest.mark.parametrize("data", [None, "x", {}, TOKENS | {"feedToken": ""}])
async def test_incomplete_login_answers_are_not_stored(connect, execute, data):
    with pytest.raises(UnexpectedResponse):
        await connect(FakeAngelOne(LOGIN=ok(data))).login(PIN, CODE)
    assert await execute("SELECT * FROM provider_sessions") == []


async def test_second_login_needs_a_logout(connect):
    fake = FakeAngelOne()
    session = connect(fake)
    await session.login(PIN, CODE)
    with pytest.raises(LoginRefused, match="already"):
        await session.login(PIN, CODE)
    assert fake.names == ["LOGIN"]


async def test_the_session_ends_at_midnight_in_india(connect, execute):
    clock = SimulatedClock(NOW)
    session = connect(FakeAngelOne(), clock)
    await session.login(PIN, CODE)
    await clock.sleep_until(MIDNIGHT - timedelta(seconds=1))
    await session.tokens()
    await clock.sleep_until(MIDNIGHT)
    with pytest.raises(NotConnected):
        await session.tokens()
    assert await execute("SELECT * FROM provider_sessions") == []


async def test_an_expired_token_is_refreshed_once(connect):
    fake = FakeAngelOne(PROFILE=[refused("AG8002"), ok({"exchanges": "[NSE]"})])
    session = connect(fake)
    await session.login(PIN, CODE)
    assert await session.exchanges() == "NSE"
    assert fake.names == ["LOGIN", "PROFILE", "REFRESH", "PROFILE"]
    assert json.loads(fake.requests[2].content) == {"refreshToken": SECRETS["refresh"]}
    tokens = await session.tokens()
    assert (tokens.jwt, tokens.expires_at) == ("jwt-SECRET-2", MIDNIGHT)


@pytest.mark.parametrize(
    ("sent", "shown"),
    [(["nse_cm", "bse_cm"], "nse_cm, bse_cm"), ('[ "NSE", "BSE" ]', "NSE, BSE"),
     (None, "not reported"), ([], "not reported")],
)  # fmt: skip
async def test_exchanges_are_shown_as_sent(connect, sent, shown):
    session = connect(FakeAngelOne(PROFILE=ok({"exchanges": sent})))
    await session.login(PIN, CODE)
    assert await session.exchanges() == shown


async def test_a_dead_session_is_forgotten(connect):
    fake = FakeAngelOne(PROFILE=refused("AG8002"), REFRESH=refused("AB8051"))
    session = connect(fake)
    await session.login(PIN, CODE)
    with pytest.raises(AuthenticationExpired):
        await session.exchanges()
    with pytest.raises(NotConnected):
        await session.tokens()


@pytest.mark.parametrize(
    ("answer", "confirmed"),
    [(ok(""), True), (refused("AG8002"), True), (httpx.Response(500), False)],
)
async def test_logout_always_removes_the_tokens(connect, execute, answer, confirmed):
    fake = FakeAngelOne(LOGOUT=answer)
    session = connect(fake)
    await session.login(PIN, CODE)
    assert await session.logout() is confirmed
    assert await execute("SELECT * FROM provider_sessions") == []
    assert await session.logout() is True
    assert fake.names.count("LOGOUT") == 1


async def test_another_encryption_key_cannot_read_the_session(connect, credentials, execute):
    await connect(FakeAngelOne()).login(PIN, CODE)
    changed = credentials.model_copy(
        update={"encryption_key": type(credentials.api_key)(Fernet.generate_key().decode())}
    )
    other = connect(FakeAngelOne(), credentials=changed)
    with pytest.raises(NotConnected, match="another key"):
        await other.tokens()
    assert await other.logout() is False
    assert await execute("SELECT * FROM provider_sessions") == []


# --- Stock list ---


def share(token, symbol: str, **changes) -> dict:
    return {
        "token": str(token), "symbol": f"{symbol}-EQ", "name": symbol, "expiry": "",
        "strike": "-1.000000", "lotsize": "1", "instrumenttype": "", "exch_seg": "nse_cm",
        "tick_size": "5.000000", "is_cas_enabled": True,
    } | changes  # fmt: skip


BASE = [share(1, "ALPHA"), share(2, "BRAVO", is_cas_enabled=False), share(3, "CHARLIE")]


def file(*entries) -> bytes:
    return json.dumps(entries).encode()


@pytest.fixture
def sync(app):
    async def do(*entries, padding=20, **options):
        # Unchanging extra shares, so that small edits are not seen as a shrinking file.
        extra = [share(900 + n, f"EXTRA{n}") for n in range(padding)]
        options = {"min_listings": 1} | options
        return await sync_instruments(app.state.engine, file(*entries, *extra), **options)

    return do


@pytest.fixture
def shares(execute):
    async def do() -> dict[str, dict]:
        rows = await execute("SELECT * FROM instruments WHERE symbol NOT LIKE 'EXTRA%'")
        return {(r["symbol"] if r["active"] else f"({r['symbol']})"): dict(r) for r in rows}

    return do


def test_only_nse_shares_are_taken():
    listings = parse_file(
        file(
            *BASE,
            share(4, "X", exch_seg="NFO"),
            share(5, "X", exch_seg="bse_cm"),
            share(6, "X") | {"symbol": "X-BE"},
            share(7, "Nifty 50", exch_seg="NSE") | {"symbol": "Nifty 50"},
            share(8, "DELTA", exch_seg="NSE"),
            share(9, "011NSETEST"),
            "junk",
        ),
        min_listings=1,
    )
    assert [x.symbol for x in listings] == ["ALPHA", "BRAVO", "CHARLIE", "DELTA"]
    assert listings[0].tick_size == Decimal("0.05")
    assert [x.closing_auction for x in listings[:2]] == [True, False]


@pytest.mark.parametrize(
    "content",
    [
        b"{}",
        file(),
        file(share(1, "A"), share(1, "B")),
        file(share(1, "A"), share(2, "A")),
        file(share("x", "A")),
        file(share(1, "")),
        file(share(1, "A", tick_size="0")),
        file(share(1, "A", tick_size="abc")),
        file(share(1, "A", tick_size="NaN")),
        file(share(1, "A", lotsize="0")),
        file({k: v for k, v in share(1, "A").items() if k != "is_cas_enabled"}),
    ],
)
def test_broken_files_are_refused(content):
    with pytest.raises(UnusableFile):
        parse_file(content, min_listings=1)
    with pytest.raises(UnexpectedResponse):
        parse_file(content[:-1], min_listings=1)


async def test_sync_adds_updates_and_repeats(sync, shares, execute):
    result = await sync(*BASE)
    assert (result.total, result.added, result.changed) == (23, 23, 0)
    first = await shares()
    assert first["ALPHA"]["provider_token"] == "1" and first["ALPHA"]["source"] == "angel_one"
    assert not first["BRAVO"]["closing_auction"]

    result = await sync(*BASE)
    assert (result.added, result.changed, result.gone) == (0, 0, ())
    assert await shares() == first

    result = await sync(BASE[0], share(2, "BRAVO"), BASE[2], share(4, "DELTA"))
    assert (result.added, result.changed) == (1, 1)
    after = await shares()
    assert after["BRAVO"]["closing_auction"]
    assert {k: v["id"] for k, v in after.items() if k in first} == {
        k: v["id"] for k, v in first.items()
    }
    assert len(await execute("SELECT * FROM instrument_syncs")) == 3


async def test_suspiciously_small_files_change_nothing(sync, shares, app):
    await sync(*BASE)
    before = await shares()
    with pytest.raises(UnusableFile, match="we have 23"):
        await sync(BASE[0], padding=10)
    assert await shares() == before
    with pytest.raises(UnusableFile, match="only 3"):
        await sync_instruments(app.state.engine, file(*BASE))


async def test_renamed_shares_wait_for_a_decision(sync, shares):
    await sync(*BASE)
    before = await shares()
    renamed = [share(1, "ALPHANEW"), *BASE[1:], share(4, "DELTA")]
    with pytest.raises(DecisionNeeded) as caught:
        await sync(*renamed)
    assert [(q.token, q.text) for q in caught.value.questions] == [
        ("1", "ALPHA is now listed as ALPHANEW")
    ]
    assert await shares() == before

    await sync(*renamed, same=["1"])
    after = await shares()
    assert after["ALPHANEW"]["id"] == before["ALPHA"]["id"] and "ALPHA" not in after


async def test_a_reused_token_becomes_a_new_share(sync, shares, app):
    await sync(*BASE)
    await set_followed(app.state.engine, ["alpha"], True)
    before = await shares()
    result = await sync(share(1, "OTHER"), *BASE[1:], different=["1"])
    after = await shares()
    assert after["OTHER"]["id"] != before["ALPHA"]["id"]
    assert after["(ALPHA)"]["id"] == before["ALPHA"]["id"]
    assert after["(ALPHA)"]["provider_token"] is None
    assert result.followed_gone == ("ALPHA",) and not after["OTHER"]["followed"]


@pytest.mark.parametrize("answer", ["same", "different"])
async def test_a_changed_token_waits_for_a_decision(sync, shares, answer):
    await sync(*BASE)
    before = await shares()
    moved = [share(50, "ALPHA"), *BASE[1:]]
    with pytest.raises(DecisionNeeded, match="1 entries"):
        await sync(*moved)
    await sync(*moved, **{answer: ["50"]})
    after = await shares()
    assert after["ALPHA"]["provider_token"] == "50"
    assert (after["ALPHA"]["id"] == before["ALPHA"]["id"]) is (answer == "same")


async def test_two_shares_can_swap_symbols(sync, shares):
    await sync(*BASE)
    before = await shares()
    await sync(share(1, "BRAVO"), share(2, "ALPHA"), BASE[2], same=["1", "2"])
    after = await shares()
    assert after["BRAVO"]["id"] == before["ALPHA"]["id"]
    assert after["ALPHA"]["id"] == before["BRAVO"]["id"]


async def test_gone_shares_are_kept_and_can_return(sync, shares, app):
    await sync(*BASE)
    await set_followed(app.state.engine, ["ALPHA"], True)
    before = await shares()
    result = await sync(*BASE[1:])
    assert result.gone == result.followed_gone == ("ALPHA",)
    assert await list_followed(app.state.engine) == [("ALPHA", "ALPHA", False)]
    await sync(*BASE)
    assert (await shares())["ALPHA"]["id"] == before["ALPHA"]["id"]


async def test_answers_must_match_a_question(sync, shares):
    await sync(*BASE)
    with pytest.raises(ValueError, match="no open question"):
        await sync(*BASE, same=["1"])
    with pytest.raises(ValueError, match="both"):
        await sync(*BASE, same=["1"], different=["1"])


async def test_following(sync, app, monkeypatch):
    await sync(*BASE)
    engine = app.state.engine
    monkeypatch.setattr(instruments, "MAX_FOLLOWED", 2)
    await set_followed(engine, ["alpha", "BRAVO"], True)
    with pytest.raises(ValueError, match="at most 2"):
        await set_followed(engine, ["CHARLIE"], True)
    with pytest.raises(ValueError, match="NOPE"):
        await set_followed(engine, ["CHARLIE", "NOPE"], True)
    await set_followed(engine, ["ALPHA"], False)
    assert [symbol for symbol, _, _ in await list_followed(engine)] == ["BRAVO"]


async def test_angel_one_shares_stay_out_of_the_web_app(sync, shares, register):
    await sync(*BASE)
    assert "angel_one" not in SOURCES
    account = await register()
    assert (await account.client.get("/api/v1/market-data/instruments")).json() == []
    response = await account.client.get(
        f"/api/v1/market-data/instruments/{(await shares())['ALPHA']['id']}/candles",
        params={"start": "2026-12-28T00:00:00Z", "end": "2026-12-29T00:00:00Z"},
    )
    assert response.status_code == 404


# --- Command line ---


@pytest.fixture
def command(app, credentials, monkeypatch):
    for name, value in credentials.model_dump().items():
        text = value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)
        monkeypatch.setenv(f"ANGEL_ONE_{name.upper()}", text)

    async def do(*arguments, fake=None) -> tuple[str, str | None]:
        answers = iter([PIN, CODE])
        output, stopped = io.StringIO(), None

        def call() -> None:
            nonlocal stopped
            try:
                cli.main(
                    arguments,
                    transport=fake or FakeAngelOne(),
                    clock=SimulatedClock(NOW),
                    ask=lambda _: next(answers),
                )
            except SystemExit as error:
                stopped = str(error)

        with redirect_stdout(output):
            await asyncio.to_thread(call)
        return output.getvalue(), stopped

    return do


async def test_a_day_at_the_command_line(command):
    everything = [share(n, f"SHARE{n}") for n in range(600)]
    fake = FakeAngelOne(INSTRUMENTS=httpx.Response(200, content=file(*everything)))
    assert "Logged in until 30 Dec 00:00" in (await command("login", fake=fake))[0]
    assert "Exchanges: NSE, BSE" in (await command("status", "--check", fake=fake))[0]
    assert "600 added" in (await command("sync", fake=fake))[0]
    # The public file must never receive credentials.
    sent = str(fake.requests[-1].headers)
    assert fake.names[-1] == "INSTRUMENTS" and "SECRET" not in sent and "privatekey" not in sent
    assert "1 followed" in (await command("follow", "share5"))[0]
    assert "SHARE5" in (await command("followed"))[0]
    assert (await command("logout", fake=fake))[0] == "Logged out\n"
    assert "not logged in" in (await command("status"))[1]

    everything[0] = share(0, "RENAMED")
    fake = FakeAngelOne(INSTRUMENTS=httpx.Response(200, content=file(*everything)))
    _, stopped = await command("sync", fake=fake)
    assert "0: SHARE0 is now listed as RENAMED" in stopped and "--same" in stopped


async def test_check_does_everything_in_one_go(command, execute):
    shares = file(*(share(n, f"SHARE{n}") for n in range(600)))
    fake = FakeAngelOne(INSTRUMENTS=httpx.Response(200, content=shares))
    output, stopped = await command("check", fake=fake)
    assert stopped is None and "600 added" in output and output.endswith("Logged out\n")
    assert fake.names == ["LOGIN", "PROFILE", "INSTRUMENTS", "LOGOUT"]


@pytest.mark.parametrize("broken", ["PROFILE", "INSTRUMENTS"])
async def test_check_logs_out_even_when_a_step_fails(command, execute, broken):
    fake = FakeAngelOne(**({"INSTRUMENTS": httpx.Response(200, content=b"[]")}
                           | {broken: httpx.Response(500)}))  # fmt: skip
    output, stopped = await command("check", fake=fake)
    assert "Stopped" in stopped and output.endswith("Logged out\n")
    assert await execute("SELECT * FROM provider_sessions") == []


async def test_check_stops_after_one_refused_login(command):
    fake = FakeAngelOne(LOGIN=refused("AB1007"))
    _, stopped = await command("check", fake=fake)
    assert "AB1007" in stopped and fake.names == ["LOGIN"]


@pytest.mark.parametrize(
    "arguments", [["check"], ["login"], ["logout"], ["sync"], ["status", "--check"]]
)
async def test_nothing_is_sent_until_live_use_is_switched_on(command, monkeypatch, arguments):
    monkeypatch.setenv("ANGEL_ONE_LIVE_ENABLED", "false")
    fake = FakeAngelOne()
    _, stopped = await command(*arguments, fake=fake)
    assert "nothing was sent" in stopped and fake.requests == []


def test_live_use_is_off_by_default():
    assert AngelOneSettings.model_fields["live_enabled"].default is False


async def test_missing_settings_are_named_without_their_values(command, monkeypatch):
    monkeypatch.setenv("ANGEL_ONE_API_KEY", "")
    monkeypatch.setenv("ANGEL_ONE_ENCRYPTION_KEY", "")
    _, stopped = await command("login")
    assert "ANGEL_ONE_API_KEY, ANGEL_ONE_ENCRYPTION_KEY" in stopped
    monkeypatch.setenv("ANGEL_ONE_API_KEY", "x")
    monkeypatch.setenv("ANGEL_ONE_ENCRYPTION_KEY", "bad-key-SECRET")
    _, stopped = await command("login")
    assert "not a valid key" in stopped and "SECRET" not in stopped


@pytest.mark.parametrize(
    "answer",
    [ok(TOKENS), refused("AB1007"), httpx.Response(500), httpx.ReadTimeout("x"), ok({}),
     httpx.Response(200, text=" ".join(SECRETS.values()))],
)  # fmt: skip
async def test_secrets_never_reach_output_errors_or_logs(command, connect, caplog, answer):
    caplog.set_level(logging.DEBUG)
    output, stopped = await command("login", fake=FakeAngelOne(LOGIN=answer))
    shown = [output, stopped or "", caplog.text]
    try:
        await connect(FakeAngelOne(LOGIN=answer, PROFILE=answer)).login(PIN, CODE)
    except Exception as error:
        shown.append("".join(traceback.TracebackException.from_exception(
            error, capture_locals=False).format()))  # fmt: skip
        assert error.__cause__ is None
    for secret in SECRETS.values():
        assert not any(secret in text for text in shown)


def test_new_key_is_usable(capsys):
    cli.main(["new-key"])
    Fernet(capsys.readouterr().out.strip())
