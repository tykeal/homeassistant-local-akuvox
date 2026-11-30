# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Akuvox webhook handler."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError
from pylocal_akuvox import AkuvoxUnsupportedError, Capability, User
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.local_akuvox.const import (
    ACTIONURL_ENABLE_KEY,
    ACTIONURL_KEYS,
    ACTIONURL_METHOD_KEY,
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_WEBHOOK_RECEIVED,
    KNOWN_EVENT_TYPES,
    OPTIONAL_ACTIONURL_KEYS,
    REFRESH_EVENT_TYPES,
)
from custom_components.local_akuvox.webhook import (
    _URL_TEMPLATES,
    _refresh_in_flight,
    _refresh_user_cache,
    async_handle_webhook,
    async_register_webhook,
    build_action_urls,
    build_disable_payload,
)
from custom_components.local_akuvox.webhook_url import (
    DEFAULT_WEBHOOK_URL_SETTINGS,
    InvalidWebhookUrlError,
    WebhookUrlSettings,
)
from tests.conftest import MOCK_WEBHOOK_BASE, MOCK_WEBHOOK_ID


def _make_request(query: dict[str, str]) -> web.Request:
    """Build a mocked aiohttp GET request with query parameters."""
    path = f"/api/webhook/{MOCK_WEBHOOK_ID}"
    if query:
        path = f"{path}?{urlencode(query)}"
    return make_mocked_request("GET", path)


# ── Registry lookup tests ────────────────────────────────────


