"""Keep a model's display name distinct from the exact identifier sent to an endpoint."""

from app.ai.changes_prompt import plain_text

MAX_MODEL_ID_CHARS = 200


def display_model_name(value: object) -> str | None:
    """One plain line for provenance. Trim again after capping so a second rendering has the same checksum."""
    if not isinstance(value, str):
        return None
    return plain_text(value)[:MAX_MODEL_ID_CHARS].rstrip() or None


def valid_ollama_name(value: object) -> bool:
    """Skip a name that would change on display. Sending its cleaned form could select a different model."""
    return isinstance(value, str) and 0 < len(value) <= MAX_MODEL_ID_CHARS and plain_text(value) == value
