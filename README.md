# senscritique-python-library

Async Python client library for [SensCritique](https://www.senscritique.com),
built on its public GraphQL API. The default client is read-only (collections,
search, work details, topcharts, reviews) and needs no credentials; an opt-in
authenticated client adds writes. No scraping, no persistence.

Movies and TV shows are the primary targets. Books, video games, comics,
albums and tracks are mapped too, so no item of a collection is dropped for
belonging to one.

## Install

Not on PyPI yet; install from the git URL:

```bash
uv add git+https://github.com/baptiste-bonnaudet/senscritique-python-library
# or
pip install git+https://github.com/baptiste-bonnaudet/senscritique-python-library
```

Requires Python >= 3.13.

## Quickstart

Async (the core API):

```python
import asyncio
from senscritique import SensCritique, Universe


async def main() -> None:
    async with SensCritique() as sc:
        # Paginated collection as an async iterator
        async for item in sc.collection("some_user", Universe.MOVIE):
            print(item.work.display_title, item.user_rating, item.date_done)

        # Or collect everything with a structured error report
        result = await sc.collection_all("some_user", Universe.TV_SHOW)
        print(len(result.items), "items,", len(result.errors), "skipped")

        # Search, details, topcharts, reviews
        works = await sc.search("dune", universe=Universe.MOVIE, limit=5)
        details = await sc.work_details(works[0].id)
        top = await sc.topchart(Universe.MOVIE)  # the "Top 111"
        if result.items and result.items[0].review_url:
            review = await sc.review(result.items[0].review_url)


asyncio.run(main())
```

Sync (thin facade for scripts and the REPL):

```python
from senscritique import SensCritiqueSync

with SensCritiqueSync() as sc:
    for work in sc.search("murnau"):
        print(work.display_title, work.year)
```

## Design principles

- **Read-only, zero credentials by default.** Writes live in the opt-in
  `AuthenticatedSensCritique` subclass.
- **Pure stateless client.** Typed Pydantic v2 models at the boundary, no
  cache, no storage.
- **Async core** (`httpx.AsyncClient`) with a thin sync facade running on a
  private event loop.
- **Polite by default.** Token-bucket rate limiting (1 request / 2.5 s) across
  all call types, exponential backoff with jitter on 429/5xx, `Retry-After`
  honored. Tune or disable via `RateLimit` and `RetryConfig`:

  ```python
  from senscritique import RateLimit, SensCritique

  sc = SensCritique(rate_limit=RateLimit(min_interval=5.0))
  ```

- **Lenient bulk reads.** Malformed items are skipped and reported
  (`BulkResult.errors`), never silently dropped; `strict=True` fails fast.
- **Typed errors.** Everything derives from `SensCritiqueError`:
  `TransportError`, `RateLimitedError`, `GraphQLError`, `UserNotFoundError`,
  `ParseError`.
- **Structured JSON logging**, no print statements.

## API surface

| Method                                             | Returns                          |
| -------------------------------------------------- | -------------------------------- |
| `collection(username, universe, action)`           | async iterator of items          |
| `collection_all(...)`                              | `BulkResult[UserCollectionItem]` |
| `search(query, universe=None, limit=10)`           | `list[WorkSummary]`              |
| `work_details(id_or_url)`                          | `WorkDetails`                    |
| `topchart(universe, subtype="TOP_111")`            | `list[TopChartEntry]`            |
| `review(url_or_id)`                                | `Review`                         |

The GraphQL contracts behind each operation are documented in
[docs/api/](docs/api/README.md).

## Authenticated client

`AuthenticatedSensCritique` subclasses `SensCritique` and adds login plus a
narrow set of write operations: rating, wishing, marking done, setting the
done date, recommending, setting current, and liking people. It is an
opt-in import; nothing about it changes the client above.

```python
import asyncio
from senscritique import AuthenticatedSensCritique


async def main() -> None:
    async with AuthenticatedSensCritique() as sc:
        await sc.login("user@example.com", "hunter2")
        await sc.rate(451178, 8)  # also marks the work done
        await sc.wish(498012)
        me = await sc.me()
        print(me.username, me.email_validated)


asyncio.run(main())
```

Credentials are held in memory only, for the life of the process, never on
disk and never logged, solely so the client can transparently re-login once
if the server reports the session expired. Calls that expire together share
one re-login, and the inherited read methods get the same treatment as the
write methods. Construct with a previously
obtained `Session` (e.g. restored from your own storage) to skip `login()`
entirely; a client built that way holds no credentials, so an expired
session raises instead of retrying.

The write surface is deliberately narrow: the collection family plus liking
people. No reviews, no lists, no shouts, no follows. See
[docs/adr/0001-authenticated-writes.md](docs/adr/0001-authenticated-writes.md)
for why, and [docs/api/auth.md](docs/api/auth.md) for the full contract.

| Method                          | Returns                        |
| -------------------------------- | ------------------------------- |
| `login(email, password)`         | `Session`                       |
| `me()`                            | `AuthenticatedUser`              |
| `rate(work, rating)`              | `None`                           |
| `unrate(work)`                    | `None`                           |
| `wish(work)`                      | `None`                           |
| `unwish(work)`                    | `None`                           |
| `mark_done(work)`                 | `bool`                           |
| `unmark_done(work)`               | `bool`                           |
| `set_date_done(work, date)`       | `None`                           |
| `recommend(work)`                 | `None`                           |
| `unrecommend(work)`               | `None`                           |
| `set_current(work)`               | `None`                           |
| `remove_current(work)`            | `None`                           |
| `like_contact(contact)`           | `None`                           |
| `unlike_contact(contact)`         | `None`                           |
| `versus(username, universe)`      | `Versus`                         |
| `list_items_minimal(list_)`       | `tuple[ListItemMinimal, ...]`    |
| `discover_products(...)`          | `Discovery` (adds `wished`/`recommended` slots) |

## Development

```bash
make install           # create venv, install deps (uv)
make check             # ruff + mypy strict + unit tests
make test              # unit tests only (offline, fixture-based)
make test-integration  # live tests against the real API (rate-limited)
```

A weekly canary workflow runs the live suite and opens a pinned issue when
the reverse-engineered contract drifts.

### Dev container

`.devcontainer/` defines an isolated environment with the full toolchain and a
default-deny egress firewall, so agent-driven sessions can run without permission
prompts while confined to this repo and a known set of domains. Open the repo in
VS Code and choose **Reopen in Container**. See
[.devcontainer/README.md](.devcontainer/README.md).

## License

[MIT](./LICENSE)
