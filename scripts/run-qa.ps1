#!/usr/bin/env pwsh
# Full local QA gate — mirrors CI
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } elseif (Test-Path "./.venv/bin/python") { "./.venv/bin/python" } else { "python" }
$isortExe = if (Test-Path ".\.venv\Scripts\isort.exe") { ".\.venv\Scripts\isort.exe" } elseif (Test-Path "./.venv/bin/isort") { "./.venv/bin/isort" } else { "isort" }
if (-not (Test-Path $py)) {
    python -m venv .venv
    & $py -m pip install -e ".[dev]" -q
}

function Invoke-QaStep {
    param([string]$Label, [scriptblock]$Action)
    Write-Host "== $Label ==" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "QA step '$Label' failed with exit code $LASTEXITCODE"
    }
}

Invoke-QaStep "compileall" { & $py -m compileall -q src tests }
Invoke-QaStep "ruff" { & $py -m ruff check src tests }
Invoke-QaStep "black" { & $py -m black --check src tests }
Invoke-QaStep "isort" { & $isortExe --check-only src tests }
Invoke-QaStep "mypy" { & $py -m mypy src/chabokan_ctl }
Invoke-QaStep "pytest" { & $py -m pytest -q }
Invoke-QaStep "build" { & $py -m build -q }

Write-Host "All QA checks passed." -ForegroundColor Green
