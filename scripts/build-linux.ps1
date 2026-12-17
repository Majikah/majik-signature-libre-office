[CmdletBinding()]
param(
    [string]$BinDirectory = "bin"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

& (Join-Path $PSScriptRoot "build-native.ps1") -Target "linux-x86_64" -BinDirectory $BinDirectory
if ($LASTEXITCODE -ne 0) {
    throw "Linux native bridge build failed."
}
