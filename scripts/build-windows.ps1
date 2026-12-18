[CmdletBinding()]
param(
    [string]$BinDirectory = "bin"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

& (Join-Path $PSScriptRoot "build-native.ps1") -Target "windows-x86_64" -BinDirectory $BinDirectory
if ($LASTEXITCODE -ne 0) {
    throw "Windows native bridge build failed."
}
