[CmdletBinding()]
param(
    [string]$OutputDirectory = "dist"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepositoryRoot

$PythonCacheSearchRoots = @("extension", "tests", "scripts")
$PythonCacheDirectoryNames = @(
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hypothesis"
)
$PythonCacheDirectory = Join-Path ([System.IO.Path]::GetTempPath()) "majik-signature-libreoffice-python-cache"

function Remove-PythonCaches {
    param(
        [Parameter(Mandatory = $true)][string[]]$SearchRoots
    )

    foreach ($RelativeRoot in $SearchRoots) {
        $SearchRoot = Join-Path $RepositoryRoot $RelativeRoot
        if (-not (Test-Path -LiteralPath $SearchRoot -PathType Container)) {
            continue
        }

        foreach ($CacheName in $PythonCacheDirectoryNames) {
            $CacheDirectories = @(
                Get-ChildItem -LiteralPath $SearchRoot -Directory -Recurse -Force -Filter $CacheName
            ) | Sort-Object { $_.FullName.Length } -Descending

            foreach ($Cache in $CacheDirectories) {
                Remove-Item -LiteralPath $Cache.FullName -Recurse -Force
                Write-Host ("Removed Python cache: {0}" -f $Cache.FullName) -ForegroundColor DarkGray
            }
        }

        $BytecodeFiles = @(
            Get-ChildItem -Path (Join-Path $SearchRoot "*") -File -Recurse -Force -Include @("*.pyc", "*.pyo")
        )
        foreach ($BytecodeFile in $BytecodeFiles) {
            Remove-Item -LiteralPath $BytecodeFile.FullName -Force
            Write-Host ("Removed Python bytecode: {0}" -f $BytecodeFile.FullName) -ForegroundColor DarkGray
        }
    }

    foreach ($CacheName in $PythonCacheDirectoryNames) {
        $RootCache = Join-Path $RepositoryRoot $CacheName
        if (Test-Path -LiteralPath $RootCache -PathType Container) {
            Remove-Item -LiteralPath $RootCache -Recurse -Force
            Write-Host ("Removed Python cache: {0}" -f $RootCache) -ForegroundColor DarkGray
        }
    }

    $RootBytecodeFiles = @(
        Get-ChildItem -Path (Join-Path $RepositoryRoot "*.pyc") -File -Force -ErrorAction SilentlyContinue
        Get-ChildItem -Path (Join-Path $RepositoryRoot "*.pyo") -File -Force -ErrorAction SilentlyContinue
    )
    foreach ($BytecodeFile in $RootBytecodeFiles) {
        Remove-Item -LiteralPath $BytecodeFile.FullName -Force
        Write-Host ("Removed Python bytecode: {0}" -f $BytecodeFile.FullName) -ForegroundColor DarkGray
    }
}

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

if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputPath = [System.IO.Path]::GetFullPath($OutputDirectory)
} else {
    $OutputPath = [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $OutputDirectory))
}

