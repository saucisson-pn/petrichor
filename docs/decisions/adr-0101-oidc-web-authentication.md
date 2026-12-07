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
- **Validation**: local RS256 validation implemented with the stdlib (RSA
  PKCS#1 v1.5 verify over the JWKS `n`/`e`, SHA-256 digest) - no crypto
  dependency in the product; `cryptography` is a dev-only test dependency.
  Claims checked: `iss`, `aud`, `exp`, `iat`, `nonce`.
- **Sessions**: server-side records in the durable store (migration
  `0002_create_sessions`), opaque id in an HttpOnly cookie named
  `petrichor-session`, SameSite=Lax, Secure in production, TTL 8 h.
- **Env contract** (harmonized with the sibling apps): `AUTH_ISSUER`,
  `AUTH_CLIENT_ID`, `AUTH_CLIENT_SECRET`, `AUTH_REDIRECT_URI`. With
  `AUTH_ISSUER` unset the auth routes stay registered and answer 401 problem+json (fail closed).
- **Clients**: created out of band by the human on Zitadel (Web client for
  the browser flow); a dedicated test client backs the harnesses (RB-21).
- **No static credential ever exists**; the `X-API-Key` mechanism is not
  reborn (RB-20's Bearer PATs are introspected, RB-20).

## Consequences

- The API owns `/v1/auth/login|callback|logout`; the SPA is served under
  `/ui/` and redirects to the API for login.
- Tests use a dev-only `cryptography` keypair to sign tokens; production
  verification is stdlib-only.
