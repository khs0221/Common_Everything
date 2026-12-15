$ErrorActionPreference = "Stop"

$stdin = [Console]::OpenStandardInput()
$stdout = [Console]::OpenStandardOutput()

function Read-NativeMessage {
    $lenBytes = New-Object byte[] 4
    $lenOffset = 0
    while ($lenOffset -lt 4) {
        $read = $stdin.Read($lenBytes, $lenOffset, 4 - $lenOffset)
        if ($read -le 0) { return $null }
        $lenOffset += $read
    }

    $length = [BitConverter]::ToInt32($lenBytes, 0)
    if ($length -le 0 -or $length -gt 1048576) { return $null }

    $buf = New-Object byte[] $length
    $offset = 0
    while ($offset -lt $length) {
        $n = $stdin.Read($buf, $offset, $length - $offset)
        if ($n -le 0) { return $null }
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

function Send-NativeResponse($resp, $reqId) {
    if ($null -ne $reqId -and $resp -is [System.Collections.IDictionary]) {
        $resp["reqId"] = $reqId
    }
    Write-NativeMessage $resp
}

$shutdownExe = Join-Path $env:SystemRoot "System32\shutdown.exe"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

while ($null -ne ($msg = Read-NativeMessage)) {
    $reqId = if ($null -ne $msg.reqId) { $msg.reqId } else { $null }
    try {
        switch ($msg.action) {
            "ping" {
                $speakerLogPath = Join-Path (Join-Path $env:LOCALAPPDATA "MeetingRecorder") "teams_speakers.jsonl"
                Send-NativeResponse @{
                    ok                   = $true
                    message              = "connected"
                    host_version         = 2
                    supports_speaker_log = $true
                    log_path             = $speakerLogPath
                } $reqId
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
                    Send-NativeResponse @{ ok = $true; message = "shutdown_scheduled"; delay = $delay; exitCode = $code } $reqId
                } else {
                    Send-NativeResponse @{ ok = $false; error = "shutdown.exe exited with code $code" } $reqId
                }
            }
            "cancel_shutdown" {
                & $shutdownExe /a *>$null
                Send-NativeResponse @{ ok = $true; message = "shutdown_cancelled"; exitCode = $LASTEXITCODE } $reqId
            }
            "log_speaker" {
                $logDir = Join-Path $env:LOCALAPPDATA "MeetingRecorder"
                if (-not (Test-Path -LiteralPath $logDir)) {
                    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
                }
                $logPath = Join-Path $logDir "teams_speakers.jsonl"

                $tsMs = if ($null -ne $msg.ts_ms) { [int64]$msg.ts_ms } else { [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }
                $speakers = [string[]]@()
                if ($null -ne $msg.speakers) {
                    $speakers = [string[]]@($msg.speakers | ForEach-Object { [string]$_ } | Where-Object { $_.Trim().Length -gt 0 })
                }
                $meetingTitle = if ($null -ne $msg.meeting_title) { [string]$msg.meeting_title } else { "" }

                $entry = [ordered]@{
                    ts_ms         = $tsMs
                    speakers      = $speakers
                    meeting_title = $meetingTitle
                }
                $line = $entry | ConvertTo-Json -Depth 4 -Compress

                $mutex = $null
                $acquired = $false
                $tmpPath = "$logPath.$PID.tmp"
                try {
                    try {
                        $mutex = New-Object System.Threading.Mutex($false, "Global\TeamsAutoJoinSpeakerLogMutex")
                    } catch {
                        $mutex = New-Object System.Threading.Mutex($false, "Local\TeamsAutoJoinSpeakerLogMutex")
                    }

                    try {
                        $acquired = $mutex.WaitOne(5000)
                    } catch [System.Threading.AbandonedMutexException] {
                        $acquired = $true
                    }
                    if (-not $acquired) {
                        throw "Timed out waiting for speaker log mutex"
                    }

                    [System.IO.File]::AppendAllText($logPath, $line + "`n", $utf8NoBom)

                    $fileInfo = Get-Item -LiteralPath $logPath -ErrorAction SilentlyContinue
                    if ($null -ne $fileInfo -and $fileInfo.Length -gt 5242880) {
                        $tailLines = @(Get-Content -LiteralPath $logPath -Tail 20000 -Encoding UTF8)
                        [System.IO.File]::WriteAllLines($tmpPath, [string[]]$tailLines, $utf8NoBom)
                        Move-Item -LiteralPath $tmpPath -Destination $logPath -Force
                    }
                } finally {
                    if (Test-Path -LiteralPath $tmpPath) {
                        Remove-Item -LiteralPath $tmpPath -Force -ErrorAction SilentlyContinue
                    }
                    if ($acquired -and $null -ne $mutex) {
                        try { $mutex.ReleaseMutex() } catch {}
                    }
                    if ($null -ne $mutex) {
                        $mutex.Dispose()
                    }
                }

                Send-NativeResponse @{ ok = $true; log_path = $logPath } $reqId
            }
            default {
                Send-NativeResponse @{ ok = $false; error = "unknown_action" } $reqId
            }
        }
    } catch {
        try {
            Send-NativeResponse @{ ok = $false; error = $_.Exception.Message } $reqId
        } catch {
            break
        }
    }
}
