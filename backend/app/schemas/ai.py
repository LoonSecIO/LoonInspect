from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.ai.providers import HostReach, Provider, Wire

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]

# An API key's bound. Enforced in the routes (app.api.ai) rather than by a validator,
# for the sentence: the route's refusal says what to check, where pydantic's would only
# count characters. The schema still states it. Neither refusal carries the key: app.main
# answers a refused body without the values it refused.
API_KEY_MAX_LENGTH = 512


ModelName = Annotated[str, Field(min_length=1, max_length=200)]


class OllamaPolicy(BaseModel):
    preferences: list[ModelName] = Field(default_factory=list, max_length=32)
    fallback: ModelName | None = None


class AITestIn(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    # Omitted means the card's default: docker_desktop for a host-local entry,
    # custom otherwise. Reserved values are refused by name (400).
    expected_model: ModelName | None = None
    ollama_policy: OllamaPolicy | None = None
    host_reach: HostReach | None = None
    base_url: str = Field(max_length=512)
    model: str = Field(min_length=1, max_length=200)
    # Request-scoped: never stored, never logged, never echoed back.
    api_key: str | None = Field(default=None, json_schema_extra={"maxLength": API_KEY_MAX_LENGTH})
    prompt: str = Field(min_length=1, max_length=4000)
    reasoning_effort: ReasoningEffort | None = None
    max_tokens: int = Field(default=1024, ge=1, le=4096)


class AIErrorOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    kind: str
    message: str
    status: int | None = None


class AITestOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    wire: Wire
    destination: str
    model: str | None
    # answered | empty | budget_exhausted_thinking | refused | context_window_exceeded | error
    outcome: str
    content: str
    reasoning: str | None
    finish_reason: str | None
    completion_tokens: int | None
    latency_ms: int
    error: AIErrorOut | None = None


class AIModelsIn(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    host_reach: HostReach | None = None
    base_url: str = Field(max_length=512)
    api_key: str | None = Field(default=None, json_schema_extra={"maxLength": API_KEY_MAX_LENGTH})


class OllamaPreviewIn(AIModelsIn):
    model: ModelName
    ollama_policy: OllamaPolicy | None = None


class AIModelOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    label: str | None = None


class AIModelsOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    wire: Wire
    destination: str
    models: list[AIModelOut]
    latency_ms: int
    error: AIErrorOut | None = None


class ProviderEntryOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    wire: Wire
    base_url: str
    model: str
    key: str
    reasoning_effort: str | None
    uses_host_reach: bool
    models: list[str]


class HostReachOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    reach: HostReach
    hostname: str | None
    implemented: bool


class ProvidersOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    entries: list[ProviderEntryOut]
    reaches: list[HostReachOut]
    reasoning_efforts: list[str]


class HostDetectionOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    runtime: str
    host_os: str
    apple_silicon: bool
    alias: str
    alias_resolves: bool
    docker_desktop_on_macos: bool
    evidence: dict[str, str]


class AppleCheckOut(BaseModel):
    """One of the Apple card's three requirements (app.core.apple_requirements). ``code`` names the
    line the card shows; the words are the page's."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: Literal["macos", "chip", "window"]
    state: Literal["pass", "fail", "unverified"]
    code: Literal[
        "macos_ok",
        "macos_too_old",
        "macos_unreadable",
        "macos_not_stated",
        "macos_stated_elsewhere",
        "macos_statement_unreadable",
        "chip_ok",
        "chip_too_old",
        "chip_unreadable",
        "chip_not_stated",
        "chip_stated_elsewhere",
        "chip_statement_unreadable",
        "window_ok",
        "window_not_measured",
        "window_waits",
        "window_too_small",
    ]
    # The macOS version or chip name judged: read from the Mac, or the operator's statement.
    value: str | None = None
    source: Literal["this_mac", "statement"] | None = None
    measured_at: datetime | None = None


class VerifiedWindow(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    base_url: str = Field(min_length=1, max_length=512)
    model: ModelName
    host_reach: HostReach | None = Field(default=None, exclude_if=lambda value: value is None)
    tokens: int = Field(strict=True, gt=0, le=2147483647)


class AIConfigIn(BaseModel):
    """A card's Save. The provider is the path."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    verified_window: VerifiedWindow | None = None
    ollama_policy: OllamaPolicy | None = None
    service_label: str | None = Field(default=None, max_length=64, pattern=r"^$|^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,63}$")
    service_kind: Literal["auto", "openai", "ollama", "compatible"] | None = None
    host_reach: HostReach | None = None
    base_url: str = Field(max_length=512)
    model: str = Field(min_length=1, max_length=200)
    reasoning_effort: ReasoningEffort | None = None
    # Write-only: stored encrypted, never returned. Omitted or null keeps the stored key.
    api_key: str | None = Field(default=None, json_schema_extra={"maxLength": API_KEY_MAX_LENGTH})
    # Removes the stored key. A key sent beside it replaces the stored one instead.
    clear_key: bool = False


class AIConfigOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Provider
    service_label: str | None = None
    service_kind: str | None = None
    service_id: str | None = None
    verified_window: VerifiedWindow | None = None
    ollama_policy: OllamaPolicy | None = None
    host_reach: HostReach | None
    base_url: str
    model: str
    reasoning_effort: str | None
    # Whether a key is stored. The key itself never leaves the server.
    has_key: bool
    updated_at: datetime | None
    updated_by: str | None


class AppleRequirementsOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # Whether an Apple card is saved; without one the checks are about the card's defaults.
    saved: bool
    # The saved Apple card the checks are of, as the saved cards list it, or None when none is
    # saved. Read in the same step as the checks were judged, so a page that takes it as its saved
    # card never shows these checks beside another card than the one they are of.
    card: AIConfigOut | None = None
    met: bool
    # LoonInspect runs on the Mac that runs fm serve, so the version and chip were read, not stated.
    native: bool
    checks: list[AppleCheckOut]
    # Set by Check requirements when the measurement it just tried could not finish: why, in a
    # sentence safe to show. The checks above still say what the saved card holds.
    measurement_error: str | None = None
    # Set by Check requirements when the check counts for nothing because of the card: the saved
    # card was not the one the check named, or it was saved with other settings while its window
    # was being measured. The checks above are of the card as it is saved now.
    card_changed: bool = False


class AppleCardRef(BaseModel):
    """One saved Apple card, by what tells it from the card as it was saved before or after: its
    endpoint and the time of its Save, which moves with every Save."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    base_url: str = Field(max_length=512)
    model: str = Field(max_length=200)
    host_reach: HostReach | None = None
    updated_at: datetime | None = None


class AppleCheckIn(BaseModel):
    """What Check requirements may be told. With no body it measures the card as it is saved."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    # The saved card the check is for, as the page that asks holds it (`AppleRequirementsOut.card`).
    # When this server holds another card, or none, nothing is measured and the answer says so.
    card: AppleCardRef | None = None
    # Measure only when that card has no measurement that counts. A Save sends this with the
    # measurement it starts by itself, so a card measured meanwhile is not measured twice.
    only_unmeasured: bool = False


class AIConfigsOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # apple_fm, openai_compatible, anthropic: the cards' order, and the order a feature
    # falls back through.
    configs: list[AIConfigOut]
