<#
.SYNOPSIS
  CrowdSight verification entrypoint (Windows). Mirrors .github/workflows/ci.yml.
.DESCRIPTION
  -Fast : ruff + mypy + semantic lint + pytest -q -x (no coverage gate, no web build)
  -Full : everything CI runs, including the >=85% coverage gate and the web build
  -NoWeb: skip frontend stages
#>
[CmdletBinding()]
param(
  [switch]$Fast,
  [switch]$Full,
  [switch]$NoWeb
)

$ErrorActionPreference = 'Continue'
$mode = if ($Fast) { 'fast' } else { 'full' }

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repoRoot

# Locate the venv bin dir cross-platform.
if (Test-Path '.venv/Scripts/python.exe') {
  $venvBin = Join-Path $repoRoot '.venv/Scripts'
  $py = Join-Path $venvBin 'python.exe'
} elseif (Test-Path '.venv/bin/python') {
  $venvBin = Join-Path $repoRoot '.venv/bin'
  $py = Join-Path $venvBin 'python'
} else {
  $venvBin = $null
  $py = (Get-Command python -ErrorAction SilentlyContinue).Source
  Write-Warning "No .venv found, falling back to $py"
}

# Invoke tools via `python -m <tool>` rather than the console-script shims.
# Shims hardcode an absolute interpreter path at install time and break if the
# venv is moved or renamed; `python -m` always resolves against $py.
function Invoke-Tool {
  param([string]$Tool, [string[]]$ToolArgs)
  & $py -m $Tool @ToolArgs
  return $LASTEXITCODE
}

$failed = [System.Collections.Generic.List[string]]::new()
$started = Get-Date

function Stage {
  param([string]$Name, [scriptblock]$Body)
  Write-Host ""
  Write-Host "=== $Name ==="
  & $Body
  if ($LASTEXITCODE -ne 0) {
    Write-Host "--- FAIL: $Name" -ForegroundColor Red
    $script:failed.Add($Name)
  } else {
    Write-Host "--- PASS: $Name" -ForegroundColor Green
  }
}

# 0. Invariant: no weights, video, or .env committed.
Stage 'Forbidden binaries' {
  $tracked = & git ls-files
  $bad = $tracked | Where-Object { $_ -match '\.(pt|pth|onnx|mp4|avi|mov)$' -or $_ -match '(^|/)\.env$' }
  if ($bad) {
    Write-Host 'Forbidden files tracked in git:' -ForegroundColor Red
    $bad | ForEach-Object { Write-Host "  $_" }
    $global:LASTEXITCODE = 1
  } else {
    Write-Host 'Git tree is clean of weights, video, and .env.'
    $global:LASTEXITCODE = 0
  }
}

Stage 'Ruff'          { Invoke-Tool 'ruff' @('check', 'src/crowdsight/service', 'tests') | Out-Null }
Stage 'Mypy (strict)' { Invoke-Tool 'mypy' @('src/crowdsight/service') | Out-Null }
Stage 'Semantic lint' { & $py 'scripts/semantic_lint.py' }

if ($mode -eq 'fast') {
  Stage 'Pytest (fast, fail-fast)' { Invoke-Tool 'pytest' @('-q', '-x') | Out-Null }
} else {
  Stage 'Pytest + coverage gate' {
    Invoke-Tool 'pytest' @('--cov=src/crowdsight/service', '--cov-report=term-missing', '--cov-fail-under=85') | Out-Null
  }
}

if (-not $NoWeb -and (Test-Path 'web')) {
  if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
    Write-Warning 'pnpm not on PATH, skipping web stages'
  } elseif ($mode -eq 'fast') {
    Stage 'Frontend typecheck' { Push-Location web; pnpm run typecheck; Pop-Location }
  } else {
    Stage 'Frontend install (frozen lockfile)' { Push-Location web; pnpm install --frozen-lockfile; Pop-Location }
    Stage 'Frontend check (tsc + vitest)'      { Push-Location web; pnpm run check; Pop-Location }
    Stage 'Frontend build'                     { Push-Location web; pnpm run build; Pop-Location }
  }
}

$elapsed = [int]((Get-Date) - $started).TotalSeconds
Write-Host ''
Write-Host '================================================'
Write-Host "verify.ps1 -$mode finished in ${elapsed}s"
if ($failed.Count -eq 0) {
  Write-Host 'RESULT: PASS - all stages green' -ForegroundColor Green
  exit 0
}
Write-Host "RESULT: FAIL - $($failed.Count) stage(s) failed:" -ForegroundColor Red
$failed | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
exit 1
