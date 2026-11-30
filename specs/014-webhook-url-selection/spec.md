<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

# Feature Specification: Webhook URL Selection

**Feature Branch**: `014-webhook-url-selection`
**Created**: 2026-11-30
**Status**: Draft
**Input**: User description: "GitHub issue #366: let the user choose which
Home Assistant URL is written into the device Action URLs (automatic,
internal, external, or a custom base URL), push the new URLs when the choice
changes, and keep every managed Action URL on the device in sync when the
integration loads."

This feature extends the webhook endpoint (feature 004) and the call webhook
events (feature 013). Today the integration always writes the URL returned by
`async_generate_url(hass, webhook_id, allow_external=True,
allow_internal=True)`, which prefers Home Assistant's external URL and falls
back to the internal URL. Users whose devices cannot reach the external URL
(for example a cloud or reverse-proxy hostname that the device cannot resolve
or route to) must hand-edit every Action URL on the device, and those edits
are lost whenever the integration pushes again.

## Clarifications

### Session 2026-11-30

- Q: Which URL modes are offered? → A: `auto` (today's behavior), `internal`
  (Home Assistant internal URL only), `external` (Home Assistant external URL
  only), and `custom` (a user-entered base URL).
- Q: What is the default? → A: `auto`, for new setups and for existing
  entries that have no stored value. A missing value is treated as `auto`;
  no config entry migration is needed.
- Q: Where is the option offered? → A: In the options flow and in the initial
  config flow's webhook step.
- Q: May a custom URL include a path prefix? → A: Yes, so Home Assistant can
  be reached behind a reverse proxy sub-path. The webhook path
  (`/api/webhook/<id>`) is appended after the prefix.
- Q: What happens when the selected Home Assistant URL is not configured? →
  A: The flow shows a form error and saves nothing.
- Q: When are new URLs pushed? → A: When webhooks are enabled or disabled (as
  today) and, while webhooks stay enabled, when the effective URL selection
  changes. Unchanged settings push nothing.
- Q: How are existing devices brought in line? → A: Full load-time
  synchronization. When an entry loads with webhooks enabled, every Action
  URL key the integration manages (the ten base keys plus supported call keys)
  that the device exposes is compared with the expected URL for the selected
  mode, and only differing keys are written.
- Q: What about users who hand-edited device Action URLs? → A: Existing
  entries default to `auto`, so the first load after upgrading replaces
  hand-edited URLs with the automatic URL. The release note MUST warn about
  this prominently and tell users to choose `internal` or `custom` to keep a
  local URL.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Choose the Webhook URL (Priority: P1)

As a Home Assistant user whose Akuvox device can only reach Home Assistant on
the local network, I can choose the internal URL (or enter a URL the device
can reach) so the device sends webhooks to an address it can use, without
hand-editing the device.

**Why this priority**: This is the request in issue #366 and the owner's own
need.

**Independent Test**: With mocked Home Assistant internal and external URLs,
build the enable payload for each mode and assert every Action URL starts
with the expected base URL followed by `/api/webhook/<id>`.

**Acceptance Scenarios**:

1. **Given** both internal and external URLs are configured, **When** mode is
   `auto`, **Then** the Action URLs use the external URL (today's behavior).
1. **Given** no external URL is configured, **When** mode is `auto`,
   **Then** the Action URLs use the internal URL, or Home Assistant's
   detected local IP URL when no internal URL is set (today's behavior).
1. **Given** both URLs are configured, **When** mode is `internal`, **Then**
   the Action URLs use the internal URL.
1. **Given** both URLs are configured, **When** mode is `external`, **Then**
   the Action URLs use the external URL.
1. **Given** mode is `custom` with `http://192.168.1.10:8123/`, **When** the
   payload is built, **Then** the Action URLs start with
   `http://192.168.1.10:8123/api/webhook/<id>` (trailing slash removed).
1. **Given** mode is `custom` with `https://example.com/ha`, **When** the
   payload is built, **Then** the Action URLs start with
   `https://example.com/ha/api/webhook/<id>`.
1. **Given** any mode, **When** the chosen URL uses `http`, **Then** the
   existing HTTP warning (PINs travel in the URL) is logged.

______________________________________________________________________

### User Story 2 - Clear Errors for Unusable Choices (Priority: P1)

As a user configuring the integration, I get a clear form error when my URL
choice cannot be used, instead of a saved setting that breaks webhooks.

**Why this priority**: A silently broken URL would stop all webhook events.

**Independent Test**: Submit the options form with mode `external` while Home
Assistant has no external URL and assert the form is shown again with the
`webhook_url_unavailable` error and nothing is pushed or saved.

**Acceptance Scenarios**:

1. **Given** an enable payload will be pushed, **When** the
   selected Home Assistant URL is unavailable (`NoURLAvailableError`),
   **Then** the form shows `webhook_url_unavailable` and nothing is saved or
   pushed.
1. **Given** mode is `custom`, **When** the custom URL is empty, has a scheme
   other than `http`/`https`, has no host, has an invalid port, or contains
   credentials, a query, or a fragment, **Then** the form shows
   `invalid_webhook_url` and nothing is saved or pushed.
1. **Given** mode is not `custom`, **When** the form is submitted, **Then**
   the custom URL field is ignored and not validated.

______________________________________________________________________

### User Story 3 - Push When the Choice Changes (Priority: P1)

As a user who changes the URL selection in the options flow while webhooks
stay enabled, I want the device updated immediately.

**Why this priority**: Without a push, the change would only reach the device
at the next load.

**Independent Test**: With webhooks enabled, submit the options form with a
different mode and assert `set_device_config()` receives the enable payload
for the new URL; submit again with unchanged settings and assert the options
flow itself pushes nothing (an options save that changes stored options
reloads the entry, which runs load-time sync, User Story 4).

**Acceptance Scenarios**:

1. **Given** webhooks stay enabled, **When** the mode changes, **Then** the
   enable payload for the new URL is pushed (including supported call keys).
1. **Given** webhooks stay enabled and mode is `custom`, **When** the custom
   URL changes (after normalization), **Then** the enable payload is pushed.
1. **Given** webhooks stay enabled, **When** the effective selection is
   unchanged (including a missing stored mode versus `auto`, or a custom URL
   that differs only by a trailing slash), **Then** the options flow pushes
   nothing (Home Assistant reloads the entry only when stored options change;
   a reload runs load-time sync).
1. **Given** webhooks stay disabled, **When** the selection changes, **Then**
   nothing is pushed and the selection is saved.
1. **Given** webhooks are enabled in the initial config flow, **When** a mode
   is selected, **Then** the enable payload uses that mode and the mode (and
   custom URL) is stored on the entry.
1. **Given** webhooks are left disabled in the initial config flow, **When**
   the step is submitted, **Then** the selected mode and custom URL are still
   stored (a custom URL is validated only when mode is `custom`), and nothing
   is pushed.
1. **Given** a config flow or options flow form is shown again after an
   error, **When** it renders, **Then** the submitted mode and custom URL are
   kept as the form defaults.
1. **Given** the push fails, **When** the form is submitted, **Then** the
   existing `webhook_push_failed` error is shown and nothing is saved.

______________________________________________________________________

### User Story 4 - Keep Devices in Sync at Load (Priority: P2)

As a user, I want the device's Action URLs to match my selection after Home
Assistant restarts or the integration reloads, even if the URLs were edited on
the device or Home Assistant's URLs changed. (Load-time sync never changes the
Action URL `Enable` flag, so recovering a factory-reset device still requires
toggling webhooks off and on in the options.)

**Why this priority**: Keeps devices correct without manual re-enabling, but
the flows already push on change.

**Independent Test**: Set up a webhook-enabled entry with a mocked device
config where some base and call keys differ from the expected URLs and assert
one `set_device_config()` call containing only those keys.

**Acceptance Scenarios**:

1. **Given** webhooks are enabled, **When** the entry loads and some managed
   keys differ from the expected URLs, **Then** only the differing keys are
   written in a single call.
1. **Given** all managed keys already match, **When** the entry loads,
   **Then** nothing is written.
1. **Given** the device config lacks some base or call keys, **When** the
   entry loads, **Then** those keys are not written.
1. **Given** webhooks are disabled or no webhook ID exists, **When** the entry
   loads, **Then** no read or write occurs.
1. **Given** the config read, URL generation (including
   `NoURLAvailableError`), or write fails, **When** the entry loads, **Then**
   the error is logged (unsupported capabilities are reported through the
   existing repairs helper) and setup still succeeds; nothing is blind-written.

### Edge Cases

- A stored custom URL is kept when the user switches to another mode, so it
  is pre-filled if they switch back; it is only used and validated in
  `custom` mode.
- Entry removal and disabling webhooks blank the Action URLs; the disable
  payload does not depend on any URL, so an unavailable URL never prevents
  cleanup.
- The `Enable` and `Method` keys are never changed by load-time sync.
- Load-time sync runs in the background and is cancelled before the device
  session closes on unload and before an options flow push, exactly as the
  feature 013 reconciliation is.
- Devices that normalize or escape stored Action URLs (for example the `$`
  substitution variables in base-key templates) would be rewritten on every
  load. Exact read-back equality is still an open hardware verification item
  from feature 013 and becomes more important now that the ten base keys are
  synced; the owner verifies it on hardware before release.
- Custom URLs with IPv6 hosts (`http://[fd00::1]:8123`) are accepted.
- Custom URL scheme and host are compared case-insensitively: normalization
  lowercases them, so `HTTPS://HA.local/` and `https://ha.local` are the same
  selection and the HTTP warning is not triggered falsely.
- In `internal` mode with no internal URL configured, Home Assistant falls
  back to its detected local IP URL (when Home Assistant does not serve TLS
  itself), so `internal` rarely reports `webhook_url_unavailable`.
- When Home Assistant serves TLS itself, its URL helper rejects IP-address
  URLs by default. Because the user explicitly chose the mode, `internal` and
  `external` allow IP-address URLs; `auto` keeps today's exact behavior.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The integration MUST support a webhook URL mode option with
  values `auto`, `internal`, `external`, and `custom`, defaulting to `auto`.
  A missing or unrecognized stored value MUST be treated as `auto`.
- **FR-002**: The integration MUST support a custom webhook base URL option
  used only when the mode is `custom`.
- **FR-003**: Mode `auto` MUST generate the URL exactly as today (external
  preferred, internal fallback). Mode `internal` MUST NOT use the external URL.
  Mode `external` MUST NOT use the internal URL. Modes `internal` and
  `external` MUST allow IP-address URLs. Cloud URLs are never used.
- **FR-004**: Mode `custom` MUST use the normalized custom base URL followed
  by the Home Assistant webhook path for the webhook ID.
- **FR-005**: A custom URL MUST be validated: surrounding whitespace trimmed,
  scheme `http` or `https`, a non-empty host, an optional valid port, no
  user credentials, no query string, and no fragment. A path prefix is
  allowed. The scheme and host MUST be lowercased and trailing slashes MUST
  be removed before storage and use.
- **FR-006**: The options flow and the config flow webhook step MUST offer
  the mode (as a translated selector) and the custom URL field.
- **FR-007**: When an enable payload will be pushed, the flows MUST resolve
  the selected URL first; `NoURLAvailableError` MUST produce the
  `webhook_url_unavailable` form error, and an invalid custom URL MUST
  produce the `invalid_webhook_url` form error. In both cases nothing is
  pushed or saved. Error strings MUST be added to `strings.json` and
  `translations/en.json`. A disable push never resolves a URL. A custom URL
  MUST be validated whenever mode `custom` is submitted, even when no push
  occurs.
- **FR-008**: The options flow MUST push the enable payload when webhooks
  remain enabled and the effective URL selection changes, and the options
  flow itself MUST NOT push when it is unchanged. Enable/disable transitions
  keep today's behavior. This does not limit FR-012: when an options save
  changes the stored options, the resulting entry reload runs load-time
  sync.
- **FR-009**: Every enable payload push (config flow, options flow) MUST use
  the selected mode and keep the capability-gated call keys from feature 013.
- **FR-010**: The disable payload (options disable and entry removal) MUST be
  built without generating a URL and MUST blank the same keys as today.
- **FR-011**: The HTTP (not HTTPS) warning MUST apply to the chosen URL in
  every mode, and MUST NOT tell the user to configure an external URL
  specifically.
- **FR-012**: Load-time reconciliation MUST be generalized from the call keys
  to all managed Action URL keys: the ten base keys and the supported call
  keys, each written only when present in the device config and different
  from the expected URL for the selected mode.
- **FR-013**: Reconciliation MUST NOT touch `Enable` or `Method`, MUST skip
  entirely if the device config cannot be read, MUST NOT fail or block entry
  setup, and MUST keep the feature 013 cancellation semantics.
- **FR-014**: Logs MUST NOT contain unmasked webhook IDs or webhook URLs.
- **FR-015**: User documentation (README and the wiki webhook page) MUST
  describe the option, its modes, custom URL rules, and load-time sync.
- **FR-016**: A Reno release note MUST describe the option and prominently
  warn that existing installs default to Automatic and that load-time sync
  replaces hand-edited device Action URLs with the automatic URL at the first
  load after upgrading; users needing a local URL should select Internal or
  Custom.
- **FR-017**: Tests MUST cover URL generation per mode, custom URL
  normalization and validation, `NoURLAvailableError` form errors, options
  push on change and no push when unchanged, config flow mode handling, and
  full reconciliation (differing keys only, absent keys skipped, disabled
  webhooks skipped, errors swallowed). Coverage MUST remain at 100%.

### Key Entities

- **Webhook URL Mode**: The stored option selecting how the base URL is
  chosen (`auto`, `internal`, `external`, `custom`).
- **Custom Webhook URL**: A normalized base URL (scheme, host, optional port,
  optional path prefix, no trailing slash).
- **Managed Action URL Keys**: The ten base relay/input/code keys plus the
  supported optional call keys.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With mode `internal`, every pushed Action URL begins with Home
  Assistant's internal URL even when an external URL is configured.
- **SC-002**: Existing entries without a stored mode produce payloads
  byte-for-byte identical to the pre-feature payloads.
- **SC-003**: Changing the mode while webhooks stay enabled results in exactly
  one enable push from the options flow; resubmitting unchanged settings
  results in no options-flow push (and, since nothing changed, no reload).
- **SC-004**: A webhook-enabled entry whose device already matches performs
  zero configuration writes on load.
- **SC-005**: The full test suite passes with 100% coverage, and ruff, mypy,
  interrogate, aislop, and pre-commit are clean.

## Assumptions & Out of Scope

- No change to the webhook handler, event types, or payloads.
- No per-key URL overrides; one base URL applies to all managed keys.
- No automatic discovery of a URL the device can reach.
- Home Assistant URL changes take effect on the device at the next load (or
  when the option is resubmitted with a change).
- Behavior on physical devices is not verified by this feature's tests.
