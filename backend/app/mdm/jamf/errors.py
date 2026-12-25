"""Safe diagnostics for failures at the Jamf response boundary."""

import httpx

from app.core.diagnostics import RefusedValue, database_error_message, refused_value
from app.mdm.jamf.contract import IDENTIFIER_WIDTH, fit


class JamfResponseError(httpx.HTTPError):
    """Jamf answered successfully, but the body is not the requested resource."""


class JamfSignInError(httpx.HTTPError):
    """Sign-in failed; optional resource reads must not swallow this failure. `network` is the failure underneath
    when Jamf never answered, which the message leaves out."""

    def __init__(self, message: str, *, network: httpx.RequestError | None = None) -> None:
        super().__init__(message)
        self.network = network


def json_object(response: httpx.Response, operation: str) -> dict:
    try:
        body = response.json()
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise JamfResponseError(
            f"Jamf Pro returned an invalid {operation} response. Check the connection's base URL and run Test connection."
        )
    return body


def fetch_error(exc: BaseException) -> str:
    """A failed webhook must have a useful message even when a socket error has none."""
    if safe := database_error_message(exc):
        return safe
    if str(exc).strip():
        return str(exc)
    if isinstance(exc, httpx.TimeoutException):
        return "Timed out reading computer inventory from Jamf Pro. Check that Jamf Pro is reachable from this container."
    if isinstance(exc, httpx.HTTPError):
        return "Reading computer inventory from Jamf Pro failed. Check the connection's base URL and network access."
    return f"Computer inventory could not be recorded ({type(exc).__name__}). Check this run's container log."


# What each read of computers is called in the sentence a refusal of it gets (`refused_read_error`).
THIS_COMPUTER = "this computer"  # Update this device, on that computer's page
COMPUTER_INVENTORY = "computer inventory"  # a sweep's pages
WEBHOOK_COMPUTER = "the computer a webhook named"


def refused_read_error(exc: BaseException, *, read: str) -> str | None:
    """What a read of computers says when Jamf Pro refused it, whichever run asked (#1267, #1378); None when `exc` is
    not Jamf's 401 or 403.

    The read, the status, why, and what to check. A 403 is an API Role without Read Computers, the one privilege every
    read of computers needs (app.mdm.jamf.privileges). A 401 is Jamf's second: `JamfClient._get` signs in again after
    the first and asks once more, so Jamf accepted both sign-ins; a refused sign-in is `JamfSignInError`. The status is
    Jamf's own: httpx's text and the address never reach the sentence, on the run or on the `run.failed` event built
    from it.
    """
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    status = exc.response.status_code
    if status == 401:
        return (
            f"Jamf Pro refused to read {read} (401), although it accepted the sign-in. Check that no proxy in front "
            "of Jamf Pro drops the Authorization header, and that the connection's API client is still enabled."
        )
    if status == 403:
        return (
            f"Jamf Pro refused to read {read} (403): the connection's API Role needs Read Computers. In Jamf Pro, "
            "open Settings → System → API roles and clients, add it to the role, then try again."
        )
    return None


def inventory_read_error(exc: BaseException) -> str | None:
    """What a sweep says when Jamf Pro refused its read of computer inventory (#1378), or None for any other failure.

    Every other read of a sweep answers its own refusal: the aperture's two, the group and extension attribute
    censuses, the department and building catalogs, and a computer the pages did not name. So a 401 or a 403 that ends
    a sweep answered an inventory page. Pages asked for together can be refused together, and arrive as one group.
    """
    refused = exc.exceptions if isinstance(exc, BaseExceptionGroup) else (exc,)
    said = {refused_read_error(one, read=COMPUTER_INVENTORY) for one in refused}
    return said.pop() if len(said) == 1 else None


def refused_read_sentences(exc: BaseException) -> tuple[str, ...]:
    """Every sentence a run on the connection gives the refusal in `exc`, or () when Jamf Pro refused no read of computers.

    It lasts until a person changes the API Role, the API client or the proxy, so `finish` gives it one alarm a day, and
    finds the day's earlier alarm by its text. Each run names its own read, so all of them are listed (#1378).
    """
    refused = exc.exceptions if isinstance(exc, BaseExceptionGroup) else (exc,)
    reads = (THIS_COMPUTER, COMPUTER_INVENTORY, WEBHOOK_COMPUTER)
    said = {tuple(refused_read_error(one, read=read) or "" for read in reads) for one in refused}
    one_refusal = said.pop() if len(said) == 1 else ()
    return one_refusal if all(one_refusal) else ()


