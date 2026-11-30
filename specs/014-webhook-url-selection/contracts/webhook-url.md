<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Contract: Webhook URL Helpers and Payload Builders

**Modules**: `custom_components.local_akuvox.webhook_url` (new) and
`custom_components.local_akuvox.webhook`.

## `webhook_url.py`

```python
class InvalidWebhookUrlError(ValueError): ...


class WebhookUrlSettings(NamedTuple):
    mode: str
    custom_url: str | None


DEFAULT_WEBHOOK_URL_SETTINGS: WebhookUrlSettings  # ("auto", None)


def normalize_custom_url(value: object) -> str: ...
def webhook_url_settings(config: Mapping[str, Any]) -> WebhookUrlSettings: ...
def generate_webhook_url(
    hass: HomeAssistant, webhook_id: str, settings: WebhookUrlSettings
) -> str: ...
def validate_webhook_url_input(user_input: dict[str, Any]) -> str | None: ...
def check_webhook_url_available(
    hass: HomeAssistant, webhook_id: str, settings: WebhookUrlSettings
) -> str | None: ...
def webhook_url_schema(current: Mapping[str, Any]) -> dict[Any, Any]: ...
```

- `normalize_custom_url`: rules in data-model.md; raises
  `InvalidWebhookUrlError` (message never includes the value). The
  `urlsplit()` call and the `.port` access are wrapped in one
  `try/except ValueError` (malformed IPv6 brackets, non-numeric or
  out-of-range ports). Any `@` in the netloc is rejected (credentials, even
  empty). The netloc is always rebuilt from the lowercased `hostname`
  (re-bracketed when it contains `:`) plus `:port` when a port is given.
- `webhook_url_settings`: never raises; unknown mode → `auto`; `custom_url`
  is `str(value).strip()` for mode `custom`, else `None`.
- `generate_webhook_url`: per-mode table in data-model.md. Raises
  `NoURLAvailableError` (from Home Assistant) or `InvalidWebhookUrlError`.
- `validate_webhook_url_input`: mutates `user_input` in place — sets
  `webhook_url_mode` to a valid mode (default `auto`) and
  `webhook_custom_url` to the normalized URL (mode `custom`) or the stripped
  text (`""` when absent). Returns `"invalid_webhook_url"` or `None`.
- `check_webhook_url_available`: returns `"webhook_url_unavailable"` when
  generation raises `NoURLAvailableError`, `"invalid_webhook_url"` for
  `InvalidWebhookUrlError`, else `None`. Logs nothing containing the URL.
- `webhook_url_schema`: returns the two schema entries to merge into a flow
  schema: `vol.Required(mode, default=current mode)` with a dropdown
  `SelectSelector(options=WEBHOOK_URL_MODES, translation_key="webhook_url_mode")`
  and `vol.Optional(custom, default=current custom or "")`: `str`. The mode
  default is `webhook_url_settings(current).mode`, so an unknown stored value
  renders as `auto` (FR-001).

## `webhook.py`

```python
def build_action_urls(
    hass: HomeAssistant,
    webhook_id: str,
    *,
    warn_http: bool = True,
    optional_keys: Collection[str] = (),
    url_settings: WebhookUrlSettings | None = None,
) -> tuple[dict[str, str], dict[str, str]]: ...


def build_disable_payload(optional_keys: Collection[str] = ()) -> dict[str, str]: ...
```

- `build_action_urls` generates the base URL with
  `generate_webhook_url(hass, webhook_id, url_settings or DEFAULT_WEBHOOK_URL_SETTINGS)`;
  `NoURLAvailableError` and `InvalidWebhookUrlError` are re-raised without
  logging (callers turn them into form errors or a single reconcile
  warning); any other generation failure is logged with the masked ID and
  re-raised (unchanged).
  Its disable half equals `build_disable_payload(optional_keys)`.
- The HTTP warning fires for any non-`https://` URL when `warn_http` is true
  and reads: "Webhook URL uses HTTP (not HTTPS). PINs may be transmitted in
  plaintext. Use an HTTPS URL for webhooks."
- `build_disable_payload` never touches `hass` or generates a URL.
