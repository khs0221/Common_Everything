param(
    [Parameter(Mandatory=$true)]
    [string]$ExtensionId
)

$ErrorActionPreference = "Stop"
$srcDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$installDir = Join-Path $env:LOCALAPPDATA "TeamsAutoJoinHost"

New-Item -ItemType Directory -Path $installDir -Force | Out-Null
Copy-Item (Join-Path $srcDir "host.ps1") (Join-Path $installDir "host.ps1") -Force
Copy-Item (Join-Path $srcDir "host.bat") (Join-Path $installDir "host.bat") -Force

$batPath = Join-Path $installDir "host.bat"
$manifestPath = Join-Path $installDir "com.teamsautojoin.power.json"

$manifest = @{
    name = "com.teamsautojoin.power"
    description = "Teams Auto Join PC Shutdown Host"
    path = $batPath
    type = "stdio"
    allowed_origins = @("chrome-extension://$ExtensionId/")
}

$manifestJson = $manifest | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($manifestPath, $manifestJson, (New-Object System.Text.UTF8Encoding($false)))

$regPath = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.teamsautojoin.power"
New-Item -Path $regPath -Force | Out-Null
Set-ItemProperty -Path $regPath -Name "(Default)" -Value $manifestPath

Write-Host "PC shutdown host installed permanently to: $installDir"
Write-Host "Registered for extension: $ExtensionId"
