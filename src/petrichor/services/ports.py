"""Store ports (RB-05): the state-store contract, implemented per backend."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from petrichor.models.auth import (
        AuthorizationCode,
        BrowserBinding,
        ClientId,
        ClientSecret,
        CodeVerifier,
        DiscoveryDocument,
        IdToken,
        JwkSet,
        PendingLogin,
        RedirectUri,
        SessionId,
        State,
        WebSession,
    )
    from petrichor.models.verdict import PullRequestNumber, ReviewVerdict


class ReviewVerdictStore(Protocol):
    """The durable contract for review verdicts (in-memory now, PostgreSQL in RB-07)."""

    def save_verdict(self, *, verdict: ReviewVerdict) -> ReviewVerdict:
        """Store one verdict."""

    def list_verdicts(
        self, *, pull_request_number: PullRequestNumber | None = None
    ) -> tuple[ReviewVerdict, ...]:
        """List verdicts, optionally filtered by pull request number."""

    def get_verdict(self, *, verdict_id: uuid.UUID) -> ReviewVerdict | None:
        """Fetch one verdict by id, or None."""


class SessionStore(Protocol):
    """The server-side session contract (RB-19): durable sessions, opaque ids."""

    def save_session(self, *, session: WebSession) -> WebSession:
        """Store one session; a duplicate id raises DuplicateSessionError."""

    def get_session(self, *, session_id: SessionId, now: datetime) -> WebSession | None:
        """Fetch a live session by id, or None (expired or unknown)."""

    def delete_session(self, *, session_id: SessionId) -> None:
        """Destroy one session (logout)."""


class PendingLoginStore(Protocol):
    """Durable, single-use authorization transactions shared by API workers."""

    def create_pending_login(self, *, pending: PendingLogin) -> PendingLogin:
        """Insert one transaction; a duplicate state hash is a typed error."""

    def pop_pending_login(
        self, *, state: State, browser_binding: BrowserBinding, now: datetime
    ) -> PendingLogin | None:
        """Atomically consume one browser-bound state, or None when invalid/expired."""


class AppStore(ReviewVerdictStore, SessionStore, PendingLoginStore, Protocol):
    """The combined store the web app needs (verdicts, sessions, and logins)."""


class OidcProvider(Protocol):
    """The outbound OIDC port (RB-19): discovery, JWKS and code exchange.

    External JSON is parsed into domain types at the adapter boundary
    (parse-don't-validate); no raw dict crosses the port.
    """

    def discovery(self) -> DiscoveryDocument:
        """Fetch (and cache) the issuer's discovery document, parsed."""

    def jwks(self) -> JwkSet:
        """Fetch the JWKS, parsed."""

    def exchange_code(
        self,
        *,
        code: AuthorizationCode,
        code_verifier: CodeVerifier,
        redirect_uri: RedirectUri,
        client_id: ClientId,
        client_secret: ClientSecret,
    ) -> IdToken:
        """Exchange the authorization code at the token endpoint; return the id_token."""
