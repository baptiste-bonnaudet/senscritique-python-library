"""Authenticated client operations against recorded fixtures (respx-mocked httpx).

Imports the concrete modules directly (``senscritique.auth``, ``.models``,
``.errors``) rather than the top-level package, since the top-level exports
are being added in parallel by another change.
"""

from __future__ import annotations

import asyncio
import datetime
import json
from typing import Any

import httpx
import pytest
import respx

from senscritique._transport import GRAPHQL_URL, AsyncTransport, RateLimit, RetryConfig
from senscritique.auth import AuthenticatedSensCritique
from senscritique.errors import (
    AuthenticationError,
    EmailNotValidatedError,
    GraphQLError,
    InvalidCredentialsError,
    ParseError,
    PermissionDeniedError,
    SessionExpiredError,
)
from senscritique.models import Session


def make_client(*, session: Session | None = None) -> AuthenticatedSensCritique:
    return AuthenticatedSensCritique(
        session=session,
        transport=AsyncTransport(
            rate_limit=RateLimit(min_interval=0),
            retry=RetryConfig(max_retries=0),
        ),
    )


def graphql_variables(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)["variables"]  # type: ignore[no-any-return]


def graphql_operation(request: httpx.Request) -> str:
    return json.loads(request.content)["operationName"]  # type: ignore[no-any-return]


STALE_SESSION = Session(token="stale-token", user_id=2499911, username="bbo8-dev")


# -- login / session -----------------------------------------------------


@respx.mock
async def test_login_parses_session_and_sets_raw_auth_header(
    load_fixture: Any,
) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_me.json")),
    ]
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        session = await sc.login("user@example.com", "hunter2")
        assert session.token == "test-token"
        assert session.user_id == 2499911
        assert session.username == "bbo8-dev"
        # Space-separated, timezone-less format, verified live.
        assert session.expires_at == datetime.datetime(2026, 9, 19, 1, 27, 55)
        assert sc.session == session

        # A subsequent authenticated call carries the raw token, no "Bearer".
        await sc.me()
    header = route.calls[-1].request.headers.get("authorization")
    assert header == "test-token"
    assert header is not None and "Bearer" not in header
    assert graphql_operation(route.calls[0].request) == "SignIn"
    variables = graphql_variables(route.calls[0].request)
    assert variables == {"email": "user@example.com", "password": "hunter2"}


def test_session_repr_and_str_redact_token_but_model_dump_does_not() -> None:
    session = Session(token="super-secret-token", user_id=1, username="someone")
    assert "super-secret-token" not in repr(session)
    assert "super-secret-token" not in str(session)
    assert "***" in repr(session)
    dumped = session.model_dump()
    assert dumped["token"] == "super-secret-token"


# -- error mapping ---------------------------------------------------------


@respx.mock
async def test_login_maps_other_auth_code_to_invalid_credentials(
    load_fixture: Any,
) -> None:
    respx.post(GRAPHQL_URL).respond(
        json=load_fixture("auth_error_invalid_credentials.json")
    )
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(InvalidCredentialsError):
            await sc.login("user@example.com", "wrong-password")


@respx.mock
async def test_email_not_validated_never_retried(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_error_email_not_validated.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(EmailNotValidatedError):
            await sc.wish(451178)
    assert route.call_count == 1


@respx.mock
async def test_list_permission_denied(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_error_permission_denied.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(PermissionDeniedError):
            await sc.list_items_minimal(2954484)
    assert route.call_count == 1


@respx.mock
async def test_login_unrelated_graphql_error_passes_through() -> None:
    """A GraphQL error with no auth/ or list/ code stays a plain GraphQLError."""
    respx.post(GRAPHQL_URL).respond(
        json={
            "errors": [{"message": "boom", "extensions": {"code": "internal/boom"}}],
            "data": None,
        }
    )
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(GraphQLError) as excinfo:
            await sc.login("user@example.com", "hunter2")
    assert not isinstance(excinfo.value, InvalidCredentialsError)


@respx.mock
async def test_relogin_and_retry_transparent(load_fixture: Any) -> None:
    """auth/unauthenticated-user triggers exactly one re-login and one retry."""
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),  # login()
        httpx.Response(
            200, json=load_fixture("auth_error_unauthenticated.json")
        ),  # me() fails: session expired
        httpx.Response(200, json=load_fixture("auth_login.json")),  # re-login
        httpx.Response(200, json=load_fixture("auth_me.json")),  # retried me()
    ]
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        user = await sc.me()
    assert user.id == 2499911
    assert user.username == "bbo8-dev"
    operations = [graphql_operation(call.request) for call in route.calls]
    assert operations == ["SignIn", "Me", "SignIn", "Me"]
    assert operations.count("SignIn") == 2
    assert operations.count("Me") == 2


