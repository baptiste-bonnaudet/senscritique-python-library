"""Payload-to-model converters.

Each function raises :class:`ParseError` with a payload snippet on unexpected
shapes; callers decide whether to skip (lenient) or propagate (strict).
"""

from __future__ import annotations

import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from .errors import ParseError
from .models import (
    AuthenticatedUser,
    AutocompleteHit,
    CastMember,
    CollectionAction,
    ContactDetails,
    ContactSearchHit,
    ContactSummary,
    Discovery,
    DiscoveryPick,
    Franchise,
    Genre,
    ListItem,
    ListItemMinimal,
    ListSearchHit,
    ListSummary,
    PollSearchHit,
    PollSummary,
    Provider,
    RatingHistogram,
    Review,
    SeasonSummary,
    Session,
    ShoutSummary,
    StreamingProvider,
    Universe,
    UserCollectionItem,
    UserProfile,
    UserSearchHit,
    UserStats,
    Versus,
    VodOffer,
    WorkDetails,
    WorkStats,
    WorkSummary,
)

_ID_BY_NUMBER = {u.numeric_id: u for u in Universe}


def universe_from_number(value: Any) -> Universe:
    """Map the API's numeric universe id to the enum."""
    if isinstance(value, int) and value in _ID_BY_NUMBER:
        return _ID_BY_NUMBER[value]
    raise ParseError(f"unknown universe id: {value!r}", payload=value)


def coerce_universe(value: Universe | str) -> Universe:
    """Accept a Universe or its API string (``"movie"``/``"tvShow"``...)."""
    if isinstance(value, Universe):
        return value
    try:
        return Universe(value)
    except ValueError as exc:
        valid = ", ".join(u.value for u in Universe)
        raise ValueError(
            f"invalid universe {value!r}, expected one of: {valid}"
        ) from exc


def parse_date(value: Any) -> datetime.date | None:
    """ISO date or datetime string to date; None stays None.

    SensCritique zero-fills the components it does not know, so a book whose
    release day and month are unrecorded comes back as ``"1970-00-00"``
    (verified live 2026-07 on the Dune novel). That is not a calendar date, so
    it parses to None rather than raising; the year, where it matters, is
    carried by a separate field.
    """
    if value is None:
        return None
    if isinstance(value, str) and len(value) >= 10:
        head = value[:10]
        parts = head.split("-")
        if len(parts) == 3 and "00" in parts[1:]:
            return None
        try:
            return datetime.date.fromisoformat(head)
        except ValueError:
            pass
    raise ParseError(f"unparseable date: {value!r}", payload=value)


def parse_datetime(value: Any) -> datetime.datetime | None:
    """ISO 8601 timestamp string to datetime; None stays None.

    ``Z`` is accepted as an alias for ``+00:00``.
    """
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    raise ParseError(f"unparseable datetime: {value!r}", payload=value)


def _snippet(payload: Any) -> Any:
    text = repr(payload)
    return text[:300] if len(text) > 300 else payload