def computer_read_error(exc: BaseException) -> str | None:
    """Why Jamf's answer to a read of one computer was no use, for **Update this device** (#1267); None when the
    failure was not Jamf's.

    What failed, why, and what to check, in the operator's words. The status is Jamf's own; httpx's text, an
    address or a body never reaches the sentence, so neither does a credential. The aperture's reads swallow
    their own refusals, so a status here answered the computer itself, and a refused sign-in is `JamfSignInError`.
    A network failure reads the same whether it met the sign-in or the read after it.
    """
    exc = network_failure(exc) or exc
    if isinstance(exc, JamfSignInError | JamfResponseError):
        return str(exc)  # written here and in client.py: fixed words, and a status
    if isinstance(exc, httpx.InvalidURL):
        return (
            "LoonInspect could not use the address it was given for Jamf Pro. Check the connection's base URL, and the "
            "HTTPS_PROXY setting if there is one: a special character in its password has to be percent-encoded."
        )
    if isinstance(exc, httpx.HTTPStatusError):
        if refusal := refused_read_error(exc, read=THIS_COMPUTER):
            return refusal
        status = exc.response.status_code
        if status == 404:
            return "This computer was not found in Jamf. The saved inventory has been kept."
        if status == 429:
            return "Jamf Pro is limiting this connection's requests (429). Wait a few minutes, then try again."
        if status >= 500:
            return (
                f"Jamf Pro could not answer the read of this computer ({status}). Check that Jamf Pro is working, then try again."
            )
        return (
            f"Jamf Pro answered the read of this computer with an unexpected status ({status}). Check the connection's base URL "
            "and run Test connection."
        )
    if isinstance(exc, httpx.TimeoutException):
        return "Jamf Pro took too long to answer. Check that Jamf Pro is working, then try again."
    if isinstance(exc, httpx.HTTPError):
        return (
            "LoonInspect could not reach Jamf Pro. Run Test connection, which shows the network's own error, and check the "
            "connection's base URL."
        )
    return None


def network_failure(exc: BaseException) -> httpx.RequestError | None:
    """The failure to reach Jamf, on the sign-in or on a read, or None."""
    if isinstance(exc, JamfSignInError):
        return exc.network
    return exc if isinstance(exc, httpx.RequestError) else None


def network_cause(exc: BaseException) -> str | None:
    """What the container log says of a failure to reach Jamf: its class, and the network's own words only when no
    connection was made. Once Jamf or a proxy has answered, the text can quote the answer, a token included."""
    failure = network_failure(exc)
    if failure is None:
        return None
    name = type(failure).__name__
    return f"{name}: {failure}" if isinstance(failure, httpx.ConnectError | httpx.ConnectTimeout) else name


# What each column a Jamf computer record is written to holds, in the words of that computer's
# record in Jamf Pro, and, per table, where on the record to look. Only the columns a Jamf value
# lands in: a refused value in any other column is not one Jamf sent, and reads as "a value".
_VALUE_WORDS: dict[str, dict[str, str]] = {
    "devices": {
        "external_id": "the computer ID",
        "serial_number": "the serial number",
        "hostname": "the computer name",
        "os_version": "the macOS version",
        "os_build": "the macOS build",
        "model_identifier": "the model identifier",
        "cpu_arch": "the processor architecture",
        "site": "the site",
        "building_id": "the building",
        "department_id": "the department",
    },
    "installed_apps": {
        "name": "an application's name",
        "bundle_id": "an application's bundle ID",
        "version": "an application's version",
    },
    "device_extension_attributes": {
        "definition_id": "an extension attribute's ID",
        "name": "an extension attribute's name",
        "values": "an extension attribute's value",
    },
    "observation_spans": {
        "subject_id": "the computer ID",
        "label": "the computer name",
        "udid": "the UDID",
        "serial_number": "the serial number",
        "management_id": "the management ID",
    },
    "observation_entries": {
        "label": "a configuration profile, group or extension attribute name",
        "body": "an entry in one of its inventory lists",
    },
    "observation_sections": {"body": "a value in one of its inventory sections"},
}
_VALUE_WORDS["app_catalog"] = _VALUE_WORDS["installed_apps"]

