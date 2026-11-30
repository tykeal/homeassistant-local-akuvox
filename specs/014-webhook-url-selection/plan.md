<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Implementation Plan: Webhook URL Selection

**Branch**: `docs/014-webhook-url-selection-plan` | **Date**: 2026-11-30 |
**Spec**: [spec.md](./spec.md) **Input**: Feature specification from
`/specs/014-webhook-url-selection/spec.md`

## Summary

Add a webhook URL mode option (`auto` default, `internal`, `external`,
`custom`) plus a custom base URL. A new `webhook_url.py` module owns the mode
constants handling, custom URL normalization/validation, URL generation per
mode, and the shared form fields. `build_action_urls()` gains a
`url_settings` argument (default `auto`, byte-identical to today) and a new
URL-independent `build_disable_payload()` is used for every disable push. The
config flow webhook step and the options flow show the fields, validate the
custom URL, pre-resolve the URL before an enable push (mapping
`NoURLAvailableError` to `webhook_url_unavailable`), and the options flow
also pushes when the effective selection changes while webhooks stay enabled.
Load-time reconciliation in `action_url_sync.py` is generalized from the call
keys to all managed Action URL keys present in the device config.

## Technical Context

**Language/Version**: Python >=3.14.2 (CI on 3.14)
**Primary Dependencies**: Home Assistant custom integration APIs
(`homeassistant.components.webhook.async_generate_url` /
`async_generate_path`, `homeassistant.helpers.network.NoURLAvailableError`,
`homeassistant.helpers.selector.SelectSelector`), `pylocal-akuvox`
(`get_device_config()`, `set_device_config()`)
**Storage**: Two new keys in config entry data (config flow) and options
(options flow): `webhook_url_mode`, `webhook_custom_url`. Read with options
taking precedence over data, as for every other setting. No migration;
missing mode means `auto`.
**Testing**: pytest + pytest-homeassistant-custom-component, `fail_under =
100` coverage, interrogate 100, ruff, mypy, reuse, markdownlint, gitlint,
codespell, aislop (pre-commit)
**Target Platform**: Home Assistant custom integration
`custom_components/local_akuvox`
**Project Type**: Single-project Python custom component
**Performance Goals**: No new device requests in flows beyond today's pushes
(an extra push only when the selection changes). Reconciliation keeps one
config read per load and at most one write, only when keys differ; it never
blocks setup.
**Constraints**: `auto` payloads byte-identical to today; disable never needs
a URL; never log unmasked webhook IDs/URLs; never touch `Enable`/`Method` in
reconciliation; `options_flow.py` and `action_url_sync.py` stay under the
aislop 440-line flag (no new file-size exemptions).
**Scale/Scope**: One new module, constants, two flow updates, payload builder
update, reconciliation generalization, strings/translations, docs, Reno note,
tests. Closes #366.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
| --------- | ------ | ----- |
| I. Code Quality (NON-NEGOTIABLE) | PASS | New module is typed and documented with SPDX headers; validation split into small helpers to stay below C901 10 and aislop function limits. |
| II. Test-Driven Development (NON-NEGOTIABLE) | PASS | Tests first for normalization, generation per mode, flow errors, push-on-change, config flow storage, and reconciliation branches. |
| III. User Experience Consistency | PASS | Translated selector, actionable form errors, sensible default (`auto`) that preserves current behavior; release note warns about load-time sync replacing hand-edited URLs. |
| IV. Performance Requirements | PASS | Reconciliation stays a cancellable background task writing only differing keys. |
| V. Atomic Commits & Compliance (NON-NEGOTIABLE) | PASS | This stage is docs-only. Implementation: Feat (code+tests), Docs (README/wiki + Reno), and a separate `Docs(tasks)` commit. |
| VI. Phased Development | PASS | Phases: foundation (constants, `webhook_url.py`, payload builders), US1/US2 flows, US3 options push, US4 reconciliation, polish. Each ends green. |

**Gate Result**: PASS. Phase 1 re-check: PASS — one new configuration
surface with a backward-compatible default, no new dependencies.

## Project Structure

### Documentation (this feature)

```text
specs/014-webhook-url-selection/
├── spec.md                  # Merged Stage 1 source of truth
├── plan.md                  # This file
├── research.md              # Phase 0 decisions
├── data-model.md            # Phase 1 options, settings, payloads
├── quickstart.md            # Phase 1 developer + owner verification
└── contracts/
    ├── webhook-url.md       # settings, normalization, generation, payloads
    ├── flows.md             # config flow + options flow behavior
    └── reconciliation.md    # generalized load-time reconciliation
```

### Source Code (repository root)

```text
custom_components/local_akuvox/
├── const.py            # CONF_WEBHOOK_URL_MODE, CONF_WEBHOOK_CUSTOM_URL,
│                       # WEBHOOK_URL_MODE_* and WEBHOOK_URL_MODES,
│                       # DEFAULT_WEBHOOK_URL_MODE
├── webhook_url.py      # NEW: WebhookUrlSettings, InvalidWebhookUrlError,
│                       # normalize_custom_url, webhook_url_settings,
│                       # generate_webhook_url, validate_webhook_url_input,
│                       # check_webhook_url_available, webhook_url_schema
├── webhook.py          # build_action_urls(url_settings=...), mode-neutral
│                       # HTTP warning, build_disable_payload(optional_keys)
├── action_url_sync.py  # async_reconcile_action_urls (all managed keys);
│                       # schedule_reconcile_task uses it
├── config_flow.py      # webhook step fields, validation, storage, push
├── options_flow.py     # fields, validation, push on selection change,
│                       # disable via build_disable_payload
├── __init__.py         # async_remove_entry uses build_disable_payload
├── strings.json        # fields, selector options, new errors
└── translations/en.json

tests/
├── conftest.py           # auto-mock retargeted to webhook_url
├── test_webhook_url.py    # NEW: normalization + generation per mode
├── test_webhook.py        # build_action_urls url_settings, disable payload,
│                          # HTTP warning per mode
├── test_action_url_sync.py  # NEW: full reconciliation (existing 013
│                          # reconcile tests in test_webhook.py are updated)
├── test_config_flow.py    # mode storage/push/errors
├── test_options_flow.py   # push on change, no push unchanged, errors
└── test_init.py           # removal disable without URL generation

README.md, wiki/Webhook-Events.md, wiki/Configuration.md
releasenotes/notes/<slug>.yaml
```

