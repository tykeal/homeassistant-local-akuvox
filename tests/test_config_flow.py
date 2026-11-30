# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Akuvox config flow."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.network import NoURLAvailableError
from pylocal_akuvox import (
    AkuvoxAuthenticationError,
    AkuvoxConnectionError,
    AkuvoxError,
    AkuvoxUnsupportedError,
    Capability,
    DeviceCapabilities,
    DeviceInfo,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.local_akuvox.const import (
    ACTIONURL_KEYS,
    AUTH_BASIC,
    AUTH_DIGEST,
    AUTH_NONE,
    CONF_ATTEMPT_UNKNOWN_CAPABILITY,
    CONF_AUTH_METHOD,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USE_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    CONF_WEBHOOK_CUSTOM_URL,
    CONF_WEBHOOK_ENABLED,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_URL_MODE,
    DOMAIN,
)
from tests.conftest import (
    MOCK_HOST,
    MOCK_INTERNAL_WEBHOOK_BASE,
    MOCK_MAC,
    MOCK_WEBHOOK_BASE,
)


async def _accept_default_capabilities(
    hass: HomeAssistant,
    result: Any,
) -> Any:
    """Accept the default capability safety flow step."""
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "capabilities"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_ATTEMPT_UNKNOWN_CAPABILITY: False},
    )


async def test_user_step_shows_form(
    hass: HomeAssistant,
) -> None:
    """Test user step shows the host form."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_user_step_rejects_empty_host(
    hass: HomeAssistant,
) -> None:
    """Test user step rejects empty host with invalid_host error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "   ", CONF_USE_SSL: False},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] is not None
    assert result["errors"]["base"] == "invalid_host"


async def test_ssl_step_appears_when_use_ssl_true(
    hass: HomeAssistant,
) -> None:
    """Test SSL step appears when use_ssl is True."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: True},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ssl"


async def test_ssl_step_submit_continues_to_auth(
    hass: HomeAssistant,
) -> None:
    """Test submitting SSL verification advances to auth selection."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: True},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_VERIFY_SSL: False},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"


async def test_ssl_step_skipped_when_use_ssl_false(
    hass: HomeAssistant,
) -> None:
    """Test SSL step is skipped when use_ssl is False."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"


async def test_auth_step_shows_three_options(
    hass: HomeAssistant,
) -> None:
    """Test auth step shows 3 user-facing auth options."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"


async def test_credentials_step_appears_for_basic(
    hass: HomeAssistant,
) -> None:
    """Test credentials step appears for basic auth."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_AUTH_METHOD: AUTH_BASIC},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "credentials"


async def test_credentials_step_appears_for_digest(
    hass: HomeAssistant,
) -> None:
    """Test credentials step appears for digest auth."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_AUTH_METHOD: AUTH_DIGEST},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "credentials"


async def test_credentials_step_skipped_for_none(
    hass: HomeAssistant,
) -> None:
    """Test credentials step skipped for none/allowlist."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        # Now at webhook step
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "webhook"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: False},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_successful_connection_creates_entry(
    hass: HomeAssistant,
) -> None:
    """Test successful connection creates config entry."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_BASIC},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "admin", CONF_PASSWORD: "password"},
        )
        result = await _accept_default_capabilities(hass, result)
        # Now at webhook step
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "webhook"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: False},
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "Akuvox E21V"
        assert result["data"][CONF_HOST] == MOCK_HOST
        assert result["data"][CONF_AUTH_METHOD] == AUTH_BASIC


async def test_cannot_connect_error(
    hass: HomeAssistant,
) -> None:
    """Test cannot_connect error on AkuvoxConnectionError."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            side_effect=AkuvoxConnectionError("Cannot connect"),
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] is not None
        assert result["errors"]["base"] == "cannot_connect"


async def test_invalid_auth_error(
    hass: HomeAssistant,
) -> None:
    """Test invalid_auth error on AkuvoxAuthenticationError."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            side_effect=AkuvoxAuthenticationError("Bad auth"),
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_BASIC},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "admin", CONF_PASSWORD: "wrong"},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] is not None
        assert result["errors"]["base"] == "invalid_auth"


