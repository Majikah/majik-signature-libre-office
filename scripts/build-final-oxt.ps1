[CmdletBinding()]
param(
    [string]$BinDirectory = "bin",
    [string]$OutputDirectory = "release-staging",
    [switch]$RequireMacOS
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepositoryRoot

$HostOS = if ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows)) {
    "windows"
} elseif ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Linux)) {
    "linux"
} elseif ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::OSX)) {
    "macos"
} else {
    "unknown"
}

$PythonCommand = if ($HostOS -eq "windows") { "python" } else { "python3" }
if (-not (Get-Command $PythonCommand -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ is required. Could not find '$PythonCommand' on PATH."
}
$PythonVersion = (& $PythonCommand -c "import sys; print('.'.join(map(str, sys.version_info[:3])))").Trim()
if ($LASTEXITCODE -ne 0 -or [version]$PythonVersion -lt [version]"3.11") {
    throw "Python 3.11 or newer is required. Found: $PythonVersion"
}

$BinPath = if ([System.IO.Path]::IsPathRooted($BinDirectory)) {
    [System.IO.Path]::GetFullPath($BinDirectory)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $BinDirectory))
}
$OutputPath = if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    [System.IO.Path]::GetFullPath($OutputDirectory)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot $OutputDirectory))
}

$ExtensionRoot = [System.IO.Path]::GetFullPath((Join-Path $RepositoryRoot "extension"))
$ExtensionPrefix = $ExtensionRoot.TrimEnd([char[]]@("\", "/")) + [System.IO.Path]::DirectorySeparatorChar
$PythonCacheDirectories = Get-ChildItem -LiteralPath $ExtensionRoot -Directory -Filter "__pycache__" -Recurse -Force
foreach ($CacheDirectory in $PythonCacheDirectories) {
    $CachePath = [System.IO.Path]::GetFullPath($CacheDirectory.FullName)
    if (-not $CachePath.StartsWith($ExtensionPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove a Python cache directory outside the extension source tree."
    }
    if (($CacheDirectory.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "A Python cache directory must not be a symbolic link: $CachePath"
    }
    Remove-Item -LiteralPath $CachePath -Recurse -Force
}

$Arguments = @(
    "scripts/package_universal_oxt.py",
    "--extension-root", "extension",
    "--bin-directory", $BinPath,
    "--output", $OutputPath
)
if ($RequireMacOS) {
    $Arguments += "--require-macos"
}

Write-Host "Host OS: $HostOS" -ForegroundColor Green
Write-Host "Bridge input directory: $BinPath" -ForegroundColor Green
Write-Host "Release staging root: $OutputPath" -ForegroundColor Green
Write-Host "The packager detects the target binaries independently of the host OS." -ForegroundColor Green

& $PythonCommand @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "Universal OXT packaging failed with exit code $LASTEXITCODE."
}

Write-Host ""
Write-Host "Universal OXT packaging completed." -ForegroundColor Green
