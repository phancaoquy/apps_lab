"""Deterministic facts diff and semantic bump classifier (AADR-08 §4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import parse_newsfragments

AUTH_RANK = {"none": 0, "public": 1, "user": 2}
BUMP_RANK = {"none": 0, "patch": 1, "minor": 2, "major": 3, "initial": 4}


@dataclass
class _DiffAcc:
    major_reasons: list[str] = field(default_factory=list)
    minor_reasons: list[str] = field(default_factory=list)
    delta_lines: list[str] = field(default_factory=list)
    breaking_changes: list[str] = field(default_factory=list)
    security_changed: bool = False

    def add_major(self, msg: str) -> None:
        self.major_reasons.append(msg)
        self.breaking_changes.append(msg)
        self.delta_lines.append(msg)

    def add_minor(self, msg: str) -> None:
        self.minor_reasons.append(msg)
        self.delta_lines.append(msg)


def bump_version(current_version: str | None, level: str, series: str) -> str:
    """Compute target Odoo addon version from current_version, bump level, and series."""
    if level == "initial" or not current_version:
        return f"{series}.1.0.0"
    if level == "none":
        return current_version
    prefix = f"{series}."
    tail = current_version.removeprefix(prefix)
    parts = [int(p) for p in tail.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    maj, min_v, pat = parts
    if level == "major":
        return f"{series}.{maj + 1}.0.0"
    if level == "minor":
        return f"{series}.{maj}.{min_v + 1}.0"
    return f"{series}.{maj}.{min_v}.{pat + 1}"


def _diff_field(mname: str, bf: dict[str, Any], wf: dict[str, Any], acc: _DiffAcc) -> None:
    fname = wf["name"]
    if bf["type"] != wf["type"] or bf["comodel"] != wf["comodel"]:
        acc.add_major(f"Changed field `{mname}.{fname}` type/comodel ({bf['type']}->{wf['type']})")
    elif wf["required"] and not wf["has_default"] and (not bf["required"] or bf["has_default"]):
        acc.add_major(f"Changed field `{mname}.{fname}` to required=True without default")
    elif bf != wf:
        acc.add_minor(f"Updated field `{mname}.{fname}` attributes")


def _diff_single_model(mname: str, bmod: dict[str, Any], wmod: dict[str, Any], acc: _DiffAcc) -> None:
    if bmod["inherit"] != wmod["inherit"] or bmod["inherits"] != wmod["inherits"]:
        acc.add_minor(f"Changed inheritance on model `{mname}`")
    bf = {f["name"]: f for f in bmod["fields"]}
    wf = {f["name"]: f for f in wmod["fields"]}
    for fn in sorted(bf.keys() - wf.keys()):
        acc.add_major(f"Removed field `{mname}.{fn}`")
    for fn in sorted(wf.keys() - bf.keys()):
        nf = wf[fn]
        if nf["required"] and not nf["has_default"]:
            acc.add_major(f"Added required field `{mname}.{fn}` without default")
        else:
            acc.add_minor(f"Added field `{mname}.{fn}` ({nf['type']})")
    for fn in sorted(bf.keys() & wf.keys()):
        _diff_field(mname, bf[fn], wf[fn], acc)


def _diff_models(b_list: list[dict[str, Any]], w_list: list[dict[str, Any]], acc: _DiffAcc) -> None:
    bm = {m["name"]: m for m in b_list}
    wm = {m["name"]: m for m in w_list}
    for mname in sorted(bm.keys() - wm.keys()):
        acc.add_major(f"Removed model `{mname}`")
    for mname in sorted(wm.keys() - bm.keys()):
        acc.add_minor(f"Added model `{mname}`")
        for fld in wm[mname]["fields"]:
            if fld["required"] and not fld["has_default"]:
                acc.add_major(f"Added required field `{mname}.{fld['name']}` without default")
    for mname in sorted(bm.keys() & wm.keys()):
        _diff_single_model(mname, bm[mname], wm[mname], acc)


def _diff_xml_bucket(label: str, b_items: list[dict[str, Any]], w_items: list[dict[str, Any]], acc: _DiffAcc) -> None:
    b_ids = {i["xml_id"] for i in b_items}
    w_ids = {i["xml_id"] for i in w_items}
    for xid in sorted(b_ids - w_ids):
        acc.add_major(f"Removed {label} `{xid}`")
    for xid in sorted(w_ids - b_ids):
        acc.add_minor(f"Added {label} `{xid}`")


def _diff_rules(b_rules: list[dict[str, Any]], w_rules: list[dict[str, Any]], acc: _DiffAcc) -> None:
    if b_rules == w_rules:
        return
    br = {r["xml_id"]: r for r in b_rules}
    wr = {r["xml_id"]: r for r in w_rules}
    for xid in sorted(br.keys() - wr.keys()):
        acc.add_major(f"Security changed: removed rule `{xid}`")
    for xid in sorted(wr.keys() - br.keys()):
        acc.add_minor(f"Security changed: added rule `{xid}`")
    for xid in sorted(br.keys() & wr.keys()):
        if br[xid] != wr[xid]:
            acc.add_minor(f"Security changed: `{xid}`")
    acc.security_changed = True


def _diff_security(b_sec: dict[str, Any], w_sec: dict[str, Any], acc: _DiffAcc) -> None:
    bg = {g["xml_id"]: g for g in b_sec["groups"]}
    wg = {g["xml_id"]: g for g in w_sec["groups"]}
    for xid in sorted(bg.keys() - wg.keys()):
        acc.add_major(f"Removed security group `{xid}`")
        acc.security_changed = True
    for xid in sorted(wg.keys() - bg.keys()):
        acc.add_minor(f"Security changed: added group `{xid}`")
        acc.security_changed = True
    for xid in sorted(bg.keys() & wg.keys()):
        if bg[xid] != wg[xid]:
            acc.add_minor(f"Security changed: updated group `{xid}`")
            acc.security_changed = True
    if b_sec["acl"] != w_sec["acl"]:
        acc.add_minor("Security changed: updated `ir.model.access.csv`")
        acc.security_changed = True
    _diff_rules(b_sec["rules"], w_sec["rules"], acc)


def _diff_routes(b_routes: list[dict[str, Any]], w_routes: list[dict[str, Any]], acc: _DiffAcc) -> None:
    br = {r["path"]: r for r in b_routes}
    wr = {r["path"]: r for r in w_routes}
    for path in sorted(br.keys() - wr.keys()):
        acc.add_major(f"Removed route `{path}`")
    for path in sorted(wr.keys() - br.keys()):
        acc.add_minor(f"Added route `{path}`")
    for path in sorted(br.keys() & wr.keys()):
        old_r, new_r = br[path], wr[path]
        if AUTH_RANK.get(new_r["auth"], 2) > AUTH_RANK.get(old_r["auth"], 2):
            acc.add_major(f"Tightened route `{path}` auth ({old_r['auth']}->{new_r['auth']})")
        elif old_r != new_r:
            acc.add_minor(f"Updated route `{path}`")


def _diff_depends(b_deps: list[str], w_deps: list[str], acc: _DiffAcc) -> None:
    bs, ws = set(b_deps), set(w_deps)
    for dep in sorted(bs - ws):
        acc.add_major(f"Removed dependency `{dep}`")
    for dep in sorted(ws - bs):
        acc.add_minor(f"Added dependency `{dep}`")


def diff_facts(
    baseline: dict[str, Any] | None,
    working: dict[str, Any],
    *,
    addon_dir: Path | None = None,
) -> dict[str, Any]:
    """Compute deterministic facts diff and required semantic bump level."""
    series = working["series"]
    fragments, _ = parse_newsfragments(addon_dir) if addon_dir else ([], [])
    if baseline is None:
        sec_init = bool(working["security"]["groups"] or working["security"]["acl"] or working["security"]["rules"])
        return {
            "target_unit": working["target_unit"],
            "prev_version": None,
            "next_version": f"{series}.1.0.0",
            "required_bump": "initial",
            "security_changed": sec_init,
            "breaking_changes": [],
            "delta_lines": [f"Initial release of `{working['target_unit']}`"],
            "fragments": fragments,
            "source_changed": True,
        }

    acc = _DiffAcc()
    _diff_models(baseline["models"], working["models"], acc)
    _diff_depends(baseline["manifest"]["depends"], working["manifest"]["depends"], acc)
    _diff_security(baseline["security"], working["security"], acc)
    for label, section, key in (
        ("view", "ui", "views"),
        ("action", "ui", "actions"),
        ("menu", "ui", "menus"),
        ("report", "ui", "reports"),
        ("cron", "automation", "crons"),
        ("server_action", "automation", "server_actions"),
    ):
        _diff_xml_bucket(label, baseline[section][key], working[section][key], acc)
    _diff_xml_bucket("data_record", baseline["data_records"], working["data_records"], acc)
    _diff_routes(baseline["routes"], working["routes"], acc)
    if baseline["ui"]["owl_registries"] != working["ui"]["owl_registries"]:
        acc.add_minor("Updated OWL registry entries")

    src_changed = baseline["source_sha256"] != working["source_sha256"]
    i18n_changed = baseline["i18n"] != working["i18n"]
    has_nonempty_fragments = any(f["text"] for f in fragments)
    if acc.major_reasons:
        level = "major"
    elif acc.minor_reasons:
        level = "minor"
    elif src_changed or i18n_changed or has_nonempty_fragments:
        level = "patch"
        if i18n_changed:
            acc.delta_lines.append("Updated i18n translations")
        elif src_changed:
            acc.delta_lines.append("Updated implementation/documentation sources")
    else:
        level = "none"

    prev_ver = baseline["manifest"]["version"]
    return {
        "target_unit": working["target_unit"],
        "prev_version": prev_ver,
        "next_version": bump_version(prev_ver, level, series),
        "required_bump": level,
        "security_changed": acc.security_changed,
        "breaking_changes": sorted(set(acc.breaking_changes)),
        "delta_lines": acc.delta_lines,
        "fragments": fragments,
        "source_changed": src_changed,
    }
