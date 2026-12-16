---
name: odoo-testing
description: Write and verify deterministic Odoo tests across Fast Pure-Python/Hoot unit tests, Odoo TransactionCase/HttpCase/Form/access tests, and Playwright/CDP UI probes aligned with AADR-05 and anti-gaming rules.
metadata:
  owner_layer: odoo-stack
  portability: generic+agy
  language: en
---

# Odoo Testing (Two-Tier AADR-05 Proof & Anti-Gaming Standard)

Follow this guide when creating Python tests (`tests/`), pure domain unit/property tests, OWL `@odoo/hoot` tests (`static/tests/`), or Playwright E2E scenarios (`tests/e2e/`).

## 1. Two-Tier Verification Architecture (`AADR-05`)

1. **Fast Tier (Pure Core & Static):**
   - Pure logic in `domain/` runs directly under `pytest` + `hypothesis` with zero Odoo boot, zero DB, and explicit injected clocks/IDs (`no datetime.now()/uuid4()`).
   - Run `uv run odoo-harness verify <module> --scoped --fail-fast --format goal` and `uv run odoo-harness check-loc --mode feature --target <module>`.
2. **Full Tier (Odoo Runtime & UI Probes):**
   - Integration tests run inside PostgreSQL template DBs (`odoo-bin -u <module> --test-enable --stop-after-init`, triggered via `uv run odoo-harness verify <module> --with-runtime` on CI/Docker).
   - UI modules add Playwright E2E + CDP smoke + `axe-core` accessibility & layout telemetry (`CLS <= 0.1`, `p95_scroll_frame_ms <= 16.6`, `0` console/RPC errors, `0` Serious/Critical WCAG 2.2 violations).

## 2. Python Test Conventions (`TransactionCase` / `HttpCase` / `Form`)

- Import every `test_*.py` module in `tests/__init__.py` and decorate test classes with `@tagged("post_install", "-at_install")` (or target tags).
- Use `odoo.tests.common.TransactionCase` / `HttpCase` and `odoo.tests.Form` (`with Form(record) as f:`) so `@api.onchange`, computed defaults, and field modifiers execute realistically.
- **Security & multi-company assertions (`with_user`):** Test positive and negative paths under non-privileged users (`base.group_user`, portal/public users via `HttpCase.url_open`), multi-company isolation (`allowed_company_ids`), and expected `AccessError` / `ValidationError` using `with self.assertRaises(...)`.
- **AC traceability (`SPEC-TRACE-001`):** Reference every `AC-XX` from `docs/02_specs/<module>/ac_contract.json` in the corresponding test method docstring (single-line) or structured test metadata; target `Test SLOC / Source SLOC >= 0.8`.

## 3. Frontend (`@odoo/hoot`) & Playwright E2E Contract

- **Odoo 18.0+ JS unit tests:** Register under `web.assets_unit_tests` in `__manifest__.py` and write `describe` / `test` / `expect` suites importing `@odoo/hoot` + `@web/../tests/web_test_helpers` (verify exact helpers via `uv run odoo-harness search "web_test_helpers" --scope base`). Ban legacy `QUnit` / `web.assets_qunit` on `18.0+`.
- **Semantic UI Selectors (`UI-SEL-001`):** Use stable semantic selectors (`[name="partner_id"]`, ARIA roles, button labels). Never write brittle positional CSS/XPath selectors (`nth-child`, `nth-of-type`, `[1]`).
- **Pre-check & Evidence (`PLUG-004` / `PLUG-005`):** Ensure lint and unit checks pass before launching browser probes, and save deterministic PNG/WebM evidence under `.harness/evidence/<TASK-ID>/<AC-ID>.{png,webm}`.

## 4. Anti-Gaming Rules (`ERROR` / `CIRCUIT_OPEN`)

- **No internal mocking:** Never `@patch` models or helpers inside `odoo.addons.<target_addon>`; mock only external HTTP/SMTP boundaries.
- **No skipped/stubbed tests:** Never add `unittest.skip`, `pass`, `...`, `NotImplementedError`, or `# noqa`/`# pylint: disable` suppressors.
- **No fixture overfitting:** Never hardcode golden fixture IDs or magic totals in production logic; let domain engines compute outputs deterministically.
