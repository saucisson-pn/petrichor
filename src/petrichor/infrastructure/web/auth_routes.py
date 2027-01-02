"""Auth settings (RB-19): fail closed unless every AUTH_* credential is set."""

import os

import structlog

from petrichor.models.auth import (
    AuthSettings,
    ClientId,
    ClientSecret,
    IssuerUrl,
    RedirectUri,
)

AUTH_ISSUER_ENV = "AUTH_ISSUER"
AUTH_CLIENT_ID_ENV = "AUTH_CLIENT_ID"
AUTH_CLIENT_SECRET_ENV = "AUTH_CLIENT_SECRET"  # noqa: S105 - env var name, not a secret
AUTH_REDIRECT_URI_ENV = "AUTH_REDIRECT_URI"
AUTH_CREDENTIAL_COUNT = 3
DEFAULT_REDIRECT_URI = "https://petrichor.linard.fr/v1/auth/callback"
AUTH_SETTINGS_DISABLED_EVENT = "auth.settings.disabled"
AUTH_SETTINGS_REJECTED_EVENT = "auth.settings.rejected"
AUTH_SETTINGS_RESOLVED_EVENT = "auth.settings.resolved"

logger = structlog.get_logger(__name__)


def auth_settings() -> AuthSettings | None:
    """Read the AUTH_* env contract; None when any credential is unset."""
    issuer = os.environ.get(AUTH_ISSUER_ENV)
    client_id = os.environ.get(AUTH_CLIENT_ID_ENV)
    client_secret = os.environ.get(AUTH_CLIENT_SECRET_ENV)
    if not issuer or not client_id or not client_secret:
        missing = [
            name
            for name, value in (
                (AUTH_ISSUER_ENV, issuer),
                (AUTH_CLIENT_ID_ENV, client_id),
                (AUTH_CLIENT_SECRET_ENV, client_secret),
            )
            if not value
        ]
        if len(missing) == AUTH_CREDENTIAL_COUNT:
            logger.debug(AUTH_SETTINGS_DISABLED_EVENT)
        else:
            logger.warning(
                AUTH_SETTINGS_REJECTED_EVENT,
                reason="incomplete_configuration",
                missing=missing,
            )
        return None
    logger.debug(AUTH_SETTINGS_RESOLVED_EVENT)
    return AuthSettings(
        issuer=IssuerUrl(issuer),
        client_id=ClientId(client_id),
        client_secret=ClientSecret(client_secret),
        redirect_uri=RedirectUri(os.environ.get(AUTH_REDIRECT_URI_ENV, DEFAULT_REDIRECT_URI)),
    )
