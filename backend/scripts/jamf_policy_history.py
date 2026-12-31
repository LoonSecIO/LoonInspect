"""Local Jamf policy history diagnostic for one computer (#996).

From backend run python -m scripts.jamf_policy_history COMPUTER_ID POLICY_ID [--details-stdin].
For Details, pipe a first line of COMPUTER_ID POLICY_ID TIME_UTC followed by the complete
text of that execution's Details. See docs/troubleshooting.md §61.
"""

import asyncio
import json
import os
import re
import sys

import httpx

from app.core.egress import validate_mdm_base_url
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.errors import JamfResponseError, JamfSignInError, refused_read_error
from app.mdm.transport import MdmAddressRefused
from scripts.jamf_policy_rows import (
    INVALID_DETAILS,
    INVALID_INPUT,
    MALFORMED,
    MAX_DETAILS,
    MAX_HISTORY,
    parse_details,
    parse_history,
    positive_id,
    problem,
    validate_media_type,
)

UNAVAILABLE = "Check JAMF_URL, the computer ID and Jamf Pro availability, then retry in a few minutes."


async def _read(response: httpx.Response) -> bytes:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError
    length = response.headers.get("content-length", "0")
    if not re.fullmatch(r"[0-9]+", length) or int(length) > MAX_HISTORY:
        raise ValueError
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > MAX_HISTORY:
            raise ValueError
        data.extend(chunk)
    return bytes(data)


async def policy_history(client: JamfClient, computer_id: int | str, policy_id: int | str, *, details: str | None = None) -> dict:
    """Read only PolicyLogs, borrowing the client's guarded pool, sign-in and token invalidation."""
    try:
        computer, policy = positive_id(computer_id), positive_id(policy_id)
        base = validate_mdm_base_url(client._base_url)
        if not re.fullmatch(r"https://[^/?#@\\\s]+", base, re.IGNORECASE):
            raise ValueError
    except ValueError:
        return problem("invalid_input", INVALID_INPUT)

    try:
        parse_details(details, computer, policy)
    except (ValueError, OverflowError):
        return problem("invalid_details", INVALID_DETAILS)

    url = f"{base}/JSSResource/computerhistory/id/{computer}/subset/PolicyLogs"
    try:
        async with asyncio.timeout(60), client.http() as http:
            # JamfClient._get buffers the response. Stream here to enforce a hard byte limit.
            for attempt in range(2):
                token = await client._authenticate(http)
                headers = {
                    "Authorization": f"Bearer {token}",
                    "User-Agent": client._user_agent("policy history"),
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                }
                async with http.stream("GET", url, headers=headers, follow_redirects=False) as response:
                    if response.status_code == 401:
                        client._forget(token)
                        if attempt == 0:
                            continue
                    response.raise_for_status()
                    if response.status_code != 200:
                        return problem("unavailable", UNAVAILABLE)
                    media_type = response.headers.get("content-type", "")
                    validate_media_type(media_type)
                    return parse_history(await _read(response), media_type, computer, policy, details=details)
    except JamfSignInError as exc:
        # Only fresh sign-in failures chain a response via "raise ... from None".
        # A cooldown exception can inherit an unrelated exception from the caller.
        cause = exc.__context__ if exc.__suppress_context__ else None
        if isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code in (400, 401, 403):
            return problem("denied", "Jamf Pro refused sign-in. Check the API client and environment settings.")
        if isinstance(cause, JamfResponseError):
            return problem("malformed", "Jamf Pro returned an invalid sign-in response. Check JAMF_URL and the proxy.")
        # During cooldown the client may have no underlying response to classify.
        return problem("unavailable", "Sign-in unavailable. Check JAMF_URL and retry in a few minutes.")
    except MdmAddressRefused:
        return problem("unavailable", "The Jamf Pro address was blocked. Check JAMF_URL and DNS.")
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, OSError) as exc:
        if refusal := refused_read_error(exc, read="policy history"):
            return problem("denied", refusal)
        return problem("unavailable", UNAVAILABLE)
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        return problem("malformed", MALFORMED)


def _command(argv: list[str]) -> dict:
    settings = [os.environ.get(key) for key in ("JAMF_URL", "JAMF_CLIENT_ID", "JAMF_CLIENT_SECRET")]
    if not all(settings) or (len(argv) != 2 and argv[2:] != ["--details-stdin"]):
        return problem(
            "invalid_input",
            "Supply COMPUTER_ID POLICY_ID [--details-stdin] and set JAMF_URL, JAMF_CLIENT_ID and JAMF_CLIENT_SECRET.",
        )
    details = None
    if len(argv) == 3:
        try:
            details = sys.stdin.read(MAX_DETAILS + 1)
            details.encode("utf-8")  # Reject invalid bytes preserved by stdin's surrogateescape handler.
        except UnicodeError:
            return problem("invalid_details", "Could not decode Details. Save the input as UTF-8 text and pipe it again.")
    return asyncio.run(policy_history(JamfClient(*settings), *argv[:2], details=details))


def main(argv: list[str]) -> int:
    try:
        report = _command(argv)
    except Exception:
        # Never let a library error or argument value reach the terminal.
        report = problem("unavailable", UNAVAILABLE)
    print(json.dumps(report))
    return 0 if report["state"] in ("ok", "empty") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
