"""Authenticated read-write client: :class:`AuthenticatedSensCritique`.

Subclasses the read-only :class:`~senscritique.client.SensCritique` and adds
login/session handling plus the write operations the API exposes: rating,
wishing, marking done, recommending, setting current, and liking people. No
credentials are ever read from disk or the environment; the caller passes
them once to :meth:`AuthenticatedSensCritique.login` and the client keeps
them in memory only to support transparent re-login on session expiry.
"""

from __future__ import annotations

import asyncio
import datetime
import warnings
from collections.abc import Sequence
from typing import Any

import httpx

from ._parse import (
    coerce_universe,
    extract_numeric_id,
    parse_authenticated_user,
    parse_discovery,
    parse_list_item_minimal,
    parse_session,
    parse_versus,
)
from ._queries import (
    CONTACT_LIKE,
    CONTACT_UNLIKE,
    DISCOVER_PRODUCTS_AUTHENTICATED,
    LIST_ITEMS_MINIMAL,
    ME,
    PRODUCT_DONE,
    PRODUCT_RATE,
    PRODUCT_RECOMMEND,
    PRODUCT_REMOVE_IS_CURRENT,
    PRODUCT_SET_IS_CURRENT,
    PRODUCT_UNDONE,
    PRODUCT_UNRATE,
    PRODUCT_UNRECOMMEND,
    PRODUCT_UNWISH,
    PRODUCT_WISH,
    SET_PRODUCT_DATE_DONE,
    SIGN_IN,
    VERSUS,
)
from ._transport import AsyncTransport, RateLimit, RetryConfig
from .client import SensCritique
from .errors import (
    AuthenticationError,
    EmailNotValidatedError,
    GraphQLError,
    InvalidCredentialsError,
    ParseError,
    PermissionDeniedError,
    SessionExpiredError,
)
from .logger import build_logger
from .models import (
    AuthenticatedUser,
    Discovery,
    DiscoveryMood,
    DiscoveryType,
    ListItemMinimal,
    Session,
    Universe,
    Versus,
)

logger = build_logger("senscritique.auth")


def _error_codes(errors: list[dict[str, Any]]) -> list[str]:
    """Extract every ``extensions.code`` string from a GraphQL errors list."""
    codes: list[str] = []
    for error in errors:
        extensions = error.get("extensions") if isinstance(error, dict) else None
        code = extensions.get("code") if isinstance(extensions, dict) else None
        if isinstance(code, str):
            codes.append(code)
    return codes


def _map_graphql_error(exc: GraphQLError) -> Exception:
    """Map a raw :class:`GraphQLError` to a typed auth error by its code.

    ``auth/unauthenticated-user`` -> :class:`SessionExpiredError`;
    ``auth/user-email-not-validated`` -> :class:`EmailNotValidatedError`;
    ``list/permission-denied`` -> :class:`PermissionDeniedError`; any other
    code starting ``auth/`` -> :class:`InvalidCredentialsError` (never
    retried). Anything else is returned unchanged.
    """
    for code in _error_codes(exc.errors):
        if code == "auth/unauthenticated-user":
            return SessionExpiredError(str(exc), errors=exc.errors)
        if code == "auth/user-email-not-validated":
            return EmailNotValidatedError(str(exc), errors=exc.errors)
        if code == "list/permission-denied":
            return PermissionDeniedError(str(exc), errors=exc.errors)
        if code.startswith("auth/"):
            return InvalidCredentialsError(str(exc), errors=exc.errors)
    return exc


