"""P-CEDAR verifier CLI runner (AADR-00 S2a)."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import cedarpy

from harness.core.plugin_loader import load_enabled_plugins
from harness.core.policies.schema_merge import (
    SchemaMergeConflictError,
    merge_cedar_schemas,
)
from harness.plugins.verifiers.cedar_policy.vectors import (
    PERMISSIVE_WORKER_PERMIT,
    SYNTHETIC_OVERLAY_CEDAR,
    SYNTHETIC_OVERLAY_SCHEMA,
    AccessVector,
    build_access_matrix_vectors,
    build_dominance_vectors,
    build_sabotage_case,
    load_plugin_overlay_vectors,
)
from harness.plugins.verifiers.common import (
    REPO_ROOT,
    emit_stdout,
    find_cedar_cli,
    truncate_goal,
    write_verifier_result,
)

CORE_SCHEMA_PATH = REPO_ROOT / "harness" / "core" / "policies" / "core.cedarschema.json"
CORE_CEDAR_PATH = REPO_ROOT / "harness" / "core" / "policies" / "core.cedar"


def _entities_payload(attrs: dict[str, object]) -> list[dict[str, object]]:
    return [
        {"uid": {"type": "Agent", "id": "worker"}, "attrs": {}, "parents": []},
        {"uid": {"type": "Agent", "id": "human"}, "attrs": {}, "parents": []},
        {"uid": {"type": "Resource", "id": "target"}, "attrs": attrs, "parents": []},
    ]


def _cli_validate(cedar_bin: str, policies_file: Path, schema_file: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [
            cedar_bin,
            "validate",
            "--policies",
            str(policies_file),
            "--schema",
            str(schema_file),
            "--schema-format",
            "json",
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


def _cli_authorize(cedar_bin: str, work_dir: Path, vec: AccessVector) -> tuple[str, str]:
    req_file = work_dir / "request.json"
    ent_file = work_dir / "entities.json"
    req_file.write_text(
        json.dumps(
            {
                "principal": vec.principal,
                "action": vec.action,
                "resource": 'Resource::"target"',
                "context": vec.context,
            }
        ),
        encoding="utf-8",
    )
    ent_file.write_text(json.dumps(_entities_payload(vec.attrs)), encoding="utf-8")
    proc = subprocess.run(
        [
            cedar_bin,
            "authorize",
            "--request-json",
            str(req_file),
            "--policies",
            str(work_dir / "bundle.cedar"),
            "--schema",
            str(work_dir / "bundle.cedarschema.json"),
            "--schema-format",
            "json",
            "--entities",
            str(ent_file),
            "--request-validation",
            "true",
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    first_word = (proc.stdout.strip().splitlines() or ["ERROR"])[0].strip().upper()
    return first_word, (proc.stdout + proc.stderr).strip()


def _ffi_decision(policy_text: str, schema: cedarpy.Schema, vec: AccessVector) -> str:
    res = cedarpy.is_authorized(
        {
            "principal": vec.principal,
            "action": vec.action,
            "resource": 'Resource::"target"',
            "context": vec.context,
        },
        policy_text,
        _entities_payload(vec.attrs),
        schema,
    )
    if res.diagnostics.errors:
        return f"ERROR:{res.diagnostics.errors}"
    return "ALLOW" if res.allowed else "DENY"


def _evaluate_bundle(
    cedar_bin: str,
    policy_text: str,
    merged_schema: dict[str, object],
    vectors: list[AccessVector],
) -> tuple[list[str], list[str]]:
    logs: list[str] = []
    mismatches: list[str] = []
    schema_obj = cedarpy.Schema.from_json_str(json.dumps(merged_schema))
    with tempfile.TemporaryDirectory(prefix="p_cedar_") as tmp:
        work = Path(tmp)
        p_file = work / "bundle.cedar"
        s_file = work / "bundle.cedarschema.json"
        p_file.write_text(policy_text, encoding="utf-8", newline="\n")
        s_file.write_text(json.dumps(merged_schema, indent=2), encoding="utf-8", newline="\n")
        ok_val, val_msg = _cli_validate(cedar_bin, p_file, s_file)
        logs.append(f"cedar validate ok={ok_val}: {val_msg}")
        if not ok_val:
            mismatches.append(f"cedar validate failed: {val_msg}")
            return mismatches, logs
        for vec in vectors:
            ffi_dec = _ffi_decision(policy_text, schema_obj, vec)
            cli_dec, cli_out = _cli_authorize(cedar_bin, work, vec)
            logs.append(f"[{vec.name}] expected={vec.expected} cli={cli_dec} ffi={ffi_dec}")
            if ffi_dec != vec.expected or cli_dec != vec.expected:
                mismatches.append(f"{vec.name}: expected {vec.expected}, got cli={cli_dec} ffi={ffi_dec} ({cli_out})")
    return mismatches, logs


def _finish(
    args: argparse.Namespace,
    log_path: Path,
    outcome: tuple[str, int, str | None],
    log_text: str,
) -> int:
    status, exit_code, goal = outcome
    payload: dict[str, object] = {
        "schema_version": 1,
        "task_id": args.task_id,
        "plugin_id": "cedar_policy",
        "status": status,
        "exit_code": exit_code,
        "active_goal": truncate_goal(goal) if goal else None,
    }
    write_verifier_result(Path(args.output) if args.output else None, log_path, payload, log_text)
    emit_stdout(payload, args.format)
    return exit_code


def _eval_real_plugin_overlays(
    cedar_bin: str,
    core_schema: dict[str, object],
    core_cedar: str,
) -> tuple[list[str], list[str]]:
    plugins = load_enabled_plugins(REPO_ROOT)
    overlay_schemas = [
        json.loads((p.plugin_dir / rel).read_text(encoding="utf-8"))
        for p in plugins
        for rel in p.manifest.get("cedar_schemas", [])
    ]
    overlay_policies = [
        (p.plugin_dir / rel).read_text(encoding="utf-8")
        for p in plugins
        for rel in p.manifest.get("policies", [])
    ]
    if not overlay_schemas and not overlay_policies:
        return [], ["real_plugin_overlays: none"]
    merged = merge_cedar_schemas(core_schema, overlay_schemas)
    policies = "\n\n".join([core_cedar, *overlay_policies]) + "\n"
    vector_paths = [p.plugin_dir / rel for p in plugins for rel in p.manifest.get("cedar_vectors", [])]
    acc_vecs, dom_vecs = load_plugin_overlay_vectors(vector_paths)
    m3, log3 = _evaluate_bundle(cedar_bin, policies, merged, acc_vecs)
    m4, log4 = _evaluate_bundle(cedar_bin, policies + "\n" + PERMISSIVE_WORKER_PERMIT + "\n", merged, dom_vecs)
    return m3 + m4, log3 + log4


def main(argv: list[str] | None = None) -> int:
    """Run P-CEDAR arch or sabotage verification and emit plugin_result.v1.json."""
    parser = argparse.ArgumentParser(description="P-CEDAR formal verifier")
    parser.add_argument("--mode", choices=["arch", "sabotage"], default="arch")
    parser.add_argument(
        "--sabotage-kind",
        choices=["trust_anchor", "raw_read", "load_skill", "run_command", "overlay"],
        default="trust_anchor",
    )
    parser.add_argument("--task-id", default="T-CEDAR")
    parser.add_argument("--format", choices=["goal", "json"], default="goal")
    parser.add_argument("--log-dir")
    parser.add_argument("--output")
    parser.add_argument("--input", help="Accepted for CLI parity with IVerifierPlugin")
    args = parser.parse_args(argv)

    log_dir = Path(args.log_dir) if args.log_dir else REPO_ROOT / ".harness" / "runs" / args.task_id / "plugins"
    log_path = log_dir / "cedar_policy.log"

    cedar_bin = find_cedar_cli()
    if cedar_bin is None:
        return _finish(
            args,
            log_path,
            ("CONTRACT_ERROR", 2, "cedar binary not found (install cedar-policy-cli or set CEDAR_CLI_BIN)."),
            "CONTRACT_ERROR: cedar CLI missing",
        )

    try:
        core_schema = json.loads(CORE_SCHEMA_PATH.read_text(encoding="utf-8"))
        merged_schema = merge_cedar_schemas(core_schema, [SYNTHETIC_OVERLAY_SCHEMA])
    except (OSError, json.JSONDecodeError, SchemaMergeConflictError) as exc:
        return _finish(args, log_path, ("CONTRACT_ERROR", 2, f"Cedar schema error: {exc}"), str(exc))

    base_policies = CORE_CEDAR_PATH.read_text(encoding="utf-8") + "\n\n" + SYNTHETIC_OVERLAY_CEDAR + "\n"

    if args.mode == "arch":
        m1, log1 = _evaluate_bundle(cedar_bin, base_policies, merged_schema, build_access_matrix_vectors())
        dom_policies = base_policies + "\n" + PERMISSIVE_WORKER_PERMIT + "\n"
        m2, log2 = _evaluate_bundle(cedar_bin, dom_policies, merged_schema, build_dominance_vectors())
        try:
            m34, log34 = _eval_real_plugin_overlays(
                cedar_bin,
                core_schema,
                CORE_CEDAR_PATH.read_text(encoding="utf-8"),
            )
        except (OSError, json.JSONDecodeError, SchemaMergeConflictError) as exc:
            return _finish(args, log_path, ("CONTRACT_ERROR", 2, f"Plugin overlay error: {exc}"), str(exc))
        mismatches = m1 + m2 + m34
        full_log = "\n".join(log1 + log2 + log34)
        if not mismatches:
            return _finish(args, log_path, ("PROVED", 0, None), full_log)
        return _finish(args, log_path, ("FAIL", 1, "; ".join(mismatches)), full_log)

    needle, replacement, probe = build_sabotage_case(args.sabotage_kind)
    if needle not in base_policies:
        return _finish(args, log_path, ("CONTRACT_ERROR", 2, f"Sabotage needle not found: {needle!r}"), "missing needle")
    mutated = base_policies.replace(needle, replacement) + "\n" + PERMISSIVE_WORKER_PERMIT + "\n"
    mismatches, sab_logs = _evaluate_bundle(cedar_bin, mutated, merged_schema, [probe])
    if mismatches:
        return _finish(args, log_path, ("FAIL", 1, "; ".join(mismatches)), "\n".join(sab_logs))
    return _finish(args, log_path, ("PROVED", 0, None), "\n".join(sab_logs))


if __name__ == "__main__":
    raise SystemExit(main())