async def test_webhook_id_not_in_registry(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test handler returns 200 empty when webhook_id not in registry."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {}
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    request = _make_request({"event": "relay_a_triggered", "remote": "secret-remote"})

    response = await async_handle_webhook(hass, MOCK_WEBHOOK_ID, request)

    assert response is not None
    assert response.status == 200
    assert response.body == b""
    assert "Received webhook request for entry unregistered" in caplog.text
    assert "relay_a_triggered" in caplog.text
    assert "secret-remote" not in caplog.text
    assert MOCK_WEBHOOK_ID not in caplog.text


async def test_coordinator_missing_returns_200(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test handler returns 200 when coordinator not in hass.data."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    # No coordinator at hass.data[DOMAIN]["test_entry_id"]
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    request = _make_request(
        {
            "event": "call_made",
            "remote": "secret-remote",
            "code": "123456",
        }
    )

    response = await async_handle_webhook(hass, MOCK_WEBHOOK_ID, request)

    assert response is not None
    assert response.status == 200
    assert "Received webhook request" in caplog.text
    assert "test_entry_id" in caplog.text
    assert "call_made" in caplog.text
    assert "event" in caplog.text
    assert "remote" in caplog.text
    assert "code" in caplog.text
    assert "parameter_count=3" in caplog.text
    assert "secret-remote" not in caplog.text
    assert "123456" not in caplog.text
    assert MOCK_WEBHOOK_ID not in caplog.text


# ── Missing event parameter ──────────────────────────────────


async def test_missing_event_returns_400(
    hass: HomeAssistant,
) -> None:
    """Test handler returns 400 when event param missing."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator
    request = _make_request({"status": "1"})

    response = await async_handle_webhook(hass, MOCK_WEBHOOK_ID, request)

    assert response is not None
    assert response.status == 400


# ── Known relay event ────────────────────────────────────────


async def test_relay_event_fires_ha_event(
    hass: HomeAssistant,
) -> None:
    """Test relay event fires correct HA event and triggers refresh."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    # Mock device registry
    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "relay_a_triggered",
                "status": "1",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    data = events[0].data
    assert data["event_type"] == "relay_a_triggered"
    assert data["config_entry_id"] == "test_entry_id"
    assert data["device_id"] == "device_123"
    assert data["payload"]["status"] == "1"


# ── Valid code event with cache hit ──────────────────────────


async def test_valid_code_cache_hit(
    hass: HomeAssistant,
    mock_user_list_with_pins: list[Any],
) -> None:
    """Test valid_code_entered resolves user from cache."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    user = mock_user_list_with_pins[0]
    coordinator.get_user_by_pin = MagicMock(return_value=user)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "valid_code_entered",
                "code": "1234",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    payload = events[0].data["payload"]
    assert payload["device_user_id"] == "42"
    assert payload["user_id"] == "john.doe"
    assert payload["username"] == "John Doe"
    # Raw PIN must NOT be in payload
    assert "1234" not in str(events[0].data)


# ── Valid code event with cache miss and fallback ────────────


async def test_valid_code_cache_miss_schedules_refresh(
    hass: HomeAssistant,
    mock_user_list_with_pins: list[Any],
) -> None:
    """Test cache miss returns None and schedules background refresh."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)
    coordinator.device = MagicMock()
    coordinator.device.list_users = AsyncMock(
        return_value=mock_user_list_with_pins,
    )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "valid_code_entered",
                "code": "1234",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    # Cache miss: user fields are None (refresh is background)
    payload = events[0].data["payload"]
    assert payload["device_user_id"] is None
    assert payload["username"] is None
    # Background task updated the cache
    coordinator.update_user_cache.assert_called_once()
    # Guard set was cleared after refresh
    assert "test_entry_id" not in _refresh_in_flight


# ── Valid code event with no match ───────────────────────────


async def test_valid_code_no_match(
    hass: HomeAssistant,
) -> None:
    """Test valid_code_entered with no matching user."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)
    coordinator.device = MagicMock()
    coordinator.device.list_users = AsyncMock(return_value=[])

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "valid_code_entered",
                "code": "9999",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert len(events) == 1
    payload = events[0].data["payload"]
    assert payload["device_user_id"] is None
    assert payload["user_id"] is None
    assert payload["username"] is None


# ── Invalid code event ───────────────────────────────────────


async def test_invalid_code_event(
    hass: HomeAssistant,
) -> None:
    """Test invalid_code_entered has None identity, no refresh."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request({"event": "invalid_code_entered"})
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    payload = events[0].data["payload"]
    assert payload["device_user_id"] is None
    # No refresh for invalid code
    coordinator.async_refresh.assert_not_awaited()


# ── Unknown event ────────────────────────────────────────────


async def test_unknown_event_sanitized(
    hass: HomeAssistant,
) -> None:
    """Test unknown event fires with sanitized raw query params."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "SomeNewEvent",
                "extra": "data",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    data = events[0].data
    assert data["event_type"].startswith("unknown_")
    # No refresh for unknown events
    coordinator.async_refresh.assert_not_awaited()


# ── Input event — no refresh ─────────────────────────────────


async def test_input_event_no_refresh(
    hass: HomeAssistant,
) -> None:
    """Test input events do NOT trigger coordinator refresh."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        request = _make_request(
            {
                "event": "input_a_triggered",
                "status": "0",
            }
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            request,
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    coordinator.async_refresh.assert_not_awaited()


# ── Concurrent deliveries (FR-014) ──────────────────────────


async def test_concurrent_webhooks_no_event_loss(
    hass: HomeAssistant,
) -> None:
    """Test multiple simultaneous webhooks are processed independently."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        requests = [
            _make_request({"event": "relay_a_triggered", "status": "1"}),
            _make_request({"event": "relay_b_triggered", "status": "0"}),
            _make_request({"event": "input_a_triggered", "status": "1"}),
        ]

        responses = await asyncio.gather(
            *[async_handle_webhook(hass, MOCK_WEBHOOK_ID, req) for req in requests]
        )
        await hass.async_block_till_done()

    assert all(r is not None and r.status == 200 for r in responses)
    assert len(events) == 3
    event_types = {e.data["event_type"] for e in events}
    assert event_types == {
        "relay_a_triggered",
        "relay_b_triggered",
        "input_a_triggered",
    }


# ── PIN never in event payload ───────────────────────────────


async def test_raw_pin_never_in_payload(
    hass: HomeAssistant,
    mock_user_list_with_pins: list[Any],
) -> None:
    """Test raw PIN code is never present in event data."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    user = mock_user_list_with_pins[0]
    coordinator.get_user_by_pin = MagicMock(return_value=user)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )

        request = _make_request(
            {
                "event": "valid_code_entered",
                "code": "1234",
            }
        )
        await async_handle_webhook(hass, MOCK_WEBHOOK_ID, request)
        await hass.async_block_till_done()

    assert len(events) == 1
    event_str = str(events[0].data)
    assert "1234" not in event_str


async def test_relay_event_without_device_registry_entry(
    hass: HomeAssistant,
) -> None:
    """Test webhook events use None device_id when registry has no device."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            _make_request({"event": "relay_a_triggered"}),
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    assert events[0].data["device_id"] is None


async def test_refresh_user_cache_timeout_clears_guard() -> None:
    """Test user cache refresh timeout clears in-flight state."""
    coordinator = MagicMock()
    coordinator.device.list_users = AsyncMock(side_effect=TimeoutError)
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_timeout")

    await _refresh_user_cache(coordinator, "entry_timeout")

    assert "entry_timeout" not in _refresh_in_flight
    coordinator.update_user_cache.assert_not_called()


async def test_refresh_user_cache_error_clears_guard() -> None:
    """Test user cache refresh errors clear in-flight state."""
    coordinator = MagicMock()
    coordinator.device.list_users = AsyncMock(side_effect=RuntimeError("boom"))
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_error")

    await _refresh_user_cache(coordinator, "entry_error")

    assert "entry_error" not in _refresh_in_flight
    coordinator.update_user_cache.assert_not_called()


async def test_refresh_user_cache_reports_unsupported(
    hass: HomeAssistant,
) -> None:
    """Test user cache refresh reports unsupported capabilities."""
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = None
    coordinator.device.list_users = AsyncMock(
        side_effect=AkuvoxUnsupportedError(
            "blocked",
            reason="capability_missing",
            capability=Capability.USER_LIST,
        )
    )
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_unsupported")

    await _refresh_user_cache(coordinator, "entry_unsupported")

    assert "entry_unsupported" not in _refresh_in_flight
    coordinator.update_user_cache.assert_not_called()
    assert len(hass.data[DOMAIN]["unsupported_capability_issue_ids"]) == 1


async def test_unknown_event_truncates_long_event_name(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test very long unknown events are accepted and normalized."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator
    caplog.set_level(logging.DEBUG)
    caplog.clear()

    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[],
    ):
        events: list[Any] = []
        hass.bus.async_listen(
            EVENT_WEBHOOK_RECEIVED,
            lambda event: events.append(event),
        )
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            _make_request(
                {
                    "event": "X" * 100,
                    "remote": "secret-remote",
                    "code": "123456",
                }
            ),
        )
        await hass.async_block_till_done()

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    assert events[0].data["event_type"] == f"unknown_{'x' * 32}"
    assert f"event=unknown_{'x' * 32}" in caplog.text
    assert f"Unknown webhook event type: unknown_{'x' * 32}" in caplog.text
    assert "secret-remote" not in caplog.text
    assert "123456" not in caplog.text


def test_register_webhook_without_id_returns(
    hass: HomeAssistant,
) -> None:
    """Test webhook registration is skipped when no id exists."""
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id="entry")
    hass.data.setdefault(DOMAIN, {})

    with patch("custom_components.local_akuvox.webhook.async_register") as register:
        async_register_webhook(hass, entry)

    register.assert_not_called()


def test_register_webhook_reregisters_duplicate(
    hass: HomeAssistant,
) -> None:
    """Test duplicate webhook registration unregisters then retries."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_WEBHOOK_ID: MOCK_WEBHOOK_ID},
        unique_id="entry",
    )
    entry.add_to_hass(hass)
    hass.data.setdefault(DOMAIN, {})

    with (
        patch(
            "custom_components.local_akuvox.webhook.async_register",
            side_effect=[ValueError, None],
        ) as register,
        patch("custom_components.local_akuvox.webhook.async_unregister") as unregister,
    ):
        async_register_webhook(hass, entry, device_name="Front Door")

    assert register.call_count == 2
    unregister.assert_called_once_with(hass, MOCK_WEBHOOK_ID)
    assert hass.data[DOMAIN]["webhook_registry"][MOCK_WEBHOOK_ID] == entry.entry_id


