"""Wave 1 P0 agent gate, AST manifest, and UI tier regressions."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from harness.checks.memory_lock import approve_artifact, unseal_harness
from harness.cli import main as cli_main

READ_AST_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "plugins"
    / "odoo-stack"
    / "checks"
    / "read_ast.py"
)
READ_AST_SPEC = importlib.util.spec_from_file_location("wave1_read_ast", READ_AST_PATH)
assert READ_AST_SPEC and READ_AST_SPEC.loader
READ_AST = importlib.util.module_from_spec(READ_AST_SPEC)
READ_AST_SPEC.loader.exec_module(READ_AST)
pre_tool = READ_AST.pre_tool


@pytest.mark.parametrize(
    "argv",
    [
        ["approve", "spec", "unit_x", "--by", "alice"],
        ["approve", "spec", "unit_x", "--by", "alice", "--json"],
        ["harness", "unlock"],
        ["review", "decide", "unit_x", "--tid", "T-1", "--decision", "REJECTED"],
        ["fsm", "unlock", "T-1", "--by", "alice"],
        ["fsm", "abort", "T-1", "--keep-main", "--by", "alice"],
    ],
)
def test_cli_human_only_actions_reject_agent_before_dispatch(
    argv: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")

    def plugin_dispatch_must_not_run(*_args: object) -> int:
        raise AssertionError("plugin dispatch happened before the agent gate")

    monkeypatch.setattr("harness.cli._try_plugin_approve", plugin_dispatch_must_not_run)
    assert cli_main(argv) == 1
    captured = capsys.readouterr()
    assert (
        "ODOO_HARNESS_AGENT=1" in captured.err or "ODOO_HARNESS_AGENT=1" in captured.out
    )


def test_memory_lock_public_human_actions_reject_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    with pytest.raises(ValueError, match=r"approve_artifact.*ODOO_HARNESS_AGENT=1"):
        approve_artifact(tmp_path, "spec", "unit_x", approved_by="alice")
    with pytest.raises(ValueError, match=r"unseal_harness.*ODOO_HARNESS_AGENT=1"):
        unseal_harness(tmp_path, approved_by="alice")


@pytest.mark.parametrize("agent_env", ["0", "", "human"])
def test_memory_lock_human_environment_passes_gate(monkeypatch, agent_env):
    from harness.checks.memory_lock import _reject_agent_env

    monkeypatch.setenv("ODOO_HARNESS_AGENT", agent_env)
    _reject_agent_env("approve_artifact")


@pytest.mark.parametrize(
    "args",
    [
        {"content": "[]"},
        {"Content": "{'version': None}"},
        {"Content": "# 'version': '19.0.1.0.0'\n{'name': 'Unit'}"},
        {"Target": "'version'", "Replacement": "'release'"},
        {"Edits": [{"Target": "'version'", "Replacement": "'release'"}]},
        {"Target": "19.0.1.0.0", "Replacement": "broken'quote"},
    ],
)
def test_manifest_root_path_and_invalid_edits_are_protected(tmp_path, args):
    target = tmp_path / "__manifest__.py"
    target.write_text("{'version': '19.0.1.0.0', 'name': 'Unit'}")
    assert READ_AST._modifies_manifest_version("__manifest__.py", args, target)


def test_manifest_unrelated_edit_and_new_manifest_are_allowed(tmp_path):
    target = tmp_path / "__manifest__.py"
    assert not READ_AST._modifies_manifest_version(
        "__manifest__.py", {"Content": "{'version': '19.0.1.0.0'}"}, target
    )
    target.write_text("{'version': '19.0.1.0.0', 'name': 'Unit'}")
    assert not READ_AST._modifies_manifest_version(
        "__manifest__.py", {"Target": "Unit", "Replacement": "New Name"}, target
    )
    assert not READ_AST.is_odoo_core_or_sibling_read("docs/README.md")


def test_normal_view_xml_is_not_a_static_asset(tmp_path):
    result = pre_tool(
        {
            "repo_root": str(tmp_path),
            "tool_name": "write_file",
            "rel_posix": "02_modules/apps/unit_x/views/view.xml",
            "args": {"Content": "<odoo/>"},
        }
    )
    assert result["resource_attrs"]["is_style_or_js_asset"] is False


def test_read_ast_manifest_versions_fail_closed_and_detect_real_edits(
    tmp_path: Path,
) -> None:
    target = tmp_path / "unit" / "__manifest__.py"
    target.parent.mkdir()
    target.write_text("{'name': 'Unit', 'version': '19.0.1.0.0'}\n", encoding="utf-8")

    def protected(content: str) -> bool:
        return pre_tool(
            {
                "repo_root": str(tmp_path),
                "tool_name": "write_file",
                "rel_posix": "unit/__manifest__.py",
                "args": {"Content": content},
            }
        )["resource_attrs"]["modifies_manifest_version"]

    assert protected("{'name': 'Unit', 'version': '19.0.1.0.0'}\n") is False
    assert protected("{'name': 'Unit', 'version': '19.0.1.0.1'}\n") is True
    assert protected("{'name': 'Unit'}\n") is True
    assert protected("{'name': 'Unit', 'version': 19}\n") is True
    assert protected("this is not a manifest") is True

    changed = pre_tool(
        {
            "repo_root": str(tmp_path),
            "tool_name": "edit_file",
            "rel_posix": "unit/__manifest__.py",
            "args": {"Target": "19.0.1.0.0", "Replacement": "19.0.1.0.2"},
        }
    )
    assert changed["resource_attrs"]["modifies_manifest_version"] is True


def test_read_ast_blocks_enterprise_raw_reads_and_static_src_xml_for_xml_only(
    tmp_path: Path,
) -> None:
    assert (
        pre_tool(
            {
                "tool_name": "read_file",
                "rel_posix": "01_enterprise/sale/models/order.py",
            }
        )["resource_attrs"]["is_odoo_core_read"]
        is True
    )

    spec = tmp_path / "docs" / "02_specs" / "unit_x"
    spec.mkdir(parents=True)
    (spec / "ac_contract.json").write_text(
        '{"write_scope":{"target_unit_path":"02_modules/apps/unit_x"},'
        '"stack_extensions":{"odoo_stack":{"ui_tier":"xml_only"}}}',
        encoding="utf-8",
    )
    result = pre_tool(
        {
            "repo_root": str(tmp_path),
            "unit": "unit_x",
            "tool_name": "write_file",
            "rel_posix": "02_modules/apps/unit_x/static/src/xml/widget.xml",
            "args": {"Content": "<templates/>"},
        }
    )
    assert result["resource_attrs"]["is_style_or_js_asset"] is True
    assert result["context"]["ui_tier"] == "xml_only"


DEPLOY_ROOT = Path(__file__).resolve().parents[1]


def _wave1_bash():
    git_bash = Path("C:/Program Files/Git/bin/bash.exe")
    return (
        str(git_bash)
        if os.name == "nt" and git_bash.is_file()
        else shutil.which("bash")
    )


def _wave1_run_bash(script, tmp_path, env=None, args=()):
    bash = _wave1_bash()
    if bash is None:
        pytest.skip("Bash is required for deployment script tests")
    return subprocess.run(
        [bash, "-c", script, "wave1", *args],
        cwd=tmp_path,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


@pytest.mark.parametrize("name", ["upgrade", "backup", "rollback"])
@pytest.mark.parametrize("quote", ["", "'", '"'])
def test_wave1_env_loader_preserves_literal_secrets(tmp_path, name, quote):
    script = (DEPLOY_ROOT / f"docker/scripts/{name}.sh").read_text()
    loader = script.split("\n}\n", 1)[0] + "\n}\n"
    value = "$pbkdf2-sha512$25000$abc${UNSET_SECRET}$(touch injected)`touch other`"
    env_file = tmp_path / ".env"
    env_file.write_bytes(f"# comment\r\n\r\nSECRET={quote}{value}{quote}".encode())
    result = _wave1_run_bash(
        loader + '\nload_env_file "$1"\nprintf "%s" "$SECRET"',
        tmp_path,
        args=(env_file.as_posix(),),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == value
    assert not (tmp_path / "injected").exists()
    assert not (tmp_path / "other").exists()


@pytest.mark.parametrize("name", ["upgrade", "backup", "rollback"])
@pytest.mark.parametrize(
    "assignment", ["9BAD=value", "BAD-NAME=value", "touch injected"]
)
def test_wave1_env_loader_rejects_bad_assignments(tmp_path, name, assignment):
    script = (DEPLOY_ROOT / f"docker/scripts/{name}.sh").read_text()
    loader = script.split("\n}\n", 1)[0] + "\n}\n"
    env_file = tmp_path / ".env"
    env_file.write_text(assignment)
    result = _wave1_run_bash(
        loader + '\nload_env_file "$1"',
        tmp_path,
        args=(env_file.as_posix(),),
    )
    assert result.returncode != 0
    assert "Invalid .env" in result.stderr
    assert not (tmp_path / "injected").exists()


def _wave1_script_tree(tmp_path, name, database="odoo_prod"):
    scripts = tmp_path / "docker/scripts"
    scripts.mkdir(parents=True)
    script = scripts / f"{name}.sh"
    script.write_text(
        (DEPLOY_ROOT / f"docker/scripts/{name}.sh").read_text(), newline="\n"
    )
    (scripts.parent / ".env").write_text(
        f"POSTGRES_DB={database}\nPOSTGRES_USER=odoo\nPOSTGRES_PASSWORD=fixture\n"
        "ODOO_ADMIN_PASSWD='$pbkdf2-sha512$25000$fixture'\nODOO_DBFILTER=^prod$\n"
        f"BACKUP_DIR={tmp_path.as_posix()}\n",
    )
    return script


@pytest.mark.parametrize(
    ("name", "argument", "database", "error"),
    [
        ("upgrade", "base;touch injected", "odoo_prod", "Invalid module list"),
        ("upgrade", "base,,sale", "odoo_prod", "Invalid module list"),
        ("rollback", "../escape", "odoo_prod", "Invalid backup stamp"),
        ("rollback", "stamp;touch injected", "odoo_prod", "Invalid backup stamp"),
        ("rollback", "stamp", 'db";DROP DATABASE prod', "Invalid database name"),
        ("backup", "stamp", "../../escape", "Invalid database name"),
    ],
)
def test_wave1_scripts_reject_unsafe_arguments(
    tmp_path, name, argument, database, error
):
    script = _wave1_script_tree(tmp_path, name, database)
    result = _wave1_run_bash(
        'bash "$1" "$2"', tmp_path, args=(script.as_posix(), argument)
    )
    assert result.returncode == 1
    assert error in result.stderr
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize(
    ("uid", "expected"), [("0", "chown:101:101\nchmod:600\n"), ("1000", "chmod:644\n")]
)
def test_wave1_upgrade_permissions_match_container_user(tmp_path, uid, expected):
    script = _wave1_script_tree(tmp_path, "upgrade")
    (script.parent.parent / "odoo.prod.conf.template").write_text(
        "${ODOO_ADMIN_PASSWD}\n"
    )
    # Execute the real rendering/permission section, ending before Docker starts.
    prefix = script.read_text().split("\nCOMPOSE=", 1)[0]
    script.write_text(prefix + "\n", newline="\n")
    stubs = """
