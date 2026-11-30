# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Tests for webhook URL selection helpers."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError

from custom_components.local_akuvox.const import (
    CONF_WEBHOOK_CUSTOM_URL,
    CONF_WEBHOOK_URL_MODE,
)
from custom_components.local_akuvox.webhook_url import (
    DEFAULT_WEBHOOK_URL_SETTINGS,
    InvalidWebhookUrlError,
    WebhookUrlSettings,
    check_webhook_url_available,
    generate_webhook_url,
    normalize_custom_url,
    validate_webhook_url_input,
    webhook_url_schema,
    webhook_url_settings,
)
from tests.conftest import MOCK_WEBHOOK_ID

_GENERATE = "custom_components.local_akuvox.webhook_url.async_generate_url"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://192.168.1.10:8123/", "http://192.168.1.10:8123"),
        ("  http://192.168.1.10:8123  ", "http://192.168.1.10:8123"),
        ("HTTPS://HA.Example.com/ha/", "https://ha.example.com/ha"),
        ("https://ha.example.com/Proxy/HA//", "https://ha.example.com/Proxy/HA"),
        ("http://[FD00::1]:8123", "http://[fd00::1]:8123"),
        ("http://ha.local:", "http://ha.local"),
        ("http://ha.local", "http://ha.local"),
    ],
)
def test_normalize_custom_url_valid(value: str, expected: str) -> None:
    """Test valid custom URLs are normalized."""
    assert normalize_custom_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "ftp://h",
        "h:8123",
        "http://",
        "http://:8123",
        "http://h:99999",
        "http://h:0",
        "http://h:abc",
        "http://u:p@h",
        "http://@ha.local",
        "http://h/?a=1",
        "http://h/?",
        "http://h#x",
        "http://h/#",
        "http://h/a b",
        "http://[fd00::1",
        "http://[notip]:80",
        None,
        8123,
    ],
)
def test_normalize_custom_url_invalid(value: Any) -> None:
    """Test invalid custom URLs raise without echoing the value."""
    with pytest.raises(InvalidWebhookUrlError) as exc_info:
        normalize_custom_url(value)
    if isinstance(value, str) and value.strip():
        assert value.strip() not in str(exc_info.value)


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, DEFAULT_WEBHOOK_URL_SETTINGS),
        ({CONF_WEBHOOK_URL_MODE: "bogus"}, WebhookUrlSettings("auto", None)),
        (
            {CONF_WEBHOOK_URL_MODE: "internal", CONF_WEBHOOK_CUSTOM_URL: "http://x"},
            WebhookUrlSettings("internal", None),
        ),
        ({CONF_WEBHOOK_URL_MODE: "external"}, WebhookUrlSettings("external", None)),
        (
            {CONF_WEBHOOK_URL_MODE: "custom", CONF_WEBHOOK_CUSTOM_URL: " http://x "},
            WebhookUrlSettings("custom", "http://x"),
        ),
        ({CONF_WEBHOOK_URL_MODE: "custom"}, WebhookUrlSettings("custom", "")),
    ],
)
def test_webhook_url_settings(
    config: dict[str, Any],
    expected: WebhookUrlSettings,
) -> None:
    """Test effective settings treat unknown modes as auto."""
    assert webhook_url_settings(config) == expected


@pytest.mark.parametrize(
    ("mode", "kwargs"),
    [
        ("auto", {"allow_external": True, "allow_internal": True}),
        (
            "internal",
            {"allow_internal": True, "allow_external": False, "allow_ip": True},
        ),
        (
            "external",
            {"allow_internal": False, "allow_external": True, "allow_ip": True},
        ),
    ],
)
def test_generate_webhook_url_modes(
    hass: HomeAssistant,
    mode: str,
    kwargs: dict[str, bool],
) -> None:
    """Test each Home Assistant URL mode requests the right URL type."""
    with patch(_GENERATE, return_value="http://x/api/webhook/id") as mock_gen:
        url = generate_webhook_url(
            hass,
            MOCK_WEBHOOK_ID,
            WebhookUrlSettings(mode, None),
        )

    assert url == "http://x/api/webhook/id"
    mock_gen.assert_called_once_with(hass, MOCK_WEBHOOK_ID, **kwargs)


