# 0001: Authenticated writes land as an opt-in subclass

Read-only was the whole premise of this library at launch: no credentials
meant nothing to protect and nothing to leak. That held until the planned
tracker and the MCP server needed to rate, wish, and mark things done through
the library instead of driving a browser session. We add write support as
`AuthenticatedSensCritique`, a subclass of the existing `SensCritique` that
inherits every read method and adds login, session handling, and the write
operations the API exposes (rating, wishing, marking done, setting the done
date, recommending, setting current, and liking people). `SensCritique`
itself gains nothing: no new constructor parameters, no credential handling,
no behavior change. A caller who never imports `AuthenticatedSensCritique`
gets exactly the client that existed before this decision.

## Why

The write surface is small (thirteen mutations, three extra reads) and reuses
almost everything the base client already has: transport, retry, parsing
helpers, and most of the models. A subclass costs one new module built on top
of that; it does not disturb the read path at all.

We considered and rejected four other shapes:

- **A separate package** (e.g. `senscritique-auth`). Splitting means
  duplicating models (`WorkSummary` and friends), a second release process,
  and two packages drifting apart every time the reverse-engineered GraphQL
  contract moves. The write surface is too small and too coupled to the read
  models to justify that.
- **The same class, with session-gated methods.** Every `SensCritique`
  instance would then either carry unused `_email`/`_password` slots, or the
  class would branch internally on "do I have a session". That quietly
  breaks the read-only, zero-credential promise for a consumer who only ever
  calls read methods but now imports a class that *can* hold a password.
  Whether a client is read-only would become a runtime question instead of a
  type-level one, which is a bad property for anyone auditing for read-only
  usage.
- **An experimental-only module.** Early prototyping happened in
  `src/senscritique/experimental/`, and shipping the write surface under that
  label was tempting: it would have signalled "use with caution" without
  committing to full docstring and test guarantees. But every mutation and
  read here was verified live against the real API before it shipped, so it
  does not need an experimental disclaimer, it needs the same guarantees as
  the rest of the library. `src/senscritique/experimental/` is deleted as
  part of this change.
- **Token-only, no password path.** Verified live behavior shows a session
  expires in roughly fifty days and that a definitive credential rejection is
  distinguishable, server-side, from a transient expiry. A token-only client
  would push re-authentication onto every caller by hand, which is exactly
  the failure mode `AuthenticatedSensCritique` exists to remove for the
  tracker and MCP use cases. `login()` is required so the client can
  transparently re-login once when the server reports the session expired.

## Consequences

The default `SensCritique` client remains read-only and credential-free,
exactly as before; that half of the original design rule holds unchanged.
What no longer holds is the claim that the *library* is read-only: only the
default client is. Any doc, slide, or comment that says "this library is
read-only" is now wrong; "the default client is read-only" is the accurate
version.

`AuthenticatedSensCritique` keeps the caller's email and password in memory
for the life of the process (never on disk, never logged) so it can
transparently re-login once if the server reports the session expired. That
is a real credential-retention decision, not an implementation detail: a
process holding this client is a process holding a SensCritique password in
memory for as long as it runs. A client constructed from a bare `Session`
instead of `login()` holds no credentials and cannot re-login; an expired
session on that client raises rather than retrying.

`Session` is in-memory and serializable, but persisting it to disk is the
caller's job; the library still touches no disk itself, and never reads a
credential from an environment variable.

Write scope is deliberately narrow: the collection family (rate/unrate,
wish/unwish, mark/unmark done, set date done, recommend/unrecommend, set/
remove current) plus liking people. No reviews, no lists, no shouts, no
follows; those stay unimplemented until there is a real consumer for them.

`setDoneUntil` is deliberately left unimplemented: it takes only a
`productId`, with no date or episode argument, and its semantics were never
verified live. Guessing at what it does would have meant shipping a
documented lie instead of an honest gap.

Rating a work also marks it done server-side, and unrating does not undo
that mark. That is a real behavior of the API being wrapped, not a defect in
this client, and it is documented rather than papered over.
