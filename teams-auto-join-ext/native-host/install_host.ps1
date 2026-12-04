param(
    [Parameter(Mandatory=$true)]
    [string]$ExtensionId
)

$ErrorActionPreference = "Stop"
$hostDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$batPath = Join-Path $hostDir "host.bat"
$manifestPath = Join-Path $hostDir "com.teamsautojoin.power.json"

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

Write-Host "PC shutdown host registered successfully for extension: $ExtensionId"
Write-Host "Manifest: $manifestPath"
