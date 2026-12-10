$ErrorActionPreference = "Stop"

$stdin = [Console]::OpenStandardInput()
$stdout = [Console]::OpenStandardOutput()

function Read-NativeMessage {
    $lenBytes = New-Object byte[] 4
    $read = $stdin.Read($lenBytes, 0, 4)
    if ($read -lt 4) { return $null }
    $length = [BitConverter]::ToInt32($lenBytes, 0)
    if ($length -le 0 -or $length -gt 1048576) { return $null }

    $buf = New-Object byte[] $length
    $offset = 0
    while ($offset -lt $length) {
        $n = $stdin.Read($buf, $offset, $length - $offset)
        if ($n -le 0) { break }
        $offset += $n
    }
    $jsonText = [System.Text.Encoding]::UTF8.GetString($buf, 0, $offset)
    return $jsonText | ConvertFrom-Json
}

function Write-NativeMessage($obj) {
    $json = $obj | ConvertTo-Json -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $lenBytes = [BitConverter]::GetBytes([int]$bytes.Length)
    $stdout.Write($lenBytes, 0, 4)
    $stdout.Write($bytes, 0, $bytes.Length)
    $stdout.Flush()
}

try {
    $msg = Read-NativeMessage
    if ($null -eq $msg) { exit 0 }

    $shutdownExe = Join-Path $env:SystemRoot "System32\shutdown.exe"

    switch ($msg.action) {
        "ping" {
            Write-NativeMessage @{ ok = $true; message = "connected" }
        }
        "shutdown" {
            $delay = 60
            if ($null -ne $msg.delay) {
                $parsed = [int]$msg.delay
                if ($parsed -ge 10 -and $parsed -le 600) { $delay = $parsed }
            }
            & $shutdownExe /s /t $delay /c "Teams meeting ended. PC will shut down in $delay seconds." *>$null
            $code = $LASTEXITCODE
            if ($code -eq 0 -or $code -eq 1190) {
                Write-NativeMessage @{ ok = $true; message = "shutdown_scheduled"; delay = $delay; exitCode = $code }
            } else {
                Write-NativeMessage @{ ok = $false; error = "shutdown.exe exited with code $code" }
            }
        }
        "cancel_shutdown" {
            & $shutdownExe /a *>$null
            Write-NativeMessage @{ ok = $true; message = "shutdown_cancelled"; exitCode = $LASTEXITCODE }
        }
        "log_speaker" {
            $logDir = Join-Path $env:LOCALAPPDATA "MeetingRecorder"
            if (-not (Test-Path -LiteralPath $logDir)) {
                New-Item -ItemType Directory -Path $logDir -Force | Out-Null
            }
            $logPath = Join-Path $logDir "teams_speakers.jsonl"

            $tsMs = if ($null -ne $msg.ts_ms) { [int64]$msg.ts_ms } else { [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }
            $speakers = @()
            if ($null -ne $msg.speakers) {
                $speakers = @($msg.speakers | ForEach-Object { [string]$_ })
            }
            $meetingTitle = if ($null -ne $msg.meeting_title) { [string]$msg.meeting_title } else { "" }

            $entry = [ordered]@{
                ts_ms         = $tsMs
                speakers      = $speakers
                meeting_title = $meetingTitle
            }
            $line = $entry | ConvertTo-Json -Compress
            $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
            [System.IO.File]::AppendAllText($logPath, $line + "`n", $utf8NoBom)

            $fileInfo = Get-Item -LiteralPath $logPath -ErrorAction SilentlyContinue
            if ($null -ne $fileInfo -and $fileInfo.Length -gt 5242880) {
                $tailLines = @(Get-Content -LiteralPath $logPath -Tail 20000 -Encoding UTF8)
                $tmpPath = "$logPath.tmp"
                [System.IO.File]::WriteAllLines($tmpPath, [string[]]$tailLines, $utf8NoBom)
                Move-Item -LiteralPath $tmpPath -Destination $logPath -Force
            }

            Write-NativeMessage @{ ok = $true }
        }
        default {
            Write-NativeMessage @{ ok = $false; error = "unknown_action" }
        }
    }
} catch {
    Write-NativeMessage @{ ok = $false; error = $_.Exception.Message }
}
