"""Text update for the Odoo stack version field in harness config."""

from __future__ import annotations

import re


def _replace_odoo_stack_version(text: str, version: str) -> str | None:
    """Replace only `plugins.odoo_stack.version`; None when that key is absent."""
    lines = text.splitlines(keepends=True)
    in_plugins = False
    in_odoo_stack = False
    ver_re = re.compile(r'^(\s+version\s*:\s*)["\']?[^"\'\s#]+["\']?')
    for idx, line in enumerate(lines):
        if re.match(r"^plugins\s*:\s*(#.*)?\r?\n?$", line):
            in_plugins = True
            in_odoo_stack = False
            continue
        if in_plugins and line.strip() and not line[0].isspace() and not line.startswith("#"):
            in_plugins = False
            in_odoo_stack = False
        if in_plugins and re.match(r"^  odoo_stack\s*:\s*(#.*)?\r?\n?$", line):
            in_odoo_stack = True
            continue
        if in_odoo_stack and line.strip() and len(line) - len(line.lstrip()) <= 2 and not line.startswith("#"):
            in_odoo_stack = False
        if in_odoo_stack and ver_re.match(line):
            lines[idx] = ver_re.sub(rf'\g<1>"{version}"', line, count=1)
            return "".join(lines)
    return None


