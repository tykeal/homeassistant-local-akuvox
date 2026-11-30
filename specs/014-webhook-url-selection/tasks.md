<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

# Tasks: Webhook URL Selection

**Input**: Design documents from `/specs/014-webhook-url-selection/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md,
quickstart.md, and contracts/

**Tests**: Required. The constitution mandates code-level TDD, so each
behavior change is preceded by a failing test in the named test file.
Coverage must remain at 100% (`fail_under = 100`).

**Organization**: Tasks are dependency-ordered and grouped by user story.
The MVP is US1 (URL generation per mode); US2 adds flow validation and
form errors; US3 pushes on selection change; US4 generalizes load-time
reconciliation. Polish covers docs, the release note, and validation.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel after prerequisites (different files or
  independent checks).
- **[Story]**: User story from `spec.md` (US1–US4) or cross-cutting work
  (no label).
- Each task names exact paths and maps to functional requirements (FR) and
  success criteria (SC).

## Path Conventions

- **Integration**: `custom_components/local_akuvox/`
- **Tests**: `tests/`
- **Spec docs**: `specs/014-webhook-url-selection/`

______________________________________________________________________

## Phase 1: Foundation (constants, URL helpers, payload builders)

**Purpose**: Add the option constants, the `webhook_url.py` module, and
mode-aware payload builders while keeping `auto` payloads byte-identical.

### Tests (Phase 1)

- [x] T001 Retarget the autouse `mock_webhook_url` fixture in
  `tests/conftest.py` and the four `tests/test_webhook.py` patches of
  `custom_components.local_akuvox.webhook.async_generate_url` to
  `custom_components.local_akuvox.webhook_url.async_generate_url` (plan
  design note 8). Keep the mock's `**kw` signature so mode kwargs are
  accepted, and make it mode-aware (return a distinct internal base when
  `allow_external=False` and a distinct external base when
  `allow_internal=False`, else today's `MOCK_WEBHOOK_BASE`) so flow tests
  can tell modes apart. This retarget lands together with T006/T007 (the
  suite cannot pass while the patch target is missing or unused).
- [x] T002 [P] [US1] Add failing tests in `tests/test_webhook_url.py` for
  `normalize_custom_url()`: every valid and invalid row of the
  data-model normalization table (trailing slash, path prefix, case,
  IPv6, empty port, whitespace trim; empty, non-http scheme, no host,
  out-of-range/zero/non-numeric port, malformed IPv6, credentials incl.
  empty userinfo, query, fragment, inner whitespace, non-string input).
  Covers FR-005.
- [x] T003 [P] [US1] Add failing tests in `tests/test_webhook_url.py` for
  `webhook_url_settings()` (missing/unknown mode → `auto`; `custom_url`
  only for `custom`) and `generate_webhook_url()` asserting the exact
  `async_generate_url` kwargs per mode (`auto` unchanged; `internal`
  `allow_external=False, allow_ip=True`; `external`
  `allow_internal=False, allow_ip=True`) and `custom` →
  normalized base + `/api/webhook/<id>`; `NoURLAvailableError`
  propagates. Covers FR-001 through FR-004.
- [x] T004 [P] [US1] Add failing tests in `tests/test_webhook.py` for
  `build_action_urls(..., url_settings=...)` (`None`/`auto` payload equal
  to the pre-feature payload; `custom` URLs use the custom base; optional
  keys preserved), `build_disable_payload()` equal to the disable half
  of `build_action_urls()` for no/one/both call keys without calling
  `async_generate_url`, the mode-neutral HTTP warning for `http` custom
  URLs and no warning for `https`, and that `NoURLAvailableError` is
  re-raised without an error log. Covers FR-009 through FR-011, SC-002.

### Implementation (Phase 1)

- [x] T005 Add `CONF_WEBHOOK_URL_MODE`, `CONF_WEBHOOK_CUSTOM_URL`,
  `WEBHOOK_URL_MODE_*`, `WEBHOOK_URL_MODES`, and
  `DEFAULT_WEBHOOK_URL_MODE` to `custom_components/local_akuvox/const.py`.
  Covers FR-001, FR-002.
- [x] T006 Create `custom_components/local_akuvox/webhook_url.py` (SPDX
  header) with `InvalidWebhookUrlError`, `WebhookUrlSettings`,
  `DEFAULT_WEBHOOK_URL_SETTINGS`, `normalize_custom_url`,
  `webhook_url_settings`, and `generate_webhook_url` per
  `contracts/webhook-url.md`. Covers FR-001 through FR-005.
- [x] T007 Update `custom_components/local_akuvox/webhook.py`: add the
  `url_settings` keyword to `build_action_urls()`, generate through
  `generate_webhook_url()`, re-raise `NoURLAvailableError`/
  `InvalidWebhookUrlError` without logging, make the HTTP warning
  mode-neutral, and add `build_disable_payload()` used for the disable
  half. Covers FR-009 through FR-011, FR-014.

**Checkpoint**: `uv run pytest tests/test_webhook_url.py
tests/test_webhook.py -q` green; other suites unchanged.

______________________________________________________________________

## Phase 2: User Stories 1 & 2 — Choose the URL, Clear Errors (P1)

**Goal**: Both flows offer the option, validate it, store it, and show
form errors instead of pushing or saving unusable choices.

### Tests (Phase 2)

- [x] T008 [P] [US2] Add failing tests in `tests/test_webhook_url.py` for
  `validate_webhook_url_input()` (normalizes in place, ignores invalid
  custom text when mode is not `custom`, returns `invalid_webhook_url`),
  `check_webhook_url_available()` (`NoURLAvailableError` →
  `webhook_url_unavailable`, invalid custom → `invalid_webhook_url`,
  success → `None`), and `webhook_url_schema()` defaults (unknown stored
  mode renders as `auto`). Covers FR-005 through FR-007.
- [x] T009 [P] [US1] [US2] Add failing tests in `tests/test_config_flow.py`
  for the webhook step: enabled + `internal`/`custom` → pushed payload
  uses that URL and entry data stores mode and normalized custom URL;
  disabled + `custom` → stored without push; invalid custom →
  `invalid_webhook_url`, no push, re-rendered form keeps the submitted
  values; `NoURLAvailableError` → `webhook_url_unavailable`, no device
  session opened; default submission (no mode) → `auto`, payload
  unchanged. Covers FR-006, FR-007, FR-009, US3 scenarios 5–7.
- [x] T010 [P] [US2] Add failing tests in `tests/test_options_flow.py`:
  enabling webhooks (off→on) with `internal` and with `custom` → the
  pushed URLs use that mode's base (SC-001); enabling with an unavailable
  selected URL → `webhook_url_unavailable`, no push, reconcile not
  cancelled; invalid custom URL → `invalid_webhook_url` regardless of
  enabled state; form re-render keeps submitted values. Covers FR-007,
  FR-009, SC-001.
- [x] T011 [P] Add a test in `tests/test_init.py` asserting
  `async_remove_entry` pushes the disable payload without generating a
  URL (generation patched to raise `NoURLAvailableError` still yields a
  successful blanking push). Covers FR-010.

### Implementation (Phase 2)

- [x] T012 [US2] Add `validate_webhook_url_input()`,
  `check_webhook_url_available()`, and `webhook_url_schema()` to
  `custom_components/local_akuvox/webhook_url.py` (dropdown
  `SelectSelector` with `translation_key="webhook_url_mode"`). Covers
  FR-005 through FR-007.
- [x] T013 [US1] [US2] Update `async_step_webhook` and
  `_async_push_webhook_config` in
  `custom_components/local_akuvox/config_flow.py` per
  `contracts/flows.md` (validate, store, pre-resolve, push with
  `url_settings`). Covers FR-006, FR-007, FR-009.
- [x] T014 [US2] Add the schema fields and validation call to
  `custom_components/local_akuvox/options_flow.py`; pass the submitted
  `url_settings` to the enable push; when an enable push will occur,
  check availability after the webhook ID is resolved and before
  cancelling reconciliation or opening a device session; use
  `build_disable_payload()` for disable pushes. Covers FR-006, FR-007,
  FR-009, FR-010.
- [x] T015 Use `build_disable_payload()` in `async_remove_entry`
  (`custom_components/local_akuvox/__init__.py`). Covers FR-010.
- [x] T016 [P] Add fields, data descriptions, `selector.webhook_url_mode`
  labels, `config.error` entries, and a new `options.error` block
  (`invalid_webhook_url`, `webhook_url_unavailable`, plus the existing
  `invalid_host`, `invalid_auth`, `webhook_push_failed`) to
  `custom_components/local_akuvox/strings.json` and
  `custom_components/local_akuvox/translations/en.json`. Covers FR-007.

**Checkpoint**: `uv run pytest tests/test_config_flow.py
tests/test_options_flow.py tests/test_init.py -q` green.

______________________________________________________________________

## Phase 3: User Story 3 — Push When the Choice Changes (P1)

### Tests (Phase 3)

- [x] T017 [US3] Add failing tests in `tests/test_options_flow.py`:
  webhooks stay enabled and mode changes (`auto`→`internal`) → one
  enable push using the new URL, including exposed call keys, reconcile
  cancelled first; custom URL changes in `custom` mode → push; stored
  entry without mode + submitted `auto` → no push; custom URL differing
  only by trailing slash or case → no push; custom text changed while
  mode is not `custom` → no push; webhooks stay disabled and mode
  changes → no push, options saved; unchanged enabled save never calls
  URL generation or opens a device session; push failure →
  `webhook_push_failed`, nothing saved, reconcile resumed when allowed.
  Covers FR-008, SC-003, US3 scenarios 1–4 and 6.

### Implementation (Phase 3)

- [x] T018 [US3] Extend `_async_handle_webhook_change` in
  `custom_components/local_akuvox/options_flow.py` with the
  settings-change push decision (`contracts/flows.md` step 3); the
  availability check from T014 runs only when that decision is true and
  webhooks are being enabled or stay enabled, after the webhook ID is
  resolved and before reconciliation is cancelled. Keep the file under
  the aislop 440-line flag (move helpers into `webhook_url.py` if
  needed). Covers FR-008, FR-009.

**Checkpoint**: `uv run pytest tests/test_options_flow.py -q` green.

______________________________________________________________________

## Phase 4: User Story 4 — Keep Devices in Sync at Load (P2)

### Tests (Phase 4)

- [x] T019 [US4] Add failing tests in a new `tests/test_action_url_sync.py`
  for `async_reconcile_action_urls()`: base and call keys differing →
  one write with only differing keys (no `Enable`/`Method`); no call
  keys exposed but stale base keys → one write with only base keys;
  all match →
  no write; keys absent from config (base and call) → skipped; entry in
  `internal`/`custom` mode → expected URLs use that mode (options
  override data); config read failure → no write;
  `NoURLAvailableError` → single warning, no error traceback, no write;
  `AkuvoxUnsupportedError` → reported; info log contains only the
  masked webhook ID. Move the feature 013 reconcile tests from
  `tests/test_webhook.py` into `tests/test_action_url_sync.py` and
  rewrite them for the new contract (invert
  `test_reconcile_skips_when_keys_missing`, which expects no payload
  build without call keys; update the log text asserted by
  `test_reconcile_swallows_errors`). Covers FR-012 through FR-014,
  SC-004.
- [x] T020 [P] [US4] Update/add setup tests in `tests/test_init.py`:
  webhook enabled → reconcile writes differing base keys; webhook
  disabled → no read/write; reconcile failure → entry `LOADED`.
  Covers FR-012, FR-013.

### Implementation (Phase 4)

- [x] T021 [US4] Replace `async_reconcile_optional_action_urls` with
  `async_reconcile_action_urls` in
  `custom_components/local_akuvox/action_url_sync.py` per
  `contracts/reconciliation.md`, keeping `schedule_reconcile_task` /
  `async_cancel_reconcile_task` semantics and updating log wording.
  Covers FR-012 through FR-014.

**Checkpoint**: Full `uv run pytest tests/ -x -q` green at 100% coverage.

______________________________________________________________________

## Phase 5: Polish & Cross-Cutting

- [x] T022 [P] Update `README.md` (configuration table and "Webhook
  Events"), `wiki/Webhook-Events.md`, and `wiki/Configuration.md`: the
  Webhook URL option and modes, custom URL rules (scheme, host, port,
  path prefix, no credentials/query), the HTTP warning, load-time sync of
  all managed keys, and that unchanged options saves do not resync.
  Covers FR-015.
- [x] T023 [P] Add a Reno release note under `releasenotes/notes/`
  (`uv run reno new webhook-url-selection` or equivalent) with a
  `features` entry describing the option and a prominent `upgrade`
  entry warning that existing installs default to Automatic and that
  load-time sync replaces hand-edited device Action URLs with the
  Automatic URL at the first load after upgrading; choose Internal or
  Custom to keep a local URL. Covers FR-016.
- [x] T024 Run `uv run pytest tests/ -x -q`,
  `uv run ruff check custom_components/ tests/`,
  `uv run ruff format --check custom_components/ tests/`, and
  `uv run pre-commit run --all-files`; fix any findings. Covers SC-005.
- [x] T025 Mark tasks complete in this file in a separate
  `Docs(tasks): Mark 014 task list complete` commit.

______________________________________________________________________

## Dependencies & Execution Order

- Phase 1 → Phase 2 → Phase 3 → Phase 4 → Phase 5.
- T001 is applied with T006/T007 (see T001). Within each phase, tests (T002–T004,
  T008–T011, T017, T019–T020) precede their implementation tasks.
- T005 precedes T006; T006 precedes T007, T012, and T021. T012 precedes
  T013 and T014. T014 precedes T018.
- T022 and T023 may run in parallel after Phase 4.

## Commit Plan (implementation PR)

1. `Feat(webhook): Add selectable webhook URL mode` — code and tests
   (T001–T021), body `Closes #366`.
2. `Docs(webhook): Document webhook URL selection` — README, wiki, and
   release note (T022–T023).
3. `Docs(tasks): Mark 014 task list complete` — this file only (T025).