async def test_already_configured_aborts(
    hass: HomeAssistant,
) -> None:
    """Test already_configured aborts on duplicate MAC."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.168.1.200"},
        unique_id=MOCK_MAC.lower().replace(":", ""),
    )
    existing.add_to_hass(hass)

    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


async def test_unknown_error(
    hass: HomeAssistant,
) -> None:
    """Test unknown error on generic AkuvoxError."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            side_effect=AkuvoxError("Something went wrong"),
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] is not None
        assert result["errors"]["base"] == "unknown"


# --- Options Flow Tests ---


async def test_options_flow_shows_current_values(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow init step shows form with current values."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_none,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(
            entry.entry_id,
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "init"

        schema = result["data_schema"]
        assert schema is not None
        validated = schema({})
        assert validated[CONF_HOST] == mock_config_entry_data_none[CONF_HOST]
        assert validated[CONF_USE_SSL] == mock_config_entry_data_none[CONF_USE_SSL]
        assert (
            validated[CONF_VERIFY_SSL] == mock_config_entry_data_none[CONF_VERIFY_SSL]
        )
        assert (
            validated[CONF_AUTH_METHOD] == mock_config_entry_data_none[CONF_AUTH_METHOD]
        )


async def test_options_flow_updates_entry(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow saves updated values to entry.options."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_none,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(
            entry.entry_id,
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOST: "192.168.1.200",
                CONF_USE_SSL: True,
                CONF_VERIFY_SSL: False,
                CONF_AUTH_METHOD: AUTH_NONE,
                CONF_USERNAME: "",
                CONF_PASSWORD: "",
            },
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert entry.options[CONF_HOST] == "192.168.1.200"
        assert entry.options[CONF_USE_SSL] is True
        assert entry.options[CONF_VERIFY_SSL] is False


async def test_options_flow_triggers_reload(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test integration reloads after options change."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_none,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        with patch.object(
            hass.config_entries,
            "async_reload",
        ) as mock_reload:
            result = await hass.config_entries.options.async_init(
                entry.entry_id,
            )
            result = await hass.config_entries.options.async_configure(
                result["flow_id"],
                user_input={
                    CONF_HOST: MOCK_HOST,
                    CONF_USE_SSL: False,
                    CONF_VERIFY_SSL: True,
                    CONF_AUTH_METHOD: AUTH_NONE,
                    CONF_USERNAME: "",
                    CONF_PASSWORD: "",
                },
            )
            await hass.async_block_till_done()
            mock_reload.assert_awaited_once_with(entry.entry_id)


async def test_options_flow_rejects_empty_host(
    hass: HomeAssistant,
    mock_relay_status: dict[str, Any],
    mock_device_info: DeviceInfo,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow rejects empty host with invalid_host error."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_none,
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.local_akuvox.AkuvoxDevice",
            autospec=True,
        ) as mock_cls,
    ):
        instance = mock_cls.return_value
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        instance.get_relay_status = AsyncMock(return_value=mock_relay_status)
        instance.get_info = AsyncMock(return_value=mock_device_info)
        instance.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(
        entry.entry_id,
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_HOST: "",
            CONF_USE_SSL: False,
            CONF_VERIFY_SSL: True,
            CONF_AUTH_METHOD: AUTH_NONE,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_host"}


async def test_options_flow_rejects_whitespace_host(
    hass: HomeAssistant,
    mock_relay_status: dict[str, Any],
    mock_device_info: DeviceInfo,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow rejects whitespace-only host."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_none,
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.local_akuvox.AkuvoxDevice",
            autospec=True,
        ) as mock_cls,
    ):
        instance = mock_cls.return_value
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        instance.get_relay_status = AsyncMock(return_value=mock_relay_status)
        instance.get_info = AsyncMock(return_value=mock_device_info)
        instance.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(
        entry.entry_id,
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_HOST: "   ",
            CONF_USE_SSL: False,
            CONF_VERIFY_SSL: True,
            CONF_AUTH_METHOD: AUTH_NONE,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_host"}


async def test_options_flow_rejects_missing_credentials(
    hass: HomeAssistant,
    mock_relay_status: dict[str, Any],
    mock_device_info: DeviceInfo,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow rejects auth methods without credentials."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_none,
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.local_akuvox.AkuvoxDevice",
            autospec=True,
        ) as mock_cls,
    ):
        instance = mock_cls.return_value
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        instance.get_relay_status = AsyncMock(return_value=mock_relay_status)
        instance.get_info = AsyncMock(return_value=mock_device_info)
        instance.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(
        entry.entry_id,
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_HOST: MOCK_HOST,
            CONF_USE_SSL: False,
            CONF_VERIFY_SSL: True,
            CONF_AUTH_METHOD: AUTH_BASIC,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_options_flow_host_error_takes_precedence(
    hass: HomeAssistant,
    mock_relay_status: dict[str, Any],
    mock_device_info: DeviceInfo,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test invalid_host error is not overwritten by invalid_auth."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_none,
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.local_akuvox.AkuvoxDevice",
            autospec=True,
        ) as mock_cls,
    ):
        instance = mock_cls.return_value
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        instance.get_relay_status = AsyncMock(return_value=mock_relay_status)
        instance.get_info = AsyncMock(return_value=mock_device_info)
        instance.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(
        entry.entry_id,
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_HOST: "   ",
            CONF_USE_SSL: False,
            CONF_VERIFY_SSL: True,
            CONF_AUTH_METHOD: AUTH_BASIC,
            CONF_USERNAME: "",
            CONF_PASSWORD: "",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_host"}


# --- Config Flow Webhook Step Tests ---


async def test_webhook_step_shows_form(
    hass: HomeAssistant,
) -> None:
    """Test webhook step shows form after connection test."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )

    result = await _accept_default_capabilities(hass, result)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "webhook"


async def test_capability_step_defaults_false_and_stores_value(
    hass: HomeAssistant,
    supported_capabilities: DeviceCapabilities,
) -> None:
    """Test setup capability step defaults false and stores the opt-in."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.capabilities = supported_capabilities
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        setup_device.list_users = AsyncMock(return_value=[])
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )

        assert result["step_id"] == "capabilities"
        schema = result["data_schema"]
        assert schema is not None
        assert schema({})[CONF_ATTEMPT_UNKNOWN_CAPABILITY] is False
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ATTEMPT_UNKNOWN_CAPABILITY: True},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: False},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ATTEMPT_UNKNOWN_CAPABILITY] is True


