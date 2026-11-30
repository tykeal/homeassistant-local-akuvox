# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Tests for Action URL detection and load-time reconciliation."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError
from pylocal_akuvox import AkuvoxUnsupportedError, Capability, DeviceConfig
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.local_akuvox.action_url_sync import (
    async_detect_optional_action_url_keys,
    async_reconcile_action_urls,
    supported_optional_action_url_keys,
)
from custom_components.local_akuvox.const import (
    ACTIONURL_ENABLE_KEY,
    ACTIONURL_KEYS,
    ACTIONURL_METHOD_KEY,
    CONF_WEBHOOK_CUSTOM_URL,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_URL_MODE,
    DOMAIN,
)
from custom_components.local_akuvox.sanitize import mask_webhook_id
from custom_components.local_akuvox.webhook import build_action_urls
from custom_components.local_akuvox.webhook_url import webhook_url_settings
from tests.conftest import (
    MOCK_INTERNAL_WEBHOOK_BASE,
    MOCK_WEBHOOK_BASE,
    MOCK_WEBHOOK_ID,
)

_MAKE_CALL_KEY = "Config.Features.ACTIONURL.MakeCall"
_HANG_UP_KEY = "Config.Features.ACTIONURL.HangUp"
_RELAY_A_KEY = ACTIONURL_KEYS["RelayATriggered"]
_VALID_CODE_KEY = ACTIONURL_KEYS["ValidCodeEntered"]

# ── Optional key detection ───────────────────────────────────


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (
            DeviceConfig(data={_MAKE_CALL_KEY: "", _HANG_UP_KEY: "x"}),
            frozenset({"MakeCall", "HangUp"}),
        ),
        ({_HANG_UP_KEY: ""}, frozenset({"HangUp"})),
        (DeviceConfig(data={"Config.Other": "1"}), frozenset()),
        ({}, frozenset()),
        (None, frozenset()),
        (42, frozenset()),
        (f"{_MAKE_CALL_KEY}{_HANG_UP_KEY}", frozenset()),
    ],
)
def test_supported_optional_action_url_keys(
    config: object,
    expected: frozenset[str],
) -> None:
    """Test supported optional keys are detected by key presence."""
    assert supported_optional_action_url_keys(config) == expected


async def test_detect_optional_keys_success() -> None:
    """Test detection reads the device config."""
    device = MagicMock()
    device.get_device_config = AsyncMock(
        return_value=DeviceConfig(data={_MAKE_CALL_KEY: ""}),
    )

    assert await async_detect_optional_action_url_keys(device) == frozenset(
        {"MakeCall"}
    )


async def test_detect_optional_keys_not_callable() -> None:
    """Test detection falls back when get_device_config is missing."""
    device = MagicMock(spec=[])

    assert await async_detect_optional_action_url_keys(device) == frozenset()


@pytest.mark.parametrize(
    "error",
    [
        AkuvoxUnsupportedError(
            "nope",
            capability=Capability.DEVICE_CONFIG_GET,
            reason="capability_missing",
        ),
        RuntimeError("boom"),
    ],
)
async def test_detect_optional_keys_read_failure(error: Exception) -> None:
    """Test detection falls back to no optional keys on read errors."""
    device = MagicMock()
    device.get_device_config = AsyncMock(side_effect=error)

    assert await async_detect_optional_action_url_keys(device) == frozenset()


# ── Setup-time reconciliation ────────────────────────────────