@respx.mock
async def test_bare_session_reraises_session_expired_without_relogin(
    load_fixture: Any,
) -> None:
    """A client built from a Session alone holds no credentials to re-login with."""
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_error_unauthenticated.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(SessionExpiredError):
            await sc.me()
    assert route.call_count == 1


@respx.mock
async def test_write_with_no_session_raises_before_request() -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json={"data": {"productWish": True}})
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(AuthenticationError):
            await sc.wish(451178)
    assert route.call_count == 0


@respx.mock
async def test_rate_rejects_out_of_range_before_request() -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json={"data": {"productRate": {"id": 451178}}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ValueError):
            await sc.rate(451178, 0)
        with pytest.raises(ValueError):
            await sc.rate(451178, 11)
    assert route.call_count == 0


# -- writes: operation names, variables, id extraction ----------------------


@respx.mock
async def test_write_methods_post_expected_operation_and_variables() -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json={"data": {"productRate": {"id": 451178}}}),
        httpx.Response(200, json={"data": {"productUnrate": True}}),
        httpx.Response(200, json={"data": {"productWish": True}}),
        httpx.Response(200, json={"data": {"productUnwish": True}}),
        httpx.Response(
            200,
            json={
                "data": {"productDone": {"success": True, "hasFinishedSeason": False}}
            },
        ),
        httpx.Response(
            200,
            json={
                "data": {
                    "productUndone": {"success": False, "hasFinishedSeason": False}
                }
            },
        ),
        httpx.Response(200, json={"data": {"setProductDateDone": {"id": 451178}}}),
        httpx.Response(200, json={"data": {"productRecommend": True}}),
        httpx.Response(200, json={"data": {"productUnrecommend": True}}),
        httpx.Response(200, json={"data": {"productSetIsCurrent": True}}),
        httpx.Response(200, json={"data": {"productRemoveIsCurrent": True}}),
        httpx.Response(200, json={"data": {"contactLike": {"id": 993}}}),
        httpx.Response(200, json={"data": {"contactUnlike": {"id": 993}}}),
    ]
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.rate(451178, 8)
        await sc.unrate(451178)
        await sc.wish(451178)
        await sc.unwish(451178)
        done = await sc.mark_done(451178)
        undone = await sc.unmark_done(451178)
        await sc.set_date_done(451178, datetime.date(2026, 7, 30))
        await sc.recommend(451178)
        await sc.unrecommend(451178)
        await sc.set_current(451178)
        await sc.remove_current(451178)
        await sc.like_contact(993)
        await sc.unlike_contact(993)

    assert done is True
    assert undone is False

    calls = route.calls
    expected: list[tuple[str, dict[str, Any]]] = [
        ("ProductRate", {"productId": 451178, "rating": 8}),
        ("ProductUnrate", {"productId": 451178}),
        ("ProductWish", {"productId": 451178}),
        ("ProductUnwish", {"productId": 451178}),
        ("ProductDone", {"productId": 451178}),
        ("ProductUndone", {"productId": 451178}),
        ("SetProductDateDone", {"productId": 451178, "date": "2026-07-30"}),
        ("ProductRecommend", {"productId": 451178}),
        ("ProductUnrecommend", {"productId": 451178}),
        ("ProductSetIsCurrent", {"productId": 451178}),
        ("ProductRemoveIsCurrent", {"productId": 451178}),
        ("ContactLike", {"id": 993}),
        ("ContactUnlike", {"id": 993}),
    ]
    assert len(calls) == len(expected)
    for call, (operation, variables) in zip(calls, expected, strict=True):
        assert graphql_operation(call.request) == operation
        assert graphql_variables(call.request) == variables


