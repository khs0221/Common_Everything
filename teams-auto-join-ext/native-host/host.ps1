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
        default {
            Write-NativeMessage @{ ok = $false; error = "unknown_action" }
        }
    }
} catch {
    Write-NativeMessage @{ ok = $false; error = $_.Exception.Message }
}
