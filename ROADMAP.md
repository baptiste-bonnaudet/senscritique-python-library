# Roadmap

Deferred work, in rough priority order.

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