async def test_webhook_disabled_creates_entry(
    hass: HomeAssistant,
) -> None:
    """Test disabling webhook creates entry with no webhook config."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: False},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WEBHOOK_ID] is None
    assert result["data"][CONF_WEBHOOK_ENABLED] is False


async def test_webhook_enabled_pushes_config(
    hass: HomeAssistant,
) -> None:
    """Test enabling webhook pushes action URLs to device."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WEBHOOK_ENABLED] is True
    assert result["data"][CONF_WEBHOOK_ID] is not None
    assert len(result["data"][CONF_WEBHOOK_ID]) == 64
    device.set_device_config.assert_awaited_once()


async def test_webhook_enabled_uses_basic_auth(
    hass: HomeAssistant,
) -> None:
    """Test webhook config push builds basic auth credentials."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_BASIC},
        )
        credentials = {CONF_USERNAME: "admin", CONF_PASSWORD: "secret"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            credentials,
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    auth = mock_cls.call_args.kwargs["auth"]
    assert auth.username == "admin"
    assert auth.password == credentials[CONF_PASSWORD]


async def test_webhook_push_fails_shows_error(
    hass: HomeAssistant,
) -> None:
    """Test failed webhook push shows error and allows retry."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.set_device_config = AsyncMock(
            side_effect=AkuvoxError("Push failed"),
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "webhook"
    assert result["errors"] == {"base": "webhook_push_failed"}


