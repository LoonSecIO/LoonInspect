"""Process entrypoint.

Replaces `fastapi run` so TLS mode can be decided before the server binds, and so
logging is configured before uvicorn emits its first line. fastapi-cli imports the app
module to resolve the import string *before* uvicorn applies its own dictConfig, which
meant the import-time logging setup was overwritten and the first few startup lines
escaped as plain text. Calling configure_logging() here and passing log_config=None
removes that whole class of problem.
"""

from __future__ import annotations

import ipaddress
import logging
import sys

import uvicorn

from app.core.config import settings
from app.core.logging import configure_logging

# Named explicitly rather than __name__: this module runs as __main__, and a log line
# attributed to "__main__" tells a reader nothing.
logger = logging.getLogger("app.serve")


def _believes_every_peer(forwarded_allow_ips: str) -> bool:
    """Whether FORWARDED_ALLOW_IPS trusts any peer at all: "*", or a network as wide as
    0.0.0.0/0 or ::/0. Either way uvicorn takes the leftmost X-Forwarded-For entry, which a
    proxy that appends to the header (an AWS load balancer by default, nginx's
    `$proxy_add_x_forwarded_for`) passes on as the caller wrote it."""
    for entry in (part.strip() for part in forwarded_allow_ips.split(",")):
        if entry == "*":
            return True
        try:
            if "/" in entry and ipaddress.ip_network(entry, strict=False).prefixlen == 0:
                return True
        except ValueError:
            continue
    return False


def main() -> int:
    configure_logging()

    ssl_options: dict[str, str] = {}

    if settings.tls_mode != "off":
        # Imported lazily so an `off` deployment never touches the TLS code path.
        from app.core.tls import ensure_certificate

        try:
            cert_path, key_path = ensure_certificate()
        except (FileNotFoundError, OSError) as exc:
            # Refuse to start rather than quietly serving plaintext on the port an
            # operator believes is encrypted.
            logger.error("TLS was requested but could not be configured: %s", exc)
            return 1

        ssl_options = {"ssl_certfile": str(cert_path), "ssl_keyfile": str(key_path)}

    scheme = "https" if ssl_options else "http"

    if settings.secure_cookies and scheme == "http":
        # The failure this prevents is nasty: login returns 200, the browser silently
        # discards the Secure cookie, and every later request 401s with nothing in the
        # logs explaining why. Localhost is exempt in modern browsers, which is why
        # this is a warning and not a refusal — it works fine on a laptop.
        logger.warning(
            "secure_cookies is on but this process is serving plain HTTP. Sign-in will "
            "work on localhost, but any other hostname will silently fail to keep the "
            "session cookie. Terminate TLS in front of this container, set "
            "TLS_MODE=self-signed, or set SECURE_COOKIES=false for a deliberate "
            "plain-HTTP deployment."
        )

    # LoonInspect.app's backend listens on 127.0.0.1 with nothing in front of it: the window
    # and the MCP helper connect straight to the port. There every caller is 127.0.0.1, the
    # default FORWARDED_ALLOW_IPS, so believing forwarded headers let any process on the Mac
    # name its own client address, and with it the sign-in lockout's row and the address the
    # audit log and the session record. The shell hands the backend a clean environment and
    # always says INSTANCE_KIND=mac-app, whatever its own environment holds (pinned by
    # macos/tests/test_shell_reliability.py), so the decision is made here, on that.
    proxy_headers = settings.instance_kind != "mac-app"
    if proxy_headers and _believes_every_peer(settings.forwarded_allow_ips):
        # A warning rather than a refusal: an instance that only a proxy which overwrites the
        # header can reach is safe with it, and refusing would stop one that was running.
        logger.warning(
            "FORWARDED_ALLOW_IPS trusts every address, so whoever reaches this port, or a proxy that appends to"
            " X-Forwarded-For, chooses the client address the sign-in lockout counts and the audit log records."
            " Set FORWARDED_ALLOW_IPS to the reverse proxy's address or subnet instead"
            ' (README, "Is everything encrypted?")',
            extra={"forwarded_allow_ips": settings.forwarded_allow_ips},
        )

    logger.info(
        "binding",
        extra={
            "scheme": scheme,
            "host": settings.host,
            "port": settings.port,
            "tls_mode": settings.tls_mode,
            "forwarded_allow_ips": settings.forwarded_allow_ips,
            "proxy_headers": proxy_headers,
            "keep_alive_timeout_seconds": settings.keep_alive_timeout_seconds,
        },
    )

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        # Makes the real client address available to the audit log when a proxy sits in
        # front. forwarded_allow_ips decides whose forwarded headers are believed; on the
        # Mac app, nobody's (above).
        proxy_headers=proxy_headers,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        # Must outlast a proxy's idle timeout, or the proxy reuses a connection this
        # process already closed and answers 502 (see the setting's comment).
        timeout_keep_alive=settings.keep_alive_timeout_seconds,
        # Keeps uvicorn from replacing the handlers configured above.
        log_config=None,
        access_log=False,
        **ssl_options,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
