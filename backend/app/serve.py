"""Process entrypoint.

Replaces `fastapi run` so TLS mode can be decided before the server binds, and so
logging is configured before uvicorn emits its first line. fastapi-cli imports the app
module to resolve the import string *before* uvicorn applies its own dictConfig, which
meant the import-time logging setup was overwritten and the first few startup lines
escaped as plain text. Calling configure_logging() here and passing log_config=None
removes that whole class of problem.

It also decides how the process stops: the runs it holds end as interrupted before uvicorn
drains its requests (`Server` below). The container's CMD and LoonInspect.app's launcher both
start here, so a SIGTERM means the same thing to both.
"""

from __future__ import annotations

import contextlib
import ipaddress
import logging
import socket
import sys

import uvicorn
from uvicorn.config import STARTUP_FAILURE

from app.core.config import settings
from app.core.logging import configure_logging

# Named explicitly rather than __name__: this module runs as __main__, and a log line
# attributed to "__main__" tells a reader nothing.
logger = logging.getLogger("app.serve")


def _hang_up_on_waiting(listener: socket.socket, at_most: int) -> None:
    """Close each connection that waits on `listener`, unread."""
    listener.setblocking(False)
    for _ in range(at_most):
        try:
            waiting, _ = listener.accept()
        except BlockingIOError:  # nobody is left
            return
        except ConnectionAbortedError:  # this one hung up first; others can still wait
            continue
        except OSError:
            logger.warning(
                "could not hang up on every request that waited while no server ran, so one whose sender has given up"
                " may be answered. The traceback below names the cause",
                exc_info=True,
            )
            return
        waiting.close()


class Server(uvicorn.Server):
    """uvicorn's server, with the runs this process holds ended before its graceful shutdown (#1089).

    uvicorn tells the application to shut down only once every request has finished, and a
    request's background task is part of the request: a Sync now waiting on Jamf held a
    LoonInspect.app backend past the shell's 15 seconds, and it was killed with its run still
    `running`. `app.core.runs.stop_held_runs` cancels each such run and closes it interrupted;
    then uvicorn's own shutdown runs, with nothing of ours left for it to wait on.
    """

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        # uvicorn accepts right after the application's own startup. Whoever asked on a socket that was open
        # before that may have given up since, so they are hung up on first, and ask again.
        application_startup = self.lifespan.startup

        async def then_hang_up() -> None:
            await application_startup()
            for listener in sockets or []:
                _hang_up_on_waiting(listener, self.config.backlog)

        self.lifespan.startup = then_hang_up
        await super().startup(sockets=sockets)

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        # Imported here: the runs module brings the database layer, which a process refusing
        # to start (a TLS pair it cannot load) never needs.
        from app.core.runs import stop_held_runs

        try:
            await stop_held_runs()
        except Exception:
            # Never the reason the process does not stop: a run left `running` is reclaimed at the next start.
            logger.exception(
                "stopping: the runs this process holds could not all be ended; shutting down regardless. A run left "
                "running is closed as failed by the next run to start once its heartbeat is RUN_STALE_AFTER_SECONDS "
                "old. The traceback below names the cause; check database connectivity first "
                "(docs/troubleshooting.md §1 step 7)"
            )
        await super().shutdown(sockets=sockets)


def run_uvicorn(target: str, listener: socket.socket | None = None, **options) -> None:
    """`uvicorn.run` for one worker and no reload, which is how this process serves, with the
    server above in place of uvicorn's own. On `listener`, where there is one, and otherwise on a
    socket uvicorn binds to the host and port in `options`."""
    server = Server(uvicorn.Config(target, **options))
    with contextlib.suppress(KeyboardInterrupt):
        server.run(sockets=[listener] if listener else None)
    if not server.started:
        sys.exit(STARTUP_FAILURE)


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


def main(listener: socket.socket | None = None) -> int:
    """`listener` is the socket LoonInspect.app already listens on (macos/launcher/loon_backend.py); the
    container has none."""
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

    run_uvicorn(
        "app.main:app",
        listener=listener,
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
