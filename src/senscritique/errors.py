"""Exception hierarchy for senscritique.

All library errors derive from :class:`SensCritiqueError` so callers can catch
one base type. The library never calls ``exit()`` and never swallows
exceptions silently.
"""

from __future__ import annotations

from typing import Any


class SensCritiqueError(Exception):
    """Base class for all senscritique errors."""


class TransportError(SensCritiqueError):
    """HTTP-level failure: connection error, timeout, or unexpected status.

    ``status_code`` is set when a response was received, None otherwise.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class RateLimitedError(TransportError):
    """The server kept returning 429 after all retries were exhausted."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = 429,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.retry_after = retry_after


class GraphQLError(SensCritiqueError):
    """The GraphQL response carried an ``errors`` payload.

    ``errors`` holds the raw error objects from the response body.
    """

    def __init__(self, message: str, *, errors: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.errors = errors


class UserNotFoundError(SensCritiqueError):
    """The requested SensCritique username does not exist."""

    def __init__(self, username: str) -> None:
        super().__init__(f"SensCritique user not found: {username!r}")
        self.username = username


class ParseError(SensCritiqueError):
    """A response body could not be parsed into the expected shape.

    ``payload`` carries a snippet of the offending raw data for debugging.
    """

    def __init__(self, message: str, *, payload: Any = None) -> None:
        super().__init__(message)
        self.payload = payload


class AuthenticationError(SensCritiqueError):
    """Base class for authentication failures.

    ``errors`` holds the raw GraphQL error objects that caused this, the way
    :class:`GraphQLError` does. It is empty for failures raised client-side
    before any request went out (e.g. calling a write with no active session).
    """

    def __init__(
        self, message: str, *, errors: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(message)
        self.errors = errors if errors is not None else []


class InvalidCredentialsError(AuthenticationError):
    """Login was rejected outright: wrong password, unknown user, or any other
    definitive ``auth/*`` failure that is not a session expiry. Never retried.
    """


class SessionExpiredError(AuthenticationError):
    """The session token is missing or expired (``auth/unauthenticated-user``).

    The authenticated client retries the operation once, after a fresh login.
    """


class EmailNotValidatedError(AuthenticationError):
    """The account's email is not validated (``auth/user-email-not-validated``).

    Every write is refused while this is the case. Never retried.
    """


class PermissionDeniedError(SensCritiqueError):
    """The authenticated user lacks permission for the requested resource.

    Raised for the API's ``list/permission-denied`` code, e.g. reading
    someone else's list with
    :meth:`~senscritique.AuthenticatedSensCritique.list_items_minimal`.
    ``errors`` holds the raw GraphQL error objects, the way
    :class:`GraphQLError` does.
    """

    def __init__(self, message: str, *, errors: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.errors = errors