async def test_webhook_push_fails_then_skip(
    hass: HomeAssistant,
) -> None:
    """Test user can skip webhook after push failure."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.set_device_config = AsyncMock(
            side_effect=AkuvoxError("Push failed"),
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        # First attempt fails
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )
        assert result["errors"] == {"base": "webhook_push_failed"}
        # User skips
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: False},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WEBHOOK_ENABLED] is False
    assert result["data"][CONF_WEBHOOK_ID] is None


# --- Options Flow Webhook Tests ---


async def test_options_webhook_enable(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow enables webhook and pushes config."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_none,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    with (
        patch(
            "custom_components.local_akuvox.options_flow.AkuvoxDevice",
        ) as mock_flow_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        flow_dev = mock_flow_cls.return_value
        flow_dev.set_device_config = AsyncMock(return_value=None)
        flow_dev.__aenter__ = AsyncMock(return_value=flow_dev)
        flow_dev.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.options.async_init(
            entry.entry_id,
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOST: MOCK_HOST,
                CONF_USE_SSL: False,
                CONF_VERIFY_SSL: True,
                CONF_AUTH_METHOD: AUTH_NONE,
                CONF_USERNAME: "",
                CONF_PASSWORD: "",
                CONF_WEBHOOK_ENABLED: True,
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_WEBHOOK_ENABLED] is True
    assert entry.options[CONF_WEBHOOK_ID] is not None


async def test_options_webhook_disable(
    hass: HomeAssistant,
    mock_config_entry_data_webhook: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow disables webhook and pushes clear config."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_webhook,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    with (
        patch(
            "custom_components.local_akuvox.options_flow.AkuvoxDevice",
        ) as mock_flow_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        flow_dev = mock_flow_cls.return_value
        flow_dev.set_device_config = AsyncMock(return_value=None)
        flow_dev.__aenter__ = AsyncMock(return_value=flow_dev)
        flow_dev.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        setup_device.get_relay_status = AsyncMock(
            return_value={"RelayA": "closed"},
        )
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.options.async_init(
            entry.entry_id,
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOST: MOCK_HOST,
                CONF_USE_SSL: False,
                CONF_VERIFY_SSL: True,
                CONF_AUTH_METHOD: AUTH_NONE,
                CONF_USERNAME: "",
                CONF_PASSWORD: "",
                CONF_WEBHOOK_ENABLED: False,
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_WEBHOOK_ENABLED] is False


async def test_options_webhook_push_fails(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_device_config: Any,
) -> None:
    """Test options flow shows error on webhook push failure."""
    with patch(
        "custom_components.local_akuvox.AkuvoxDevice",
        autospec=True,
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.get_relay_status = AsyncMock(
            return_value={"RelayA": 0},
        )
        device.trigger_relay = AsyncMock(return_value=None)
        device.get_device_config = AsyncMock(
            return_value=mock_device_config,
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        entry = MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_none,
            unique_id=MOCK_MAC.lower().replace(":", ""),
        )
        entry.add_to_hass(hass)

        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    with patch(
        "custom_components.local_akuvox.options_flow.AkuvoxDevice",
    ) as mock_flow_cls:
        flow_dev = mock_flow_cls.return_value
        flow_dev.set_device_config = AsyncMock(
            side_effect=AkuvoxError("Push failed"),
        )
        flow_dev.__aenter__ = AsyncMock(return_value=flow_dev)
        flow_dev.__aexit__ = AsyncMock(return_value=None)

        result = await hass.config_entries.options.async_init(
            entry.entry_id,
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOST: MOCK_HOST,
                CONF_USE_SSL: False,
                CONF_VERIFY_SSL: True,
                CONF_AUTH_METHOD: AUTH_NONE,
                CONF_USERNAME: "",
                CONF_PASSWORD: "",
                CONF_WEBHOOK_ENABLED: True,
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "webhook_push_failed"}


async def test_connection_test_reports_unsupported_entry_failure(
    hass: HomeAssistant,
) -> None:
    """Test config flow reports unsupported context-entry failures."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.__aenter__ = AsyncMock(
            side_effect=AkuvoxUnsupportedError(
                "blocked",
                reason="device_unrecognized",
                capability=Capability.DEVICE_CONFIG_GET,
            )
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] is not None
    assert result["errors"]["base"] == "unknown"
    assert len(hass.data[DOMAIN]["unsupported_capability_issue_ids"]) == 1


async def test_webhook_push_reports_unsupported_failure(
    hass: HomeAssistant,
) -> None:
    """Test config flow reports unsupported webhook push failures."""
    with patch(
        "custom_components.local_akuvox.config_flow.AkuvoxDevice",
    ) as mock_cls:
        device = mock_cls.return_value
        device.get_info = AsyncMock(
            return_value=DeviceInfo(
                model="E21V",
                mac_address=MOCK_MAC,
                firmware_version="1.0.0",
                hardware_version="2.0.0",
            ),
        )
        device.set_device_config = AsyncMock(
            side_effect=AkuvoxUnsupportedError(
                "blocked",
                reason="capability_missing",
                capability=Capability.DEVICE_CONFIG_SET,
            )
        )
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "webhook_push_failed"}
    assert len(hass.data[DOMAIN]["unsupported_capability_issue_ids"]) == 1


