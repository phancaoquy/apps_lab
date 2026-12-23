"""T-019 OCI probe must reject containers that can see other host paths."""

import importlib.util
from pathlib import Path, PurePosixPath

import pytest

PROBE = (
    Path(__file__).resolve().parents[1]
    / "harness/plugins/paseo-slp/scripts/probe_oci.py"
)
SPEC = importlib.util.spec_from_file_location("t019_probe_oci", PROBE)
assert SPEC and SPEC.loader
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def _inspect(source="/peer/alpha", *, extra_mount=False, cap_drop=None):
    mounts = [
        {"Type": "bind", "Source": source, "Destination": "/workspace", "RW": True}
    ]
    if extra_mount:
        mounts.append(
            {"Type": "bind", "Source": "/peer/beta", "Destination": "/beta", "RW": True}
        )
    return {
        "Mounts": mounts,
        "HostConfig": {
            "Tmpfs": {probe.CONTAINER_TMP: "rw,nosuid,nodev,noexec"},
            "CapDrop": ["ALL"] if cap_drop is None else cap_drop,
            "SecurityOpt": ["no-new-privileges"],
            "ReadonlyRootfs": True,
            "NetworkMode": "none",
        },
    }


def test_oci_boundary_accepts_single_peer_mount():
    assert probe.validate_boundary(_inspect(), PurePosixPath("/peer/alpha")) is None


@pytest.mark.parametrize(
    "inspect",
    [
        _inspect(extra_mount=True),
        _inspect(source="/peer/beta"),
        _inspect(cap_drop=[]),
    ],
)
def test_oci_boundary_rejects_extra_wrong_or_weak_mount(inspect):
    with pytest.raises(ValueError, match="peer boundary"):
        probe.validate_boundary(inspect, PurePosixPath("/peer/alpha"))