@respx.mock
async def test_write_accepts_int_numeric_string_and_url_ids() -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json={"data": {"productWish": True}}),
        httpx.Response(200, json={"data": {"productWish": True}}),
        httpx.Response(200, json={"data": {"productWish": True}}),
    ]
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.wish(451178)
        await sc.wish("451178")
        await sc.wish("https://www.senscritique.com/film/l_aurore/451178")
    for call in route.calls:
        assert graphql_variables(call.request) == {"productId": 451178}


@respx.mock
async def test_set_date_done_paris_caveat_not_corrected() -> None:
    # Documented, not corrected: the library sends the plain ISO date and lets
    # the server interpret it in Europe/Paris.
    route = respx.post(GRAPHQL_URL)
    route.respond(json={"data": {"setProductDateDone": {"id": 451178}}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.set_date_done(451178, datetime.date(2026, 7, 30))
    assert graphql_variables(route.calls[0].request)["date"] == "2026-07-30"


# -- reads -------------------------------------------------------------------


@respx.mock
async def test_me_parses_authenticated_user(load_fixture: Any) -> None:
    respx.post(GRAPHQL_URL).respond(json=load_fixture("auth_me.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        user = await sc.me()
    assert user.id == 2499911
    assert user.username == "bbo8-dev"
    assert user.email == "user@example.com"
    assert user.email_validated is True
    assert user.has_password is True
    assert user.date_created is not None
    assert user.date_created.year == 2026
    assert user.avatar_url is not None


@respx.mock
async def test_versus_parses_perfect_match_and_they_like(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_versus.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        versus = await sc.versus("bbo8")
    assert versus.user_id == 529392
    assert versus.username == "bbo8"
    assert [w.id for w in versus.perfect_match] == [498012]
    assert versus.perfect_match[0].display_title == "Kohi jikou"
    # `they_like` maps from the API's `heLikes` field.
    assert [w.id for w in versus.they_like] == [11348008]
    assert versus.difference == ()
    assert versus.wishes == ()
    assert versus.alone == ()
    assert versus.solo == ()
    variables = graphql_variables(route.calls[0].request)
    assert variables["username"] == "bbo8"
    assert variables["universe"] == "movie"


@respx.mock
async def test_list_items_minimal_parses(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_list_items_minimal.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        items = await sc.list_items_minimal(451178)
    assert len(items) == 1
    assert items[0].id == 451178
    assert items[0].position == 1
    assert items[0].title == "L'Aurore"
    assert items[0].name is None
    assert graphql_variables(route.calls[0].request)["listId"] == 451178


@respx.mock
async def test_discover_products_wished_and_recommended(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_discover.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        discovery = await sc.discover_products(hide_seen=True)
    assert discovery.fresh is not None
    assert discovery.fresh.work.id == 111660012
    assert discovery.popular is not None
    assert discovery.popular.work.title == "La Ligne verte"
    assert discovery.wished is not None
    assert discovery.wished.work.id == 432069
    assert discovery.recommended is not None
    assert discovery.recommended.work.title == "Scarface"
    variables = graphql_variables(route.calls[0].request)
    assert variables["hideSeen"] is True
    assert variables["universe"] == "movie"


@respx.mock
async def test_discover_products_passes_through_optional_filters() -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json={"data": {"discoverProducts": {}}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        discovery = await sc.discover_products(
            mood="GOOD_VIBES", type="BANGER", excluded_ids=[1, 2]
        )
    assert discovery.fresh is None
    assert discovery.popular is None
    assert discovery.wished is None
    assert discovery.recommended is None
    variables = graphql_variables(route.calls[0].request)
    assert variables["mood"] == "GOOD_VIBES"
    assert variables["type"] == "BANGER"
    assert variables["excludedProductIds"] == [1, 2]


# -- ParseError branches: malformed/missing response payloads ---------------


@respx.mock
async def test_me_missing_payload_raises_parse_error() -> None:
    respx.post(GRAPHQL_URL).respond(json={"data": {"me": None}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError):
            await sc.me()


@respx.mock
async def test_login_parse_error_does_not_leak_the_session_token() -> None:
    payload = {
        "isNew": False,
        "userCookie": {"id": 1, "userId": 7, "cookieRef": "secret-token"},
        "me": {"id": 7},
    }
    respx.post(GRAPHQL_URL).respond(
        json={"data": {"signInWithEmailAndPassword": payload}}
    )
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError) as excinfo:
            await sc.login("user@example.com", "hunter2")
    assert "secret-token" not in repr(excinfo.value.payload)
    assert "secret-token" not in str(excinfo.value)


@respx.mock
async def test_versus_missing_payload_raises_parse_error() -> None:
    respx.post(GRAPHQL_URL).respond(json={"data": {"versus": None}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError):
            await sc.versus("bbo8")


@respx.mock
async def test_list_items_minimal_missing_payload_raises_parse_error() -> None:
    respx.post(GRAPHQL_URL).respond(json={"data": {"listFullItemsMinimal": None}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError):
            await sc.list_items_minimal(451178)


@respx.mock
async def test_discover_products_missing_payload_raises_parse_error() -> None:
    respx.post(GRAPHQL_URL).respond(json={"data": {"discoverProducts": None}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError):
            await sc.discover_products()


@respx.mock
async def test_mark_done_missing_payload_raises_parse_error() -> None:
    respx.post(GRAPHQL_URL).respond(json={"data": {"productDone": None}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError):
            await sc.mark_done(451178)


# -- re-login: serialization, reads, repeated expiry ---------------------------


class FakeServer:
    """Issues a fresh ``tok-N`` per SignIn and rejects tokens it has expired."""

    def __init__(self, load_fixture: Any) -> None:
        self._fixture = load_fixture
        self.valid: set[str] = set()
        self.operations: list[str] = []
        self.reject_sign_in = False

    def expire_all(self) -> None:
        self.valid.clear()

    @property
    def sign_ins(self) -> int:
        return self.operations.count("SignIn")

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        # Yield so concurrent callers interleave the way real network I/O does.
        await asyncio.sleep(0)
        operation = graphql_operation(request)
        self.operations.append(operation)
        if operation == "SignIn":
            if self.reject_sign_in:
                return httpx.Response(
                    200, json=self._fixture("auth_error_invalid_credentials.json")
                )
            token = f"tok-{self.sign_ins}"
            self.valid.add(token)
            body = self._fixture("auth_login.json")
            body["data"]["signInWithEmailAndPassword"]["userCookie"]["cookieRef"] = (
                token
            )
            return httpx.Response(200, json=body)
        if request.headers.get("authorization") not in self.valid:
            return httpx.Response(
                200, json=self._fixture("auth_error_unauthenticated.json")
            )
        if operation == "Me":
            return httpx.Response(200, json=self._fixture("auth_me.json"))
        return httpx.Response(200, json=self._fixture("user_profile.json"))


@respx.mock
async def test_concurrent_calls_after_expiry_trigger_one_login(
    load_fixture: Any,
) -> None:
    server = FakeServer(load_fixture)
    respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        server.expire_all()
        users = await asyncio.gather(*(sc.me() for _ in range(5)))
    assert [u.id for u in users] == [2499911] * 5
    assert server.sign_ins == 2
    assert sc.session is None  # closed by the context manager


@respx.mock
async def test_second_expiry_after_a_relogin_logs_in_again(load_fixture: Any) -> None:
    server = FakeServer(load_fixture)
    respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        server.expire_all()
        await sc.me()
        assert sc.session is not None and sc.session.token == "tok-2"
        server.expire_all()
        await sc.me()
        assert sc.session is not None and sc.session.token == "tok-3"
        await sc.me()
    assert server.sign_ins == 3


@respx.mock
async def test_repeated_expiry_is_not_retried_more_than_once(
    load_fixture: Any,
) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_error_unauthenticated.json")),
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_error_unauthenticated.json")),
    ]
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        with pytest.raises(SessionExpiredError):
            await sc.me()
    assert route.call_count == 4


@respx.mock
async def test_concurrent_calls_share_one_failed_relogin(load_fixture: Any) -> None:
    server = FakeServer(load_fixture)
    respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        server.expire_all()
        server.reject_sign_in = True
        results = await asyncio.gather(
            *(sc.me() for _ in range(4)), return_exceptions=True
        )
    assert all(isinstance(r, InvalidCredentialsError) for r in results)
    assert server.sign_ins == 2  # the original login plus one rejected re-login


@respx.mock
async def test_a_later_call_retries_after_a_rejected_relogin(
    load_fixture: Any,
) -> None:
    server = FakeServer(load_fixture)
    respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        server.expire_all()
        server.reject_sign_in = True
        with pytest.raises(InvalidCredentialsError):
            await sc.me()
        server.reject_sign_in = False
        user = await sc.me()
    assert user.id == 2499911
    assert server.sign_ins == 3


@respx.mock
async def test_inherited_reads_map_auth_errors_and_relogin(load_fixture: Any) -> None:
    server = FakeServer(load_fixture)
    respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        server.expire_all()
        profile = await sc.user_profile("bbo8")
    assert profile.username
    assert server.operations == ["SignIn", "UserProfile", "SignIn", "UserProfile"]


@respx.mock
async def test_inherited_reads_raise_typed_error_without_credentials(
    load_fixture: Any,
) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("auth_error_unauthenticated.json"))
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(SessionExpiredError):
            await sc.user_profile("bbo8")
    assert route.call_count == 1


@respx.mock
async def test_inherited_reads_work_with_no_session(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json=load_fixture("user_profile.json"))
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        profile = await sc.user_profile("bbo8")
    assert profile.username
    assert "authorization" not in route.calls[0].request.headers


# -- logout ------------------------------------------------------------------


@respx.mock
async def test_logout_clears_session_token_and_credentials(load_fixture: Any) -> None:
    server = FakeServer(load_fixture)
    route = respx.post(GRAPHQL_URL).mock(side_effect=server)
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        await sc.login("user@example.com", "hunter2")
        await sc.logout()
        assert sc.session is None

        with pytest.raises(AuthenticationError):
            await sc.wish(451178)
        assert server.operations == ["SignIn"]

        # Public reads carry no token and, with the credentials gone, an
        # expiry error surfaces instead of a silent re-login.
        server.expire_all()
        with pytest.raises(SessionExpiredError):
            await sc.user_profile("bbo8")
    assert "authorization" not in route.calls[-1].request.headers
    assert server.sign_ins == 1


@respx.mock
async def test_login_parse_failure_never_echoes_the_response(
    load_fixture: Any,
) -> None:
    respx.post(GRAPHQL_URL).respond(text="not json cookieRef=secret-token")
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError) as excinfo:
            await sc.login("user@example.com", "hunter2")
    assert "secret-token" not in repr(excinfo.value.payload)
    assert "secret-token" not in str(excinfo.value)
    assert excinfo.value.__context__ is None


@respx.mock
async def test_login_non_string_cookie_ref_never_reaches_the_error() -> None:
    payload = {
        "userCookie": {"userId": 7, "cookieRef": {"leak": "secret-token"}},
        "me": {"id": 7, "username": "u"},
    }
    respx.post(GRAPHQL_URL).respond(
        json={"data": {"signInWithEmailAndPassword": payload}}
    )
    async with make_client() as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.raises(ParseError) as excinfo:
            await sc.login("user@example.com", "hunter2")
    assert "secret-token" not in repr(excinfo.value)
    assert excinfo.value.__cause__ is None


@respx.mock
async def test_like_person_is_a_deprecated_alias_for_like_contact() -> None:
    route = respx.post(GRAPHQL_URL)
    route.respond(json={"data": {"contactLike": {"id": 993}}})
    async with make_client(session=STALE_SESSION) as sc:
        assert isinstance(sc, AuthenticatedSensCritique)
        with pytest.warns(DeprecationWarning, match="like_contact"):
            await sc.like_person(993)
        with pytest.warns(DeprecationWarning, match="unlike_contact"):
            await sc.unlike_person(993)
    assert [graphql_operation(c.request) for c in route.calls] == [
        "ContactLike",
        "ContactUnlike",
    ]
