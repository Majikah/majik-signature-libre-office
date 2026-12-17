[CmdletBinding()]
param(
    [string]$BinDirectory = "bin"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

& (Join-Path $PSScriptRoot "build-native.ps1") -Target "macos-aarch64" -BinDirectory $BinDirectory
if ($LASTEXITCODE -ne 0) {
    throw "macOS Apple Silicon native bridge build failed."
}