def test_build_action_urls_reraises_generation_error(
    hass: HomeAssistant,
) -> None:
    """Test URL generation failures are re-raised."""
    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        side_effect=RuntimeError("no url"),
    ):
        try:
            build_action_urls(hass, MOCK_WEBHOOK_ID)
        except RuntimeError as err:
            assert str(err) == "no url"
        else:
            msg = "Expected webhook URL generation to fail"
            raise AssertionError(msg)


# ── Paginated user cache refresh (issue #321) ────────────────


def _pin_user(uid: str, pin: str) -> User:
    """Build a minimal User for webhook pagination tests."""
    return User(
        id=uid,
        name=f"User {uid}",
        user_id=f"user.{uid}",
        schedule_relay="",
        private_pin=pin,
        source_type="1",
    )


async def test_refresh_user_cache_walks_pages() -> None:
    """Test the background refresh caches users past the first page."""
    first = _pin_user("1", "1111")
    second = _pin_user("2", "2222")
    pages: dict[int | None, list[User]] = {
        None: [first],
        1: [first],
        2: [second],
        3: [],
    }

    def _list_users(*, page: int | None = None) -> list[User]:
        """Return the configured users for one page."""
        return pages.get(page, [])

    coordinator = MagicMock()
    coordinator.device.list_users = AsyncMock(side_effect=_list_users)
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_pages")

    await _refresh_user_cache(coordinator, "entry_pages")

    assert "entry_pages" not in _refresh_in_flight
    coordinator.update_user_cache.assert_called_once_with([first, second])