def parse_work_summary(payload: dict[str, Any]) -> WorkSummary:
    """A ``Product`` node from a listing into a :class:`WorkSummary`.

    Raises :class:`ParseError` for a work of a universe id the library does not
    map, which is how bulk reads skip such items leniently.
    """
    try:
        return WorkSummary(
            id=payload["id"],
            title=payload["title"],
            original_title=payload.get("originalTitle"),
            year=payload.get("yearOfProduction"),
            url=payload.get("url"),
            rating=payload.get("rating"),
            universe=universe_from_number(payload.get("universe")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid work payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_contact_summary(payload: dict[str, Any]) -> ContactSummary:
    """A ``Contact`` node into a :class:`ContactSummary`."""
    try:
        return ContactSummary(
            id=payload["id"],
            name=payload["name"],
            url=payload.get("url"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid contact payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_autocomplete_hit(payload: dict[str, Any]) -> AutocompleteHit:
    """One instant-search item into an :class:`AutocompleteHit`.

    The API mixes works and people in one list; the hit carries whichever it
    was, never both.
    """
    product = payload.get("product")
    contact = payload.get("contact")
    if product is None and contact is None:
        raise ParseError(
            "autocomplete item has neither product nor contact",
            payload=_snippet(payload),
        )
    return AutocompleteHit(
        work=parse_work_summary(product) if product is not None else None,
        contact=parse_contact_summary(contact) if contact is not None else None,
    )


def parse_collection_item(
    payload: dict[str, Any], action: CollectionAction
) -> UserCollectionItem:
    """One collection entry into a :class:`UserCollectionItem`.

    ``action`` is the filter the entry was fetched under, which the payload
    itself does not repeat.
    """
    work = parse_work_summary(payload)
    infos = payload.get("otherUserInfos") or {}
    try:
        review = infos.get("review") or {}
        return UserCollectionItem(
            work=work,
            action=action,
            user_rating=infos.get("rating"),
            date_done=parse_date(infos.get("dateDone")),
            is_reviewed=bool(infos.get("isReviewed", False)),
            review_url=review.get("url"),
        )
    except (AttributeError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid collection item payload: {exc}", payload=_snippet(payload)
        ) from exc


def _names(payload: dict[str, Any], *keys: str) -> tuple[str, ...]:
    """Collect contact names from the first non-empty of ``keys``."""
    for key in keys:
        contacts = payload.get(key)
        if contacts:
            return tuple(
                c["name"] for c in contacts if isinstance(c, dict) and c.get("name")
            )
    return ()


def _people(payload: dict[str, Any], *keys: str) -> tuple[ContactSummary, ...]:
    """Collect identified contacts from the first non-empty of ``keys``.

    Mirrors :func:`_names`, but keeps only the entries the API gave an id to,
    since an id is the whole point of this view: without one, a name cannot be
    followed to the rest of that person's work.
    """
    for key in keys:
        contacts = payload.get(key)
        if contacts:
            return tuple(
                ContactSummary(id=c["person_id"], name=c["name"], url=c.get("url"))
                for c in contacts
                if isinstance(c, dict) and c.get("name") and c.get("person_id")
            )
    return ()


def _histogram(payload: dict[str, Any]) -> RatingHistogram | None:
    split = (payload.get("statsDetails") or {}).get("split") or {}
    counts = tuple(split.get(f"rating{n}") or 0 for n in range(1, 11))
    if not any(counts):
        return None
    return RatingHistogram(counts=counts)  # type: ignore[arg-type]


def _cast(payload: dict[str, Any]) -> tuple[CastMember, ...]:
    members = []
    for actor in payload.get("actors") or []:
        if isinstance(actor, dict) and actor.get("name"):
            members.append(
                CastMember(
                    name=actor["name"],
                    role=actor.get("role"),
                    url=actor.get("url"),
                    person_id=actor.get("person_id"),
                )
            )
    return tuple(members)


def _similar(payload: dict[str, Any]) -> tuple[WorkSummary, ...]:
    # Auxiliary data: unparseable entries (e.g. unmapped universes) are
    # dropped rather than failing the whole details fetch.
    works = []
    for item in payload.get("similarProducts") or []:
        try:
            works.append(parse_work_summary(item))
        except ParseError:
            continue
    return tuple(works)


def _seasons(payload: dict[str, Any]) -> tuple[SeasonSummary, ...]:
    seasons = []
    for item in payload.get("seasons") or []:
        if isinstance(item, dict) and item.get("id") and item.get("title"):
            seasons.append(
                SeasonSummary(
                    id=item["id"],
                    title=item["title"],
                    url=item.get("url"),
                    rating=item.get("rating"),
                )
            )
    return tuple(seasons)


def _vod_offers(payload: dict[str, Any]) -> tuple[VodOffer, ...]:
    offers = []
    for entry in payload.get("vodPlatforms") or []:
        if not isinstance(entry, dict):
            continue
        label = (entry.get("platform") or {}).get("label")
        if not label:
            continue
        for modality in entry.get("modalities") or []:
            if isinstance(modality, dict):
                offers.append(
                    VodOffer(
                        platform=label,
                        mode=modality.get("mode"),
                        price=modality.get("price"),
                        quality=modality.get("quality"),
                        url=modality.get("url"),
                    )
                )
    return tuple(offers)


def _providers(payload: dict[str, Any]) -> tuple[Provider, ...]:
    providers = []
    for entry in payload.get("providers") or []:
        if isinstance(entry, dict) and entry.get("webUrl") is not None:
            providers.append(
                Provider(
                    name=entry.get("name"),
                    web_url=entry["webUrl"],
                    provider_id=entry.get("providerId") or 0,
                )
            )
    return tuple(providers)


def _franchises(payload: dict[str, Any]) -> tuple[Franchise, ...]:
    return tuple(
        Franchise(id=f["id"], label=f.get("label"), url=f.get("url"))
        for f in payload.get("franchises") or []
        if isinstance(f, dict) and f.get("id") is not None
    )


def parse_work_details(payload: dict[str, Any]) -> WorkDetails:
    """A full ``Product`` node into a :class:`WorkDetails`.

    Flattens the API's nested credits, providers, VOD offers and seasons.
    """
    try:
        genres = payload.get("genresInfos") or []
        medias = payload.get("medias") or {}
        stats = payload.get("stats") or {}
        return WorkDetails(
            id=payload["id"],
            title=payload["title"],
            original_title=payload.get("originalTitle"),
            year=payload.get("yearOfProduction") or payload.get("displayedYear"),
            url=payload.get("url"),
            universe=universe_from_number(payload.get("universe")),
            rating=payload.get("rating"),
            rating_count=stats.get("ratingCount"),
            synopsis=payload.get("synopsis"),
            duration_seconds=payload.get("duration"),
            release_date=parse_date(
                payload.get("dateRelease") or payload.get("frenchReleaseDate")
            ),
            genres=tuple(
                g["label"] for g in genres if isinstance(g, dict) and g.get("label")
            ),
            creators=_names(
                payload, "directors", "creators", "authors", "developers", "artists"
            ),
            picture_url=medias.get("picture"),
            alternative_titles=tuple(
                t for t in payload.get("alternativeTitles") or [] if t
            ),
            screenwriters=_names(payload, "screenwriters"),
            producers=_names(payload, "producers"),
            directed_by=_people(
                payload, "directors", "creators", "authors", "developers", "artists"
            ),
            written_by=_people(payload, "screenwriters"),
            produced_by=_people(payload, "producers"),
            cast=_cast(payload),
            stats=WorkStats(
                current_count=stats.get("currentCount"),
                rating_count=stats.get("ratingCount"),
                recommend_count=stats.get("recommendCount"),
                review_count=stats.get("reviewCount"),
                wish_count=stats.get("wishCount"),
            )
            if stats
            else None,
            rating_histogram=_histogram(payload),
            similar=_similar(payload),
            providers=_providers(payload),
            vod_offers=_vod_offers(payload),
            # 0 means "not a show" (movies report 0), not a real count.
            number_of_seasons=payload.get("numberOfSeasons") or None,
            seasons=_seasons(payload),
            franchises=_franchises(payload),
            backdrop_url=medias.get("backdrop"),
            screenshot_url=medias.get("screenshot"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid work details payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_list_summary(payload: dict[str, Any]) -> ListSummary:
    """A ``UserList`` node into a :class:`ListSummary`, without its items."""
    try:
        author = payload.get("author") or {}
        return ListSummary(
            id=payload["id"],
            label=payload["label"],
            description=payload.get("description"),
            url=payload.get("url"),
            universe_id=payload.get("universe"),
            is_official=bool(payload.get("isOfficial", False)),
            is_ordered=bool(payload.get("isOrdered", False)),
            is_private=bool(payload.get("isPrivate", False)),
            product_count=payload.get("productCount"),
            author_username=author.get("username"),
            date_created=parse_datetime(payload.get("dateCreation")),
            date_last_update=parse_datetime(payload.get("dateLastUpdate")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid list payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_list_item(payload: dict[str, Any]) -> ListItem:
    """One list entry into a :class:`ListItem`: work, position, annotation."""
    product = payload.get("product")
    if not isinstance(product, dict):
        raise ParseError("list item has no product", payload=_snippet(payload))
    try:
        return ListItem(
            work=parse_work_summary(product),
            position=payload.get("position"),
            annotation=payload.get("annotation"),
        )
    except (TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid list item payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_list_search_hit(payload: dict[str, Any]) -> ListSearchHit:
    """One list search result into a :class:`ListSearchHit`."""
    try:
        nested = payload.get("list") or {}
        author = nested.get("author") or {}
        return ListSearchHit(
            id=payload["id"],
            title=payload["title"],
            url=payload.get("url"),
            backdrop_url=payload.get("backdrop"),
            like_count=payload.get("like_count"),
            universe_id=nested.get("universe"),
            product_count=nested.get("productCount"),
            author_username=author.get("username"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid list search payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_poll_summary(payload: dict[str, Any]) -> PollSummary:
    """A ``Poll`` node into a :class:`PollSummary`, without its works."""
    try:
        return PollSummary(
            id=payload["id"],
            label=payload["label"],
            description=payload.get("description"),
            url=payload.get("url"),
            universe_id=payload.get("universe"),
            answers_count=payload.get("answersCount"),
            participation_count=payload.get("participationCount"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid poll payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_poll_search_hit(payload: dict[str, Any]) -> PollSearchHit:
    """One poll search result into a :class:`PollSearchHit`.

    The search index returns ``universe`` as the API string rather than the
    numeric id used everywhere else; it is kept as-is.
    """
    try:
        fields = payload.get("fields") or {}
        return PollSearchHit(
            id=payload["id"],
            title=fields["title"],
            url=fields.get("url"),
            universe=fields.get("universe"),
            description=fields.get("description") or None,
            cover_url=fields.get("cover"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid poll search payload: {exc}", payload=_snippet(payload)
        ) from exc


def _universe_counts(entries: Any, *, drop_zero: bool = False) -> dict[str, int]:
    """``[{universe, count}]`` to a dict, dropping the ``total`` pseudo-entry.

    ``drop_zero`` also drops empty universes, which some endpoints enumerate
    exhaustively (a person's ``productStats`` lists every internal universe).
    """
    counts: dict[str, int] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        universe = entry.get("universe")
        count = entry.get("count") or 0
        if universe and universe != "total" and not (drop_zero and count == 0):
            counts[universe] = count
    return counts


def parse_user_profile(payload: dict[str, Any]) -> UserProfile:
    """A ``User`` node into a :class:`UserProfile`.

    Per-universe counters keep the API's universe strings as keys, including
    universes the library does not map; the ``"total"`` pseudo-universe is
    dropped.
    """
    try:
        medias = payload.get("medias") or {}
        stats = payload.get("stats") or {}
        return UserProfile(
            id=payload["id"],
            username=payload["username"],
            display_name=payload.get("name"),
            url=payload.get("url"),
            description=payload.get("description"),
            date_created=parse_datetime(payload.get("dateCreation")),
            avatar_url=medias.get("avatar"),
            backdrop_url=medias.get("backdrop"),
            stats=UserStats(
                collection_count=stats.get("collectionCount"),
                diary_count=stats.get("diaryCount"),
                follower_count=stats.get("followerCount"),
                list_count=stats.get("listCount"),
                poll_count=stats.get("pollCount"),
                top_count=stats.get("topCount"),
                rating_count=stats.get("ratingCount"),
                review_count=stats.get("reviewCount"),
                scout_count=stats.get("scoutCount"),
            )
            if stats
            else None,
            rating_counts=_universe_counts(payload.get("ratingCounts")),
            wish_counts=_universe_counts(payload.get("wishCounts")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid user profile payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_user_search_hit(payload: dict[str, Any]) -> UserSearchHit:
    """One user search result into a :class:`UserSearchHit`."""
    try:
        user = payload.get("user") or {}
        username = user.get("username") or payload.get("title")
        if not username:
            raise KeyError("username")
        return UserSearchHit(
            id=payload["id"],
            username=username,
            display_name=payload.get("title"),
            url=payload.get("url"),
            avatar_url=payload.get("avatar"),
            followers_count=payload.get("followers_count"),
            rating_count=payload.get("rating_count"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid user search payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_shout(payload: dict[str, Any]) -> ShoutSummary:
    """A ``Shout`` node into a :class:`ShoutSummary`."""
    try:
        author = payload.get("author") or {}
        return ShoutSummary(
            id=payload["id"],
            body=payload.get("body"),
            rating=payload.get("rating"),
            like_count=payload.get("likeCount"),
            url=payload.get("url"),
            author_username=author.get("username"),
            date_created=parse_datetime(payload.get("dateCreation")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid shout payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_review(payload: dict[str, Any]) -> Review:
    """A ``Review`` node into a :class:`Review`.

    Keeps both bodies: the rendered HTML and the author's source text.
    """
    try:
        author = payload.get("author") or {}
        return Review(
            id=payload["id"],
            url=payload["url"],
            title=payload.get("title"),
            body_html=payload.get("bodyText"),
            body_raw=payload.get("body"),
            rating=payload.get("rating"),
            author_username=author.get("username"),
            date_created=parse_datetime(payload.get("dateCreation")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid review payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_genre(payload: dict[str, Any]) -> Genre:
    """A ``Genre`` node into a :class:`Genre`."""
    try:
        return Genre(id=payload["id"], label=payload.get("label"))
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid genre payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_streaming_provider(payload: dict[str, Any]) -> StreamingProvider:
    """A ``Provider`` node into a :class:`StreamingProvider`."""
    try:
        return StreamingProvider(id=payload["id"], name=payload["name"])
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid provider payload: {exc}", payload=_snippet(payload)
        ) from exc


def _discovery_pick(payload: Any) -> DiscoveryPick | None:
    if not isinstance(payload, dict):
        return None
    product = payload.get("product")
    if not isinstance(product, dict):
        return None
    similar = payload.get("similarProduct")
    similar_work = None
    if isinstance(similar, dict):
        # Auxiliary: an unmapped-universe suggestion must not kill the pick.
        try:
            similar_work = parse_work_summary(similar)
        except ParseError:
            similar_work = None
    return DiscoveryPick(work=parse_work_summary(product), similar=similar_work)


def parse_discovery(payload: dict[str, Any]) -> Discovery:
    """A ``discoverProducts`` payload into a :class:`Discovery`.

    ``wishedProduct``/``recommendedProduct`` are only present when the query
    was made with a session (see
    :meth:`~senscritique.AuthenticatedSensCritique.discover_products`);
    otherwise those keys are absent and the slots stay ``None``.
    """
    try:
        return Discovery(
            fresh=_discovery_pick(payload.get("freshProduct")),
            popular=_discovery_pick(payload.get("popularProduct")),
            wished=_discovery_pick(payload.get("wishedProduct")),
            recommended=_discovery_pick(payload.get("recommendedProduct")),
        )
    except (TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid discovery payload: {exc}", payload=_snippet(payload)
        ) from exc


def _strings(value: Any) -> tuple[str, ...]:
    """A list-of-strings API field to a tuple, dropping blanks."""
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item)


_PARIS = ZoneInfo("Europe/Paris")


def parse_paris_date(value: Any) -> datetime.date | None:
    """A birth/death instant to the Paris calendar date the API meant.

    ``Contact.dateOfBirth`` is a UTC instant sitting at Paris midnight
    (``1946-12-17T23:00:00Z`` for a 18 December birthday), so truncating the
    string would be off by one day.
    """
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.date()
    return parsed.astimezone(_PARIS).date()


def parse_contact_details(payload: dict[str, Any]) -> ContactDetails:
    """A full ``Contact`` node into a :class:`ContactDetails`.

    Birth and death dates arrive as UTC instants at Paris midnight and are
    converted back to Paris calendar dates.
    """
    try:
        best = []
        for item in payload.get("bestProducts") or []:
            # Auxiliary data: unmapped universes are dropped, like `similar`.
            try:
                best.append(parse_work_summary(item))
            except ParseError:
                continue
        return ContactDetails(
            id=payload["id"],
            name=payload["name"],
            url=payload.get("url"),
            picture_url=payload.get("picture"),
            backdrop_url=payload.get("backdrop"),
            short_bio=payload.get("shortBio"),
            professions=_strings(payload.get("profession")),
            nationalities=_strings(payload.get("nationality")),
            countries=_strings(payload.get("country")),
            date_of_birth=parse_paris_date(payload.get("dateOfBirth")),
            date_of_death=parse_paris_date(payload.get("dateOfDeath")),
            place_of_birth=payload.get("placeOfBirth"),
            place_of_death=payload.get("placeOfDeath"),
            like_count=payload.get("likeCount"),
            product_count=payload.get("productCount"),
            product_counts=_universe_counts(
                payload.get("productStats"), drop_zero=True
            ),
            best_products=tuple(best),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid contact details payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_contact_search_hit(payload: dict[str, Any]) -> ContactSearchHit:
    """One people search result into a :class:`ContactSearchHit`."""
    try:
        return ContactSearchHit(
            id=payload["id"],
            name=payload["name"],
            url=payload.get("url"),
            picture_url=payload.get("picture"),
            professions=_strings(payload.get("profession")),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid contact search payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_session(payload: dict[str, Any]) -> Session:
    """A ``signInWithEmailAndPassword`` payload into a :class:`Session`.

    ``dateExpiration`` comes back space-separated with no timezone marker
    (``"2026-09-19 01:27:55"``); when it fails to parse, ``expires_at`` stays
    ``None`` rather than guessing.

    A malformed payload raises a :class:`ParseError` with a fixed message, no
    payload and no chained cause: pydantic's validation errors echo the
    offending input, which here may be the session token.
    """
    session: Session | None = None
    try:
        cookie = payload.get("userCookie") or {}
        me = payload.get("me") or {}
        token = cookie.get("cookieRef")
        user_id = cookie.get("userId") or me.get("id")
        username = me.get("username")
        if not token or user_id is None or not username:
            raise KeyError("missing token, userId, or username")
        expires_at = None
        raw_expiration = cookie.get("dateExpiration")
        if raw_expiration is not None:
            try:
                expires_at = parse_datetime(raw_expiration)
            except ParseError:
                expires_at = None
        session = Session(
            token=token,
            user_id=user_id,
            username=username,
            expires_at=expires_at,
        )
    except (KeyError, TypeError, AttributeError, ValidationError):
        pass
    if session is None:
        raise ParseError("invalid session payload", payload=None)
    return session


def parse_authenticated_user(payload: dict[str, Any]) -> AuthenticatedUser:
    """A ``me`` node into an :class:`AuthenticatedUser`."""
    try:
        medias = payload.get("medias") or {}
        return AuthenticatedUser(
            id=payload["id"],
            username=payload["username"],
            name=payload.get("name"),
            display_name=payload.get("displayed_name"),
            email=payload.get("email"),
            email_validated=bool(payload.get("validEmail", False)),
            has_password=bool(payload.get("hasPassword", False)),
            date_created=parse_datetime(payload.get("dateCreation")),
            avatar_url=medias.get("avatar"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid authenticated user payload: {exc}", payload=_snippet(payload)
        ) from exc


def parse_list_item_minimal(payload: dict[str, Any]) -> ListItemMinimal:
    """One ``listFullItemsMinimal`` entry into a :class:`ListItemMinimal`."""
    try:
        return ListItemMinimal(
            id=payload["id"],
            position=payload.get("position"),
            title=payload.get("title"),
            name=payload.get("name"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid list item minimal payload: {exc}", payload=_snippet(payload)
        ) from exc


def _versus_works(payload: dict[str, Any], key: str) -> tuple[WorkSummary, ...]:
    # Auxiliary data: unparseable entries (e.g. unmapped universes) are
    # dropped rather than failing the whole comparison, like `_similar`.
    works = []
    for item in payload.get(key) or []:
        try:
            works.append(parse_work_summary(item))
        except ParseError:
            continue
    return tuple(works)


def parse_versus(payload: dict[str, Any]) -> Versus:
    """A ``versus`` payload into a :class:`Versus`."""
    try:
        user = payload.get("user") or {}
        return Versus(
            user_id=user["id"],
            username=user["username"],
            name=user.get("name"),
            perfect_match=_versus_works(payload, "perfectMatch"),
            difference=_versus_works(payload, "difference"),
            they_like=_versus_works(payload, "heLikes"),
            wishes=_versus_works(payload, "wishes"),
            alone=_versus_works(payload, "alone"),
            solo=_versus_works(payload, "solo"),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ParseError(
            f"invalid versus payload: {exc}", payload=_snippet(payload)
        ) from exc


def extract_numeric_id(value: int | str, *, kind: str) -> int:
    """Accept a numeric id, a numeric string, or a SensCritique URL.

    Work URLs end in the id (``/film/l_aurore/451178``); review URLs end in
    ``/critique/{id}``. Query strings and fragments are stripped.
    """
    if isinstance(value, int):
        return value
    text = value.strip().split("?", 1)[0].split("#", 1)[0].rstrip("/")
    candidate = text.rsplit("/", 1)[-1]
    if candidate.isdigit():
        return int(candidate)
    raise ValueError(f"cannot extract a {kind} id from {value!r}")
