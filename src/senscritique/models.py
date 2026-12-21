"""Pydantic v2 models forming the typed boundary of the library.

Null ratings, years, and dates stay ``None``; they must never leak out as the
string ``"None"``.
"""

from __future__ import annotations

import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict


class Universe(StrEnum):
    """A SensCritique universe (content category).

    Values are the strings the GraphQL API uses. ``numeric_id`` is the id used
    in site URLs (``?universe=N``). Movies and TV are the primary targets;
    the others (books, video games, comics, albums, tracks) are mapped so
    that no item of a user's collection is dropped for belonging to one.
    TV seasons (id 5) are modelled as ``SeasonSummary``, not a universe.
    """

    MOVIE = "movie"
    TV_SHOW = "tvShow"
    BOOK = "book"
    GAME = "game"
    COMIC_BOOK = "comicBook"
    MUSIC_ALBUM = "musicAlbum"
    MUSIC_TRACK = "musicTrack"

    @property
    def numeric_id(self) -> int:
        """The id this universe carries in site URLs (``?universe=N``)."""
        return _UNIVERSE_IDS[self]


# Numeric ids as returned by the GraphQL API (Product.universe) and used in
# site URLs (?universe=N). movie=1 and tvShow=4 come from the s2l contract;
# book=2 verified live via searchProductExplorer (2026-07); game=3,
# comicBook=6, musicAlbum=7 and musicTrack=8 verified live (2026-07-29 probes,
# and a collection read on 2026-12-21 that returned id 3 and 6 items under
# the ``game`` and ``comicBook`` filters). Id 5 is a TV season, unmapped.
_UNIVERSE_IDS: dict[Universe, int] = {
    Universe.MOVIE: 1,
    Universe.BOOK: 2,
    Universe.GAME: 3,
    Universe.TV_SHOW: 4,
    Universe.COMIC_BOOK: 6,
    Universe.MUSIC_ALBUM: 7,
    Universe.MUSIC_TRACK: 8,
}


class CollectionAction(StrEnum):
    """User action filter for collection queries (API ``ProductAction``)."""

    CURRENT = "CURRENT"
    DONE = "DONE"
    RATING = "RATING"
    RECENT = "RECENT"
    RECOMMEND = "RECOMMEND"
    SHOPPING_LIST = "SHOPPING_LIST"
    WISH = "WISH"


class CollectionSort(StrEnum):
    """Server-side sort order for collection queries."""

    DATE_RELEASE_DESC = "DATE_RELEASE_DESC"
    LAST_ACTION_DESC = "LAST_ACTION_DESC"
    MY_RATING_DESC = "MY_RATING_DESC"
    POPULARITY_DESC = "POPULARITY_DESC"
    RATING_DESC = "RATING_DESC"
    TITLE_ASC = "TITLE_ASC"
    USER_RATING_DESC = "USER_RATING_DESC"


class ReviewFilter(StrEnum):
    """Server-side filter for a work's reviews listing."""

    NEGATIVE = "NEGATIVE"
    POSITIVE = "POSITIVE"
    RECOMMEND = "RECOMMEND"
    SCOUT = "SCOUT"


class ReviewSort(StrEnum):
    """Sort order for a work's reviews listing."""

    DATE_ASC = "DATE_ASC"
    DATE_DESC = "DATE_DESC"
    LIKE_POSITIVE_COUNT = "LIKE_POSITIVE_COUNT"


class ShoutSort(StrEnum):
    """Sort order for a work's shouts listing."""

    DATE_ASC = "DATE_ASC"
    DATE_DESC = "DATE_DESC"


class GenreSort(StrEnum):
    """Sort order for a genre's product listing (API ``GenreSort``).

    ``LAST_ACTION_DESC`` and ``MY_RATING_DESC`` are per-user and meaningless
    without auth.
    """

    DATE_RELEASE_DESC = "DATE_RELEASE_DESC"
    LAST_ACTION_DESC = "LAST_ACTION_DESC"
    MY_RATING_DESC = "MY_RATING_DESC"
    POPULARITY_DESC = "POPULARITY_DESC"
    RATING_DESC = "RATING_DESC"
    TITLE_ASC = "TITLE_ASC"