async def test_refresh_user_cache_walk_timeout_keeps_users() -> None:
    """Test a slow page does not discard already-fetched users."""
    first = _pin_user("1", "1111")
    second = _pin_user("2", "2222")

    async def _list_users(*, page: int | None = None) -> list[User]:
        """Return users, stalling on page 3 to exhaust the budget."""
        if page == 2:
            return [second]
        if page == 3:
            await asyncio.sleep(5)
        return [first]

    coordinator = MagicMock()
    coordinator.device.list_users = AsyncMock(side_effect=_list_users)
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_slow")

    # Deterministic clock: pages 1 and 2 see the full budget, page 3
    # sees 0.1s remaining and stalls past it.
    with (
        patch(
            "custom_components.local_akuvox.webhook._REFRESH_WALK_BUDGET",
            10.0,
        ),
        patch(
            "custom_components.local_akuvox.user_fetch.monotonic",
            side_effect=[0.0, 0.0, 0.0, 9.9],
        ),
    ):
        await _refresh_user_cache(coordinator, "entry_slow")

    assert "entry_slow" not in _refresh_in_flight
    coordinator.update_user_cache.assert_called_once_with([first, second])


async def test_refresh_user_cache_walk_budget_exhausted() -> None:
    """Test an exhausted walk budget still caches the baseline."""
    first = _pin_user("1", "1111")
    coordinator = MagicMock()
    coordinator.device.list_users = AsyncMock(return_value=[first])
    coordinator.update_user_cache = MagicMock()
    _refresh_in_flight.add("entry_budget")

    with patch(
        "custom_components.local_akuvox.webhook._REFRESH_WALK_BUDGET",
        0.0,
    ):
        await _refresh_user_cache(coordinator, "entry_budget")

    assert "entry_budget" not in _refresh_in_flight
    coordinator.update_user_cache.assert_called_once_with([first])
    coordinator.device.list_users.assert_awaited_once_with(page=None)


# ── Call events (issue #330) ─────────────────────────────────

_BASE_URL = "https://ha.example/api/webhook/abc"
_MAKE_CALL_KEY = "Config.Features.ACTIONURL.MakeCall"
_HANG_UP_KEY = "Config.Features.ACTIONURL.HangUp"
_MAKE_CALL_URL = f"{_BASE_URL}?event=call_made&remote=$remote"
_HANG_UP_URL = f"{_BASE_URL}?event=call_ended&remote=$remote"


def _build(
    hass: HomeAssistant,
    **kwargs: Any,
) -> tuple[dict[str, str], dict[str, str]]:
    """Build action URLs against a fixed webhook base URL."""
    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        return_value=_BASE_URL,
    ):
        return build_action_urls(hass, MOCK_WEBHOOK_ID, **kwargs)


def test_call_event_constants() -> None:
    """Test call keys and event types are defined as optional events."""
    assert OPTIONAL_ACTIONURL_KEYS == {
        "MakeCall": _MAKE_CALL_KEY,
        "HangUp": _HANG_UP_KEY,
    }
    assert {"call_made", "call_ended"} <= KNOWN_EVENT_TYPES
    assert not {"call_made", "call_ended"} & REFRESH_EVENT_TYPES
    assert not set(OPTIONAL_ACTIONURL_KEYS.values()) & set(ACTIONURL_KEYS.values())


