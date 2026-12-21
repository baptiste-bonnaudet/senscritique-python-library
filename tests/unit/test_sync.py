"""Sync facade: same operations, blocking API, private loop thread."""

from __future__ import annotations

import datetime
from typing import Any

import httpx
import pytest
import respx

from senscritique import (
    AuthenticatedSensCritiqueSync,
    AuthenticationError,
    EmailNotValidatedError,
    InvalidCredentialsError,
    PermissionDeniedError,
    RateLimit,
    RetryConfig,
    SensCritiqueSync,
    Universe,
)
from senscritique._transport import GRAPHQL_URL


def make_sync_client() -> SensCritiqueSync:
    return SensCritiqueSync(
        rate_limit=RateLimit(min_interval=0), retry=RetryConfig(max_retries=0)
    )


def make_auth_sync_client() -> AuthenticatedSensCritiqueSync:
    return AuthenticatedSensCritiqueSync(
        rate_limit=RateLimit(min_interval=0), retry=RetryConfig(max_retries=0)
    )


@respx.mock
def test_sync_search(load_fixture: Any) -> None:
    respx.post(GRAPHQL_URL).respond(json=load_fixture("search.json"))
    with make_sync_client() as sc:
        results = sc.search("dune", universe=Universe.MOVIE)
    assert results[0].display_title == "Dune: Part Two"


@respx.mock
def test_sync_collection_iterator(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("collection_page1.json")),
        httpx.Response(200, json=load_fixture("collection_page2.json")),
    ]
    with make_sync_client() as sc:
        items = list(sc.collection("bbo8", page_size=2))
    assert len(items) == 2
    assert items[0].work.title == "Mercuriales"


@respx.mock
def test_sync_collection_all(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("collection_page1.json")),
        httpx.Response(200, json=load_fixture("collection_page2.json")),
    ]
    with make_sync_client() as sc:
        result = sc.collection_all("bbo8", page_size=2)
    assert len(result.items) == 2
    assert len(result.errors) == 1


@respx.mock
def test_sync_work_details_and_review(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("work_details.json")),
        httpx.Response(200, json=load_fixture("review.json")),
    ]
    with make_sync_client() as sc:
        details = sc.work_details(451178)
        review = sc.review(7355694)
    assert details.title == "L'Aurore"
    assert review.rating == 10


@respx.mock
def test_sync_browse_and_people(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("genres.json")),
        httpx.Response(200, json=load_fixture("providers.json")),
        httpx.Response(200, json=load_fixture("discover_products.json")),
        httpx.Response(200, json=load_fixture("contact.json")),
        httpx.Response(200, json=load_fixture("contact_search.json")),
        httpx.Response(200, json=load_fixture("products_by_month.json")),
    ]
    with make_sync_client() as sc:
        genres = sc.genres(Universe.TV_SHOW)
        providers = sc.providers()
        discovery = sc.discover_products()
        contact = sc.contact(993)
        hits = sc.search_contacts("murnau")
        releases = list(sc.products_by_month(2026, 6, page_size=5))
    assert genres[0].label == "Action"
    assert providers[0].name == "Netflix"
    assert discovery.popular is not None
    assert contact.name == "Steven Spielberg"
    assert hits[0].name == "F.W. Murnau"
    assert len(releases) == 3


@respx.mock
def test_sync_contact_products_iterator(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("contact_products_page1.json")),
        httpx.Response(200, json=load_fixture("contact_products_page2.json")),
    ]
    with make_sync_client() as sc:
        works = list(sc.contact_products(993, "movie", page_size=2))
    assert [w.id for w in works] == [43486292, 422876, 400170]


def test_sync_close_is_idempotent() -> None:
    sc = make_sync_client()
    sc.close()
    sc.close()


@respx.mock
def test_sync_auth_login_and_me(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_me.json")),
    ]
    with make_auth_sync_client() as sc:
        assert sc.session is None
        session = sc.login("user@example.com", "hunter2")
        assert session.user_id == 2499911
        assert sc.session is not None
        assert sc.session.username == "bbo8-dev"
        me = sc.me()
    assert me.username == "bbo8-dev"
    assert me.email_validated is True


