# SPDX-License-Identifier: AGPL-3.0-only
# One click (Windows, PowerShell): every model, font and program file the app needs (checked by SHA-256, resumable) and
# the app's Python packages in .venv. Run it again at any time: what is there and right is kept.
#   .\install.ps1                 install everything (the text finder included)
#   .\install.ps1 -Start          … and start the app at the end
#   .\install.ps1 -NoFinder       … without the 🔍 text finder
#   .\install.ps1 -FinderBuild vulkan
# If PowerShell refuses to run it:  powershell -ExecutionPolicy Bypass -File .\install.ps1
param(
    [switch]$Start,
    [switch]$NoFinder,
    [switch]$Check,
    [switch]$List,
    [switch]$Quick,
    [switch]$DryRun,
    [ValidateSet("auto", "cuda", "vulkan", "source", "none")]
    [string]$FinderBuild = "",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

$pass = @()
if ($Start) { $pass += "--start" }
if ($NoFinder) { $pass += "--no-finder" }
if ($Check) { $pass += "--check" }
if ($List) { $pass += "--list" }
if ($Quick) { $pass += "--quick" }
if ($DryRun) { $pass += "--dry-run" }
if ($FinderBuild) { $pass += @("--finder-build", $FinderBuild) }
if ($Rest) { $pass += $Rest }

# The app's packages exist ready-made for Python 3.12, 3.13 and 3.14 (tools/install.py PY_MIN, PY_MAX). "py -3" alone would
# take the newest one there is, so the three are asked for by name first. Looking must not install a Python.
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
$py = Find-Python
if (-not $py) {
    Write-Host "Python 3.12, 3.13 or 3.14 is needed (an older or newer one does not work):"
    Write-Host "winget install --id Python.Python.3.13    or https://www.python.org/downloads/windows/"
    exit 1
}

$exe, $opt = $py -split " "
$run = @($opt | Where-Object { $_ }) + @("tools\install.py", "--deps") + $pass
& $exe @run
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# -Start ran the app to its end: the hint would come after it exited, so it is skipped then
if (-not $Start) {
    Write-Host ""
    Write-Host "Start the app: start.bat   then open http://127.0.0.1:8190/"
}
if (-not $Start -and -not $Check -and -not $List) { Read-Host "Press Enter to close" | Out-Null }
