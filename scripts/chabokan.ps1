# Windows helper — sets UTF-8 and launches chabokan-ctl
# Usage: .\scripts\chabokan.ps1 <command> [options]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PYTHONIOENCODING = "utf-8"
if (-not $env:CHABOKAN_RTL) { $env:CHABOKAN_RTL = "auto" }
if (-not $env:CHABOKAN_FA_SURFACE) { $env:CHABOKAN_FA_SURFACE = "en" }
if (-not $env:CHABOKAN_GUI) { $env:CHABOKAN_GUI = "auto" }
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    [Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {}
python -m chabokan_ctl @Args
exit $LASTEXITCODE
