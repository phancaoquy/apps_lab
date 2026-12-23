"""File collection and command batching for static gates."""

from __future__ import annotations

from pathlib import Path


def _is_vendored_asset(rel_posix: str) -> bool:
    return (
        rel_posix.startswith(("static/lib/", "static/src/lib/"))
        or "/static/lib/" in rel_posix
        or "/static/src/lib/" in rel_posix
        or rel_posix.endswith(".min.js")
    )


def _collect_files(addon_dirs: list[Path], extensions: set[str]) -> list[Path]:
    """Collect non-vendored files matching given extensions across addon dirs."""
    files: list[Path] = []
    for addon_dir in addon_dirs:
        for file_path in sorted(addon_dir.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in extensions:
                continue
            rel = file_path.relative_to(addon_dir).as_posix()
            if _is_vendored_asset(rel):
                continue
            files.append(file_path)
    return files


def _compact_arg(path: Path, cwd: Path) -> str:
    try:
        return path.resolve().relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return str(path)


def _chunk_file_args(
    base_cmd: list[str],
    files: list[Path],
    cwd: Path,
    max_chars: int = 6000,
) -> list[list[str]]:
    """Split file arguments into command chunks under Windows CLI length limits."""
    if not files:
        return []
    base_len = sum(len(part) + 1 for part in base_cmd)
    chunks: list[list[str]] = []
    current: list[str] = []
    current_len = base_len
    for path in files:
        arg = _compact_arg(path, cwd)
        arg_len = len(arg) + 1
        if current and (current_len + arg_len) > max_chars:
            chunks.append([*base_cmd, *current])
            current = [arg]
            current_len = base_len + arg_len
        else:
            current.append(arg)
            current_len += arg_len
    if current:
        chunks.append([*base_cmd, *current])
    return chunks


def _run_chunked_cmd(
    base_cmd: list[str],
    files: list[Path],
    *,
    cwd: Path,
    max_chars: int = 6000,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, float, str, str]:
    """Execute command across batched file chunks and aggregate outputs."""
    worst_rc = 0
    total_dur = 0.0
    outs: list[str] = []
    errs: list[str] = []
    for cmd in _chunk_file_args(base_cmd, files, cwd, max_chars=max_chars):
        from harness import runner as r

        rc, dur, out, err = r._run_cmd(cmd, cwd=cwd, extra_env=extra_env)
        total_dur += dur
        if rc != 0 and worst_rc == 0:
            worst_rc = rc
        if out.strip():
            outs.append(out.strip())
        if err.strip():
            errs.append(err.strip())
    return worst_rc, round(total_dur, 3), "\n".join(outs), "\n".join(errs)