def _expected(
    hass: HomeAssistant,
    *,
    call_keys: frozenset[str] = frozenset({"MakeCall", "HangUp"}),
    settings: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Return the expected enable payload for the given settings."""
    payload, _ = build_action_urls(
        hass,
        MOCK_WEBHOOK_ID,
        warn_http=False,
        optional_keys=call_keys,
        url_settings=webhook_url_settings(settings or {}),
    )
    return payload


def _matching_config(hass: HomeAssistant, **kwargs: Any) -> dict[str, str]:
    """Return a device config whose managed keys already match."""
    return dict(_expected(hass, **kwargs))


def _reconcile_entry(
    hass: HomeAssistant,
    *,
    data: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    """Return a config entry added to hass for reconciliation tests."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_WEBHOOK_ID: MOCK_WEBHOOK_ID, **(data or {})},
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


def _reconcile_device(config: Any) -> MagicMock:
    """Return a mocked device with the given device config."""
    device = MagicMock()
    device.get_device_config = AsyncMock(return_value=config)
    device.set_device_config = AsyncMock(return_value=None)
    return device


async def _reconcile(
    hass: HomeAssistant,
    device: Any,
    entry: MockConfigEntry | None = None,
) -> MockConfigEntry:
    """Run reconciliation for an entry (a default one if omitted)."""
    entry = entry or _reconcile_entry(hass)
    await async_reconcile_action_urls(hass, entry, device, MOCK_WEBHOOK_ID)
    return entry


async def test_reconcile_writes_only_differing_keys(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test base and call keys are written only when they differ."""
    config = _matching_config(hass)
    config[_RELAY_A_KEY] = "http://old.example/api/webhook/x"
    config[_MAKE_CALL_KEY] = ""
    config[ACTIONURL_ENABLE_KEY] = "0"
    config[ACTIONURL_METHOD_KEY] = "1"
    expected = _expected(hass)
    device = _reconcile_device(DeviceConfig(data=config))
    caplog.set_level(logging.DEBUG)

    await _reconcile(hass, device)

    device.get_device_config.assert_awaited_once()
    device.set_device_config.assert_awaited_once_with(
        {
            _RELAY_A_KEY: expected[_RELAY_A_KEY],
            _MAKE_CALL_KEY: expected[_MAKE_CALL_KEY],
        },
    )
    assert "Webhook URL uses HTTP" not in caplog.text
    assert MOCK_WEBHOOK_ID not in caplog.text
    assert MOCK_WEBHOOK_BASE not in caplog.text
    assert "Updated 2 action URL(s)" in caplog.text
    assert mask_webhook_id(MOCK_WEBHOOK_ID) in caplog.text


async def test_reconcile_writes_base_keys_without_call_keys(
    hass: HomeAssistant,
) -> None:
    """Test stale base keys are written when no call keys are exposed."""
    config = _matching_config(hass, call_keys=frozenset())
    config[_VALID_CODE_KEY] = "http://old.example/api/webhook/x"
    device = _reconcile_device(config)

    await _reconcile(hass, device)

    device.set_device_config.assert_awaited_once_with(
        {_VALID_CODE_KEY: _expected(hass, call_keys=frozenset())[_VALID_CODE_KEY]},
    )


async def test_reconcile_skips_when_values_match(
    hass: HomeAssistant,
) -> None:
    """Test reconciliation does not write when all managed keys match."""
    device = _reconcile_device(_matching_config(hass))

    await _reconcile(hass, device)

    device.set_device_config.assert_not_awaited()


async def test_reconcile_skips_absent_keys(
    hass: HomeAssistant,
) -> None:
    """Test keys missing from the device config are never created."""
    device = _reconcile_device(
        DeviceConfig(data={"Config.Other": "1", _RELAY_A_KEY: ""}),
    )

    await _reconcile(hass, device)

    device.set_device_config.assert_awaited_once_with(
        {_RELAY_A_KEY: _expected(hass)[_RELAY_A_KEY]},
    )


@pytest.mark.parametrize(
    ("data", "options", "prefix"),
    [
        (
            {CONF_WEBHOOK_URL_MODE: "auto"},
            {CONF_WEBHOOK_URL_MODE: "internal"},
            MOCK_INTERNAL_WEBHOOK_BASE,
        ),
        (
            {},
            {
                CONF_WEBHOOK_URL_MODE: "custom",
                CONF_WEBHOOK_CUSTOM_URL: "http://10.0.0.5:8123",
            },
            "http://10.0.0.5:8123/api/webhook",
        ),
    ],
)
async def test_reconcile_uses_selected_mode(
    hass: HomeAssistant,
    data: dict[str, Any],
    options: dict[str, Any],
    prefix: str,
) -> None:
    """Test expected URLs follow the entry's mode (options override data)."""
    device = _reconcile_device(_matching_config(hass))
    entry = _reconcile_entry(hass, data=data, options=options)

    await _reconcile(hass, device, entry)

    device.set_device_config.assert_awaited_once()
    written = device.set_device_config.await_args.args[0]
    assert set(written) == set(_expected(hass)) - {
        ACTIONURL_ENABLE_KEY,
        ACTIONURL_METHOD_KEY,
    }
    assert all(
        url.startswith(f"{prefix}/{MOCK_WEBHOOK_ID}?") for url in written.values()
    )


async def test_reconcile_skips_without_get_device_config(
    hass: HomeAssistant,
) -> None:
    """Test reconciliation returns when the device cannot read config."""
    device = MagicMock(spec=["set_device_config"])
    device.set_device_config = AsyncMock()

    await _reconcile(hass, device)

    device.set_device_config.assert_not_awaited()


async def test_reconcile_url_unavailable_warns_once(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test a missing Home Assistant URL logs one warning and writes nothing."""
    device = _reconcile_device(DeviceConfig(data={_RELAY_A_KEY: ""}))

    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        side_effect=NoURLAvailableError,
    ):
        await _reconcile(hass, device)

    device.set_device_config.assert_not_awaited()
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert warnings[0].exc_info is None
    assert "NoURLAvailableError" in caplog.text
    assert MOCK_WEBHOOK_ID not in caplog.text


@pytest.mark.parametrize("fail_on", ["read", "write"])
async def test_reconcile_reports_unsupported(
    hass: HomeAssistant,
    fail_on: str,
) -> None:
    """Test unsupported errors are reported without the device message."""
    err = AkuvoxUnsupportedError(
        f"rejected http://ha.local/api/webhook/{MOCK_WEBHOOK_ID}",
        capability=Capability.DEVICE_CONFIG_SET,
        device_class="E21V",
        reason="capability_missing",
    )
    device = _reconcile_device(DeviceConfig(data={_MAKE_CALL_KEY: ""}))
    if fail_on == "read":
        device.get_device_config.side_effect = err
    else:
        device.set_device_config.side_effect = err

    with patch(
        "custom_components.local_akuvox.action_url_sync.async_report_unsupported_capability",
        new_callable=AsyncMock,
    ) as mock_report:
        entry = await _reconcile(hass, device)

    mock_report.assert_awaited_once()
    report_args = mock_report.await_args
    assert report_args is not None
    assert report_args.args[1] is entry
    assert report_args.kwargs["context"] == "webhook action URL reconciliation"
    reported = report_args.args[2]
    assert isinstance(reported, AkuvoxUnsupportedError)
    assert MOCK_WEBHOOK_ID not in str(reported)
    assert reported.capability is Capability.DEVICE_CONFIG_SET
    assert reported.device_class == "E21V"
    assert reported.reason == "capability_missing"


@pytest.mark.parametrize("fail_on", ["read", "url", "write"])
async def test_reconcile_swallows_errors(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    fail_on: str,
) -> None:
    """Test unexpected reconciliation errors are logged, not raised."""
    device = _reconcile_device(DeviceConfig(data={_MAKE_CALL_KEY: ""}))
    if fail_on == "read":
        device.get_device_config.side_effect = RuntimeError("boom")
    elif fail_on == "write":
        device.set_device_config.side_effect = RuntimeError("boom")

    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        side_effect=RuntimeError("no url") if fail_on == "url" else None,
        return_value="http://ha.local/api/webhook/abc",
    ):
        await _reconcile(hass, device)

    assert "Failed to reconcile action URLs" in caplog.text
    assert MOCK_WEBHOOK_ID not in caplog.text
    if fail_on == "read":
        device.set_device_config.assert_not_awaited()


async def test_reconcile_propagates_cancellation(
    hass: HomeAssistant,
) -> None:
    """Test cancellation is not swallowed by reconciliation."""
    device = _reconcile_device(None)
    device.get_device_config.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _reconcile(hass, device)