class GroupSort(StrEnum):
    """Sort order for a franchise's product listing (API ``GroupSort``).

    ``LAST_ACTION_DESC`` and ``MY_RATING_DESC`` are per-user and meaningless
    without auth.
    """

    DATE_RELEASE_DESC = "DATE_RELEASE_DESC"
    LAST_ACTION_DESC = "LAST_ACTION_DESC"
    MY_RATING_DESC = "MY_RATING_DESC"
    POPULARITY_DESC = "POPULARITY_DESC"
    RATING_DESC = "RATING_DESC"
    TITLE_ASC = "TITLE_ASC"


class ReleaseSort(StrEnum):
    """Sort order for release listings (API ``ProductReleaseSortBy``)."""

    POPULARITY = "POPULARITY"
    RATING = "RATING"


class StreamingSort(StrEnum):
    """Sort order for the streaming explorer (API ``StreamingSort``)."""

    DATE_RELEASE_DESC = "DATE_RELEASE_DESC"
    POPULARITY_DESC = "POPULARITY_DESC"
    RATING_DESC = "RATING_DESC"


class ContactProductSort(StrEnum):
    """Sort order for a person's product listing (API ``ContactProductSort``).

    ``LAST_ACTION_DESC``, ``MY_RATING_DESC`` and ``SCOUT_RATING_DESC`` are
    per-user and meaningless without auth.
    """

    DATE_OF_PRODUCTION_DESC = "DATE_OF_PRODUCTION_DESC"
    DATE_RELEASE_DESC = "DATE_RELEASE_DESC"
    LAST_ACTION_DESC = "LAST_ACTION_DESC"
    MY_RATING_DESC = "MY_RATING_DESC"
    POPULARITY_DESC = "POPULARITY_DESC"
    RATING_DESC = "RATING_DESC"
    SCOUT_RATING_DESC = "SCOUT_RATING_DESC"
    TITLE_ASC = "TITLE_ASC"


class DiscoveryMood(StrEnum):
    """Mood filter of the discovery roulette (API ``DiscoveryMood``)."""

    AMBIGUOUS = "AMBIGUOUS"
    ANGRY = "ANGRY"
    ANIMALS = "ANIMALS"
    BAD_VIBES = "BAD_VIBES"
    CHRISTMAS = "CHRISTMAS"
    CRIME = "CRIME"
    ENGAGED = "ENGAGED"
    ESCAPE = "ESCAPE"
    FEAR = "FEAR"
    FIGHT = "FIGHT"
    FOCUS = "FOCUS"
    GOOD_VIBES = "GOOD_VIBES"
    HUMOR = "HUMOR"
    KIDS = "KIDS"
    LOVE = "LOVE"
    SUPERHERO = "SUPERHERO"
    TIRED = "TIRED"


class DiscoveryType(StrEnum):
    """Quality bucket of the discovery roulette (API ``ProductDiscoveryType``)."""

    BANGER = "BANGER"
    DUD = "DUD"
    GUILTY_PLEASURE = "GUILTY_PLEASURE"
    MID = "MID"


class WorkSummary(BaseModel):
    """A work (movie, show, book...) as it appears in list responses."""

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    original_title: str | None = None
    year: int | None = None
    url: str | None = None
    rating: float | None = None
    universe: Universe

    @property
    def display_title(self) -> str:
        """Original title when known, else the (often French) local title."""
        return self.original_title or self.title


class ContactSummary(BaseModel):
    """A person (director, actor, author...) as referenced by works."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    url: str | None = None


class ContactDetails(BaseModel):
    """Full public profile of a person (or company/group).

    ``professions`` holds the API's raw tags (``"directors"``, ``"actors"``,
    ``"producers"``, ``"labels"``...), reusable as the ``profession`` filter of
    :meth:`~senscritique.SensCritique.contact_products`. ``product_counts``
    is keyed by the API universe string, zero-count universes dropped.

    ``date_of_birth``/``date_of_death`` come back as UTC instants at Paris
    midnight and are converted back to Paris calendar dates.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    url: str | None = None
    picture_url: str | None = None
    backdrop_url: str | None = None
    short_bio: str | None = None
    professions: tuple[str, ...] = ()
    nationalities: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    date_of_birth: datetime.date | None = None
    date_of_death: datetime.date | None = None
    place_of_birth: str | None = None
    place_of_death: str | None = None
    like_count: int | None = None
    product_count: int | None = None
    product_counts: dict[str, int] = {}
    best_products: tuple[WorkSummary, ...] = ()


