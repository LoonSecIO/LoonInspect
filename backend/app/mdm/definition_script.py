"""Current EA script writes belonging to a successful definition census."""

from collections.abc import Mapping

from app.core.sensitive_text import replace_current_text
from app.mdm.jamf.contract import SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION


def input_and_body(raw):
    options = raw.get("inputType")
    kind = options.get("type") if isinstance(options, Mapping) else options
    if not isinstance(kind, str) or not kind.strip():
        return None, None
    if kind.strip().upper() != "SCRIPT":
        return False, None
    body = raw.get("scriptContents")
    if "scriptContents" not in raw and isinstance(options, Mapping):
        body = options.get("scriptContents", options.get("script"))
    if isinstance(body, str):
        try:
            body.encode("utf-8")
        except UnicodeEncodeError:
            return True, None
        return True, body
    return True, None


async def write_definition_script(db, connection_id, subject_id, body):
    await replace_current_text(db, connection_id, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, subject_id, body)