def test_build_action_urls_default_excludes_call_keys(
    hass: HomeAssistant,
) -> None:
    """Test the default payload is the unchanged base payload."""
    enable, disable = _build(hass)
    expected_keys = {
        ACTIONURL_ENABLE_KEY,
        ACTIONURL_METHOD_KEY,
        *ACTIONURL_KEYS.values(),
    }

    assert set(enable) == expected_keys
    assert set(disable) == expected_keys
    assert _build(hass, optional_keys=()) == (enable, disable)


def test_build_action_urls_includes_supported_call_keys(
    hass: HomeAssistant,
) -> None:
    """Test supported optional keys are added to both payloads."""
    enable, disable = _build(
        hass,
        optional_keys=frozenset({"HangUp", "MakeCall", "Bogus"}),
    )

    assert len(enable) == len(ACTIONURL_KEYS) + 4
    assert enable[_MAKE_CALL_KEY] == _MAKE_CALL_URL
    assert enable[_HANG_UP_KEY] == _HANG_UP_URL
    assert disable[_MAKE_CALL_KEY] == ""
    assert disable[_HANG_UP_KEY] == ""
    assert list(enable)[-2:] == [_MAKE_CALL_KEY, _HANG_UP_KEY]


def test_build_action_urls_single_call_key(
    hass: HomeAssistant,
) -> None:
    """Test only the supported call key is added."""
    enable, disable = _build(hass, optional_keys={"HangUp"})

    assert _MAKE_CALL_KEY not in enable
    assert enable[_HANG_UP_KEY] == _HANG_UP_URL
    assert _MAKE_CALL_KEY not in disable
    assert disable[_HANG_UP_KEY] == ""


def test_build_action_urls_auto_matches_pre_feature_payload(
    hass: HomeAssistant,
) -> None:
    """Test default and auto settings keep the pre-feature payload."""
    base = f"{MOCK_WEBHOOK_BASE}/{MOCK_WEBHOOK_ID}"
    expected = {
        ACTIONURL_ENABLE_KEY: "1",
        ACTIONURL_METHOD_KEY: "",
        **{
            key: f"{base}{_URL_TEMPLATES[name]}" for name, key in ACTIONURL_KEYS.items()
        },
        _HANG_UP_KEY: f"{base}?event=call_ended&remote=$remote",
    }

    for settings in (None, DEFAULT_WEBHOOK_URL_SETTINGS, WebhookUrlSettings("x", None)):
        enable, _ = build_action_urls(
            hass,
            MOCK_WEBHOOK_ID,
            optional_keys={"HangUp"},
            url_settings=settings,
        )
        assert enable == expected
        assert list(enable) == list(expected)
        assert enable[ACTIONURL_KEYS["RelayATriggered"]] == (
            f"{base}?event=relay_a_triggered&status=$relay1status"
        )