class ContactSearchHit(BaseModel):
    """One result of a people search."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    url: str | None = None
    picture_url: str | None = None
    professions: tuple[str, ...] = ()


class Genre(BaseModel):
    """A genre of one universe, as returned by ``genres(universe:)``.

    ``id`` is what the genre listings and filters expect, never the label.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    label: str | None = None


class StreamingProvider(BaseModel):
    """A streaming service known to SensCritique.

    Ids match :attr:`Provider.provider_id` on work details, so a work's
    availability can be joined against this catalogue.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    name: str


class DiscoveryPick(BaseModel):
    """One suggestion of the discovery roulette."""

    model_config = ConfigDict(frozen=True)

    work: WorkSummary
    similar: WorkSummary | None = None


class Discovery(BaseModel):
    """Suggestions of ``discoverProducts``.

    ``fresh`` and ``popular`` are public. ``wished`` and ``recommended`` need
    an authenticated session (see
    :meth:`~senscritique.AuthenticatedSensCritique.discover_products`) and
    stay ``None`` otherwise; ``wished`` additionally needs a non-empty
    wishlist to populate (verified live 2026-07).
    """

    model_config = ConfigDict(frozen=True)

    fresh: DiscoveryPick | None = None
    popular: DiscoveryPick | None = None
    wished: DiscoveryPick | None = None
    recommended: DiscoveryPick | None = None


class AutocompleteHit(BaseModel):
    """One autocomplete result: a work or a person, never both."""

    model_config = ConfigDict(frozen=True)

    work: WorkSummary | None = None
    contact: ContactSummary | None = None


class UserCollectionItem(BaseModel):
    """One entry of a user's collection: a work plus the user's own data."""

    model_config = ConfigDict(frozen=True)

    work: WorkSummary
    action: CollectionAction
    user_rating: int | None = None
    date_done: datetime.date | None = None
    is_reviewed: bool = False
    review_url: str | None = None


class UserStats(BaseModel):
    """Aggregate counters of a user account."""

    model_config = ConfigDict(frozen=True)

    collection_count: int | None = None
    diary_count: int | None = None
    follower_count: int | None = None
    list_count: int | None = None
    poll_count: int | None = None
    top_count: int | None = None
    rating_count: int | None = None
    review_count: int | None = None
    scout_count: int | None = None


class UserProfile(BaseModel):
    """A user's public profile.

    ``rating_counts``/``wish_counts`` are keyed by the API universe string
    (``"movie"``, ``"game"``...), including universes the library does not
    map as :class:`Universe` members; the ``"total"`` pseudo-universe entry
    is dropped.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    username: str
    display_name: str | None = None
    url: str | None = None
    description: str | None = None
    date_created: datetime.datetime | None = None
    avatar_url: str | None = None
    backdrop_url: str | None = None
    stats: UserStats | None = None
    rating_counts: dict[str, int] = {}
    wish_counts: dict[str, int] = {}


class UserSearchHit(BaseModel):
    """One result of a user search."""

    model_config = ConfigDict(frozen=True)

    id: int
    username: str
    display_name: str | None = None
    url: str | None = None
    avatar_url: str | None = None
    followers_count: int | None = None
    rating_count: int | None = None


class Review(BaseModel):
    """A user review fetched via the GraphQL ``review(id:)`` query.

    ``body_html`` is the rendered HTML (the API's ``bodyText`` field);
    ``body_raw`` is the author's source text (the API's ``body`` field,
    markdown-flavoured).
    """

    model_config = ConfigDict(frozen=True)

    id: int
    url: str
    title: str | None = None
    body_html: str | None = None
    body_raw: str | None = None
    rating: int | None = None
    author_username: str | None = None
    date_created: datetime.datetime | None = None


