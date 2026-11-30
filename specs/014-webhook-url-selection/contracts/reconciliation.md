<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Contract: Load-Time Action URL Reconciliation

**Module**: `custom_components.local_akuvox.action_url_sync`. Replaces
`async_reconcile_optional_action_urls` (feature 013) with
`async_reconcile_action_urls`; `schedule_reconcile_task` and
`async_cancel_reconcile_task` keep their signatures and semantics.

## Signature

```python
async def async_reconcile_action_urls(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device: Any,
    webhook_id: str,
) -> None: ...
```

## Scheduling

Unchanged from feature 013: only when webhooks are enabled and a webhook ID
exists, after platform setup succeeds; task stored on the coordinator,
cancelled and awaited before the device session closes and before an options
flow push.

## Behavior

1. `get_device_config` not callable → debug log, return.
2. `config = await device.get_device_config()`; failure → handled below
   (nothing written).
3. `supported = supported_optional_action_url_keys(config)`.
4. `settings = webhook_url_settings({**entry.data, **entry.options})`.
5. `expected, _ = build_action_urls(hass, webhook_id, warn_http=False, optional_keys=supported, url_settings=settings)`.
6. `updates = {k: v for k, v in expected.items() if k not in (Enable, Method) and k in config and config.get(k) != v}`.
7. Empty → debug log, return. Else one `set_device_config(updates)`; info log
   with the count and masked webhook ID only.

## Errors

| Error | Handling |
| ----- | -------- |
| `AkuvoxUnsupportedError` | sanitized copy reported via `async_report_unsupported_capability(..., context="webhook action URL reconciliation")`; return |
| `asyncio.CancelledError` | propagate |
| any other `Exception` (incl. `NoURLAvailableError`, `InvalidWebhookUrlError`) | warning with entry title, masked ID, exception type name; return |

Never raises to the caller; never writes `Enable`/`Method`; never writes keys
absent from the device config; never writes after a failed read.