**Structure Decision**: Put URL selection logic in a new `webhook_url.py`.
`webhook.py` already carries an aislop file-size exemption and
`options_flow.py` (363 lines) must stay below the 440-line flag, so shared
schema fields and validation helpers live in the new module and both flows
call them. Reconciliation stays in `action_url_sync.py`.

## Design Notes

1. **Form design (single form, conditional validation).** Both flows show the
   mode as a `SelectSelector` (dropdown, `translation_key="webhook_url_mode"`)
   and an always-visible optional `webhook_custom_url` text field validated
   only when mode is `custom`. Rationale: the options flow is a single-step
   form whose submit both validates and pushes; a follow-up step would need to
   carry the half-submitted options across steps, re-run the push decision
   after the second step, and would hide the URL when the user only edits it.
   Many core integrations use the same "optional field validated by another
   field" pattern, and the field description explains it is used only for
   `custom`. The custom URL is kept when another mode is chosen so switching
   back pre-fills it.
2. **Mode semantics.** `auto` → `async_generate_url(hass, id,
   allow_external=True, allow_internal=True)` (unchanged call). `internal` →
   `allow_external=False, allow_internal=True, allow_ip=True`. `external` →
   `allow_internal=False, allow_external=True, allow_ip=True`. `custom` →
   normalized base + `async_generate_path(id)`. `async_generate_url` always
   passes `allow_cloud=False`, so cloud URLs are never used. Explicit modes set
   `allow_ip=True` because Home Assistant otherwise rejects IP-address URLs
   when it serves TLS itself, which is exactly the local-IP case in #366.
3. **Custom URL validation.** `urllib.parse.urlsplit`; reject empty input,
   whitespace inside the value, schemes other than `http`/`https`, missing
   host, invalid or zero port, credentials, `?` or `#` anywhere. Lowercase the
   scheme and host, keep the port, keep the path prefix, strip trailing `/`.
   IPv6 hosts are re-bracketed.
4. **Pre-resolution.** Before opening the device session for an enable push,
   flows call `check_webhook_url_available()` which calls
   `generate_webhook_url()` and maps `NoURLAvailableError` to
   `webhook_url_unavailable`. So nothing is pushed or saved, and no traceback
   is logged for a configuration choice. `build_action_urls()` keeps its
   existing log-and-reraise path for unexpected errors.
5. **Disable payload.** `build_disable_payload(optional_keys)` returns
   `Enable=0`, `Method=""`, and blanks for the base keys plus supported
   optional keys — the same dict `build_action_urls()` returns today. Options
   disable and entry removal use it, so an unavailable URL can no longer block
   cleanup. `build_action_urls()` builds its disable half with the same helper.
6. **Options push decision.** `push = was_enabled != now_enabled or (now_enabled
   and was_enabled and old_settings != new_settings)` where settings are
   `WebhookUrlSettings(mode, custom_url-or-None)` computed from the merged
   current config and from the validated submission. Reconcile cancellation
   and resume semantics from feature 013 apply unchanged to the new push.
7. **Reconciliation.** `async_reconcile_action_urls()` reads the config once
   (any read failure → warning, return; nothing written), detects supported
   optional keys, builds the enable payload for the entry's settings, and
   writes `{key: expected}` for every non-`Enable`/`Method` key in that payload
   that is present in the device config and differs. URL generation errors
   (including `NoURLAvailableError`) are caught by the generic handler and
   logged by type name only; `build_action_urls()` no longer logs a
   traceback for `NoURLAvailableError`/`InvalidWebhookUrlError`.
8. **Test fixtures.** `tests/conftest.py` auto-mocks
   `custom_components.local_akuvox.webhook.async_generate_url`, and four
   `tests/test_webhook.py` tests patch the same target. Because generation
   moves to `webhook_url.py`, the shared mock and those patches MUST target
   `custom_components.local_akuvox.webhook_url.async_generate_url` (and the
   new module's `async_generate_path` stays real). Without this the test
   `hass` has no URLs and every enable test would hit
   `webhook_url_unavailable`.
9. **Options reload.** Home Assistant only calls the update listener (and so
   reloads the entry) when the saved options differ from the stored ones.
   The first save on a pre-feature entry adds the two new keys and reloads;
   a later save with identical values neither pushes nor reloads. Docs MUST
   NOT tell users to resubmit unchanged options to resync; reloading the
   integration (or restarting Home Assistant) triggers load-time sync.
10. **Logging.** The HTTP warning becomes mode-neutral: "Webhook URL uses HTTP
   (not HTTPS). PINs may be transmitted in plaintext. Use an HTTPS URL for
   webhooks." Custom URLs and generated URLs are never logged; only the masked
   webhook ID and key counts.

## Complexity Tracking

No constitution violations planned. If the options flow's
`_async_handle_webhook_change` grows past C901 10, the settings-change decision
moves into a pure helper in `webhook_url.py`.

<!-- markdownlint-enable MD013 -->