@respx.mock
def test_sync_auth_versus_list_items_and_discover(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_versus.json")),
        httpx.Response(200, json=load_fixture("auth_list_items_minimal.json")),
        httpx.Response(200, json=load_fixture("auth_discover.json")),
    ]
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        versus = sc.versus("bbo8", Universe.MOVIE)
        items = sc.list_items_minimal(451178)
        discovery = sc.discover_products(hide_seen=True)
    assert versus.perfect_match[0].title == "Café Lumière"
    assert versus.they_like[0].title == "Mercuriales"
    assert items[0].title == "L'Aurore"
    assert discovery.wished is not None
    assert discovery.recommended is not None


@respx.mock
def test_sync_auth_writes(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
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
        httpx.Response(200, json={"data": {"productUndone": {"success": True}}}),
        httpx.Response(200, json={"data": {"setProductDateDone": {"id": 451178}}}),
        httpx.Response(200, json={"data": {"productRecommend": True}}),
        httpx.Response(200, json={"data": {"productUnrecommend": True}}),
        httpx.Response(200, json={"data": {"productSetIsCurrent": True}}),
        httpx.Response(200, json={"data": {"productRemoveIsCurrent": True}}),
        httpx.Response(200, json={"data": {"contactLike": {"id": 993}}}),
        httpx.Response(200, json={"data": {"contactUnlike": {"id": 993}}}),
    ]
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        sc.rate(451178, 8)
        sc.unrate(451178)
        sc.wish(451178)
        sc.unwish(451178)
        assert sc.mark_done(451178) is True
        assert sc.unmark_done(451178) is True
        sc.set_date_done(451178, datetime.date(2026, 7, 30))
        sc.recommend(451178)
        sc.unrecommend(451178)
        sc.set_current(451178)
        sc.remove_current(451178)
        sc.like_contact(993)
        sc.unlike_contact(993)


def test_sync_auth_rate_invalid_rating_raises() -> None:
    with make_auth_sync_client() as sc, pytest.raises(ValueError):
        sc.rate(451178, 11)


def test_sync_auth_write_without_session_raises() -> None:
    with make_auth_sync_client() as sc, pytest.raises(AuthenticationError):
        sc.wish(451178)


@respx.mock
def test_sync_auth_login_invalid_credentials(load_fixture: Any) -> None:
    respx.post(GRAPHQL_URL).respond(
        json=load_fixture("auth_error_invalid_credentials.json")
    )
    with make_auth_sync_client() as sc, pytest.raises(InvalidCredentialsError):
        sc.login("user@example.com", "wrong-password")


@respx.mock
def test_sync_auth_login_email_not_validated(load_fixture: Any) -> None:
    respx.post(GRAPHQL_URL).respond(
        json=load_fixture("auth_error_email_not_validated.json")
    )
    with make_auth_sync_client() as sc, pytest.raises(EmailNotValidatedError):
        sc.login("user@example.com", "hunter2")


@respx.mock
def test_sync_auth_list_items_minimal_permission_denied(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_error_permission_denied.json")),
    ]
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        with pytest.raises(PermissionDeniedError):
            sc.list_items_minimal(2954484)


@respx.mock
def test_sync_auth_reauth_on_session_expiry(load_fixture: Any) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json=load_fixture("auth_error_unauthenticated.json")),
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json={"data": {"productWish": True}}),
    ]
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        sc.wish(451178)


@respx.mock
def test_sync_auth_logout_clears_session(load_fixture: Any) -> None:
    respx.post(GRAPHQL_URL).respond(json=load_fixture("auth_login.json"))
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        assert sc.session is not None
        sc.logout()
        assert sc.session is None


@respx.mock
def test_sync_like_person_is_a_deprecated_alias_for_like_contact(
    load_fixture: Any,
) -> None:
    route = respx.post(GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=load_fixture("auth_login.json")),
        httpx.Response(200, json={"data": {"contactLike": {"id": 993}}}),
        httpx.Response(200, json={"data": {"contactUnlike": {"id": 993}}}),
    ]
    with make_auth_sync_client() as sc:
        sc.login("user@example.com", "hunter2")
        with pytest.warns(DeprecationWarning, match="like_contact"):
            sc.like_person(993)
        with pytest.warns(DeprecationWarning, match="unlike_contact"):
            sc.unlike_person(993)
