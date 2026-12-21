# Roadmap

Deferred work, in rough priority order.

## Map all seven universes

The library currently maps only `movie`, `tvShow`, and `book`. Extending the
`Universe` enum to the full set is deliberately deferred until there is a
consumer for it.

The mapping below was verified live on 2026-07-29 (search probes plus an
album `tracklistExtract`), so implementing this is a code change only, no
re-probing needed:

| API string   | Numeric id | URL segment |
| ------------ | ---------- | ----------- |
| `movie`      | 1          | film        |
| `book`       | 2          | livre       |
| `game`       | 3          | jeuvideo    |
| `tvShow`     | 4          | serie       |
| (tv season)  | 5          | serie .../SN |
| `comicBook`  | 6          | bd          |
| `musicAlbum` | 7          | album       |
| `musicTrack` | 8          | morceau     |

Notes:

- Universe 5 is a TV season (items of `Product.seasons`, URLs like
  `/serie/breaking_bad/264963/S1`); it has no known filter string and never
  appears in search. The library models seasons as `SeasonSummary`, without
  a `Universe` member.
- Tracks (`musicTrack`, 8) are absent from the search index: filtering
  `searchProductExplorer` or `searchResult` on `musicTrack` returns nothing
  or a server error. Reach tracks through an album's
  `tracklistExtract { items { ... } }`.
- When implemented: extend `Universe` and `_UNIVERSE_IDS` in `models.py`,
  and unmapped-universe `ParseError` skips (e.g. comics in autocomplete
  results) disappear on their own.

## streamingExplorer: authenticated fields (needs auth)

`streamingExplorer.myProviders` is null without a session, and its
`onlyWish`/`hideSeen` filters have nothing to act on without it (verified
live 2026-07-29). Out of scope for `AuthenticatedSensCritique`: its read
scope covers `me`, `versus`, `listFullItemsMinimal`, and the personalized
`discoverProducts` slots only (see
[docs/api/auth.md](docs/api/auth.md)), not `streamingExplorer`. Revisit if a
consumer needs it.

## setDoneUntil

`setDoneUntil` takes only a `productId`, with no date or episode argument,
and its semantics were never verified live (probing it risked corrupting
test-account state with an unknown effect). Deferred until there is a real
need and a safe way to verify what it actually does; see
[docs/adr/0001-authenticated-writes.md](docs/adr/0001-authenticated-writes.md).

---

Previously listed here as "needs auth" and now implemented by
`AuthenticatedSensCritique` (see [docs/api/auth.md](docs/api/auth.md)):
personalized `discoverProducts` slots (`wishedProduct`, `recommendedProduct`),
`listFullItemsMinimal`, and `versus`. One correction against the original
entries: `listFullItemsMinimal` does not merely reject unauthenticated
callers, it is **author-only**. A logged-in caller requesting someone else's
list, even a public one, still gets `list/permission-denied`.