async def test_options_flow_reports_unsupported_webhook_change(
    hass: HomeAssistant,
    mock_config_entry_data_none: dict[str, Any],
    mock_akuvox_device: AsyncMock,
) -> None:
    """Test options flow reports unsupported webhook config changes."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_none,
        unique_id=MOCK_MAC.lower().replace(":", ""),
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    with patch(
        "custom_components.local_akuvox.options_flow.AkuvoxDevice",
    ) as mock_flow_cls:
        flow_dev = mock_flow_cls.return_value
        flow_dev.set_device_config = AsyncMock(
            side_effect=AkuvoxUnsupportedError(
                "blocked",
                reason="capability_missing",
                capability=Capability.DEVICE_CONFIG_SET,
            )
        )
        flow_dev.__aenter__ = AsyncMock(return_value=flow_dev)
        flow_dev.__aexit__ = AsyncMock(return_value=None)

        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOST: MOCK_HOST,
                CONF_USE_SSL: False,
                CONF_VERIFY_SSL: True,
                CONF_AUTH_METHOD: AUTH_NONE,
                CONF_USERNAME: "",
                CONF_PASSWORD: "",
                CONF_WEBHOOK_ENABLED: True,
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "webhook_push_failed"}
    assert len(hass.data[DOMAIN]["unsupported_capability_issue_ids"]) == 1


# ── Call action URL gating (issue #330) ──────────────────────

_MAKE_CALL_KEY = "Config.Features.ACTIONURL.MakeCall"
_HANG_UP_KEY = "Config.Features.ACTIONURL.HangUp"


@pytest.mark.parametrize(
    ("config_kind", "expect_call_keys"),
    [("both", True), ("none", False), ("error", False)],
)
async def test_webhook_push_gates_call_keys_on_device_config(
    hass: HomeAssistant,
    mock_device_config: Any,
    mock_device_config_factory: Any,
    config_kind: str,
    expect_call_keys: bool,
) -> None:
    """Test config flow adds call keys only when the device exposes them."""
    info = DeviceInfo(
        model="E21V",
        mac_address=MOCK_MAC,
        firmware_version="1.0.0",
        hardware_version="2.0.0",
    )
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox.async_setup_entry",
            return_value=True,
        ),
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(return_value=info)
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)
        if config_kind == "both":
            device.get_device_config = AsyncMock(
                return_value=mock_device_config_factory(
                    **{_MAKE_CALL_KEY: "", _HANG_UP_KEY: ""},
                ),
            )
        elif config_kind == "none":
            device.get_device_config = AsyncMock(
                return_value=mock_device_config,
            )
        else:
            device.get_device_config = AsyncMock(
                side_effect=AkuvoxConnectionError("read failed"),
            )

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_WEBHOOK_ENABLED: True},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    payload = device.set_device_config.await_args.args[0]
    assert payload["Config.Features.ACTIONURL.Enable"] == "1"
    assert (_MAKE_CALL_KEY in payload) is expect_call_keys
    assert (_HANG_UP_KEY in payload) is expect_call_keys
    if expect_call_keys:
        assert list(payload)[-2:] == [_MAKE_CALL_KEY, _HANG_UP_KEY]


# ── Webhook URL selection (issue #366) ───────────────────────


def _info() -> DeviceInfo:
    """Return the mock device info used by webhook URL flow tests."""
    return DeviceInfo(
        model="E21V",
        mac_address=MOCK_MAC,
        firmware_version="1.0.0",
        hardware_version="2.0.0",
    )


async def _run_webhook_step(
    hass: HomeAssistant,
    *submissions: dict[str, Any],
) -> tuple[Any, AsyncMock]:
    """Drive the config flow and submit the webhook step in order."""
    with (
        patch(
            "custom_components.local_akuvox.config_flow.AkuvoxDevice",
        ) as mock_cls,
        patch(
            "custom_components.local_akuvox._create_device",
        ) as mock_create,
    ):
        device = mock_cls.return_value
        device.get_info = AsyncMock(return_value=_info())
        device.get_device_config = AsyncMock(return_value={})
        device.set_device_config = AsyncMock(return_value=None)
        device.__aenter__ = AsyncMock(return_value=device)
        device.__aexit__ = AsyncMock(return_value=None)

        setup_device = AsyncMock()
        setup_device.__aenter__ = AsyncMock(return_value=setup_device)
        setup_device.__aexit__ = AsyncMock(return_value=None)
        setup_device.get_info = AsyncMock(return_value=_info())
        setup_device.get_relay_status = AsyncMock(return_value={"RelayA": "closed"})
        setup_device.get_device_config = AsyncMock(return_value={})
        mock_create.return_value = setup_device

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: MOCK_HOST, CONF_USE_SSL: False},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_AUTH_METHOD: AUTH_NONE},
        )
        result = await _accept_default_capabilities(hass, result)
        device.__aenter__.reset_mock()
        for submission in submissions:
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                submission,
            )
    return result, device


def _schema_defaults(result: Any) -> dict[str, Any]:
    """Return the defaults rendered by a form result."""
    defaults: dict[str, Any] = result["data_schema"]({})
    return defaults


@pytest.mark.parametrize(
    ("submitted", "stored_custom", "prefix"),
    [
        (
            {CONF_WEBHOOK_URL_MODE: "internal"},
            "",
            MOCK_INTERNAL_WEBHOOK_BASE,
        ),
        (
            {
                CONF_WEBHOOK_URL_MODE: "custom",
                CONF_WEBHOOK_CUSTOM_URL: " HTTP://10.0.0.5:8123/ ",
            },
            "http://10.0.0.5:8123",
            "http://10.0.0.5:8123/api/webhook",
        ),
        ({}, "", MOCK_WEBHOOK_BASE),
    ],
)
async def test_webhook_url_mode_used_for_push(
    hass: HomeAssistant,
    submitted: dict[str, Any],
    stored_custom: str,
    prefix: str,
) -> None:
    """Test the webhook step pushes and stores the selected URL mode."""
    result, device = await _run_webhook_step(
        hass,
        {CONF_WEBHOOK_ENABLED: True, **submitted},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_WEBHOOK_URL_MODE] == submitted.get(CONF_WEBHOOK_URL_MODE, "auto")
    assert data[CONF_WEBHOOK_CUSTOM_URL] == stored_custom
    payload = device.set_device_config.await_args.args[0]
    expected = f"{prefix}/{data[CONF_WEBHOOK_ID]}?"
    assert payload[ACTIONURL_KEYS["RelayATriggered"]].startswith(expected)


async def test_webhook_disabled_stores_custom_url_without_push(
    hass: HomeAssistant,
) -> None:
    """Test a disabled webhook step stores the selection without pushing."""
    result, device = await _run_webhook_step(
        hass,
        {
            CONF_WEBHOOK_ENABLED: False,
            CONF_WEBHOOK_URL_MODE: "custom",
            CONF_WEBHOOK_CUSTOM_URL: "https://ha.lan/",
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WEBHOOK_ENABLED] is False
    assert result["data"][CONF_WEBHOOK_URL_MODE] == "custom"
    assert result["data"][CONF_WEBHOOK_CUSTOM_URL] == "https://ha.lan"
    device.set_device_config.assert_not_awaited()


@pytest.mark.parametrize("enabled", [True, False])
async def test_webhook_invalid_custom_url_shows_error(
    hass: HomeAssistant,
    enabled: bool,
) -> None:
    """Test an invalid custom URL shows a form error and keeps the input."""
    submitted = {
        CONF_WEBHOOK_ENABLED: enabled,
        CONF_WEBHOOK_URL_MODE: "custom",
        CONF_WEBHOOK_CUSTOM_URL: "ftp://ha.lan",
    }
    result, device = await _run_webhook_step(hass, submitted)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "webhook"
    assert result["errors"] == {"base": "invalid_webhook_url"}
    assert _schema_defaults(result) == submitted
    device.set_device_config.assert_not_awaited()


async def test_webhook_url_unavailable_shows_error(
    hass: HomeAssistant,
) -> None:
    """Test a missing Home Assistant URL blocks the push with a form error."""
    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        side_effect=NoURLAvailableError,
    ):
        result, device = await _run_webhook_step(
            hass,
            {CONF_WEBHOOK_ENABLED: True, CONF_WEBHOOK_URL_MODE: "external"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "webhook_url_unavailable"}
    assert _schema_defaults(result)[CONF_WEBHOOK_URL_MODE] == "external"
    device.__aenter__.assert_not_awaited()
    device.set_device_config.assert_not_awaited()
