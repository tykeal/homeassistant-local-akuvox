# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Detect optional Action URL keys and reconcile Action URLs on devices."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from pylocal_akuvox import AkuvoxUnsupportedError

from .capability_support import async_report_unsupported_capability
from .const import (
    ACTIONURL_ENABLE_KEY,
    ACTIONURL_METHOD_KEY,
    OPTIONAL_ACTIONURL_KEYS,
)
from .sanitize import mask_webhook_id
from .webhook import build_action_urls
from .webhook_url import webhook_url_settings

_LOGGER = logging.getLogger(__name__)


def supported_optional_action_url_keys(device_config: object) -> frozenset[str]:
    """Return the optional Action URL keys present in a device config.

    A key is supported when its config key is present; its value is
    irrelevant (devices report empty strings for unset URLs).

    Args:
        device_config: A ``DeviceConfig`` or mapping of config keys.

    Returns:
        Logical names from ``OPTIONAL_ACTIONURL_KEYS`` that are present,
        or an empty set for unexpected inputs.

    """
    if isinstance(device_config, (str, bytes)):
        return frozenset()
    try:
        return frozenset(
            name
            for name, config_key in OPTIONAL_ACTIONURL_KEYS.items()
            if config_key in device_config  # type: ignore[operator]
        )
    except TypeError:
        return frozenset()


async def async_detect_optional_action_url_keys(device: Any) -> frozenset[str]:
    """Detect optional Action URL keys supported by an entered device.

    Any failure falls back to no optional keys so callers push the
    base payload unchanged.

    Args:
        device: An entered ``AkuvoxDevice`` session.

    Returns:
        Supported logical optional key names (possibly empty).

    """
    get_device_config = getattr(device, "get_device_config", None)
    if not callable(get_device_config):
        _LOGGER.debug("Device cannot read config; skipping optional action URLs")
        return frozenset()
    try:
        device_config = await get_device_config()
    except Exception as err:
        _LOGGER.debug(
            "Could not read device config for optional action URLs (%s)",
            type(err).__name__,
        )
        return frozenset()
    return supported_optional_action_url_keys(device_config)


def _action_url_updates(
    device_config: Any,
    enable_payload: dict[str, str],
) -> dict[str, str]:
    """Return managed Action URL keys whose device values differ.

    ``Enable`` and ``Method`` are never included, and keys missing from
    the device config are skipped rather than created.

    Args:
        device_config: The device config read from the device.
        enable_payload: The expected enable payload.

    Returns:
        Mapping of config key to expected URL for differing keys only.

    """
    return {
        config_key: expected
        for config_key, expected in enable_payload.items()
        if config_key not in (ACTIONURL_ENABLE_KEY, ACTIONURL_METHOD_KEY)
        and config_key in device_config
        and device_config.get(config_key) != expected
    }


async def async_reconcile_action_urls(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device: Any,
    webhook_id: str,
) -> None:
    """Write missing or stale managed Action URLs at entry load.

    Base and supported call keys present in the device config are
    compared with the URLs for the entry's selected webhook URL mode;
    only differing keys are written. ``Enable`` and ``Method`` are never
    touched, and nothing is written if the config cannot be read.
    Never raises except for task cancellation.

    Args:
        hass: The Home Assistant instance.
        entry: The config entry being set up.
        device: The entered ``AkuvoxDevice`` session for the entry.
        webhook_id: The registered webhook ID.

    """
    masked_id = mask_webhook_id(webhook_id)
    get_device_config = getattr(device, "get_device_config", None)
    if not callable(get_device_config):
        _LOGGER.debug("Device cannot read config; skipping action URL reconcile")
        return
    try:
        device_config = await get_device_config()
        enable_payload, _ = build_action_urls(
            hass,
            webhook_id,
            warn_http=False,
            optional_keys=supported_optional_action_url_keys(device_config),
            url_settings=webhook_url_settings({**entry.data, **entry.options}),
        )
        updates = _action_url_updates(device_config, enable_payload)
        if not updates:
            _LOGGER.debug("Action URLs already current for %s", entry.title)
            return
        await device.set_device_config(updates)
    except AkuvoxUnsupportedError as err:
        # Device messages may echo the submitted URL; keep only the
        # structured fields so the webhook ID is never logged
        safe_err = AkuvoxUnsupportedError(
            "Action URL reconciliation is unsupported",
            capability=err.capability,
            device_class=err.device_class,
            reason=err.reason,
        )
        await async_report_unsupported_capability(
            hass,
            entry,
            safe_err,
            context="webhook action URL reconciliation",
        )
        return
    except Exception as err:
        _LOGGER.warning(
            "Failed to reconcile action URLs for %s (webhook %s): %s",
            entry.title,
            masked_id,
            type(err).__name__,
        )
        return
    _LOGGER.info(
        "Updated %d action URL(s) for %s (webhook %s)",
        len(updates),
        entry.title,
        masked_id,
    )


def schedule_reconcile_task(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: Any,
    webhook_id: str,
) -> None:
    """Start Action URL reconciliation as an entry background task.

    Args:
        hass: The Home Assistant instance.
        entry: The loaded config entry.
        coordinator: The entry's coordinator owning the device session.
        webhook_id: The registered webhook ID.

    """
    coordinator.action_url_reconcile_task = entry.async_create_background_task(
        hass,
        async_reconcile_action_urls(
            hass,
            entry,
            coordinator.device,
            webhook_id,
        ),
        name=f"local_akuvox_reconcile_action_urls_{entry.entry_id}",
    )


async def async_cancel_reconcile_task(coordinator: Any) -> bool:
    """Cancel and await in-flight Action URL reconciliation.

    Must run before the device session closes or another Action URL
    write is pushed, because Home Assistant only cancels entry
    background tasks after unload returns.

    Args:
        coordinator: The coordinator owning the reconcile task, if any.

    Returns:
        True if an in-flight task was cancelled.

    """
    task = getattr(coordinator, "action_url_reconcile_task", None)
    if not isinstance(task, asyncio.Task) or task.done():
        return False
    task.cancel()
    await asyncio.wait({task})
    return True
