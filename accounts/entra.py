"""The MSAL client used by the Django admin's Microsoft sign-in (the API uses accounts.tokens)."""
from functools import lru_cache

import msal
from django.conf import settings


def authority_url() -> str:
    """Microsoft's sign-in address for our company only (single tenant)."""
    return f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}"


class NoTokenCache(msal.TokenCache):
    """A token cache that keeps nothing.

    The admin sign-in only needs the ID token's claims, once. MSAL's default cache lives in
    process memory and is shared by every user of the one client below, so it would collect
    everyone's tokens for as long as the process runs.
    """

    def add(self, event, **kwargs):
        pass


@lru_cache(maxsize=1)
def get_msal_app() -> msal.ConfidentialClientApplication:
    """One MSAL client per process, created on first use (it contacts Microsoft when built)."""
    return msal.ConfidentialClientApplication(
        client_id=settings.ENTRA_CLIENT_ID,
        client_credential=settings.ENTRA_CLIENT_SECRET,
        authority=authority_url(),
        token_cache=NoTokenCache(),
        # Don't ask for a refresh token: nothing uses one.
        exclude_scopes=["offline_access"],
    )
