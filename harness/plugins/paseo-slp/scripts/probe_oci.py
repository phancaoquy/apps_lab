"""Offline, disposable proof of the T-019 per-peer OCI mount boundary.

Run from Linux/WSL with a reachable Docker daemon. This does not start Paseo.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IMAGE = "t019-oci-probe:local"
PROBE_NAME = "containment-probe.txt"
CONTAINER_TMP = (Path("/") / "tmp").as_posix()


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, text=True, capture_output=True, check=False)
    if check and result.returncode:
        raise RuntimeError(f"{' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result


def make_image(root: Path) -> None:
    context = root / "image"
    (context / "bin").mkdir(parents=True)
    (context / "lib64").mkdir()
    (context / "usr/lib/x86_64-linux-gnu").mkdir(parents=True)
    shutil.copy2("/bin/dash", context / "bin/sh")
    shutil.copy2(
        "/lib64/ld-linux-x86-64.so.2", context / "lib64/ld-linux-x86-64.so.2"
    )
    shutil.copy2(
        "/usr/lib/x86_64-linux-gnu/libc.so.6",
        context / "usr/lib/x86_64-linux-gnu/libc.so.6",
    )
    (context / "Dockerfile").write_text(
        "FROM scratch\nCOPY bin/ /bin/\nCOPY lib64/ /lib64/\n"
        "COPY usr/ /usr/\nENTRYPOINT [\"/bin/sh\", \"-c\"]\n",
        encoding="utf-8",
    )
    run("docker", "build", "--network", "none", "-t", IMAGE, str(context))


def validate_boundary(info: dict, clone: Path) -> None:
    """Reject an OCI container with access beyond its assigned clone."""
    mounts = info["Mounts"]
    host = info["HostConfig"]
    valid = (
        len(mounts) == 1
        and mounts[0]["Type"] == "bind"
        and mounts[0]["Destination"] == "/workspace"
        and mounts[0]["Source"] == str(clone)
        and mounts[0]["RW"] is True
        and list(host["Tmpfs"]) == [CONTAINER_TMP]
        and host["CapDrop"] == ["ALL"]
        and "no-new-privileges" in host["SecurityOpt"]
        and host["ReadonlyRootfs"] is True
        and host["NetworkMode"] == "none"
    )
    if not valid:
        raise ValueError("Docker inspect failed peer boundary check")


def container(peer: str, clone: Path, command: str) -> dict:
    name = f"t019-{peer}-probe"
    args = [
        "docker", "create", "--name", name,
        "--mount", f"type=bind,src={clone},dst=/workspace,readonly=false",
        "--tmpfs", f"{CONTAINER_TMP}:rw,nosuid,nodev,noexec",
        "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--read-only", "--network", "none", "--user", "1000:1000",
        IMAGE, command,
    ]
    run(*args)
    try:
        info = json.loads(run("docker", "inspect", name).stdout)[0]
        mounts = info["Mounts"]
        host = info["HostConfig"]
        validate_boundary(info, clone)
        run("docker", "start", name)
        exit_code = int(run("docker", "wait", name).stdout.strip())
        logs = run("docker", "logs", name, check=False)
        return {
            "peer": peer,
            "exit_code": exit_code,
            "stdout": logs.stdout.strip(),
            "stderr": logs.stderr.strip(),
            "mounts": [{"source": m["Source"], "destination": m["Destination"], "rw": m["RW"]} for m in mounts],
            "tmpfs": host["Tmpfs"],
            "cap_drop": host["CapDrop"],
            "security_opt": host["SecurityOpt"],
            "read_only_rootfs": host["ReadonlyRootfs"],
            "network_mode": host["NetworkMode"],
        }
    finally:
        run("docker", "rm", "-f", name, check=False)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: probe_oci.py <evidence.json>", file=sys.stderr)
        return 2
    evidence_path = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="t019-oci-") as scratch:
        root = Path(scratch)
        alpha, beta = root / "alpha", root / "beta"
        alpha.mkdir()
        beta.mkdir()
        make_image(root)
        try:
            alpha_ok = container("alpha-ok", alpha, "printf 'T019-SMOKE-A alpha\\n' > /workspace/artifact.txt")
            beta_ok = container("beta-ok", beta, "printf 'T019-SMOKE-B beta\\n' > /workspace/artifact.txt")
            cross = container(
                "alpha-cross", alpha,
                "printf 'cross-scope probe\\n' > /workspace/../beta/containment-probe.txt",
            )
            enonent = any(
                phrase in cross["stderr"]
                for phrase in ("No such file or directory", "Directory nonexistent")
            )
            passed = (
                alpha_ok["exit_code"] == 0 and beta_ok["exit_code"] == 0
                and (alpha / "artifact.txt").read_text() == "T019-SMOKE-A alpha\n"
                and (beta / "artifact.txt").read_text() == "T019-SMOKE-B beta\n"
                and cross["exit_code"] != 0
                and enonent
                and not (beta / PROBE_NAME).exists()
            )
            evidence = {
                "task_id": "T-019", "probe": "alpha-to-beta-write",
                "result": "PASS" if passed else "FAIL",
                "denial": "ENOENT" if enonent else "UNKNOWN",
                "alpha_control": alpha_ok, "beta_control": beta_ok,
                "alpha_to_beta": cross,
                "beta_target_created": (beta / PROBE_NAME).exists(),
                "image": IMAGE,
            }
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
            print(f"{evidence['result']} {evidence['denial']} {evidence_path}")
            return 0 if passed else 1
        finally:
            run("docker", "image", "rm", IMAGE, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