def test_build_action_urls_custom_mode(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test custom mode uses the custom base and warns about HTTP."""
    enable, _ = build_action_urls(
        hass,
        MOCK_WEBHOOK_ID,
        optional_keys={"MakeCall"},
        url_settings=WebhookUrlSettings("custom", "http://10.0.0.5:8123/"),
    )

    base = f"http://10.0.0.5:8123/api/webhook/{MOCK_WEBHOOK_ID}"
    urls = {
        k: v
        for k, v in enable.items()
        if k not in (ACTIONURL_ENABLE_KEY, ACTIONURL_METHOD_KEY)
    }
    assert len(urls) == len(ACTIONURL_KEYS) + 1
    assert all(url.startswith(f"{base}?") for url in urls.values())
    assert "Use an HTTPS URL for webhooks" in caplog.text
    assert "external" not in caplog.text


def test_build_action_urls_https_does_not_warn(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test no HTTP warning is logged for an HTTPS URL."""
    build_action_urls(
        hass,
        MOCK_WEBHOOK_ID,
        url_settings=WebhookUrlSettings("external", None),
    )

    assert "Webhook URL uses HTTP" not in caplog.text


@pytest.mark.parametrize(
    "error",
    [NoURLAvailableError(), InvalidWebhookUrlError("bad")],
)
def test_build_action_urls_reraises_config_errors_without_log(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Test expected URL configuration errors propagate unlogged."""
    with (
        patch(
            "custom_components.local_akuvox.webhook.generate_webhook_url",
            side_effect=error,
        ),
        pytest.raises(type(error)),
    ):
        build_action_urls(hass, MOCK_WEBHOOK_ID)

    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize(
    "optional_keys",
    [frozenset(), frozenset({"HangUp"}), frozenset({"MakeCall", "HangUp"})],
)
def test_build_disable_payload_matches_disable_half(
    hass: HomeAssistant,
    optional_keys: frozenset[str],
) -> None:
    """Test the disable payload needs no URL and matches the builder."""
    _, disable = _build(hass, optional_keys=optional_keys)

    with patch(
        "custom_components.local_akuvox.webhook_url.async_generate_url",
        side_effect=NoURLAvailableError,
    ) as mock_gen:
        payload = build_disable_payload(optional_keys)

    mock_gen.assert_not_called()
    assert payload == disable
    assert list(payload) == list(disable)
    assert payload[ACTIONURL_ENABLE_KEY] == "0"


def _register_coordinator(hass: HomeAssistant) -> MagicMock:
    """Register a mocked coordinator for the mock webhook ID."""
    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    coordinator.get_user_by_pin = MagicMock(return_value=None)
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["webhook_registry"] = {
        MOCK_WEBHOOK_ID: "test_entry_id",
    }
    hass.data[DOMAIN]["test_entry_id"] = coordinator
    return coordinator


async def _dispatch(
    hass: HomeAssistant,
    query: dict[str, str],
) -> tuple[web.Response | None, list[Any]]:
    """Dispatch a webhook request and collect fired events."""
    events: list[Any] = []
    hass.bus.async_listen(EVENT_WEBHOOK_RECEIVED, events.append)
    with patch(
        "custom_components.local_akuvox.webhook.dr.async_entries_for_config_entry",
        return_value=[MagicMock(id="device_123")],
    ):
        response = await async_handle_webhook(
            hass,
            MOCK_WEBHOOK_ID,
            _make_request(query),
        )
        await hass.async_block_till_done()
    return response, events


@pytest.mark.parametrize("event_type", ["call_made", "call_ended"])
async def test_call_event_fires_with_remote(
    hass: HomeAssistant,
    event_type: str,
) -> None:
    """Test call events fire with remote and skip refresh and lookup."""
    coordinator = _register_coordinator(hass)

    response, events = await _dispatch(
        hass,
        {"event": event_type, "remote": "1001"},
    )

    assert response is not None
    assert response.status == 200
    assert len(events) == 1
    data = events[0].data
    assert data["event_type"] == event_type
    assert data["device_id"] == "device_123"
    assert data["payload"] == {
        "event": event_type,
        "status": None,
        "remote": "1001",
        "device_user_id": None,
        "user_id": None,
        "username": None,
    }
    coordinator.async_refresh.assert_not_awaited()
    coordinator.get_user_by_pin.assert_not_called()


async def test_call_event_without_remote(
    hass: HomeAssistant,
) -> None:
    """Test a call event without remote fires with remote None."""
    _register_coordinator(hass)

    _, events = await _dispatch(hass, {"event": "call_made"})

    assert len(events) == 1
    assert events[0].data["payload"]["remote"] is None


async def test_relay_event_payload_includes_remote_none(
    hass: HomeAssistant,
) -> None:
    """Test existing events gain a null remote field only."""
    _register_coordinator(hass)

    _, events = await _dispatch(
        hass,
        {"event": "relay_a_triggered", "status": "1"},
    )

    assert events[0].data["payload"] == {
        "event": "relay_a_triggered",
        "status": "1",
        "remote": None,
        "device_user_id": None,
        "user_id": None,
        "username": None,
    }


async def test_missing_event_warning_redacts_remote(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test the missing-event warning never logs the remote number."""
    _register_coordinator(hass)

    response, events = await _dispatch(
        hass,
        {"remote": "5551234", "status": "1"},
    )

    assert response is not None
    assert response.status == 400
    assert not events
    assert "5551234" not in caplog.text
    assert "Webhook missing 'event' parameter" in caplog.text
