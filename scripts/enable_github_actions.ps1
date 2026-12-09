<#
.SYNOPSIS
    Enables automatic GitHub Actions cross-OS builds & Pages deploys on every push to main.
.DESCRIPTION
    Refreshes GitHub CLI OAuth token with the `workflow` scope, copies
    `scripts/release-all.workflow.yml` into `.github/workflows/release-all.yml`,
    commits, and pushes to `origin/main`.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

Write-Host "[ScreenQR] Requesting GitHub 'workflow' scope via gh CLI..." -ForegroundColor Cyan
gh auth refresh -h github.com -s workflow

$src = Join-Path $repoRoot 'scripts\release-all.workflow.yml'
$dstDir = Join-Path $repoRoot '.github\workflows'
$dst = Join-Path $dstDir 'release-all.yml'

if (-not (Test-Path $src)) {
    throw "Workflow template not found: $src"
}

New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
Copy-Item -Path $src -Destination $dst -Force

git add .github/workflows/release-all.yml
git commit -m "ci: enable automatic cross-OS GitHub Actions release and Pages pipeline"
git push origin main

Write-Host "[ScreenQR] GitHub Actions CI/CD enabled! Every push to main now auto-builds & publishes OTA updates." -ForegroundColor Green