_WHERE: dict[str, str] = {
    "devices": "its General, Hardware, Operating System and User and Location inventory",
    "installed_apps": "its Applications inventory",
    "app_catalog": "its Applications inventory",
    "device_extension_attributes": "its Extension Attributes",
    "observation_spans": "its General and Hardware inventory",
    "observation_entries": (
        "its Applications, Certificates, Local User Accounts, Configuration Profiles, Groups and Extension Attributes"
    ),
    "observation_sections": "its General, Hardware, Operating System, Security and Purchasing inventory",
}


def _refused_words(refused: RefusedValue) -> tuple[str, str]:
    """(what the value is, where on the computer's record in Jamf Pro to look) for a refused value.

    The columns the statement bound a value of the refused kind to, when it says (`refused_value`).
    Otherwise every column the refusal could be about: a 22001 names its column's width, so only
    the columns of that width; a NUL in text (22021) only the text columns; a `\\u0000` in JSON
    (22P05) only the JSON ones. More than one are all named.
    """
    words = _VALUE_WORDS.get(refused.table or "", {})
    candidates = [said for column, said in words.items() if column in refused.columns]
    if not candidates:
        candidates = [said for column, said in words.items() if _could_be(refused, column)]
    what = " or ".join(candidates) if len(candidates) < 3 else f"{', '.join(candidates[:-1])} or {candidates[-1]}"
    return what or "a value", _WHERE.get(refused.table or "", "its inventory for an unusually long or garbled value")


def _could_be(refused: RefusedValue, column: str) -> bool:
    """Whether `column` of the refused statement's table is of the kind the refusal names."""
    from sqlalchemy import String
    from sqlalchemy.dialects.postgresql import JSONB

    from app.models.schema import Base

    table = Base.metadata.tables.get(refused.table or "")
    kind = table.c[column].type if table is not None and column in table.c else None
    if refused.sqlstate == "22001":
        return isinstance(kind, String) and (refused.width is None or kind.length == refused.width)
    if refused.sqlstate == "22021":
        return isinstance(kind, String)
    if refused.sqlstate == "22P05":
        return isinstance(kind, JSONB)
    return True


def refused_value_error(exc: BaseException, *, jamf_id: object, serial: object = None) -> str | None:
    """The run-log words for one Mac whose value the database would not store, or None.

    What failed (this Mac was not recorded), why (which of its values, as far as the refusal
    says, is too long or holds a character no column takes), and what to check (that value on the
    computer's record in Jamf Pro) — instead of "check database health", which is fine. The value
    is never shown: it is what was refused, and it came from a Mac. The ingest path bounds the
    values it knows (`contract.fit`), so this is what is left: an id, or a column it does not.
    """
    refused = refused_value(exc)
    if refused is None:
        return None
    what, where = _refused_words(refused)
    mac = f"Jamf computer ID {_shown(jamf_id)}" if jamf_id is not None else "A Jamf computer record with no ID"
    mac += f" (serial {_shown(serial)})" if serial else ""
    if refused.sqlstate == "22001":
        width = f"the {refused.width} characters " if refused.width else ""
        why = f"is longer than {width}LoonInspect stores"
    else:
        why = "holds a character LoonInspect cannot store (a NUL or a broken Unicode character)"
    report = f" and the error code ({refused.identity})" if refused.identity else ""
    return (
        f"{mac} was not recorded: {what} it reports {why}, so nothing from this read of it was saved. "
        f"In Jamf Pro, open that computer and check {where}; if nothing there looks unusual, report "
        f"this run's ID{report}."
    )


def _shown(value: object) -> str:
    # An id or a serial in a sentence about a value that would not store: fitted, so the
    # sentence itself always does.
    return fit(str(value), IDENTIFIER_WIDTH)
