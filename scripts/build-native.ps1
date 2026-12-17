[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("windows-x86_64", "linux-x86_64", "macos-aarch64")]
    [string]$Target,

    [string]$BinDirectory = "bin"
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
    if ($LASTEXITCODE -ne 0) {
        throw ("Command failed with exit code {0}: {1} {2}" -f $LASTEXITCODE, $Executable, ($Arguments -join " "))
    }
}

$CurrentArchitecture = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
$CurrentOS = if ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows)) {
    "windows"
} elseif ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Linux)) {
    "linux"
} elseif ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::OSX)) {
    "macos"
} else {
    "unknown"
}

$ExpectedOS = @{
    "windows-x86_64" = "windows"
    "linux-x86_64" = "linux"
    "macos-aarch64" = "macos"
}[$Target]

$ExpectedArchitecture = if ($Target -eq "macos-aarch64") { "arm64" } else { "x64" }
$NormalizedArchitecture = if ($CurrentArchitecture -in @("x64", "amd64", "x86_64")) {
    "x64"
} elseif ($CurrentArchitecture -in @("arm64", "aarch64")) {
    "arm64"
} else {
    $CurrentArchitecture
}

if ($CurrentOS -ne $ExpectedOS) {
    throw "Target $Target must be built on $ExpectedOS. Current host: $CurrentOS."
}
if ($NormalizedArchitecture -ne $ExpectedArchitecture) {
    throw "Target $Target requires a $ExpectedArchitecture host. Current host architecture: $CurrentArchitecture."
}

$PythonCommand = if ($CurrentOS -eq "windows") { "python" } else { "python3" }

foreach ($Tool in @("rustup", "cargo", "rustc", $PythonCommand)) {
    if (-not (Get-Command $Tool -ErrorAction SilentlyContinue)) {
        throw "Required command '$Tool' was not found on PATH."
    }
}

$PythonVersion = (& $PythonCommand -c "import sys; print('.'.join(map(str, sys.version_info[:3])))").Trim()
if ($LASTEXITCODE -ne 0 -or [version]$PythonVersion -lt [version]"3.11") {
    throw "Python 3.11 or newer is required. Found: $PythonVersion"
}

$CargoLock = Join-Path $RepositoryRoot "bridge/Cargo.lock"
if (-not (Test-Path -LiteralPath $CargoLock -PathType Leaf)) {
    throw "bridge/Cargo.lock is missing. Generate and review it before building; release builds must not resolve dependencies implicitly."
}

$RustTarget = @{
    "windows-x86_64" = "x86_64-pc-windows-msvc"
    "linux-x86_64" = "x86_64-unknown-linux-gnu"
    "macos-aarch64" = "aarch64-apple-darwin"
}[$Target]

$BinaryName = if ($Target -eq "windows-x86_64") {
    "majik-signature-office-bridge.exe"
} else {
    "majik-signature-office-bridge"
}

$OutputRoot = if ([System.IO.Path]::IsPathRooted($BinDirectory)) {
    [System.IO.Path]::GetFullPath($BinDirectory)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $BinDirectory))
}

