param(
    [Parameter(Mandatory = $true)]
    [string]$Target,
    [ValidateSet("merge", "force")]
    [string]$Mode = "merge",
    [switch]$Update,
    [switch]$DryRun,
    [switch]$Json,
    [switch]$Bootstrap,
    [switch]$SkipSlpSync,
    [string]$GeminiPluginsDir = "",
    [switch]$SkipSlpNpm
)

$ErrorActionPreference = "Stop"
$HarnessRoot = Split-Path -Parent $PSScriptRoot
$Action = if ($Update) { "update" } else { "install" }

$CmdArgs = @("run", "--project", $HarnessRoot, "odoo-harness", $Action, $Target, "--mode", $Mode)
if ($DryRun) { $CmdArgs += "--dry-run" }
if ($Json) { $CmdArgs += "--json" }
if (-not $SkipSlpSync) {
    $CmdArgs += "--sync-slp-graph"
    if ($GeminiPluginsDir) { $CmdArgs += @("--gemini-plugins-dir", $GeminiPluginsDir) }
    if ($SkipSlpNpm) { $CmdArgs += "--skip-slp-npm" }
}

& uv @CmdArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($Bootstrap -and -not $DryRun) {
    Push-Location $Target
    try {
        & uv sync
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        if (Test-Path "package-lock.json") {
            & npm ci
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } elseif (Test-Path "package.json") {
            & npm install
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        & uv run odoo-harness doctor
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}
exit 0