def test_generate_webhook_url_custom(hass: HomeAssistant) -> None:
    """Test custom mode appends the webhook path to the normalized base."""
    with patch(_GENERATE) as mock_gen:
        url = generate_webhook_url(
            hass,
            MOCK_WEBHOOK_ID,
            WebhookUrlSettings("custom", "HTTP://10.0.0.5:8123/ha/"),
        )

    assert url == f"http://10.0.0.5:8123/ha/api/webhook/{MOCK_WEBHOOK_ID}"
    mock_gen.assert_not_called()


def test_generate_webhook_url_propagates_no_url(hass: HomeAssistant) -> None:
    """Test a missing Home Assistant URL propagates."""
    with (
        patch(_GENERATE, side_effect=NoURLAvailableError),
        pytest.raises(NoURLAvailableError),
    ):
        generate_webhook_url(
            hass,
            MOCK_WEBHOOK_ID,
            WebhookUrlSettings("internal", None),
        )


@pytest.mark.parametrize(
    ("user_input", "error", "expected_mode", "expected_custom"),
    [
        ({}, None, "auto", ""),
        ({CONF_WEBHOOK_URL_MODE: "bogus"}, None, "auto", ""),
        (
            {CONF_WEBHOOK_URL_MODE: "internal", CONF_WEBHOOK_CUSTOM_URL: " junk "},
            None,
            "internal",
            "junk",
        ),
        (
            {
                CONF_WEBHOOK_URL_MODE: "custom",
                CONF_WEBHOOK_CUSTOM_URL: "HTTP://10.0.0.5:8123/",
            },
            None,
            "custom",
            "http://10.0.0.5:8123",
        ),
        (
            {CONF_WEBHOOK_URL_MODE: "custom", CONF_WEBHOOK_CUSTOM_URL: "ftp://x "},
            "invalid_webhook_url",
            "custom",
            "ftp://x",
        ),
        ({CONF_WEBHOOK_URL_MODE: "custom"}, "invalid_webhook_url", "custom", ""),
    ],
)
def test_validate_webhook_url_input(
    user_input: dict[str, Any],
    error: str | None,
    expected_mode: str,
    expected_custom: str,
) -> None:
    """Test submitted fields are normalized in place."""
    assert validate_webhook_url_input(user_input) == error
    assert user_input[CONF_WEBHOOK_URL_MODE] == expected_mode
    assert user_input[CONF_WEBHOOK_CUSTOM_URL] == expected_custom


def test_check_webhook_url_available(hass: HomeAssistant) -> None:
    """Test URL availability maps failures to form errors."""
    assert (
        check_webhook_url_available(hass, MOCK_WEBHOOK_ID, DEFAULT_WEBHOOK_URL_SETTINGS)
        is None
    )
    assert (
        check_webhook_url_available(
            hass,
            MOCK_WEBHOOK_ID,
            WebhookUrlSettings("custom", "ftp://x"),
        )
        == "invalid_webhook_url"
    )
    with patch(_GENERATE, side_effect=NoURLAvailableError):
        assert (
            check_webhook_url_available(
                hass,
                MOCK_WEBHOOK_ID,
                WebhookUrlSettings("external", None),
            )
            == "webhook_url_unavailable"
        )


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ({}, {CONF_WEBHOOK_URL_MODE: "auto", CONF_WEBHOOK_CUSTOM_URL: ""}),
        (
            {CONF_WEBHOOK_URL_MODE: "bogus", CONF_WEBHOOK_CUSTOM_URL: "http://x"},
            {CONF_WEBHOOK_URL_MODE: "auto", CONF_WEBHOOK_CUSTOM_URL: "http://x"},
        ),
        (
            {CONF_WEBHOOK_URL_MODE: "custom", CONF_WEBHOOK_CUSTOM_URL: "http://y"},
            {CONF_WEBHOOK_URL_MODE: "custom", CONF_WEBHOOK_CUSTOM_URL: "http://y"},
        ),
    ],
)
def test_webhook_url_schema_defaults(
    current: dict[str, Any],
    expected: dict[str, str],
) -> None:
    """Test the form fields default to the current (normalized) values."""
    assert vol.Schema(webhook_url_schema(current))({}) == expected