$OutputRootComparison = $OutputRoot.TrimEnd([char[]]@("\", "/"))
$RepositoryComparison = [System.IO.Path]::GetFullPath($RepositoryRoot).TrimEnd([char[]]@("\", "/"))
if ([string]::Equals($OutputRootComparison, $RepositoryComparison, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "BinDirectory cannot be the repository root."
}
if ($RepositoryComparison.StartsWith(
    ($OutputRootComparison + [System.IO.Path]::DirectorySeparatorChar),
    [System.StringComparison]::OrdinalIgnoreCase
)) {
    throw "BinDirectory cannot be a parent of the repository root."
}

$ProtectedPaths = @(".git", "bridge", "extension", "scripts", "tests") |
    ForEach-Object { [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $_)).TrimEnd([char[]]@("\", "/")) }
foreach ($ProtectedPath in $ProtectedPaths) {
    if (
        [string]::Equals($OutputRootComparison, $ProtectedPath, [System.StringComparison]::OrdinalIgnoreCase) -or
        $OutputRootComparison.StartsWith(
            ($ProtectedPath + [System.IO.Path]::DirectorySeparatorChar),
            [System.StringComparison]::OrdinalIgnoreCase
        )
    ) {
        throw "BinDirectory cannot be inside a protected source or repository metadata directory."
    }
}

Write-Host "Repository: $RepositoryRoot" -ForegroundColor Green
Write-Host "Host: $CurrentOS/$NormalizedArchitecture" -ForegroundColor Green
Write-Host "Rust target: $RustTarget" -ForegroundColor Green
Write-Host "Python: $PythonVersion" -ForegroundColor Green
Write-Host "Binary output: $OutputRoot/$Target/$BinaryName" -ForegroundColor Green

Invoke-Checked "rustup" @("toolchain", "install", "stable", "--component", "rustfmt", "--component", "clippy")
Invoke-Checked "rustup" @("target", "add", $RustTarget, "--toolchain", "stable")

Invoke-Checked "cargo" @("+stable", "fmt", "--manifest-path", "bridge/Cargo.toml", "--all", "--", "--check")
Invoke-Checked "cargo" @("+stable", "test", "--manifest-path", "bridge/Cargo.toml", "--locked", "--all-targets")
Invoke-Checked "cargo" @("+stable", "clippy", "--manifest-path", "bridge/Cargo.toml", "--locked", "--all-targets", "--", "-D", "warnings")
Invoke-Checked "cargo" @("+stable", "build", "--manifest-path", "bridge/Cargo.toml", "--locked", "--release", "--target", $RustTarget)

$PreviousPythonCachePrefix = $env:PYTHONPYCACHEPREFIX
$PreviousPythonNoBytecode = $env:PYTHONDONTWRITEBYTECODE
$PreviousPythonPath = $env:PYTHONPATH
$PythonCacheDirectory = Join-Path ([System.IO.Path]::GetTempPath()) "majik-signature-libreoffice-python-cache"
$env:PYTHONPYCACHEPREFIX = $PythonCacheDirectory
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = @("extension/python", "scripts") -join [System.IO.Path]::PathSeparator

try {
    Invoke-Checked $PythonCommand @("-m", "compileall", "-q", "extension/python", "tests/python", "tests/integration", "scripts")
    Invoke-Checked $PythonCommand @("-m", "unittest", "discover", "-s", "tests/python", "-v")

    $XmlValidation = "import xml.etree.ElementTree as ET; paths = ('extension/Addons.xcu', 'extension/META-INF/manifest.xml', 'extension/ProtocolHandler.xcu', 'extension/description.xml'); [ET.parse(path) for path in paths]; print('Validated extension XML files')"
    Invoke-Checked $PythonCommand @("-c", $XmlValidation)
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
}

$BridgeBinary = Join-Path $RepositoryRoot ("bridge/target/{0}/release/{1}" -f $RustTarget, $BinaryName)
if (-not (Test-Path -LiteralPath $BridgeBinary -PathType Leaf)) {
    throw "Expected native bridge executable was not produced: $BridgeBinary"
}

$BridgeItem = Get-Item -LiteralPath $BridgeBinary
if ($BridgeItem.Length -lt 1024) {
    throw "The generated bridge executable is unexpectedly small: $($BridgeItem.Length) bytes."
}

$TargetOutput = Join-Path $OutputRoot $Target
if (Test-Path -LiteralPath $TargetOutput) {
    Remove-Item -LiteralPath $TargetOutput -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $TargetOutput | Out-Null

$Destination = Join-Path $TargetOutput $BinaryName
Copy-Item -LiteralPath $BridgeBinary -Destination $Destination -Force

if ($CurrentOS -ne "windows") {
    Invoke-Checked "chmod" @("+x", $Destination)
}

Write-Host ""
Write-Host "Native bridge build completed." -ForegroundColor Green
Write-Host "Copy this binary directory into the release checkout's bin/ directory:" -ForegroundColor Green
Write-Host $TargetOutput -ForegroundColor Green