class ListSummary(BaseModel):
    """A user-made (or official) list, without its items.

    ``universe_id`` is the API's numeric universe, kept raw because lists
    exist for universes the library does not map.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    label: str
    description: str | None = None
    url: str | None = None
    universe_id: int | None = None
    is_official: bool = False
    is_ordered: bool = False
    is_private: bool = False
    product_count: int | None = None
    author_username: str | None = None
    date_created: datetime.datetime | None = None
    date_last_update: datetime.datetime | None = None


class ListSearchHit(BaseModel):
    """One result of a list search."""

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    url: str | None = None
    backdrop_url: str | None = None
    like_count: int | None = None
    universe_id: int | None = None
    product_count: int | None = None
    author_username: str | None = None


class ListItem(BaseModel):
    """One entry of a list: a work plus its position and annotation."""

    model_config = ConfigDict(frozen=True)

    work: WorkSummary
    position: int | None = None
    annotation: str | None = None


class PollSummary(BaseModel):
    """A poll ("top" survey), without its ranked works."""

    model_config = ConfigDict(frozen=True)

    id: int
    label: str
    description: str | None = None
    url: str | None = None
    universe_id: int | None = None
    answers_count: int | None = None
    participation_count: int | None = None


class PollSearchHit(BaseModel):
    """One result of a poll search.

    Unlike everywhere else, the search index returns ``universe`` as the API
    string (``"movie"``...), kept as-is.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    url: str | None = None
    universe: str | None = None
    description: str | None = None
    cover_url: str | None = None


class WorkStats(BaseModel):
    """Aggregate user-action counters of a work."""

    model_config = ConfigDict(frozen=True)

    current_count: int | None = None
    rating_count: int | None = None
    recommend_count: int | None = None
    review_count: int | None = None
    wish_count: int | None = None


class RatingHistogram(BaseModel):
    """How many users gave each rating 1..10."""

    model_config = ConfigDict(frozen=True)

    counts: tuple[int, int, int, int, int, int, int, int, int, int]

    def count_for(self, rating: int) -> int:
        """Number of users who rated exactly ``rating`` (1..10)."""
        if not 1 <= rating <= 10:
            raise ValueError(f"rating must be 1..10, got {rating}")
        return self.counts[rating - 1]

    @property
    def total(self) -> int:
        """How many users rated the work at all."""
        return sum(self.counts)


class CastMember(BaseModel):
    """An actor credit on a work."""

    model_config = ConfigDict(frozen=True)

    name: str
    role: str | None = None
    url: str | None = None
    person_id: int | None = None


class SeasonSummary(BaseModel):
    """One season of a TV show.

    Seasons are API products of the unmapped universe 5 and never appear in
    search, hence a dedicated model without a :class:`Universe` field.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    url: str | None = None
    rating: float | None = None


class Provider(BaseModel):
    """An external streaming provider offering a work (via JustWatch)."""

    model_config = ConfigDict(frozen=True)

    name: str | None = None
    web_url: str
    provider_id: int


class VodOffer(BaseModel):
    """One VOD purchase/rental modality, flattened per platform."""

    model_config = ConfigDict(frozen=True)

    platform: str
    mode: str | None = None
    price: float | None = None
    quality: str | None = None
    url: str | None = None


class Franchise(BaseModel):
    """A franchise/group a work belongs to."""

    model_config = ConfigDict(frozen=True)

    id: int
    label: str | None = None
    url: str | None = None


class ShoutSummary(BaseModel):
    """A short comment ("shout") on a work."""

    model_config = ConfigDict(frozen=True)

    id: int
    body: str | None = None
    rating: int | None = None
    like_count: int | None = None
    url: str | None = None
    author_username: str | None = None
    date_created: datetime.datetime | None = None


class WorkDetails(BaseModel):
    """Detailed information about a single work.

    Credits appear twice: ``creators``, ``screenwriters`` and ``producers``
    are plain names, while ``directed_by``, ``written_by`` and ``produced_by``
    carry the contact ids :meth:`~senscritique.SensCritique.contact_products`
    needs to fetch someone else's work.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    original_title: str | None = None
    year: int | None = None
    url: str | None = None
    universe: Universe | None = None
    rating: float | None = None
    rating_count: int | None = None
    synopsis: str | None = None
    duration_seconds: int | None = None
    release_date: datetime.date | None = None
    genres: tuple[str, ...] = ()
    creators: tuple[str, ...] = ()
    picture_url: str | None = None
    alternative_titles: tuple[str, ...] = ()
    screenwriters: tuple[str, ...] = ()
    producers: tuple[str, ...] = ()
    # The same people as the three name tuples above, carrying the ids that
    # `contact_products` needs. Names without an id are dropped here and kept
    # there, so neither view is a subset of the other by construction.
    directed_by: tuple[ContactSummary, ...] = ()
    written_by: tuple[ContactSummary, ...] = ()
    produced_by: tuple[ContactSummary, ...] = ()
    cast: tuple[CastMember, ...] = ()
    stats: WorkStats | None = None
    rating_histogram: RatingHistogram | None = None
    similar: tuple[WorkSummary, ...] = ()
    providers: tuple[Provider, ...] = ()
    vod_offers: tuple[VodOffer, ...] = ()
    number_of_seasons: int | None = None
    seasons: tuple[SeasonSummary, ...] = ()
    franchises: tuple[Franchise, ...] = ()
    backdrop_url: str | None = None
    screenshot_url: str | None = None


