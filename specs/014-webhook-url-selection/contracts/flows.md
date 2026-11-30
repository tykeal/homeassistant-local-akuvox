<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Contract: Config Flow and Options Flow

## Config flow `async_step_webhook`

Schema: `webhook_enabled` (bool) + `webhook_url_schema(defaults)` where
defaults come from the submitted input on re-render, else `self._data`.

On submit:

1. `err = validate_webhook_url_input(user_input)`; on error show the form
   with `errors["base"] = err`.
2. Store `webhook_url_mode` and `webhook_custom_url` in `self._data`.
3. If enabled: `webhook_id = secrets.token_hex(32)`;
   `err = check_webhook_url_available(hass, webhook_id, settings)` → form
   error; else push the enable payload built with `url_settings=settings`
   (failure → `webhook_push_failed`, unchanged). Disabled: no push.
4. Create the entry with the stored values.

## Options flow `async_step_init` / `_async_handle_webhook_change`

Schema: existing fields + `webhook_url_schema(current)`.

On submit (after host/auth checks):

1. `err = validate_webhook_url_input(user_input)` → form error.
2. `old = webhook_url_settings(current)`, `new = webhook_url_settings(user_input)`.
3. `push = was_enabled != now_enabled or (was_enabled and now_enabled and old != new)`.
   No push → preserve webhook ID/enabled exactly as today; return `None`.
4. Resolve or generate the webhook ID (unchanged).
5. If `now_enabled`: `check_webhook_url_available(hass, id, new)` → return the
   error before cancelling reconciliation or contacting the device.
6. Cancel in-flight reconciliation, push enable payload
   (`url_settings=new`, detected optional keys) or
   `build_disable_payload(optional_keys)`; on failure resume reconciliation
   when allowed (feature 013 semantics) and return `webhook_push_failed`.
7. Save: `async_create_entry(data=user_input)` stores mode and custom URL.

## Entry removal (`async_remove_entry`)

Uses `build_disable_payload(optional_keys)`; no URL generation. All other
behavior unchanged.

## Strings (`strings.json`, `translations/en.json`)

- `config.step.webhook.data` / `data_description`: `webhook_url_mode`,
  `webhook_custom_url`.
- `options.step.init.data` / `data_description`: same two fields.
- `config.error` and `options.error`: `invalid_webhook_url`,
  `webhook_url_unavailable`. `options.error` is created and also lists the
  errors the options flow already returns (`invalid_host`, `invalid_auth`,
  `webhook_push_failed`), which currently lack translations.
- `selector.webhook_url_mode.options`: `auto`, `internal`, `external`,
  `custom` labels.
