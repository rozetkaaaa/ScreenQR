<#
.SYNOPSIS
    Builds ScreenQR standalone EXE, generates SHA-256 version.json, publishes a GitHub Release,
    and updates GitHub Pages (PWA + version.json + iOS Shortcut) so all devices auto-update.
.PARAMETER SkipBuild
    Reuse existing dist\ScreenQR.exe instead of rebuilding with PyInstaller.
.PARAMETER ReleaseNotes
    Release notes string embedded into version.json and the GitHub Release body.
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [string]$ReleaseNotes = "ScreenQR OTA update"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$py = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

$version = (& $py -c "import sys; sys.path.insert(0, 'desktop'); import screenqr; print(screenqr.__version__)").Trim()
$tag = "v$version"
$repo = (& $py -c "import sys; sys.path.insert(0, 'desktop'); import screenqr; print(screenqr.__default_repo__)").Trim()

Write-Host "[ScreenQR] Publishing $tag to $repo..." -ForegroundColor Cyan

if (-not $SkipBuild) {
    Write-Host "[ScreenQR] Building standalone dist\ScreenQR.exe..." -ForegroundColor Cyan
    & $py installers\windows\build_exe.py --mode onefile
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
}

$exePath = Join-Path $repoRoot 'dist\ScreenQR.exe'
if (-not (Test-Path $exePath)) { throw "Missing $exePath" }

# Stage release assets
$stageDir = Join-Path $repoRoot 'dist\release_stage'
if (Test-Path $stageDir) { Remove-Item -Recurse -Force $stageDir }
New-Item -ItemType Directory -Force -Path $stageDir | Out-Null

Copy-Item $exePath (Join-Path $stageDir 'ScreenQR.exe') -Force

$winZipDir = Join-Path $stageDir 'win_zip_tmp'
New-Item -ItemType Directory -Force -Path $winZipDir | Out-Null
Copy-Item $exePath $winZipDir
Copy-Item (Join-Path $repoRoot 'installers\windows\Install-ScreenQR.bat') $winZipDir
Copy-Item (Join-Path $repoRoot 'installers\windows\install.ps1') $winZipDir
Copy-Item (Join-Path $repoRoot 'installers\windows\uninstall.ps1') $winZipDir
Copy-Item (Join-Path $repoRoot 'README.md') $winZipDir
$winZip = Join-Path $stageDir 'ScreenQR-windows-x64.zip'
Compress-Archive -Path "$winZipDir\*" -DestinationPath $winZip -Force
Remove-Item -Recurse -Force $winZipDir

$shortcutSrc = Join-Path $repoRoot 'mobile\ios\shortcut\ScreenQR-BackTap.shortcut'
if (Test-Path $shortcutSrc) {
    Copy-Item $shortcutSrc (Join-Path $stageDir 'ScreenQR-BackTap.shortcut') -Force
}

$manifestPath = Join-Path $stageDir 'version.json'
$sumsPath = Join-Path $stageDir 'SHA256SUMS.txt'

& $py scripts\generate_version_manifest.py `
    --version $version `
    --tag $tag `
    --repo $repo `
    --release-notes $ReleaseNotes `
    --assets-dir $stageDir `
    --output $manifestPath `
    --sha256sums-output $sumsPath
if ($LASTEXITCODE -ne 0) { throw "Manifest generation failed." }

# Create or update GitHub Release
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$null = gh release view $tag --repo $repo 2>&1
$releaseExists = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $prevEap

if ($releaseExists) {
    Write-Host "[ScreenQR] Updating existing GitHub Release $tag..." -ForegroundColor Cyan
    gh release upload $tag `
        (Join-Path $stageDir 'ScreenQR.exe') `
        $winZip `
        (Join-Path $stageDir 'ScreenQR-BackTap.shortcut') `
        $manifestPath `
        $sumsPath `
        --repo $repo --clobber
    if ($LASTEXITCODE -ne 0) { throw "gh release upload failed." }
    gh release edit $tag --repo $repo --notes $ReleaseNotes --latest
    if ($LASTEXITCODE -ne 0) { throw "gh release edit failed." }
} else {
    Write-Host "[ScreenQR] Creating GitHub Release $tag..." -ForegroundColor Cyan
    gh release create $tag `
        (Join-Path $stageDir 'ScreenQR.exe') `
        $winZip `
        (Join-Path $stageDir 'ScreenQR-BackTap.shortcut') `
        $manifestPath `
        $sumsPath `
        --repo $repo `
        --title "ScreenQR $tag" `
        --notes $ReleaseNotes `
        --latest
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed." }
}

# Deploy GitHub Pages (PWA + version.json + iOS shortcut portal)
$pagesTmp = Join-Path ([System.IO.Path]::GetTempPath()) ("screenqr-gh-pages-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $pagesTmp | Out-Null
try {
    Copy-Item -Path (Join-Path $repoRoot 'mobile\pwa\*') -Destination $pagesTmp -Recurse -Force
    Copy-Item -Path $manifestPath -Destination (Join-Path $pagesTmp 'version.json') -Force
    $iosOut = Join-Path $pagesTmp 'ios'
    New-Item -ItemType Directory -Force -Path $iosOut | Out-Null
    Copy-Item -Path (Join-Path $repoRoot 'mobile\ios\shortcut\INSTALL_IOS.html') -Destination (Join-Path $iosOut 'INSTALL_IOS.html') -Force
    Copy-Item -Path (Join-Path $repoRoot 'mobile\ios\shortcut\INSTALL_IOS.html') -Destination (Join-Path $iosOut 'index.html') -Force
    if (Test-Path $shortcutSrc) {
        Copy-Item -Path $shortcutSrc -Destination (Join-Path $iosOut 'ScreenQR-BackTap.shortcut') -Force
    }
    Set-Content -Path (Join-Path $pagesTmp '.nojekyll') -Value "" -NoNewline

    $originUrl = (git remote get-url origin).Trim()
    Push-Location $pagesTmp
    $prevEap2 = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    git init -b gh-pages 2>&1 | Out-Null
    git config user.name "ScreenQR Publisher"
    git config user.email "publisher@screenqr.local"
    git add -A
    git commit -m "deploy: ScreenQR $tag PWA, version.json, and iOS shortcut portal" 2>&1 | Out-Null
    git remote add origin $originUrl
    git push -f origin gh-pages 2>&1
    $pushRc = $LASTEXITCODE
    $ErrorActionPreference = $prevEap2
    Pop-Location
    if ($pushRc -ne 0) { throw "git push gh-pages failed with code $pushRc" }
} finally {
    Remove-Item -Recurse -Force $pagesTmp -ErrorAction SilentlyContinue
}

Write-Host "[ScreenQR] Release $tag published and GitHub Pages updated!" -ForegroundColor Green
