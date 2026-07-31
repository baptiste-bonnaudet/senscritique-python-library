"""Live integration tests for :class:`AuthenticatedSensCritique`.

Marked ``integration`` and ``auth``. Skipped entirely, at module level,
whenever ``SENSCRITIQUE_EMAIL`` / ``SENSCRITIQUE_PASSWORD`` are not set in
the environment (loaded either from the real environment or from a
gitignored ``.env`` at the repo root, via ``tests/integration/conftest.py``;
see ``.env.example``). Never runs in default CI. Run manually with
``make test-integration-auth``.

This exercises real writes against a real profile. Every write test undoes
what it did in a ``try``/``finally`` teardown that runs even on failure, and
stays scoped to "Le Voyage dans la Lune" (id 364792), a stable, obscure
silent film that the read-only live suite (``test_live.py``) never touches.

Sharing one module-scoped, authenticated client keeps this under the default
rate limiter (1 request / 2.5 s): roughly 17 requests, so about 45 seconds.
"""

from __future__ import annotations

import datetime
import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

_EMAIL = os.environ.get("SENSCRITIQUE_EMAIL")
_PASSWORD = os.environ.get("SENSCRITIQUE_PASSWORD")

if not _EMAIL or not _PASSWORD:
    pytest.skip(
        "SENSCRITIQUE_EMAIL / SENSCRITIQUE_PASSWORD not set: skipping the "
        "live authenticated suite (it writes to a real profile). "
        "See .env.example.",
        allow_module_level=True,
    )

# Imports of names that only exist once the authenticated client is wired up
# come after the skip guard above, so a missing env stays a clean skip even
# if the rest of the package is mid-change.
from senscritique import (  # noqa: E402
    AuthenticatedSensCritique,
    AuthenticatedUser,
    CollectionAction,
    PermissionDeniedError,
    Session,
    Universe,
    UserCollectionItem,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.auth,
    pytest.mark.asyncio(loop_scope="module"),
]

# "Le Voyage dans la Lune" (Méliès, 1902): stable, obscure, safe to write to
# and undo repeatedly. Distinct from test_live.py's WORK_ID on purpose.
WORK_ID = 364792

# The test account's collection is small, so one generous page covers it and
# the read-back stays a single request.
COLLECTION_SCAN_SIZE = 50

# Public account used for the versus() comparison (same one test_live.py
# reads from, so it is known to have a populated collection).
VERSUS_USERNAME = "vsv"

RATING = 7
# setProductDateDone interprets "YYYY-MM-DD" in Europe/Paris and the library
# does not correct for it (see AUTH_SPEC.md and auth.py's docstring):
# sending a date reads back one calendar day earlier in UTC.
DATE_SENT = datetime.date(2024, 3, 15)
DATE_EXPECTED = DATE_SENT - datetime.timedelta(days=1)


@pytest_asyncio.fixture(loop_scope="module", scope="module")
async def client() -> AsyncIterator[AuthenticatedSensCritique]:
    """One authenticated client, logged in once, shared by every test.

    Not used as an async context manager: ``SensCritique.__aenter__`` is
    typed to return the base class, which would widen ``sc`` back to
    :class:`~senscritique.SensCritique` under mypy strict. Constructing
    directly and closing in ``finally`` keeps the precise subclass type.
    """
    assert _EMAIL is not None
    assert _PASSWORD is not None
    sc = AuthenticatedSensCritique()
    try:
        await sc.login(_EMAIL, _PASSWORD)
        yield sc
    finally:
        await sc.aclose()


async def _collection_entry(
    client: AuthenticatedSensCritique,
    username: str,
    action: CollectionAction,
) -> UserCollectionItem | None:
    """The account's collection entry for :data:`WORK_ID` under ``action``.

    Deliberately does not use the server-side ``keywords`` filter: it is
    backed by a search index that lags for a freshly created account, so on
    the test account it returns nothing for a work that is demonstrably in
    the collection (verified live 2026-07-30). Scanning the first page is
    both correct and cheap, since the test account's collection is tiny.
    """
    async for item in client.collection(
        username,
        Universe.MOVIE,
        action,
        page_size=COLLECTION_SCAN_SIZE,
    ):
        if item.work.id == WORK_ID:
            return item
    return None


async def test_login_returns_session_with_future_expiry(
    client: AuthenticatedSensCritique,
) -> None:
    session = client.session
    assert session is not None
    assert isinstance(session, Session)
    assert session.user_id > 0
    assert session.username
    assert session.expires_at is not None
    assert session.expires_at > datetime.datetime.now(session.expires_at.tzinfo)
    assert not session.is_expired


async def test_me_reports_account_and_valid_email(
    client: AuthenticatedSensCritique,
) -> None:
    session = client.session
    assert session is not None
    me = await client.me()
    assert isinstance(me, AuthenticatedUser)
    assert me.id == session.user_id
    assert me.username == session.username
    assert me.email_validated is True


async def test_wish_unwish_roundtrip(client: AuthenticatedSensCritique) -> None:
    session = client.session
    assert session is not None
    try:
        await client.wish(WORK_ID)
        entry = await _collection_entry(client, session.username, CollectionAction.WISH)
        assert entry is not None
    finally:
        await client.unwish(WORK_ID)
    entry = await _collection_entry(client, session.username, CollectionAction.WISH)
    assert entry is None


async def test_rate_and_set_date_done_roundtrip(
    client: AuthenticatedSensCritique,
) -> None:
    session = client.session
    assert session is not None
    try:
        await client.rate(WORK_ID, RATING)
        entry = await _collection_entry(client, session.username, CollectionAction.DONE)
        # Appearing under the DONE filter at all is the proof that rating a
        # work also marks it done. Rating does not set a done *date*, though:
        # dateDone stays null until set_date_done (verified live 2026-07-30).
        assert entry is not None
        assert entry.user_rating == RATING
        assert entry.date_done is None

        await client.set_date_done(WORK_ID, DATE_SENT)
        entry = await _collection_entry(client, session.username, CollectionAction.DONE)
        assert entry is not None
        assert entry.date_done == DATE_EXPECTED
    finally:
        await client.unrate(WORK_ID)
        # unrate() does not undo the "done" mark that rate() set.
        await client.unmark_done(WORK_ID)
    entry = await _collection_entry(client, session.username, CollectionAction.DONE)
    assert entry is None


async def test_versus_against_public_account(
    client: AuthenticatedSensCritique,
) -> None:
    result = await client.versus(VERSUS_USERNAME, Universe.MOVIE)
    assert result.username == VERSUS_USERNAME
    assert isinstance(result.perfect_match, tuple)


async def test_list_items_minimal_raises_on_list_not_owned(
    client: AuthenticatedSensCritique,
) -> None:
    # The system "top 10" list is always authored by "senscritique" (see
    # test_live.py's test_top10_list): a cheap way to reach a list the
    # authenticated account definitely does not own, without creating and
    # deleting one of our own.
    details = await client.top10_list(Universe.MOVIE)
    assert details.author_username == "senscritique"
    with pytest.raises(PermissionDeniedError):
        await client.list_items_minimal(details.id)


async def test_discover_products_hide_seen(client: AuthenticatedSensCritique) -> None:
    discovery = await client.discover_products(Universe.MOVIE, hide_seen=True)
    assert discovery.fresh is not None or discovery.popular is not None
