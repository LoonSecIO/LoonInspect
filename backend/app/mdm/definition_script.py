"""Current EA script writes belonging to a successful definition census."""

import re
from collections.abc import Mapping

from app.core.sensitive_text import replace_current_text
from app.mdm.jamf.contract import SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION


def input_and_body(raw):
    options = raw.get("inputType")
    kind = options.get("type") if isinstance(options, Mapping) else options
    if not isinstance(kind, str) or not kind.strip():
        return None, None
    kind = kind.strip().upper()
    if kind != "SCRIPT":
        return (False if kind in {"TEXT", "POPUP", "DIRECTORY_SERVICE_ATTRIBUTE_MAPPING"} else None), None
    body = raw.get("scriptContents")
    if "scriptContents" not in raw and isinstance(options, Mapping):
        body = options.get("scriptContents", options.get("script"))
    return True, body if isinstance(body, str) and not re.search(r"[\ud800-\udfff]", body) else None


async def write_standalone_script(db, connection_id, subject_id, body):
    await replace_current_text(db, connection_id, "script", subject_id, body)


async def write_definition_script(db, connection_id, subject_id, body):
    await replace_current_text(db, connection_id, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, subject_id, body)