class AuthenticatedSensCritique(SensCritique):
    """Authenticated read-write client for the SensCritique GraphQL API.

    Subclasses the read-only :class:`~senscritique.client.SensCritique`,
    inheriting every read method, and adds session handling plus the
    collection write operations (rate, wish, mark done, recommend, set
    current) and liking people. No reviews, lists, shouts, or follows.

    Construct either with ``session=`` (a previously obtained :class:`Session`,
    e.g. restored from storage) or with no session and call :meth:`login`
    afterwards. Credentials passed to :meth:`login` are kept in memory (never
    on disk, never logged) so the client can transparently re-login once if
    the server reports the session expired (calls that expire together share
    one re-login, and the inherited reads are covered too); a client
    constructed from a bare ``Session`` holds no credentials and raises
    :class:`SessionExpiredError` instead, since there is nothing to re-login
    with.

    Use as an async context manager like :class:`SensCritique`::

        async with AuthenticatedSensCritique() as sc:
            await sc.login("user@example.com", "hunter2")
            await sc.rate(451178, 8)
    """

    def __init__(
        self,
        *,
        session: Session | None = None,
        user_agent: str | None = None,
        rate_limit: RateLimit | None = None,
        retry: RetryConfig | None = None,
        timeout: httpx.Timeout | None = None,
        transport: AsyncTransport | None = None,
    ) -> None:
        super().__init__(
            user_agent=user_agent,
            rate_limit=rate_limit,
            retry=retry,
            timeout=timeout,
            transport=transport,
        )
        self._session = session
        self._email: str | None = None
        self._password: str | None = None
        self._login_generation = 0
        self._relogin_lock = asyncio.Lock()
        self._relogin_pending = 0
        self._relogin_failure: tuple[type[AuthenticationError], str, list[Any]] | None
        self._relogin_failure = None
        if session is not None:
            self._transport.set_auth_token(session.token)

    @property
    def session(self) -> Session | None:
        """The current session, or ``None`` before :meth:`login`."""
        return self._session

    async def _graphql_typed(
        self, operation: str, query: str, variables: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            return await self._transport.graphql(operation, query, variables)
        except GraphQLError as exc:
            raise _map_graphql_error(exc) from exc

    async def _graphql(
        self, operation: str, query: str, variables: dict[str, Any]
    ) -> dict[str, Any]:
        """Run a GraphQL operation with typed auth errors and one re-login.

        Every operation takes this path, the inherited reads included. On
        :class:`SessionExpiredError` with credentials in memory, re-logins
        (once, however many calls expired together) and retries the
        operation once; without credentials the error is re-raised.
        """
        generation = self._login_generation
        try:
            return await self._graphql_typed(operation, query, variables)
        except SessionExpiredError:
            if not await self._relogin(generation, operation):
                raise
            return await self._graphql_typed(operation, query, variables)

    async def _relogin(self, expired_generation: int, operation: str) -> bool:
        """Refresh the session unless another call already did.

        Calls that expired under the same login share one re-login: the lock
        serializes them and each later one sees the generation has moved on.
        A rejected re-login is re-raised to the calls queued behind it, so the
        password is not posted once per waiting call; the failure is dropped
        once the queue drains, so a later call tries again.
        """
        self._relogin_pending += 1
        try:
            async with self._relogin_lock:
                if self._email is None or self._password is None:
                    return False
                if self._login_generation != expired_generation:
                    return True
                if self._relogin_failure is not None:
                    kind, message, errors = self._relogin_failure
                    raise kind(message, errors=errors)
                logger.info(
                    "session expired, re-logging in", extra={"operation": operation}
                )
                try:
                    await self._sign_in(self._email, self._password)
                except AuthenticationError as exc:
                    # Kept as plain data: the exception's frames hold the password.
                    self._relogin_failure = (type(exc), str(exc), exc.errors)
                    raise
                return True
        finally:
            self._relogin_pending -= 1
            if self._relogin_pending == 0:
                self._relogin_failure = None

    async def _authed(
        self, operation: str, query: str, variables: dict[str, Any]
    ) -> dict[str, Any]:
        """Run an operation that needs a session.

        Raises :class:`AuthenticationError` immediately if there is no active
        session; otherwise behaves like :meth:`_graphql`.
        """
        if self._session is None:
            raise AuthenticationError("no active session: call login() first")
        return await self._graphql(operation, query, variables)

    async def login(self, email: str, password: str) -> Session:
        """Authenticate and start a session.

        Posts the password exactly once per call. Stores the resulting
        :class:`Session`, sets it as the transport's auth token, and keeps
        the credentials in memory so the client can transparently re-login
        once if a later call reports the session expired. Raises
        :class:`InvalidCredentialsError` for a rejected login and
        :class:`EmailNotValidatedError` if the account's email is
        unvalidated; neither is retried.
        """
        return await self._sign_in(email, password)

    async def _sign_in(self, email: str, password: str) -> Session:
        failure: str | None = None
        try:
            data = await self._graphql_typed(
                "SignIn", SIGN_IN, {"email": email, "password": password}
            )
            payload = data.get("signInWithEmailAndPassword")
            if payload is None:
                raise ParseError("no signInWithEmailAndPassword in response")
            session = parse_session(payload)
        except ParseError as exc:
            failure = str(exc)
        if failure is not None:
            # Outside the except: no chained context, the response may hold the token.
            raise ParseError(failure)
        self._session = session
        self._email = email
        self._password = password
        self._login_generation += 1
        self._transport.set_auth_token(session.token)
        logger.info("logged in", extra={"user_id": session.user_id})
        return session

    async def logout(self) -> None:
        """Clear the auth token, the session, and the stored credentials."""
        self._transport.set_auth_token(None)
        self._session = None
        self._email = None
        self._password = None
        self._login_generation += 1

    async def aclose(self) -> None:
        """Close the underlying HTTP client and clear session and credentials."""
        await self.logout()
        await super().aclose()

    # -- reads ----------------------------------------------------------

    async def me(self) -> AuthenticatedUser:
        """Fetch the authenticated account's own profile."""
        data = await self._authed("Me", ME, {})
        payload = data.get("me")
        if payload is None:
            raise ParseError("no me in response", payload=data)
        return parse_authenticated_user(payload)

    async def versus(
        self, username: str, universe: Universe | str = Universe.MOVIE
    ) -> Versus:
        """Compare the authenticated user's tastes against another user's.

        Only ``perfect_match`` (works both users rated the same) has
        verified population semantics; see :class:`Versus`.
        """
        data = await self._authed(
            "Versus",
            VERSUS,
            {"username": username, "universe": coerce_universe(universe).value},
        )
        payload = data.get("versus")
        if payload is None:
            raise ParseError("no versus in response", payload=data)
        return parse_versus(payload)

    async def list_items_minimal(self, list_: int | str) -> tuple[ListItemMinimal, ...]:
        """Fetch a list's items in the minimal, author-only shape.

        Author-only: someone else's list, even a public one, raises
        :class:`PermissionDeniedError` (verified live).
        """
        list_id = extract_numeric_id(list_, kind="list")
        data = await self._authed(
            "ListFullItemsMinimal", LIST_ITEMS_MINIMAL, {"listId": list_id}
        )
        items = data.get("listFullItemsMinimal")
        if items is None:
            raise ParseError("no listFullItemsMinimal in response", payload=data)
        return tuple(parse_list_item_minimal(item) for item in items)

    async def discover_products(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        mood: DiscoveryMood | str | None = None,
        type: DiscoveryType | str | None = None,
        excluded_ids: Sequence[int] | None = None,
        hide_seen: bool | None = None,
    ) -> Discovery:
        """Draw personalized suggestions from the discovery roulette.

        Extends :meth:`SensCritique.discover_products` with two slots that
        need a session: ``wished`` (which additionally needs a non-empty
        wishlist to populate, verified live) and ``recommended``. Pass
        ``hide_seen=True`` to exclude works already marked done.
        """
        variables: dict[str, Any] = {"universe": coerce_universe(universe).value}
        if mood is not None:
            variables["mood"] = DiscoveryMood(mood).value
        if type is not None:
            variables["type"] = DiscoveryType(type).value
        if excluded_ids is not None:
            variables["excludedProductIds"] = list(excluded_ids)
        if hide_seen is not None:
            variables["hideSeen"] = hide_seen
        data = await self._authed(
            "DiscoverProducts", DISCOVER_PRODUCTS_AUTHENTICATED, variables
        )
        payload = data.get("discoverProducts")
        if payload is None:
            raise ParseError("no discoverProducts in response", payload=data)
        return parse_discovery(payload)

    # -- writes: ratings and collection -----------------------------------

    async def rate(self, work: int | str, rating: int) -> None:
        """Rate a work 1..10.

        Also marks the work done (verified live: rating flips ``isDone``
        true). Raises :class:`ValueError` for a rating outside 1..10, before
        any request is sent.
        """
        if not 1 <= rating <= 10:
            raise ValueError(f"rating must be 1..10, got {rating}")
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "ProductRate", PRODUCT_RATE, {"productId": work_id, "rating": rating}
        )

    async def unrate(self, work: int | str) -> None:
        """Remove a work's rating.

        Does not undo the "done" mark that rating set; call
        :meth:`unmark_done` too if you also want that reverted.
        """
        work_id = extract_numeric_id(work, kind="work")
        await self._authed("ProductUnrate", PRODUCT_UNRATE, {"productId": work_id})

    async def wish(self, work: int | str) -> None:
        """Add a work to the wishlist."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed("ProductWish", PRODUCT_WISH, {"productId": work_id})

    async def unwish(self, work: int | str) -> None:
        """Remove a work from the wishlist."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed("ProductUnwish", PRODUCT_UNWISH, {"productId": work_id})

    @staticmethod
    def _done_success(data: dict[str, Any], field: str) -> bool:
        payload = data.get(field)
        if not isinstance(payload, dict):
            raise ParseError(f"no {field} in response", payload=data)
        return bool(payload.get("success", False))

    async def mark_done(self, work: int | str) -> bool:
        """Mark a work done. Returns the API's ``success`` flag."""
        work_id = extract_numeric_id(work, kind="work")
        data = await self._authed("ProductDone", PRODUCT_DONE, {"productId": work_id})
        return self._done_success(data, "productDone")

    async def unmark_done(self, work: int | str) -> bool:
        """Unmark a work done. Returns the API's ``success`` flag."""
        work_id = extract_numeric_id(work, kind="work")
        data = await self._authed(
            "ProductUndone", PRODUCT_UNDONE, {"productId": work_id}
        )
        return self._done_success(data, "productUndone")

    async def set_date_done(self, work: int | str, date: datetime.date) -> None:
        """Set the date a work was marked done.

        ``date`` is sent as ``YYYY-MM-DD`` and interpreted by the API in
        Europe/Paris (verified live: ``2026-07-30`` reads back as
        ``2026-07-29T22:00:00.000Z``); the library does not correct for this.
        """
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "SetProductDateDone",
            SET_PRODUCT_DATE_DONE,
            {"productId": work_id, "date": date.isoformat()},
        )

    async def recommend(self, work: int | str) -> None:
        """Recommend a work."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "ProductRecommend", PRODUCT_RECOMMEND, {"productId": work_id}
        )

    async def unrecommend(self, work: int | str) -> None:
        """Remove a recommendation from a work."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "ProductUnrecommend", PRODUCT_UNRECOMMEND, {"productId": work_id}
        )

    async def set_current(self, work: int | str) -> None:
        """Mark a work as currently in progress."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "ProductSetIsCurrent", PRODUCT_SET_IS_CURRENT, {"productId": work_id}
        )

    async def remove_current(self, work: int | str) -> None:
        """Unmark a work as currently in progress."""
        work_id = extract_numeric_id(work, kind="work")
        await self._authed(
            "ProductRemoveIsCurrent",
            PRODUCT_REMOVE_IS_CURRENT,
            {"productId": work_id},
        )

    # -- writes: contacts -----------------------------------------------------

    async def like_contact(self, contact: int | str) -> None:
        """Like a contact (a person, company or group)."""
        contact_id = extract_numeric_id(contact, kind="contact")
        await self._authed("ContactLike", CONTACT_LIKE, {"id": contact_id})

    async def unlike_contact(self, contact: int | str) -> None:
        """Remove a like from a contact (a person, company or group)."""
        contact_id = extract_numeric_id(contact, kind="contact")
        await self._authed("ContactUnlike", CONTACT_UNLIKE, {"id": contact_id})

    async def like_person(self, person: int | str) -> None:
        """Deprecated alias of :meth:`like_contact`."""
        warnings.warn(
            "like_person() is deprecated, use like_contact()",
            DeprecationWarning,
            stacklevel=2,
        )
        await self.like_contact(person)

    async def unlike_person(self, person: int | str) -> None:
        """Deprecated alias of :meth:`unlike_contact`."""
        warnings.warn(
            "unlike_person() is deprecated, use unlike_contact()",
            DeprecationWarning,
            stacklevel=2,
        )
        await self.unlike_contact(person)
