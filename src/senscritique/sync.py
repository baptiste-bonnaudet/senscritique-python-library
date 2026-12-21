"""Thin sync facade over the async client.

Runs a private event loop in a daemon thread so a single ``httpx.AsyncClient``
(and its rate limiter) persists across calls. Intended for scripts and the
REPL; async consumers (e.g. the MCP server) should use
:class:`~senscritique.client.SensCritique` directly.
"""

from __future__ import annotations

import asyncio
import datetime
import threading
import warnings
from collections.abc import AsyncIterator, Coroutine, Iterator, Sequence
from typing import Any, Self, TypeVar

import httpx

from ._transport import RateLimit, RetryConfig
from .auth import AuthenticatedSensCritique
from .client import DEFAULT_PAGE_SIZE, SensCritique
from .models import (
    AuthenticatedUser,
    AutocompleteHit,
    BulkResult,
    CollectionAction,
    CollectionSort,
    ContactDetails,
    ContactProductSort,
    ContactSearchHit,
    Discovery,
    DiscoveryMood,
    DiscoveryType,
    Genre,
    GenreSort,
    GroupSort,
    ListItem,
    ListItemMinimal,
    ListSearchHit,
    ListSummary,
    PollSearchHit,
    PollSummary,
    ReleaseSort,
    Review,
    ReviewFilter,
    ReviewSort,
    Session,
    ShoutSort,
    ShoutSummary,
    StreamingProvider,
    StreamingSort,
    TopChartEntry,
    Universe,
    UserCollectionItem,
    UserProfile,
    UserSearchHit,
    Versus,
    WorkDetails,
    WorkSummary,
)

T = TypeVar("T")