class TopChartEntry(BaseModel):
    """One ranked entry of a topchart."""

    model_config = ConfigDict(frozen=True)

    position: int
    work: WorkSummary


class BulkError(BaseModel):
    """A single skipped item from a lenient bulk operation."""

    model_config = ConfigDict(frozen=True)

    payload: Any = None
    error_type: str
    message: str


class BulkResult[T](BaseModel):
    """Result of a lenient bulk operation: parsed items plus skipped ones."""

    items: list[T]
    errors: list[BulkError]

    @property
    def ok(self) -> bool:
        """True when every item parsed and nothing was skipped."""
        return not self.errors


class Session(BaseModel):
    """An authenticated session: the auth token plus who it belongs to.

    In-memory and serializable; persisting it to disk is the caller's job.
    ``token`` is the raw ``cookieRef`` sent as the ``authorization`` header
    (no ``Bearer`` prefix) and must never be logged: :meth:`__repr__` and
    ``str()`` both redact it.
    """

    model_config = ConfigDict(frozen=True)

    token: str
    user_id: int
    username: str
    expires_at: datetime.datetime | None = None

    @property
    def is_expired(self) -> bool:
        """True when ``expires_at`` is set and in the past; False otherwise.

        ``False`` when ``expires_at`` is unknown, since expiry is ultimately
        decided by the server: an unrecognized token surfaces as
        :class:`~senscritique.errors.SessionExpiredError` on the next call.
        """
        if self.expires_at is None:
            return False
        now = datetime.datetime.now(self.expires_at.tzinfo)
        return self.expires_at <= now

    def __repr__(self) -> str:
        return (
            f"Session(user_id={self.user_id!r}, username={self.username!r}, "
            f"expires_at={self.expires_at!r}, token='***')"
        )

    __str__ = __repr__


class AuthenticatedUser(BaseModel):
    """The authenticated account's own profile (the ``me`` payload).

    Unlike :class:`UserProfile`, this exposes fields only the account holder
    can see: ``email``, its validation state, and whether the account has a
    password set.
    """

    model_config = ConfigDict(frozen=True)

    id: int
    username: str
    name: str | None = None
    display_name: str | None = None
    email: str | None = None
    email_validated: bool = False
    has_password: bool = False
    date_created: datetime.datetime | None = None
    avatar_url: str | None = None


class ListItemMinimal(BaseModel):
    """One entry of ``listFullItemsMinimal``, an author-only unhydrated view.

    ``name`` is presumably set for people entries and ``title`` for works,
    though only ``title`` has been observed populated (verified live 2026-07,
    a movie item had ``name: null``).
    """

    model_config = ConfigDict(frozen=True)

    id: int
    position: int | None = None
    title: str | None = None
    name: str | None = None


class Versus(BaseModel):
    """Head-to-head comparison between the authenticated user and another user.

    Every slot is a tuple of :class:`WorkSummary`. Only ``perfect_match``
    (works both users rated the same) has verified population semantics; the
    other five slots (``difference``, ``they_like``, ``wishes``, ``alone``,
    ``solo``) came back empty on a near-empty test account, so their exact
    population rules are unverified (verified live 2026-07).
    """

    model_config = ConfigDict(frozen=True)

    user_id: int
    username: str
    name: str | None = None
    perfect_match: tuple[WorkSummary, ...] = ()
    difference: tuple[WorkSummary, ...] = ()
    they_like: tuple[WorkSummary, ...] = ()
    wishes: tuple[WorkSummary, ...] = ()
    alone: tuple[WorkSummary, ...] = ()
    solo: tuple[WorkSummary, ...] = ()
