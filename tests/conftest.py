"""Fixtures for NEC PBX tests."""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


@pytest.fixture(autouse=True)
def quick_ami_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected FreePBX login is retried after a minute; not in tests."""
    monkeypatch.setattr("aionecpbx.ami.AUTH_RETRY", 0.05)