id() { printf '%s\\n' "$TEST_UID"; }
chown() { printf 'chown:%s\\n' "$1" >> "$CALL_LOG"; }
chmod() { printf 'chmod:%s\\n' "$1" >> "$CALL_LOG"; }
envsubst() { cat >/dev/null; printf '%s\\n' "$ODOO_ADMIN_PASSWD"; }
export -f id chown chmod envsubst
bash "$1" base,sale_2
"""
    log = tmp_path / "calls"
    result = _wave1_run_bash(
        stubs,
        tmp_path,
        {"TEST_UID": uid, "CALL_LOG": log.as_posix()},
        (script.as_posix(),),
    )
    assert result.returncode == 0, result.stderr
    assert log.read_text() == expected
    assert (script.parent.parent / "odoo.prod.conf").read_text().strip() == (
        "$pbkdf2-sha512$25000$fixture"
    )


def _wave1_workflow_step(filename, name):
    workflow = yaml.safe_load(
        (DEPLOY_ROOT / ".github/workflows" / filename).read_text()
    )
    return next(
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if step.get("name") == name
    )


@pytest.mark.parametrize("filename", ["cd-deploy.yml", "ci-stage2-runtime.yml"])
def test_wave1_workflows_keep_expressions_out_of_shell(filename):
    workflow = yaml.safe_load(
        (DEPLOY_ROOT / ".github/workflows" / filename).read_text()
    )
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", "")


@pytest.mark.parametrize(
    ("ref", "modules", "valid"),
    [
        ("main", "base,sale_2", True),
        ("release/v58", "base", True),
        ("v58.0", "base", True),
        ("abcdef123", "base", True),
        ("-main", "base", False),
        ("main..next", "base", False),
        ("main\nmodules=evil", "base", False),
        ("$(touch injected)", "base", False),
        ("main", "base;touch injected", False),
        ("main", "base,,sale", False),
    ],
)
def test_wave1_deploy_validates_before_writing_outputs(tmp_path, ref, modules, valid):
    step = _wave1_workflow_step("cd-deploy.yml", "Resolve target ref and modules")
    assert step["env"] == {
        "INPUT_REF": "${{ inputs.ref }}",
        "INPUT_MODULES": "${{ inputs.modules_to_upgrade }}",
    }
    output = tmp_path / "output"
    result = _wave1_run_bash(
        step["run"],
        tmp_path,
        {
            "INPUT_REF": ref,
            "INPUT_MODULES": modules,
            "GITHUB_OUTPUT": output.as_posix(),
        },
    )
    assert (result.returncode == 0) is valid
    if valid:
        assert output.read_text() == f"ref={ref}\nmodules={modules}\n"
    else:
        assert not output.exists()
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize(
    ("module", "valid"),
    [
        ("sale_2", True),
        ("", True),
        ("Sale", False),
        ("-sale", False),
        ("sale\nother", False),
        ("$(touch injected)", False),
    ],
)
def test_wave1_stage2_validates_module_input(tmp_path, module, valid):
    step = _wave1_workflow_step("ci-stage2-runtime.yml", "Detect target Odoo modules")
    assert step["env"]["INPUT_MODULE_NAME"] == "${{ inputs.module_name }}"
    output = tmp_path / "output"
    result = _wave1_run_bash(
        step["run"],
        tmp_path,
        {
            "INPUT_MODULE_NAME": module,
            "GITHUB_OUTPUT": output.as_posix(),
        },
    )
    assert (result.returncode == 0) is valid, result.stderr
    if valid:
        assert output.read_text() == f"list={module}\n"
    else:
        assert not output.exists()
    assert not (tmp_path / "injected").exists()


def test_wave1_stage2_passes_each_module_as_one_argument(tmp_path):
    step = _wave1_workflow_step(
        "ci-stage2-runtime.yml",
        "Verify modules with Stage 2 Docker Odoo runtime",
    )
    assert step["env"]["TARGET_MODULES"] == "${{ steps.modules.outputs.list }}"
    log = tmp_path / "calls"
    result = _wave1_run_bash(
        'uv() { printf "%s\\n" "$*" >> "$CALL_LOG"; };\n' + step["run"],
        tmp_path,
        {"TARGET_MODULES": "base sale_2", "CALL_LOG": log.as_posix()},
    )
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        "run odoo-harness verify base --with-runtime",
        "run odoo-harness verify sale_2 --with-runtime",
    ]


def test_wave1_deploy_requires_pinned_host_keys(tmp_path):
    step = _wave1_workflow_step("cd-deploy.yml", "Validate deployment configuration")
    assert (
        step["env"]["DEPLOY_SSH_KNOWN_HOSTS"] == "${{ secrets.DEPLOY_SSH_KNOWN_HOSTS }}"
    )
    env = {key: "fixture" for key in step["env"]}
    env["DEPLOY_SSH_KNOWN_HOSTS"] = ""
    result = _wave1_run_bash(step["run"], tmp_path, env)
    assert result.returncode == 1
    assert "DEPLOY_SSH_KNOWN_HOSTS" in result.stdout
    env["DEPLOY_SSH_KNOWN_HOSTS"] = "fixture-host-key"
    assert _wave1_run_bash(step["run"], tmp_path, env).returncode == 0


_WAVE1_DEPLOY_STUBS = r"""
install() { mkdir -p "${@: -1}"; }
chmod() { printf 'chmod:%s\n' "$*" >> "$CALL_LOG"; }
git() {
    printf 'git:%s\n' "$*" >> "$CALL_LOG"
    case "$1" in
        fetch) return "$FETCH_RC" ;;
        for-each-ref)
            [[ "$ENUM_RC" == 0 ]] || return "$ENUM_RC"
            if [[ "$GIT_MODE" == branch &&
                  "${@: -1}" == refs/remotes/origin/main ]]; then
                printf '%s\n' refs/remotes/origin/main
            elif [[ "$GIT_MODE" == tag && "${@: -1}" == refs/tags/v58 ]]; then
                printf '%s\n' refs/tags/v58
            fi ;;
        rev-parse) printf '%s\n' abcdef123456789012345678901234567890123456 ;;
        checkout) return "$CHECKOUT_RC" ;;
        *) return 92 ;;
    esac
}
ssh() {
    printf 'ssh:%s\n' "$*" >> "$CALL_LOG"
    [[ -f ~/.ssh/deploy_key && -f ~/.ssh/known_hosts ]] || return 93
    [[ "$(cat ~/.ssh/known_hosts)" == "$DEPLOY_SSH_KNOWN_HOSTS" ]] || return 94
    bash -c "${@: -1}"
}
export -f git ssh install chmod
"""


@pytest.mark.parametrize(
    ("mode", "ref", "fetch_rc", "enum_rc", "checkout_rc", "expected"),
    [
        ("branch", "main", "0", "0", "0", "refs/remotes/origin/main"),
        ("tag", "v58", "0", "0", "0", "refs/tags/v58"),
        ("sha", "abcdef1", "0", "0", "0", "abcdef123456789012345678901234567890123456"),
        ("unknown", "missing", "0", "0", "0", None),
        ("branch", "main", "7", "0", "0", None),
        ("branch", "main", "0", "7", "0", None),
        ("branch", "main", "0", "0", "7", None),
    ],
)
def test_wave1_deploy_quotes_arguments_and_stops_on_git_errors(
    tmp_path,
    mode,
    ref,
    fetch_rc,
    enum_rc,
    checkout_rc,
    expected,
):
    step = _wave1_workflow_step("cd-deploy.yml", "Deploy & upgrade via SSH")
    run = step["run"]
    assert "ssh-keyscan" not in run
    assert "|| true" not in run
    assert run.index("trap ") < run.index("> ~/.ssh/deploy_key")
    remote = tmp_path / "remote space's;literal"
    scripts = remote / "docker/scripts"
    scripts.mkdir(parents=True)
    (scripts / "upgrade.sh").write_text('printf "upgraded:%s\\n" "$*" >> "$CALL_LOG"\n')
    log = tmp_path / "calls"
    result = _wave1_run_bash(
        _WAVE1_DEPLOY_STUBS + run,
        tmp_path,
        {
            "HOME": tmp_path.as_posix(),
            "CALL_LOG": log.as_posix(),
            "GIT_MODE": mode,
            "FETCH_RC": fetch_rc,
            "ENUM_RC": enum_rc,
            "CHECKOUT_RC": checkout_rc,
            "DEPLOY_HOST": "fixture.invalid",
            "DEPLOY_USER": "fixture",
            "DEPLOY_SSH_KEY": "fixture-key",
            "DEPLOY_SSH_KNOWN_HOSTS": "fixture-host-key",
            "DEPLOY_PORT": "22",
            "DEPLOY_PATH": remote.as_posix(),
            "TARGET_REF": ref,
            "MODULES": "base,sale_2",
        },
    )
    assert log.is_file(), result.stderr
    calls = log.read_text()
    assert "StrictHostKeyChecking=yes" in calls
    assert "UserKnownHostsFile=" in calls
    assert not (tmp_path / ".ssh/deploy_key").exists()
    assert not (tmp_path / ".ssh/known_hosts").exists()
    if expected is None:
        assert result.returncode != 0
        assert "upgraded:" not in calls
    else:
        assert result.returncode == 0, result.stderr
        assert f"git:checkout --detach {expected}\n" in calls
        assert "upgraded:base,sale_2\n" in calls
