<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Research: Webhook URL Selection

**Feature**: 014-webhook-url-selection **Date**: 2026-11-30
**Status**: Complete

## Verified facts (Home Assistant 2026.10.4 in `.venv`)

### `homeassistant.components.webhook`

- `async_generate_url(hass, webhook_id, allow_internal=True,
  allow_external=True, allow_ip=None, prefer_external=True)` returns
  `get_url(hass, allow_internal=..., allow_external=..., allow_cloud=False,
  allow_ip=..., prefer_external=...) + async_generate_path(webhook_id)`.
- `async_generate_path(webhook_id)` returns `/api/webhook/<webhook_id>`.
- Cloud URLs are never produced (`allow_cloud=False`).

### `homeassistant.helpers.network.get_url`

- `allow_ip=None` becomes `not hass.config.api.use_ssl` (IP URLs allowed only
  when Home Assistant does not serve TLS itself).
- `prefer_external=True` with both allowed: try external, then internal.
- Internal resolution: configured `internal_url` (subject to `allow_ip`),
  else the detected `http://<local_ip>:<port>` when `allow_ip` and Home
  Assistant does not serve TLS and the IP is not loopback.
- External resolution: configured `external_url` (subject to `allow_ip`),
  then cloud (disabled here).
- Failure raises `homeassistant.helpers.network.NoURLAvailableError`
  (a `HomeAssistantError`).

## Decisions

| Topic | Decision | Rationale | Alternatives rejected |
| ----- | -------- | --------- | --------------------- |
| Option storage | `webhook_url_mode`, `webhook_custom_url` in entry data/options | Matches every other setting; options override data | Separate store (unnecessary) |
| Default/migration | Missing or unknown mode → `auto` | Spec FR-001; no migration step or version bump | Config entry migration (no benefit) |
| `auto` call | Exactly today's `async_generate_url(hass, id, allow_external=True, allow_internal=True)` | SC-002 byte-identical payloads | Passing `allow_ip` (could change auto results) |
| `internal`/`external` | Disable the other side, `allow_ip=True` | User explicitly chose; IP-address internal URLs are the #366 use case even when HA serves TLS | Default `allow_ip` (would reject `https://192.168.x.y`) |
| Custom URL | Base URL (scheme/host/port/path prefix) + `async_generate_path` | Reverse proxy sub-paths work; webhook path stays HA's | Full URL including webhook ID (error-prone, leaks ID into stored option) |
| Custom validation | `urlsplit`; http/https; host; valid non-zero port; no creds/query/fragment/whitespace; lowercase scheme+host; strip trailing `/` | Predictable, comparable values; no secrets stored in the option | `vol.Url()` (accepts creds/query, no normalization) |
| Form | Single form, optional custom field validated only for `custom` | Options flow is one step that validates and pushes; simpler state | Follow-up step for custom (extra state, hides field) |
| Selector | `SelectSelector` dropdown with `translation_key` | Translated mode labels | `vol.In` (untranslated raw values) |
| Unavailable URL | Pre-resolve before enable push → `webhook_url_unavailable` | Clear error; nothing pushed or saved; no traceback | Letting the push fail with `webhook_push_failed` (misleading) |
| Disable payload | URL-independent `build_disable_payload` | Disable/removal must not depend on URL availability | Keep generating a URL for disable (can now fail in `internal`/`external`) |
| Options push | Push on enable change or settings change while enabled | Spec FR-008 | Always push on save (unneeded device writes) |
| Reconciliation | Generalize to all managed keys present in config | Owner chose full sync | Base keys only on explicit change (spec 013 behavior) |
| File layout | New `webhook_url.py`; no new aislop exemptions | `options_flow.py` near the 440-line flag; shared helpers avoid duplication | Growing `webhook.py`/flows |

## Risks

- **Read-back equality** for base keys (their templates contain `$`
  variables) is not verified on hardware. If a device escapes stored values,
  every load rewrites all base keys (harmless but noisy). Owner verifies
  before release (quickstart).
- **Hand-edited URLs** are replaced on the first load after upgrade for
  entries left on `auto`. Mitigated by the release note warning and docs.
- **Detected IP fallback** means `internal` resolves to the detected local IP
  when no internal URL is set; the device must be able to reach it.
