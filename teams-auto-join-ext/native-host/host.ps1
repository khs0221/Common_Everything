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
            Start-Process -FilePath "shutdown.exe" -ArgumentList "/s", "/t", "$delay", "/c", "Teams meeting ended. PC will shut down in $delay seconds. Run 'shutdown /a' to cancel." -NoNewWindow
            Write-NativeMessage @{ ok = $true; message = "shutdown_scheduled"; delay = $delay }
        }
        "cancel_shutdown" {
            Start-Process -FilePath "shutdown.exe" -ArgumentList "/a" -NoNewWindow
            Write-NativeMessage @{ ok = $true; message = "shutdown_cancelled" }
        }
        default {
            Write-NativeMessage @{ ok = $false; error = "unknown_action" }
        }
    }
} catch {
    Write-NativeMessage @{ ok = $false; error = $_.Exception.Message }
}