$OutputPathComparison = $OutputPath.TrimEnd([char[]]@('\', '/'))
$RepositoryRootComparison = [System.IO.Path]::GetFullPath($RepositoryRoot).TrimEnd([char[]]@('\', '/'))
$OutputVolumeRoot = [System.IO.Path]::GetPathRoot($OutputPath).TrimEnd([char[]]@('\', '/'))
if ([string]::Equals($OutputPathComparison, $OutputVolumeRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "OutputDirectory cannot be a drive or volume root because the build clears it before starting."
}
if ([string]::Equals($OutputPathComparison, $RepositoryRootComparison, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "OutputDirectory cannot be the repository root because the build clears it before starting."
}
if ($RepositoryRootComparison.StartsWith(
    ($OutputPathComparison + [System.IO.Path]::DirectorySeparatorChar),
    [System.StringComparison]::OrdinalIgnoreCase
)) {
    throw "OutputDirectory cannot be a parent of the repository because the build clears it before starting."
}

foreach ($ProtectedDirectory in @(".git", "bridge", "extension", "tests", "scripts", "docs")) {
    $ProtectedPath = [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $ProtectedDirectory)).TrimEnd([System.IO.Path]::DirectorySeparatorChar)
    if (
        [string]::Equals($OutputPathComparison, $ProtectedPath, [System.StringComparison]::OrdinalIgnoreCase) -or
        $OutputPathComparison.StartsWith(
            ($ProtectedPath + [System.IO.Path]::DirectorySeparatorChar),
            [System.StringComparison]::OrdinalIgnoreCase
        )
    ) {
        throw "OutputDirectory cannot be inside a source or repository metadata directory: $ProtectedDirectory"
    }
}

if (Test-Path -LiteralPath $OutputPath) {
    $ExistingOutput = Get-Item -LiteralPath $OutputPath -Force
    if (-not $ExistingOutput.PSIsContainer) {
        throw "OutputDirectory exists but is not a directory: $OutputPath"
    }
    if (($ExistingOutput.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "OutputDirectory cannot be a symbolic link or junction: $OutputPath"
    }

    Write-Host "Removing previous output directory: $OutputPath" -ForegroundColor Yellow
    Remove-Item -LiteralPath $OutputPath -Recurse -Force
}

Write-Host "Cleaning repository-local Python caches..." -ForegroundColor Yellow
Remove-PythonCaches -SearchRoots $PythonCacheSearchRoots

if (Test-Path -LiteralPath $PythonCacheDirectory) {
    Write-Host "Removing previous temporary Python cache: $PythonCacheDirectory" -ForegroundColor DarkGray
    Remove-Item -LiteralPath $PythonCacheDirectory -Recurse -Force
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
Write-Host "Output directory: $OutputPath" -ForegroundColor Green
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

# Keep Python bytecode in a temporary location for syntax compilation, and
# disable import-time bytecode writes so extension sources remain package-clean.
$PreviousPythonCachePrefix = $env:PYTHONPYCACHEPREFIX
$PreviousPythonNoBytecode = $env:PYTHONDONTWRITEBYTECODE
$PreviousPythonPath = $env:PYTHONPATH
$env:PYTHONPYCACHEPREFIX = $PythonCacheDirectory
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = "extension/python;scripts"

try {
    Invoke-Checked "python" @("-m", "compileall", "-q", "extension/python", "tests/python", "tests/integration", "scripts/package_oxt.py")
    Invoke-Checked "python" @("-m", "unittest", "discover", "-s", "tests/python", "-v")

    $XmlValidation = "import xml.etree.ElementTree as ET; paths = ('extension/Addons.xcu', 'extension/META-INF/manifest.xml', 'extension/ProtocolHandler.xcu', 'extension/description.xml'); [ET.parse(path) for path in paths]; print('Validated extension XML files')"
    Invoke-Checked "python" @("-c", $XmlValidation)
} finally {
    if ($null -eq $PreviousPythonCachePrefix) {
        Remove-Item Env:PYTHONPYCACHEPREFIX -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPYCACHEPREFIX = $PreviousPythonCachePrefix
    }

    if ($null -eq $PreviousPythonNoBytecode) {
        Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONDONTWRITEBYTECODE = $PreviousPythonNoBytecode
    }

    if ($null -eq $PreviousPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $PreviousPythonPath
    }

    if (Test-Path -LiteralPath $PythonCacheDirectory) {
        Remove-Item -LiteralPath $PythonCacheDirectory -Recurse -Force
    }
    Remove-PythonCaches -SearchRoots $PythonCacheSearchRoots
}

$BridgeBinary = Join-Path $RepositoryRoot "bridge/target/x86_64-pc-windows-msvc/release/majik-signature-office-bridge.exe"
if (-not (Test-Path -LiteralPath $BridgeBinary -PathType Leaf)) {
    throw "Expected Windows bridge executable was not produced: $BridgeBinary"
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
