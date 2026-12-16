---
name: odoo-i18n
description: 'Enforce deterministic Odoo translation hygiene (I18N-001..005): literal _()/self.env._()/UserError wrapping, normalized .pot parity, canonical locale .po resolution (vi_VN -> vi.po), and placeholder validation.'
metadata:
  owner_layer: odoo-i18n
  portability: generic+agy
  language: en
---

# Odoo Internationalization (I18N-001..005)

Apply these checks when `odoo-i18n` is enabled for custom or product Odoo modules.

## Mandatory Rules

1. **Literal Translation Wrappers (`I18N-001`):**
   - Wrap user-facing messages with `_("Message %s", arg)` or `self.env._("Message %s", arg)`.
   - Never pass dynamic f-strings (`_(f"...")`) or raw unwrapped string literals to `UserError`, `ValidationError`, `AccessError`, or `RedirectWarning`.
2. **Deterministic POT Parity (`I18N-002`):**
   - Every translatable string in the addon (and DB `--i18n-export` at `VerifyFull`) must exist in `i18n/<module>.pot`.
   - Normalize `.pot` headers without volatile timestamps so consecutive exports are byte-identical.
3. **Locale File Resolution & Grace (`I18N-003` / `I18N-004`):**
   - Map POSIX locale codes cleanly to Odoo `.po` filenames (for example `vi_VN` -> `i18n/vi.po`); never commit both `i18n/vi_VN.po` and `i18n/vi.po`.
   - Keep `%s` and `%(key)s` placeholders aligned between `msgid` and `msgstr` (`I18N-004`).
   - Run `uv run odoo-harness i18n sync <module>` during `AADR04_EXEC_LOOP` to refresh `i18n/*.pot` and `i18n/*.po`.
4. **Report Bridge (`I18N-005`):**
   - Emit `i18n_report.json` (`i18n_report.v1.json`) and render locale status in `REVIEW_REPORT.md`. Translation-only release deltas classify as `patch`.
