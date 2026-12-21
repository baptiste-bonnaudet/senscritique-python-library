# Auth: login, session, and writes

The contract behind `AuthenticatedSensCritique`. Reverse-engineered and
verified live on 2026-07-30 against the real API, on a throwaway account
(`bbo8-dev`). See
[docs/adr/0001-authenticated-writes.md](../adr/0001-authenticated-writes.md)
for why this shipped as a separate opt-in client rather than folded into
`SensCritique`.

## Endpoint and headers

Same endpoint as every other operation (`POST https://apollo.senscritique.com/`,
spoofed browser User-Agent). Auth adds exactly one thing: an `authorization`
header whose value is the raw `cookieRef` string returned by login.

```
authorization: <cookieRef>
```

**No `Bearer` prefix.** Cookies do nothing; the header is the only thing the
server checks.

## Login

```graphql
mutation SignIn($email: String!, $password: String!) {
  signInWithEmailAndPassword(email: $email, password: $password) {
    isNew
    userCookie { id userId cookieRef dateExpiration applicationId }
    me { id name username email validEmail }
  }
}
```

### `LoginResult` / `UserCookie` shape

- `isNew`: whether the account was just created by this call (not otherwise
  used by the library).
- `userCookie.cookieRef`: the session token. This becomes `Session.token` and
  is sent back as the raw `authorization` header value on every subsequent
  request.
- `userCookie.dateExpiration`: e.g. `"2026-09-19 01:27:55"`, space-separated,
  no timezone marker. Observed roughly fifty days out from login. Parsed with
  the library's existing `parse_datetime` helper; if it does not parse, the
  library keeps `Session.expires_at` as `None` rather than guessing.
- `userCookie.id`, `userCookie.userId`, `userCookie.applicationId`: not
  currently surfaced on `Session` beyond `user_id` (from `userCookie.userId`).
- `me.id`, `me.name`, `me.username`, `me.email`, `me.validEmail`: the
  logged-in user's basic identity, used to fill `Session.username`.

`signInWithEmailAndPassword` maps to `AuthenticatedSensCritique.login()`,
which returns the parsed `Session`.

## Error codes

Observed in `errors[].extensions.code`:

| Code | Meaning | Handling |
| --- | --- | --- |
| `auth/unauthenticated-user` | No or expired token | Triggers one re-login + retry (if credentials are held), shared by every call that expired together; applies to inherited reads too |
| `auth/user-email-not-validated` | Account email unvalidated; **every write is refused** until it is validated | Raised immediately as `EmailNotValidatedError`, never retried |
| `list/permission-denied` | `listFullItemsMinimal` requested on a list you do not own | Raised immediately as `PermissionDeniedError` |

Wrong-password and unknown-user codes were **not verified live**: probing
them risked tripping an account lockout, so they were not provoked on
purpose. The library matches defensively on any code starting `auth/` that
is not `auth/unauthenticated-user` and treats it as a definitive,
never-retried `InvalidCredentialsError`; the exact code string a bad password
returns is unconfirmed.

## Writes

All verified live. Every write has a paired undo mutation except
`setProductDateDone`, which has none: set it again to change the date.

| Mutation | Signature | Returns | Client method |
| --- | --- | --- | --- |
| `productRate` | `(productId: Int!, rating: Int!, formatId: Int)` | `Product` | `rate(work, rating)` |
| `productUnrate` | `(productId: Int!)` | `Boolean!` | `unrate(work)` |
| `productWish` | `(productId: Int!)` | `Boolean!` | `wish(work)` |
| `productUnwish` | `(productId: Int!)` | `Boolean!` | `unwish(work)` |
| `productDone` | `(productId: Int!)` | `DoneResult! { success hasFinishedSeason }` | `mark_done(work)` |
| `productUndone` | `(productId: Int!)` | `DoneResult!` | `unmark_done(work)` |
| `setProductDateDone` | `(productId: Int!, date: String!)` | `Product` | `set_date_done(work, date)` |
| `productRecommend` | `(productId: Int!)` | `Boolean!` | `recommend(work)` |
| `productUnrecommend` | `(productId: Int!)` | `Boolean!` | `unrecommend(work)` |
| `productSetIsCurrent` | `(productId: Int!)` | `Boolean!` | `set_current(work)` |
| `productRemoveIsCurrent` | `(productId: Int!)` | `Boolean!` | `remove_current(work)` |
| `contactLike` | `(id: Int!)` | `Contact!` | `like_contact(contact)` |
| `contactUnlike` | `(id: Int!)` | `Contact!` | `unlike_contact(contact)` |

