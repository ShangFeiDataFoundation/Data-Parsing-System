param()

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $root "runtime\pids\system.json"

if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-Host "No managed process record was found." -ForegroundColor Yellow
    exit 0
}

$records = Get-Content -LiteralPath $pidFile -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($record in @($records)) {
    $process = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        Write-Host "$($record.name) is already stopped"
        continue
    }

    $expectedStart = [datetime]::Parse($record.started_at).ToUniversalTime()
    $actualStart = $process.StartTime.ToUniversalTime()
    if ([math]::Abs(($actualStart - $expectedStart).TotalSeconds) -gt 30) {
        Write-Host "Skipping PID $($record.pid): process start time does not match the record." -ForegroundColor Yellow
        continue
    }

    Stop-Process -Id $record.pid -ErrorAction Stop
    Write-Host "Stopped $($record.name) (PID $($record.pid))"
}

Remove-Item -LiteralPath $pidFile -Force
Write-Host "System stopped." -ForegroundColor Green
