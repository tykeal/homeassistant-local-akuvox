<!--
SPDX-FileCopyrightText: 2026 Andrew Grimberg <tykeal@bardicgrove.org>
SPDX-License-Identifier: Apache-2.0
-->

<!-- markdownlint-disable MD013 -->

# Quickstart: Webhook URL Selection

**Feature**: 014-webhook-url-selection

## Developer validation

```bash
uv run pytest tests/ -x -q
uv run ruff check custom_components/ tests/
uv run ruff format --check custom_components/ tests/
uv run pre-commit run --all-files
```

Focused suites:

```bash
uv run pytest tests/test_webhook_url.py tests/test_webhook.py \
  tests/test_action_url_sync.py tests/test_config_flow.py \
  tests/test_options_flow.py tests/test_init.py -q
```

## Owner verification (before release)

1. With webhooks enabled and both HA URLs set, open the integration options,
   choose **Internal**, submit, and confirm the device's Action URLs now start
   with the internal URL.
2. Choose **Custom** with `http://<ha-ip>:8123/` and confirm the stored value
   has no trailing slash and the device URLs use it.
3. Choose **External** with no external URL configured and confirm the form
   error appears and nothing changes on the device.
4. Edit one relay Action URL on the device, reload the integration, and
   confirm only that key is rewritten (debug log shows one update) and a
   second reload writes nothing (read-back equality for base keys).
