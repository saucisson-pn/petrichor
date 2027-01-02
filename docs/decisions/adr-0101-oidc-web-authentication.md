# ADR-0101: OIDC web authentication (Zitadel on auth.linard.fr)

- Status: draft (date-opened: 2026-12-06; acceptance per ADR-0011)
- Date: 2026-12-06
- Reversal cost: medium - the auth domain is the adapter boundary; the
  shared auth platform is pending in saucisson-pn/infrastructure, so this
  ADR records the instance-local choices until the registry lands.

## Context

M3 (issue #19) rebuilds authentication: real OIDC against Zitadel at
`https://auth.linard.fr`, consumed at the adapter boundary only while the
platform registry is pending (ADR-0010; owner decision 2026-12-06, issue #19
comment). Re-carried from original ADR-0109. Harmonized with
`saucisson-pn/infrastructure`, `saucisson-pn/layered-data` and
`saucisson-pn/lisage`.

## Decision

- **Flow**: Authorization Code + PKCE (S256) for the browser; RP-initiated
  logout with `id_token_hint`. Endpoints come from the issuer's discovery
  document, never hard-coded.
- **Pending logins**: authorization transactions live for 10 minutes in the
  shared durable store (migration `0004_create_pending_logins`). Only the
  SHA-256 state hash is persisted, never the bearer state. A random HttpOnly,
  Secure, SameSite=Lax cookie binds the initiating browser; only its SHA-256
  hash is stored too. Callback consumes the matching hash pair with one atomic
  `DELETE ... RETURNING`, so concurrent replays have exactly one winner and a
  wrong browser cannot consume the transaction. Expired rows are removed on
  create and on consume.
- **Validation**: local RS256 validation implemented with the stdlib (RSA
  PKCS#1 v1.5 verify over the JWKS `n`/`e`, SHA-256 digest) - no crypto
  dependency in the product; `cryptography` is a dev-only test dependency.
  Claims checked: `iss`, `aud`, `exp`, `iat`, `nonce`, and `sub` when
  present. `sub` must be a string. Whenever `azp` is present it must be a
  string equal to `client_id`, including for single-audience tokens;
  multi-audience tokens require `azp`.
- **Sessions**: server-side records in the durable store (migration
  `0002_create_sessions`), opaque 64-character id in an HttpOnly cookie named
  `petrichor-session`, SameSite=Lax, Secure in production, TTL 8 h.
- **Logout CSRF**: local logout is `POST /v1/auth/logout` with the
  session-bound synchronizer token in `x-csrf-token`; `GET /v1/auth/csrf`
  returns the current session's token to the same-origin UI. Tokens carry 32
  random bytes as 43 base64url characters and are never logged. Migration
  `0003_add_session_csrf_token` is the nullable expand phase: legacy NULL-token
  rows are preserved but rejected at read time, and a later contract migration
  owns cleanup and NOT NULL (owner decision on issue #19, Q2).
- **HTTP errors**: auth failures use RFC 7807 `application/problem+json` with
  `type`, `title`, `status` and `detail`; discovery failures map to 502,
  duplicate session ids and pending states map to 409, and logout without a
  live session maps to 401. Internal 500 responses redact exception messages
  and stacks while ERROR logs retain safe method, path, status, and error-type
  context. The versioned contract is `docs/api/auth.openapi.yaml`.
- **Discovery**: the well-known segment preserves a path-bearing issuer and
  the document's `issuer` must exactly match the configured issuer.
- **Env contract** (harmonized with the sibling apps): `AUTH_ISSUER`,
  `AUTH_CLIENT_ID`, `AUTH_CLIENT_SECRET`, `AUTH_REDIRECT_URI`. With
  `AUTH_ISSUER` unset the auth routes stay registered and answer 401 problem+json
  (fail closed). When AUTH is enabled, the default composition requires
  `DATABASE_URL`; an explicitly injected store is reserved for single-process
  tests and local development, never implicit per-worker memory in a
  multi-worker deployment.
- **Clients**: created out of band by the human on Zitadel (Web client for
  the browser flow); a dedicated test client backs the harnesses (RB-21).
- **No static credential ever exists**; the `X-API-Key` mechanism is not
  reborn (RB-20's Bearer PATs are introspected, RB-20).

## Consequences

- The API owns `/v1/auth/login|callback|logout|csrf`; the SPA is served under
  `/ui/` and redirects to the API for login.
- Tests use a dev-only `cryptography` keypair to sign tokens; production
  verification is stdlib-only.
- Credential-bearing settings and session records hide secrets from `repr`;
  DEBUG events narrate success and WARNING events narrate rejected payloads
  without logging state, session ids, tokens, codes or client secrets.
