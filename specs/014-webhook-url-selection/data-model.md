<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Data Model: Webhook URL Selection

**Feature**: 014-webhook-url-selection **Date**: 2026-11-30

## Constants (`const.py`)

| Name | Value |
| ---- | ----- |
| `CONF_WEBHOOK_URL_MODE` | `"webhook_url_mode"` |
| `CONF_WEBHOOK_CUSTOM_URL` | `"webhook_custom_url"` |
| `WEBHOOK_URL_MODE_AUTO` | `"auto"` |
| `WEBHOOK_URL_MODE_INTERNAL` | `"internal"` |
| `WEBHOOK_URL_MODE_EXTERNAL` | `"external"` |
| `WEBHOOK_URL_MODE_CUSTOM` | `"custom"` |
| `WEBHOOK_URL_MODES` | tuple of the four modes in the order above |
| `DEFAULT_WEBHOOK_URL_MODE` | `WEBHOOK_URL_MODE_AUTO` |

## Stored entry values

| Key | Where | Type | Notes |
| --- | ----- | ---- | ----- |
| `webhook_url_mode` | data (config flow), options (options flow) | `str` | Missing/unknown → `auto` |
| `webhook_custom_url` | same | `str` | Normalized when mode is `custom`; stripped text otherwise; may be `""` |

Effective value lookup: `{**entry.data, **entry.options}` (options win), as
for all other settings.

## `WebhookUrlSettings` (`webhook_url.py`)

`NamedTuple(mode: str, custom_url: str | None)`.

- Built by `webhook_url_settings(config: Mapping[str, Any])`.
- `mode` is a member of `WEBHOOK_URL_MODES` (unknown → `auto`).
- `custom_url` is the stored custom URL when `mode == "custom"`, else `None`.
  Equality of two settings defines "selection changed".

## Custom URL normalization

| Input | Result |
| ----- | ------ |
| `http://192.168.1.10:8123/` | `http://192.168.1.10:8123` |
| `HTTPS://HA.Example.com/ha/` | `https://ha.example.com/ha` |
| `http://[FD00::1]:8123` | `http://[fd00::1]:8123` |
| `http://ha.local:` (empty port) | `http://ha.local` |
| `http://@ha.local` (empty userinfo) | `InvalidWebhookUrlError` |
| `""`, `ftp://h`, `http://`, `http://h:99999`, `http://h:0`, `http://u:p@h`, `http://h/?a=1`, `http://h#x`, `http://h/a b`, `http://[fd00::1`, `http://[notip]:80`, `http://h:abc` | `InvalidWebhookUrlError` |

Surrounding whitespace is trimmed before parsing.

## Generated base URL per mode

| Mode | Source |
| ---- | ------ |
| `auto` | `async_generate_url(hass, id, allow_external=True, allow_internal=True)` |
| `internal` | `async_generate_url(hass, id, allow_internal=True, allow_external=False, allow_ip=True)` |
| `external` | `async_generate_url(hass, id, allow_internal=False, allow_external=True, allow_ip=True)` |
| `custom` | `normalize_custom_url(custom_url) + async_generate_path(id)` |

## Payloads

- Enable (`build_action_urls(..., url_settings=S)`): `Enable="1"`,
  `Method=""`, ten base keys, supported optional keys; every URL is
  `<generated URL><template>`. With `S` omitted or `auto`, identical to today.
- Disable (`build_disable_payload(optional_keys)`): `Enable="0"`,
  `Method=""`, the same Action URL keys set to `""`. No URL generated.

## Reconciliation update set

`{key: expected[key] for key in expected if key not in (Enable, Method) and
key in device_config and device_config.get(key) != expected[key]}` where
`expected` is the enable payload for the entry's settings and the device's
supported optional keys.

## Form errors

| Key | When |
| --- | ---- |
| `invalid_webhook_url` | Mode `custom` with an invalid/empty custom URL |
| `webhook_url_unavailable` | `NoURLAvailableError` resolving the selected URL before an enable push |
| `webhook_push_failed` | Existing: device push failed |
