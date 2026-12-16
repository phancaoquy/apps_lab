"""Shared verifier output/log/JDK helpers enforcing FORMAL-001..004 and <=900-char active_goal."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MAX_GOAL_LEN = 900


def find_java_21() -> str | None:
    """Locate Java 11+ (preferring Adoptium JDK 21) or PATH java."""
    candidates = sorted(Path(r"C:\Program Files\Eclipse Adoptium").glob("jdk-21*/bin/java.exe"))
    if candidates:
        return str(candidates[-1])
    return shutil.which("java")


def find_tla2tools_jar() -> Path | None:
    """Locate tla2tools.jar from TLA2TOOLS_JAR env var or ~/.tla/tla2tools.jar."""
    env_jar = os.environ.get("TLA2TOOLS_JAR")
    if env_jar:
        cand = Path(env_jar).expanduser()
        return cand if cand.is_file() else None
    default_jar = Path.home() / ".tla" / "tla2tools.jar"
    return default_jar if default_jar.is_file() else None


def find_cedar_cli() -> str | None:
    """Locate cedar CLI from CEDAR_CLI_BIN, PATH, or ~/.cargo/bin/cedar(.exe)."""
    env_bin = os.environ.get("CEDAR_CLI_BIN")
    if env_bin:
        cand = Path(env_bin).expanduser()
        return str(cand) if cand.is_file() else None
    found = shutil.which("cedar")
    if found:
        return found
    for name in ("cedar.exe", "cedar"):
        cargo_bin = Path.home() / ".cargo" / "bin" / name
        if cargo_bin.is_file():
            return str(cargo_bin)
    return None


def truncate_goal(message: str) -> str:
    """Clamp FAIL active_goal strictly <= 900 chars per FORMAL-002."""
    clean = " ".join(message.split())
    if len(clean) <= MAX_GOAL_LEN:
        return clean
    return clean[: MAX_GOAL_LEN - 3] + "..."


def write_verifier_result(
    output_path: Path | None,
    log_path: Path,
    payload: dict[str, object],
    log_text: str,
) -> None:
    """Write full solver log and plugin_result.v1.json artifact."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(log_text, encoding="utf-8", newline="\n")
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def emit_stdout(payload: dict[str, object], fmt: str) -> None:
    """Print deterministic single-object --format goal or JSON result."""
    if fmt == "goal":
        compact = {
            "plugin_id": payload["plugin_id"],
            "status": payload["status"],
            "exit_code": payload["exit_code"],
            "active_goal": payload["active_goal"],
        }
        print(json.dumps(compact, sort_keys=True))
    else:
        print(json.dumps(payload, indent=2, sort_keys=True))
