# SPDX-License-Identifier: AGPL-3.0-only
# One-line start on a fresh Windows machine: clone the app, then install everything and start it.
#   powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1
# Nothing is installed system-wide and no administrator rights are used: what is missing is printed with the command
# that adds it.
param(
    [string]$Dir = $(if ($env:WILLTOON_DIR) { $env:WILLTOON_DIR } else { "willtoon" })
)
$ErrorActionPreference = "Stop"

# The repository to clone. Placeholder until the public repository exists.
$RepoUrl = "https://github.com/willtoon-app/willtoon.git"

function Have($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# The same as in install.ps1: the app's packages exist ready-made for Python 3.12, 3.13 and 3.14 (tools/install.py PY_MIN,
# PY_MAX). "py -3" alone would take the newest one there is, so the three are asked for by name first. Looking must not
# install a Python.
function Find-Python {
    $ErrorActionPreference = "SilentlyContinue"   # py writes to stderr when it lacks a version; that is no error here
    $was = $env:PYTHON_MANAGER_AUTOMATIC_INSTALL
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = "0"
    $found = $null
    foreach ($c in @("py -3.13", "py -3.12", "py -3.14", "py -3", "python")) {
        $exe, $opt = $c -split " "
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $ask = @($opt | Where-Object { $_ }) + @("-c", 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))')
        & $exe @ask 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $found = $c; break }
    }
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = $was
    return $found
}

$missing = @()
if (-not (Have "git")) { $missing += "git (https://git-scm.com/download/win, or: winget install --id Git.Git)" }
if (-not (Find-Python)) {
    $missing += "Python 3.12, 3.13 or 3.14; an older or newer one does not work (winget install --id Python.Python.3.13, or: https://www.python.org/downloads/windows/)"
}
if ($missing.Count -gt 0) {
    Write-Host "This machine is missing:"
    foreach ($m in $missing) { Write-Host "  - $m" }
    Write-Host ""
    Write-Host "Nothing was changed. Install those, then run this script again."
    exit 1
}

if (Test-Path "tools\install.py") {
    Write-Host "Installing in the clone this script is in."
} else {
    if (Test-Path (Join-Path $Dir ".git")) {
        Write-Host "Using the existing clone in .\$Dir"
    } else {
        Write-Host "Cloning into .\$Dir"
        git clone --depth 1 $RepoUrl $Dir
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    Set-Location $Dir
}

Write-Host ""
Write-Host "Installing what the app needs (the text finder too); this downloads about 55 GB the first time."
& powershell -ExecutionPolicy Bypass -File ".\install.ps1" -Start
exit $LASTEXITCODE
