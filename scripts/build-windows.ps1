[CmdletBinding()]
param(
    [string]$OutputDirectory = "dist"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepositoryRoot

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    Write-Host ""
    Write-Host ("> {0} {1}" -f $Executable, ($Arguments -join " ")) -ForegroundColor Cyan
    & $Executable @Arguments
    $ExitCode = $LASTEXITCODE
    if ($ExitCode -ne 0) {
        throw ("Command failed with exit code {0}: {1} {2}" -f $ExitCode, $Executable, ($Arguments -join ' '))
    }
}

if ($env:OS -ne "Windows_NT") {
    throw "This script builds the Windows x86-64 OXT and must run on Windows."
}
if (-not [Environment]::Is64BitOperatingSystem) {
    throw "The Windows x86-64 package requires a 64-bit Windows installation."
}

foreach ($Tool in @("rustup", "cargo", "rustc", "python")) {
    if (-not (Get-Command $Tool -ErrorAction SilentlyContinue)) {
        throw "Required command '$Tool' was not found on PATH. Install Rust with rustup and Python 3.11+, then reopen PowerShell."
    }
}

$PythonVersion = (& python -c "import sys; print('.'.join(map(str, sys.version_info[:3])))").Trim()
if ($LASTEXITCODE -ne 0 -or [version]$PythonVersion -lt [version]"3.11") {
    throw "Python 3.11 or newer is required. Found: $PythonVersion"
}

Write-Host "Repository: $RepositoryRoot" -ForegroundColor Green
Write-Host "Python: $PythonVersion" -ForegroundColor Green
Write-Host "Rust target: x86_64-pc-windows-msvc" -ForegroundColor Green
Write-Host "Output directory: $OutputDirectory" -ForegroundColor Green
Write-Host "The MSVC C++ build tools and a Windows SDK must be installed." -ForegroundColor Yellow

Invoke-Checked "rustup" @("toolchain", "install", "stable", "--component", "rustfmt", "--component", "clippy")
Invoke-Checked "rustup" @("target", "add", "x86_64-pc-windows-msvc", "--toolchain", "stable")

# Generate a lockfile only when one is absent. Existing dependency resolution
# is preserved and all subsequent Cargo commands use --locked.
$LockFile = Join-Path $RepositoryRoot "bridge/Cargo.lock"
if (-not (Test-Path -LiteralPath $LockFile -PathType Leaf)) {
    Write-Host "No bridge/Cargo.lock found; resolving dependencies once." -ForegroundColor Yellow
    Invoke-Checked "cargo" @("+stable", "generate-lockfile", "--manifest-path", "bridge/Cargo.toml")
} else {
    Write-Host "Reusing existing bridge/Cargo.lock." -ForegroundColor Green
}

Invoke-Checked "cargo" @("+stable", "fmt", "--manifest-path", "bridge/Cargo.toml", "--all", "--", "--check")
Invoke-Checked "cargo" @("+stable", "test", "--manifest-path", "bridge/Cargo.toml", "--locked", "--all-targets")
Invoke-Checked "cargo" @("+stable", "clippy", "--manifest-path", "bridge/Cargo.toml", "--locked", "--all-targets", "--", "-D", "warnings")
Invoke-Checked "cargo" @("+stable", "build", "--manifest-path", "bridge/Cargo.toml", "--locked", "--release", "--target", "x86_64-pc-windows-msvc")

# Keep Python bytecode outside extension sources because the OXT packager
# intentionally rejects __pycache__ and .pyc files in the package source.
$PreviousPythonCache = $env:PYTHONPYCACHEPREFIX
$env:PYTHONPYCACHEPREFIX = Join-Path $env:TEMP "majik-python-cache"
try {
    Invoke-Checked "python" @("-m", "compileall", "-q", "extension/python", "tests/python", "tests/integration", "scripts/package_oxt.py")
} finally {
    if ($null -eq $PreviousPythonCache) {
        Remove-Item Env:PYTHONPYCACHEPREFIX -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPYCACHEPREFIX = $PreviousPythonCache
    }
}

$PreviousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = "extension/python;scripts"
try {
    Invoke-Checked "python" @("-m", "unittest", "discover", "-s", "tests/python", "-v")

    $XmlValidation = "import xml.etree.ElementTree as ET; paths = ('extension/Addons.xcu', 'extension/META-INF/manifest.xml', 'extension/ProtocolHandler.xcu', 'extension/description.xml'); [ET.parse(path) for path in paths]; print('Validated extension XML files')"
    Invoke-Checked "python" @("-c", $XmlValidation)
} finally {
    if ($null -eq $PreviousPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $PreviousPythonPath
    }
}

$BridgeBinary = Join-Path $RepositoryRoot "bridge/target/x86_64-pc-windows-msvc/release/majik-signature-office-bridge.exe"
if (-not (Test-Path -LiteralPath $BridgeBinary -PathType Leaf)) {
    throw "Expected Windows bridge executable was not produced: $BridgeBinary"
}

if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputPath = [System.IO.Path]::GetFullPath($OutputDirectory)
} else {
    $OutputPath = [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $OutputDirectory))
}
New-Item -ItemType Directory -Force -Path $OutputPath | Out-Null

Invoke-Checked "python" @(
    "scripts/package_oxt.py",
    "--extension-root", "extension",
    "--bridge-binary", $BridgeBinary,
    "--target", "windows-x86_64",
    "--output", $OutputPath
)

$Packages = Get-ChildItem -LiteralPath $OutputPath -Filter "*.oxt" -File |
    Sort-Object LastWriteTime -Descending
if (-not $Packages) {
    throw "The package builder completed without producing an OXT in $OutputPath."
}

Write-Host ""
Write-Host "Windows OXT build completed." -ForegroundColor Green
Write-Host "Packages and SHA-256 checksums: $OutputPath" -ForegroundColor Green
$Packages | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize
