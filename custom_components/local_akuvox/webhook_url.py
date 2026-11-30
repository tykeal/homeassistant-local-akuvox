# SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
# SPDX-License-Identifier: Apache-2.0

"""Select and validate the Home Assistant URL written to device Action URLs."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple
from urllib.parse import urlsplit, urlunsplit

# aislop-ignore-next-line ai-slop/hallucinated-import -- provided by homeassistant
import voluptuous as vol  # provided by homeassistant
from homeassistant.components.webhook import (
    async_generate_path,
    async_generate_url,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_WEBHOOK_CUSTOM_URL,
    CONF_WEBHOOK_URL_MODE,
    DEFAULT_WEBHOOK_URL_MODE,
    WEBHOOK_URL_MODE_CUSTOM,
    WEBHOOK_URL_MODE_EXTERNAL,
    WEBHOOK_URL_MODE_INTERNAL,
    WEBHOOK_URL_MODES,
)

_ALLOWED_SCHEMES = frozenset({"http", "https"})


class InvalidWebhookUrlError(ValueError):
    """Raised when a custom webhook base URL is invalid."""


class WebhookUrlSettings(NamedTuple):
    """Effective webhook URL selection for an entry."""

    mode: str
    custom_url: str | None


DEFAULT_WEBHOOK_URL_SETTINGS = WebhookUrlSettings(DEFAULT_WEBHOOK_URL_MODE, None)


def normalize_custom_url(value: object) -> str:
    """Validate and normalize a custom webhook base URL.

    Accepts ``http``/``https`` URLs with a host, an optional port, and an
    optional path prefix. Credentials, query strings, and fragments are
    rejected. The scheme and host are lowercased and trailing slashes
    removed.

    Args:
        value: The user-supplied base URL.

    Returns:
        The normalized base URL.

    Raises:
        InvalidWebhookUrlError: If the URL is not acceptable. The message
            never contains the submitted value.

    """
    if not isinstance(value, str):
        raise InvalidWebhookUrlError("Custom webhook URL must be text")
    text = value.strip()
    if not text or any(char.isspace() for char in text):
        raise InvalidWebhookUrlError("Custom webhook URL is empty or has spaces")
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as err:
        raise InvalidWebhookUrlError("Custom webhook URL is malformed") from err
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise InvalidWebhookUrlError("Custom webhook URL must use http or https")
    # Checked on the raw text so empty "?" / "#" markers are rejected too
    if "@" in parts.netloc or "?" in text or "#" in text:
        raise InvalidWebhookUrlError(
            "Custom webhook URL must not contain credentials, query, or fragment"
        )
    host = parts.hostname
    if not host:
        raise InvalidWebhookUrlError("Custom webhook URL must include a host")
    if port == 0:
        raise InvalidWebhookUrlError("Custom webhook URL port is invalid")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path.rstrip("/"), "", ""))


def webhook_url_settings(config: Mapping[str, Any]) -> WebhookUrlSettings:
    """Return the effective webhook URL settings from stored values.

    Args:
        config: Merged entry data and options (or submitted input).

    Returns:
        Settings with an unknown or missing mode treated as ``auto`` and
        the custom URL kept only for ``custom`` mode.

    """
    mode = config.get(CONF_WEBHOOK_URL_MODE, DEFAULT_WEBHOOK_URL_MODE)
    if mode not in WEBHOOK_URL_MODES:
        mode = DEFAULT_WEBHOOK_URL_MODE
    if mode != WEBHOOK_URL_MODE_CUSTOM:
        return WebhookUrlSettings(mode, None)
    custom = config.get(CONF_WEBHOOK_CUSTOM_URL)
    return WebhookUrlSettings(mode, "" if custom is None else str(custom).strip())


def generate_webhook_url(
    hass: HomeAssistant,
    webhook_id: str,
    settings: WebhookUrlSettings,
) -> str:
    """Generate the full webhook URL for the selected mode.

    Args:
        hass: The Home Assistant instance.
        webhook_id: The webhook ID.
        settings: The selected URL settings.

    Returns:
        The full webhook URL.

    Raises:
        NoURLAvailableError: If Home Assistant has no matching URL.
        InvalidWebhookUrlError: If the custom URL is invalid.

    """
    if settings.mode == WEBHOOK_URL_MODE_CUSTOM:
        base = normalize_custom_url(settings.custom_url)
        return f"{base}{async_generate_path(webhook_id)}"
    if settings.mode == WEBHOOK_URL_MODE_INTERNAL:
        return async_generate_url(
            hass,
            webhook_id,
            allow_internal=True,
            allow_external=False,
            allow_ip=True,
        )
    if settings.mode == WEBHOOK_URL_MODE_EXTERNAL:
        return async_generate_url(
            hass,
            webhook_id,
            allow_internal=False,
            allow_external=True,
            allow_ip=True,
        )
    return async_generate_url(
        hass,
        webhook_id,
        allow_external=True,
        allow_internal=True,
    )


def validate_webhook_url_input(user_input: dict[str, Any]) -> str | None:
    """Normalize the submitted webhook URL fields in place.

    The custom URL is validated only when ``custom`` mode is selected;
    otherwise its stripped text is kept so switching back is easy.

    Args:
        user_input: The submitted flow input (modified in place).

    Returns:
        ``"invalid_webhook_url"`` for an invalid custom URL, else None.

    """
    mode = webhook_url_settings(user_input).mode
    user_input[CONF_WEBHOOK_URL_MODE] = mode
    raw = user_input.get(CONF_WEBHOOK_CUSTOM_URL)
    text = "" if raw is None else str(raw).strip()
    user_input[CONF_WEBHOOK_CUSTOM_URL] = text
    if mode != WEBHOOK_URL_MODE_CUSTOM:
        return None
    try:
        user_input[CONF_WEBHOOK_CUSTOM_URL] = normalize_custom_url(text)
    except InvalidWebhookUrlError:
        return "invalid_webhook_url"
    return None


def check_webhook_url_available(
    hass: HomeAssistant,
    webhook_id: str,
    settings: WebhookUrlSettings,
) -> str | None:
    """Return a form error if the selected webhook URL cannot be built.

    Args:
        hass: The Home Assistant instance.
        webhook_id: The webhook ID.
        settings: The selected URL settings.

    Returns:
        A form error key, or None when a URL is available.

    """
    try:
        generate_webhook_url(hass, webhook_id, settings)
    except NoURLAvailableError:
        return "webhook_url_unavailable"
    except InvalidWebhookUrlError:
        return "invalid_webhook_url"
    return None


def webhook_url_schema(current: Mapping[str, Any]) -> dict[Any, Any]:
    """Return the webhook URL form fields with current values as defaults.

    Args:
        current: Current or re-submitted values.

    Returns:
        Schema entries to merge into a flow form schema.

    """
    custom = current.get(CONF_WEBHOOK_CUSTOM_URL)
    return {
        vol.Required(
            CONF_WEBHOOK_URL_MODE,
            default=webhook_url_settings(current).mode,
        ): SelectSelector(
            SelectSelectorConfig(
                options=list(WEBHOOK_URL_MODES),
                mode=SelectSelectorMode.DROPDOWN,
                translation_key=CONF_WEBHOOK_URL_MODE,
            )
        ),
        vol.Optional(
            CONF_WEBHOOK_CUSTOM_URL,
            default="" if custom is None else str(custom),
        ): str,
    }