class SensCritiqueSync:
    """Blocking wrapper around :class:`SensCritique`.

    Use as a context manager or call :meth:`close` when done::

        with SensCritiqueSync() as sc:
            results = sc.search("dune", universe="movie")
            for item in sc.collection("some_user"):
                ...

    Every operation mirrors its async counterpart one for one, with the same
    parameters and the same guarantees; only the return types change.
    Operations that are async iterators there are plain
    :class:`~collections.abc.Iterator` here, driven a page at a time on the
    background loop, so a listing stays lazy and can be abandoned early.

    Paginated operations come in pairs. The bare form iterates and skips
    malformed items with a log line. The ``_all`` form walks the whole listing
    and returns a :class:`BulkResult`, where ``items`` holds what parsed and
    ``errors`` holds what did not, so a bulk export never silently loses rows.
    Both take ``strict=True`` to raise :class:`ParseError` on the first bad
    item instead.

    Rate limiting (one request per 2.5 s) and retries apply here exactly as
    they do to the async client, and they are shared across every call on one
    instance: reuse a single client rather than building one per call.
    """

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        rate_limit: RateLimit | None = None,
        retry: RetryConfig | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        """Start the private event loop thread and build the async client.

        Takes the same tuning as :class:`~senscritique.SensCritique`:
        ``user_agent``, ``rate_limit``, ``retry`` and ``timeout``.
        """
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="senscritique-sync", daemon=True
        )
        self._thread.start()
        # The transport's httpx client must be created on the loop thread so
        # its async primitives bind to the right event loop.
        self._client: SensCritique = self._call(
            self._make_client(
                user_agent=user_agent,
                rate_limit=rate_limit,
                retry=retry,
                timeout=timeout,
            )
        )

    @staticmethod
    async def _make_client(**kwargs: Any) -> SensCritique:
        return SensCritique(**kwargs)

    def _call(self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    @staticmethod
    async def _anext(aiterator: AsyncIterator[T]) -> T:
        return await anext(aiterator)

    def _iterate(self, aiterator: AsyncIterator[T]) -> Iterator[T]:
        while True:
            try:
                yield self._call(self._anext(aiterator))
            except StopAsyncIteration:
                return

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP client and stop the background event loop.

        Idempotent; :meth:`__exit__` calls it for you.
        """
        if self._loop.is_closed():
            return
        self._call(self._client.aclose())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()

    # -- operations ---------------------------------------------------------

    def collection(
        self,
        username: str,
        universe: Universe | str = Universe.MOVIE,
        action: CollectionAction | str = CollectionAction.DONE,
        *,
        genre_id: int | None = None,
        year_date_done: int | None = None,
        keywords: str | None = None,
        order: CollectionSort | str | None = None,
        is_agenda: bool | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[UserCollectionItem]:
        """Iterate over a user's collection, page by page.

        Optional server-side filters: ``genre_id``, ``year_date_done`` (the year
        the item was marked done, not its release year), ``keywords`` (title
        search), ``order`` (:class:`CollectionSort`) and ``is_agenda``.

        Lenient by default: malformed items are logged and skipped, and
        ``strict=True`` raises :class:`ParseError` on the first one. Raises
        :class:`UserNotFoundError` for unknown usernames.
        """
        return self._iterate(
            self._client.collection(
                username,
                universe,
                action,
                genre_id=genre_id,
                year_date_done=year_date_done,
                keywords=keywords,
                order=order,
                is_agenda=is_agenda,
                strict=strict,
                page_size=page_size,
            )
        )

    def collection_all(
        self,
        username: str,
        universe: Universe | str = Universe.MOVIE,
        action: CollectionAction | str = CollectionAction.DONE,
        *,
        genre_id: int | None = None,
        year_date_done: int | None = None,
        keywords: str | None = None,
        order: CollectionSort | str | None = None,
        is_agenda: bool | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[UserCollectionItem]:
        """Collect a whole collection into a :class:`BulkResult`.

        Same filters as :meth:`collection`, but skipped items come back in
        ``errors`` rather than only reaching the log. Expect a long rate-limited
        walk: a thousand items is roughly 45 minutes at the default interval.
        """
        return self._call(
            self._client.collection_all(
                username,
                universe,
                action,
                genre_id=genre_id,
                year_date_done=year_date_done,
                keywords=keywords,
                order=order,
                is_agenda=is_agenda,
                strict=strict,
                page_size=page_size,
            )
        )

    def user_profile(self, username: str) -> UserProfile:
        """Fetch a user's public profile, stats and per-universe counts.

        Raises :class:`UserNotFoundError` for unknown usernames.
        """
        return self._call(self._client.user_profile(username))

    def search_users(
        self,
        query: str,
        *,
        limit: int = 10,
        offset: int = 0,
        strict: bool = False,
    ) -> list[UserSearchHit]:
        """Search user accounts by name."""
        return self._call(
            self._client.search_users(query, limit=limit, offset=offset, strict=strict)
        )

    def search(
        self,
        query: str,
        universe: Universe | str | None = None,
        *,
        limit: int = 10,
        offset: int = 0,
        strict: bool = False,
    ) -> list[WorkSummary]:
        """Search works, optionally restricted to one universe."""
        return self._call(
            self._client.search(
                query, universe, limit=limit, offset=offset, strict=strict
            )
        )

    def autocomplete(
        self,
        keywords: str,
        universe: Universe | str | None = None,
        *,
        limit: int = 10,
        strict: bool = False,
    ) -> list[AutocompleteHit]:
        """Instant-search suggestions: works and people mixed.

        Each hit carries either ``work`` or ``contact``, never both.
        """
        return self._call(
            self._client.autocomplete(keywords, universe, limit=limit, strict=strict)
        )

    def work_details(self, id_or_url: int | str) -> WorkDetails:
        """Fetch details for one work by numeric id or SensCritique URL."""
        return self._call(self._client.work_details(id_or_url))

    def work_reviews(
        self,
        id_or_url: int | str,
        *,
        filter: ReviewFilter | str | None = None,
        sort_by: ReviewSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[Review]:
        """Iterate over a work's reviews, page by page.

        ``filter`` narrows to positive, negative, recommended or scout reviews;
        ``sort_by`` orders them.
        """
        return self._iterate(
            self._client.work_reviews(
                id_or_url,
                filter=filter,
                sort_by=sort_by,
                strict=strict,
                page_size=page_size,
            )
        )

    def work_reviews_all(
        self,
        id_or_url: int | str,
        *,
        filter: ReviewFilter | str | None = None,
        sort_by: ReviewSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[Review]:
        """Collect all reviews of a work into a :class:`BulkResult`."""
        return self._call(
            self._client.work_reviews_all(
                id_or_url,
                filter=filter,
                sort_by=sort_by,
                strict=strict,
                page_size=page_size,
            )
        )

    def work_shouts(
        self,
        id_or_url: int | str,
        *,
        order: ShoutSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[ShoutSummary]:
        """Iterate over a work's shouts (short comments), page by page."""
        return self._iterate(
            self._client.work_shouts(
                id_or_url, order=order, strict=strict, page_size=page_size
            )
        )

    def work_shouts_all(
        self,
        id_or_url: int | str,
        *,
        order: ShoutSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[ShoutSummary]:
        """Collect all shouts of a work into a :class:`BulkResult`."""
        return self._call(
            self._client.work_shouts_all(
                id_or_url, order=order, strict=strict, page_size=page_size
            )
        )

    def topchart(
        self,
        universe: Universe | str = Universe.MOVIE,
        subtype: str = "TOP_111",
        *,
        limit: int | None = None,
        offset: int = 0,
        strict: bool = False,
    ) -> list[TopChartEntry]:
        """Fetch a generated topchart, such as a universe's "Top 111".

        ``subtype`` is one of the API's ``TopSubtype`` values: ``TOP_111``,
        ``TOP_111_ANIME`` or ``TOP_100_OUT_OF_TOP_10``. Each entry pairs a
        ranking position with the work.
        """
        return self._call(
            self._client.topchart(
                universe, subtype, limit=limit, offset=offset, strict=strict
            )
        )

    def review(self, url_or_id: int | str) -> Review:
        """Fetch a review by its numeric id or its URL.

        Review URLs look like ``/film/{slug}/critique/{id}``, as returned in
        :attr:`UserCollectionItem.review_url`.
        """
        return self._call(self._client.review(url_or_id))

    def list_details(self, id_or_url: int | str) -> ListSummary:
        """Fetch a list's metadata (label, author, counts) without its items."""
        return self._call(self._client.list_details(id_or_url))

    def list_items(
        self,
        id_or_url: int | str,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[ListItem]:
        """Iterate over a list's items: a work, its position and its annotation."""
        return self._iterate(
            self._client.list_items(id_or_url, strict=strict, page_size=page_size)
        )

    def list_items_all(
        self,
        id_or_url: int | str,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[ListItem]:
        """Collect all items of a list into a :class:`BulkResult`."""
        return self._call(
            self._client.list_items_all(id_or_url, strict=strict, page_size=page_size)
        )

    def search_lists(
        self,
        query: str,
        *,
        limit: int = 10,
        offset: int = 0,
        strict: bool = False,
    ) -> list[ListSearchHit]:
        """Search lists by title."""
        return self._call(
            self._client.search_lists(query, limit=limit, offset=offset, strict=strict)
        )

    def top10_list(self, universe: Universe | str = Universe.MOVIE) -> ListSummary:
        """Fetch the site's aggregated "Top 100 of Top 10s" list metadata.

        This is the list itself, not its entries: pass the returned id to
        :meth:`list_items` to read those.
        """
        return self._call(self._client.top10_list(universe))

    def poll(self, id_or_url: int | str) -> PollSummary:
        """Fetch a poll's metadata without its ranked works."""
        return self._call(self._client.poll(id_or_url))

    def poll_works(
        self,
        id_or_url: int | str,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Iterate over a poll's ranked works.

        ``Poll.products`` exposes no total, so iteration stops on the first
        short page rather than on a count.
        """
        return self._iterate(
            self._client.poll_works(id_or_url, strict=strict, page_size=page_size)
        )

    def poll_works_all(
        self,
        id_or_url: int | str,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect all ranked works of a poll into a :class:`BulkResult`."""
        return self._call(
            self._client.poll_works_all(id_or_url, strict=strict, page_size=page_size)
        )

    def top_polls(self, *, strict: bool = False) -> list[PollSummary]:
        """Fetch the currently featured polls."""
        return self._call(self._client.top_polls(strict=strict))

    def polls(
        self,
        universe: Universe | str | None = None,
        *,
        limit: int = 10,
        offset: int = 0,
        sort_by: str | None = None,
        strict: bool = False,
    ) -> list[PollSummary]:
        """Browse polls, optionally restricted to one universe.

        ``sort_by`` is one of the API's ``PollSortBy`` values (``ALL``, ``NEW``,
        ``COMPLETE``, ``INCOMPLETE``, ``NOT_STARTED``); the completion states
        are meaningless without auth.
        """
        return self._call(
            self._client.polls(
                universe, limit=limit, offset=offset, sort_by=sort_by, strict=strict
            )
        )

    def search_polls(
        self,
        query: str,
        *,
        limit: int = 10,
        offset: int = 0,
        strict: bool = False,
    ) -> list[PollSearchHit]:
        """Search polls by title."""
        return self._call(
            self._client.search_polls(query, limit=limit, offset=offset, strict=strict)
        )

    def genres(
        self, universe: Universe | str = Universe.MOVIE, *, strict: bool = False
    ) -> list[Genre]:
        """List a universe's genres.

        Genre ids, never labels, are what :meth:`genre_products` and the
        ``genre_id`` collection filter expect, and they differ per universe.
        """
        return self._call(self._client.genres(universe, strict=strict))

    def genre_products(
        self,
        universe: Universe | str = Universe.MOVIE,
        genre_id: int | None = None,
        *,
        order: GenreSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Browse a universe's works, optionally narrowed to one genre.

        ``genre_id`` comes from :meth:`genres`; omitting it browses the whole
        universe.
        """
        return self._iterate(
            self._client.genre_products(
                universe,
                genre_id,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def genre_products_all(
        self,
        universe: Universe | str = Universe.MOVIE,
        genre_id: int | None = None,
        *,
        order: GenreSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect a genre listing into a :class:`BulkResult`.

        A universe holds six figures of works, so pass ``genre_id`` and expect a
        long, rate-limited walk.
        """
        return self._call(
            self._client.genre_products_all(
                universe,
                genre_id,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def products_by_release(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        year: int | None = None,
        sort_by: ReleaseSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Browse a universe by release, most recent releases first.

        ``year`` narrows to one release year; without it the listing spans the
        whole universe.
        """
        return self._iterate(
            self._client.products_by_release(
                universe,
                year=year,
                sort_by=sort_by,
                strict=strict,
                page_size=page_size,
            )
        )

    def products_by_release_all(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        year: int | None = None,
        sort_by: ReleaseSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect a release listing into a :class:`BulkResult`."""
        return self._call(
            self._client.products_by_release_all(
                universe,
                year=year,
                sort_by=sort_by,
                strict=strict,
                page_size=page_size,
            )
        )

    def products_by_month(
        self,
        year: int,
        month: int,
        universe: Universe | str = Universe.MOVIE,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Browse the works released in one calendar month."""
        return self._iterate(
            self._client.products_by_month(
                year, month, universe, strict=strict, page_size=page_size
            )
        )

    def products_by_month_all(
        self,
        year: int,
        month: int,
        universe: Universe | str = Universe.MOVIE,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect one month of releases into a :class:`BulkResult`."""
        return self._call(
            self._client.products_by_month_all(
                year, month, universe, strict=strict, page_size=page_size
            )
        )

    def products_by_day(
        self,
        year: int,
        month: int,
        day: int,
        universe: Universe | str = Universe.MOVIE,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Browse the works released on one exact date.

        Backed by the API's misnamed ``productsByWeek`` field, which returns a
        single day rather than a week. Most French releases land on Wednesdays.
        """
        return self._iterate(
            self._client.products_by_day(
                year, month, day, universe, strict=strict, page_size=page_size
            )
        )

    def products_by_day_all(
        self,
        year: int,
        month: int,
        day: int,
        universe: Universe | str = Universe.MOVIE,
        *,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect one day of releases into a :class:`BulkResult`."""
        return self._call(
            self._client.products_by_day_all(
                year, month, day, universe, strict=strict, page_size=page_size
            )
        )

    def group_products(
        self,
        franchise_id: int,
        universe: Universe | str | None = None,
        *,
        order: GroupSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Iterate over the contents of a franchise.

        ``franchise_id`` is :attr:`Franchise.id` from :meth:`work_details`, the
        ``/groupe/`` URL segment. A franchise spans universes: without a
        ``universe`` filter, works of a universe id the library does not know
        are skipped leniently.
        """
        return self._iterate(
            self._client.group_products(
                franchise_id,
                universe,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def group_products_all(
        self,
        franchise_id: int,
        universe: Universe | str | None = None,
        *,
        order: GroupSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect a franchise's contents into a :class:`BulkResult`."""
        return self._call(
            self._client.group_products_all(
                franchise_id,
                universe,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def providers(self, *, strict: bool = False) -> list[StreamingProvider]:
        """List the streaming services SensCritique knows about.

        Ids feed :meth:`streaming_explorer` and match
        :attr:`Provider.provider_id` on work details, so a work's availability
        can be joined against this catalogue.
        """
        return self._call(self._client.providers(strict=strict))

    def streaming_explorer(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        provider_ids: Sequence[int] | None = None,
        genre_ids: Sequence[int] | None = None,
        years: Sequence[int] | None = None,
        ratings: Sequence[int] | None = None,
        country_ids: Sequence[int] | None = None,
        only_popular: bool | None = None,
        order: StreamingSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Browse what is streaming, filtered like the site's explorer.

        ``provider_ids`` come from :meth:`providers` and ``genre_ids`` from
        :meth:`genres`; ``years`` and ``ratings`` are inclusive ``[min, max]``
        bounds. The API's own facets (countries, period) and its per-user
        ``myProviders`` are not exposed.
        """
        return self._iterate(
            self._client.streaming_explorer(
                universe,
                provider_ids=provider_ids,
                genre_ids=genre_ids,
                years=years,
                ratings=ratings,
                country_ids=country_ids,
                only_popular=only_popular,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def streaming_explorer_all(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        provider_ids: Sequence[int] | None = None,
        genre_ids: Sequence[int] | None = None,
        years: Sequence[int] | None = None,
        ratings: Sequence[int] | None = None,
        country_ids: Sequence[int] | None = None,
        only_popular: bool | None = None,
        order: StreamingSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect a streaming listing into a :class:`BulkResult`."""
        return self._call(
            self._client.streaming_explorer_all(
                universe,
                provider_ids=provider_ids,
                genre_ids=genre_ids,
                years=years,
                ratings=ratings,
                country_ids=country_ids,
                only_popular=only_popular,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def discover_products(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        mood: DiscoveryMood | str | None = None,
        type: DiscoveryType | str | None = None,
        excluded_ids: Sequence[int] | None = None,
    ) -> Discovery:
        """Draw suggestions from the site's discovery roulette.

        Returns the two public slots, a fresh release and a popular work; the
        wish and recommendation slots need a session and stay ``None``. Pass
        ``excluded_ids`` to re-draw without works already seen.
        """
        return self._call(
            self._client.discover_products(
                universe, mood=mood, type=type, excluded_ids=excluded_ids
            )
        )

    def contact(self, id_or_url: int | str) -> ContactDetails:
        """Fetch a person (or company, label, studio) by numeric id or URL.

        People URLs look like ``/contact/{slug}/{id}``, as returned by
        :meth:`autocomplete` and :meth:`search_contacts`.
        """
        return self._call(self._client.contact(id_or_url))

    def contact_products(
        self,
        id_or_url: int | str,
        universe: Universe | str | None = None,
        *,
        profession: str | None = None,
        order: ContactProductSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[WorkSummary]:
        """Iterate over the works a person is credited on.

        ``profession`` is one of the raw API tags exposed as
        :attr:`ContactDetails.professions` (``"directors"``, ``"actors"``,
        ``"producers"``...); without it, every credit is returned.
        """
        return self._iterate(
            self._client.contact_products(
                id_or_url,
                universe,
                profession=profession,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def contact_products_all(
        self,
        id_or_url: int | str,
        universe: Universe | str | None = None,
        *,
        profession: str | None = None,
        order: ContactProductSort | str | None = None,
        strict: bool = False,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> BulkResult[WorkSummary]:
        """Collect a person's credits into a :class:`BulkResult`."""
        return self._call(
            self._client.contact_products_all(
                id_or_url,
                universe,
                profession=profession,
                order=order,
                strict=strict,
                page_size=page_size,
            )
        )

    def search_contacts(
        self,
        query: str,
        *,
        limit: int = 10,
        offset: int = 0,
        strict: bool = False,
    ) -> list[ContactSearchHit]:
        """Search people (and companies, labels, studios) by name."""
        return self._call(
            self._client.search_contacts(
                query, limit=limit, offset=offset, strict=strict
            )
        )


class AuthenticatedSensCritiqueSync(SensCritiqueSync):
    """Blocking wrapper around :class:`~senscritique.auth.AuthenticatedSensCritique`.

    Subclasses :class:`SensCritiqueSync` exactly the way
    :class:`~senscritique.auth.AuthenticatedSensCritique` subclasses
    :class:`~senscritique.client.SensCritique`: every inherited read method
    keeps working unchanged, and this adds session handling plus the write
    operations (rate, wish, mark done, recommend, set current) and liking
    people. Same private-event-loop pattern as the base facade; only the
    return types differ from the async client, where they do.

    Construct either with ``session=`` (a previously obtained :class:`Session`,
    e.g. restored from storage) or with no session and call :meth:`login`
    afterwards::

        with AuthenticatedSensCritiqueSync() as sc:
            sc.login("user@example.com", "hunter2")
            sc.rate(451178, 8)
    """

    def __init__(
        self,
        *,
        session: Session | None = None,
        user_agent: str | None = None,
        rate_limit: RateLimit | None = None,
        retry: RetryConfig | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        """Start the private event loop thread and build the authenticated client.

        Takes the same tuning as :class:`SensCritiqueSync`
        (``user_agent``, ``rate_limit``, ``retry``, ``timeout``), plus
        ``session=`` to restore a previously obtained :class:`Session`
        instead of calling :meth:`login` afterwards.
        """
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever,
            name="senscritique-auth-sync",
            daemon=True,
        )
        self._thread.start()
        # The transport's httpx client must be created on the loop thread so
        # its async primitives bind to the right event loop.
        self._client: AuthenticatedSensCritique = self._call(
            self._make_authenticated_client(
                session=session,
                user_agent=user_agent,
                rate_limit=rate_limit,
                retry=retry,
                timeout=timeout,
            )
        )

    @staticmethod
    async def _make_authenticated_client(**kwargs: Any) -> AuthenticatedSensCritique:
        return AuthenticatedSensCritique(**kwargs)

    @property
    def session(self) -> Session | None:
        """The current session, or ``None`` before :meth:`login`."""
        return self._client.session

    # -- session ----------------------------------------------------------

    def login(self, email: str, password: str) -> Session:
        """Authenticate and start a session.

        Posts the password exactly once per call. Stores the resulting
        :class:`Session`, sets it as the transport's auth token, and keeps
        the credentials in memory so the client can transparently re-login
        once if a later call reports the session expired. Raises
        :class:`~senscritique.errors.InvalidCredentialsError` for a rejected
        login and :class:`~senscritique.errors.EmailNotValidatedError` if the
        account's email is unvalidated; neither is retried.
        """
        return self._call(self._client.login(email, password))

    def logout(self) -> None:
        """Clear the auth token, the session, and the stored credentials."""
        self._call(self._client.logout())

    # -- reads ----------------------------------------------------------

    def me(self) -> AuthenticatedUser:
        """Fetch the authenticated account's own profile."""
        return self._call(self._client.me())

    def versus(
        self, username: str, universe: Universe | str = Universe.MOVIE
    ) -> Versus:
        """Compare the authenticated user's tastes against another user's.

        Only ``perfect_match`` (works both users rated the same) has
        verified population semantics; see :class:`Versus`.
        """
        return self._call(self._client.versus(username, universe))

    def list_items_minimal(self, list_: int | str) -> tuple[ListItemMinimal, ...]:
        """Fetch a list's items in the minimal, author-only shape.

        Author-only: someone else's list, even a public one, raises
        :class:`~senscritique.errors.PermissionDeniedError` (verified live).
        """
        return self._call(self._client.list_items_minimal(list_))

    def discover_products(
        self,
        universe: Universe | str = Universe.MOVIE,
        *,
        mood: DiscoveryMood | str | None = None,
        type: DiscoveryType | str | None = None,
        excluded_ids: Sequence[int] | None = None,
        hide_seen: bool | None = None,
    ) -> Discovery:
        """Draw personalized suggestions from the discovery roulette.

        Extends :meth:`SensCritiqueSync.discover_products` with two slots
        that need a session: ``wished`` (which additionally needs a
        non-empty wishlist to populate, verified live) and ``recommended``.
        Pass ``hide_seen=True`` to exclude works already marked done.
        """
        return self._call(
            self._client.discover_products(
                universe,
                mood=mood,
                type=type,
                excluded_ids=excluded_ids,
                hide_seen=hide_seen,
            )
        )

    # -- writes: ratings and collection -----------------------------------

    def rate(self, work: int | str, rating: int) -> None:
        """Rate a work 1..10.

        Also marks the work done (verified live: rating flips ``isDone``
        true). Raises :class:`ValueError` for a rating outside 1..10, before
        any request is sent.
        """
        self._call(self._client.rate(work, rating))

    def unrate(self, work: int | str) -> None:
        """Remove a work's rating.

        Does not undo the "done" mark that rating set; call
        :meth:`unmark_done` too if you also want that reverted.
        """
        self._call(self._client.unrate(work))

    def wish(self, work: int | str) -> None:
        """Add a work to the wishlist."""
        self._call(self._client.wish(work))

    def unwish(self, work: int | str) -> None:
        """Remove a work from the wishlist."""
        self._call(self._client.unwish(work))

    def mark_done(self, work: int | str) -> bool:
        """Mark a work done. Returns the API's ``success`` flag."""
        return self._call(self._client.mark_done(work))

    def unmark_done(self, work: int | str) -> bool:
        """Unmark a work done. Returns the API's ``success`` flag."""
        return self._call(self._client.unmark_done(work))

    def set_date_done(self, work: int | str, date: datetime.date) -> None:
        """Set the date a work was marked done.

        ``date`` is sent as ``YYYY-MM-DD`` and interpreted by the API in
        Europe/Paris (verified live: ``2026-07-30`` reads back as
        ``2026-07-29T22:00:00.000Z``); the library does not correct for this.
        """
        self._call(self._client.set_date_done(work, date))

    def recommend(self, work: int | str) -> None:
        """Recommend a work."""
        self._call(self._client.recommend(work))

    def unrecommend(self, work: int | str) -> None:
        """Remove a recommendation from a work."""
        self._call(self._client.unrecommend(work))

    def set_current(self, work: int | str) -> None:
        """Mark a work as currently in progress."""
        self._call(self._client.set_current(work))

    def remove_current(self, work: int | str) -> None:
        """Unmark a work as currently in progress."""
        self._call(self._client.remove_current(work))

    # -- writes: contacts -----------------------------------------------------

    def like_contact(self, contact: int | str) -> None:
        """Like a contact (a person, company or group)."""
        self._call(self._client.like_contact(contact))

    def unlike_contact(self, contact: int | str) -> None:
        """Remove a like from a contact (a person, company or group)."""
        self._call(self._client.unlike_contact(contact))

    def like_person(self, person: int | str) -> None:
        """Deprecated alias of :meth:`like_contact`."""
        warnings.warn(
            "like_person() is deprecated, use like_contact()",
            DeprecationWarning,
            stacklevel=2,
        )
        self.like_contact(person)

    def unlike_person(self, person: int | str) -> None:
        """Deprecated alias of :meth:`unlike_contact`."""
        warnings.warn(
            "unlike_person() is deprecated, use unlike_contact()",
            DeprecationWarning,
            stacklevel=2,
        )
        self.unlike_contact(person)
