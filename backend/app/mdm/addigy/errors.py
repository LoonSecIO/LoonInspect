"""What a failed read of Addigy says, in the operator's words (#1228).

Addigy's own words, an address and a reply's body never reach these sentences, so neither can the token.
"""

from __future__ import annotations

# The issue's own sentence. It is what a run says when Addigy refuses the app list, and the app rows stay as they were.
APPS_REFUSED = "Couldn't read installed apps for this organization. Check the token's app inventory permissions."


class AddigyError(Exception):
    """A read of Addigy that ends the run. `standing`: it fails the same way on every run until a person changes something."""

    standing = False


class AddigyTokenRefused(AddigyError):
    standing = True

    def __init__(self) -> None:
        super().__init__(
            "Addigy refused this connection's API token (401). The token may be expired, deleted or mistyped. In Addigy, open "
            "Account › Integrations and create a token, then enter it on Settings › Connections."
        )


class AddigyPermissionRefused(AddigyError):
    """Addigy knows the token and will not let it make this read."""

    standing = True

    def __init__(self, what: str, permission: str) -> None:
        super().__init__(
            f"Addigy refused to let this connection's API token read {what} (403). In Addigy, open Account › Integrations and "
            f"check that the token has {permission}."
        )


class AddigyWrongOrganization(AddigyError):
    standing = True

    def __init__(self, *, chosen: str, actual: str) -> None:
        super().__init__(
            f"This API token belongs to Addigy organization {actual}, not {chosen}, so nothing was read. Use a token made in "
            f"organization {chosen}, or add a separate connection for {actual}."
        )


class AddigyThrottled(AddigyError):
    def __init__(self) -> None:
        super().__init__(
            "Addigy is limiting this connection's requests (429), so LoonInspect stopped asking at once: Addigy can lock a token "
            "that keeps asking. Check whether another tool uses the same token, then wait for the next scheduled run."
        )


class AddigyUnreachable(AddigyError):
    def __init__(self, reason: str) -> None:
        super().__init__(
            f"LoonInspect could not reach Addigy ({reason}). Check this server's network access and the connection's base URL, "
            "then run Test connection."
        )


class AddigyUnexpected(AddigyError):
    """An answer that is not one of Addigy's: a redirect, another status, or a body of another shape."""

    def __init__(self, what: str, problem: str) -> None:
        super().__init__(
            f"Addigy's answer about {what} was not usable: {problem}. Check the connection's base URL and run Test connection. "
            "If it repeats, Addigy may have changed its API."
        )