`like_person` and `unlike_person` remain as deprecated aliases of the two
contact methods and emit a `DeprecationWarning`.

Observed behaviour, verified live:

- **Rating also marks the work done.** Calling `productRate` flips
  `isDone` true server-side, so the work starts appearing under the `DONE`
  collection filter. `productUnrate` does **not** undo that; a caller who
  wants the done mark gone too must also call `productUndone`
  (`unmark_done`). Rating does **not** set a done *date*: `dateDone` stays
  null until `setProductDateDone` is called.
- **The collection `keywords` filter lags for fresh accounts.** It is backed
  by a search index, so on a newly created account it returns nothing for a
  work that is demonstrably in the collection. Reading a write back by
  scanning the collection works; filtering it by keyword may not.
- **`setProductDateDone` interprets its date in Europe/Paris**, not UTC.
  The mutation takes `date` as `"YYYY-MM-DD"`; sending `"2026-07-30"` reads
  back as `"2026-07-29T22:00:00.000Z"`. The library sends the date
  as-is and does not correct for the offset.
- **Every write is refused with `auth/user-email-not-validated`** until the
  account's own email address is validated, regardless of which mutation is
  called.
- **`setDoneUntil` is not implemented.** It takes only a `productId`, with
  no date or episode argument, and what it actually does was never verified
  live. It is left out rather than guessed at; see the ADR.

## Reads

Four operations become available (or become populated) with a session.

### `me`

```graphql
query Me {
  me {
    id name username displayed_name email validEmail hasPassword
    dateCreation firstName lastName zipCode rights
    medias { avatar backdrop }
  }
}
```

The authenticated account's own profile, including fields no one else can
see (`email`, `validEmail`, `hasPassword`). Maps to `AuthenticatedUser` and
`AuthenticatedSensCritique.me()`.

### `versus`

```graphql
query Versus($username: String, $universe: String) {
  versus(username: $username, universe: $universe) {
    user { id name username }
    perfectMatch { ...work }
    difference { ...work }
    heLikes { ...work }
    wishes { ...work }
    alone { ...work }
    solo { ...work }
  }
}
```

Head-to-head comparison between the logged-in user and `username`. Every
slot is a tuple of `WorkSummary`. Only `perfectMatch` (API field) /
`perfect_match` (model field) has **verified** population semantics: with two
matching ratings seeded on both accounts, it returned both works. The other
five slots (`difference`, `heLikes` / `they_like`, `wishes`, `alone`, `solo`)
all came back `[]` on a near-empty test account, so their exact population
rules are **unverified**. The library models all six identically and says so
in the `Versus` docstring rather than inventing semantics for the untested
ones.

### `listFullItemsMinimal`

```graphql
query ListFullItemsMinimal($listId: Int!) {
  listFullItemsMinimal(listId: $listId) { id position title name }
}
```

Cheap, unhydrated dump of a list's items. **Author-only, not merely
auth-gated**: requesting someone else's list, even a public one, raises
`list/permission-denied` (`PermissionDeniedError`). Verified live against a
throwaway private list (created, dumped, deleted). `name` was `null` for a
movie item; it is presumably populated for people entries, though that was
not observed. Sample payload:

```json
[{"id": 451178, "position": 1, "title": "L'Aurore", "name": null}]
```

### `discoverProducts`, personalized slots

Same `discoverProducts` query the read-only client already exposes, plus two
slots that need a session and an extra `hideSeen: Boolean` argument:

```graphql
query DiscoverProducts(
  $universe: String!, $mood: DiscoveryMood, $type: ProductDiscoveryType,
  $excludedProductIds: [Int!], $hideSeen: Boolean
) {
  discoverProducts(
    universe: $universe, mood: $mood, type: $type,
    excludedProductIds: $excludedProductIds, hideSeen: $hideSeen
  ) {
    freshProduct { product { ...work } similarProduct { ...work } }
    popularProduct { product { ...work } similarProduct { ...work } }
    wishedProduct { product { ...work } similarProduct { ...work } }
    recommendedProduct { product { ...work } similarProduct { ...work } }
  }
}
```

Every slot is a `DiscoveredProduct { product similarProduct }`, **not** a
bare `Product`. `freshProduct` and `popularProduct` already work
anonymously; `wishedProduct` and `recommendedProduct` need a session, and
`wishedProduct` additionally needs a non-empty wishlist to populate (verified
live: after wishing two films, `wishedProduct` returned one of them). Pass
`hideSeen=True` to exclude works already marked done.
