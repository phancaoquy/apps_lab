param(
    [Parameter(Mandatory = $true)]
    [string]$Target,
    [ValidateSet("merge", "force")]
    [string]$Mode = "merge",
    [switch]$Update,
    [switch]$DryRun,
    [switch]$Json
)

$ErrorActionPreference = "Stop"
$HarnessRoot = Split-Path -Parent $PSScriptRoot
$Action = if ($Update) { "update" } else { "install" }

$CmdArgs = @("run", "--project", $HarnessRoot, "odoo-harness", $Action, $Target, "--mode", $Mode)
if ($DryRun) { $CmdArgs += "--dry-run" }
if ($Json) { $CmdArgs += "--json" }

& uv @CmdArgs
exit $LASTEXITCODE
