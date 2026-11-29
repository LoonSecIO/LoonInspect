"""Configuration alone cannot authorize sensitive text inference."""

import pytest

from app.ai.providers import Provider
from app.core.local_inference import sensitive_text_destination


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", list(Provider))
@pytest.mark.parametrize(
    ("base", "model"),
    [
        ("http://[::1]:1976/v1", "system"),
        ("http://localhost/v1", "on-device"),
        ("http://127.0.0.1/v1", "pcc"),
        ("http://host.docker.internal:1976/v1", "system"),
        ("http://10.0.0.2/v1", "local"),
        ("https://model.example/v1", "system"),
    ],
)
async def test_configuration_without_runtime_proof_is_refused(provider, base, model):
    result = await sensitive_text_destination(provider, base, model)
    assert not result.allowed
    assert result.connect_ip is None
    assert result.reason == "on_device_execution_unverified"
