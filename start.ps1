param(
    [switch]$NoBrowser,
    [switch]$VisibleWindows,
    [switch]$OfflineDemo,
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtime = Join-Path $root "runtime"
$logDir = Join-Path $runtime "logs"
$pidDir = Join-Path $runtime "pids"
$pidFile = Join-Path $pidDir "system.json"

New-Item -ItemType Directory -Force -Path $logDir, $pidDir | Out-Null
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
if (-not $env:PORTAL_INTERNAL_TOKEN) {
    $env:PORTAL_INTERNAL_TOKEN = [guid]::NewGuid().ToString("N")
}
if ($OfflineDemo) {
    $env:LLM_ENABLE_API = "false"
    $env:LLM_REQUIRED = "false"
}

$projectPython = if ($PythonPath) {
    [System.IO.Path]::GetFullPath($PythonPath)
} else {
    Join-Path $root ".venv\Scripts\python.exe"
}
if ($PythonPath -and -not (Test-Path -LiteralPath $projectPython)) {
    throw "The specified Python executable does not exist: $projectPython"
}
if (-not $PythonPath -and -not (Test-Path -LiteralPath $projectPython)) {
    Write-Host "Root .venv was not found. Falling back to an existing Python installation." -ForegroundColor Yellow
    Write-Host "For a reliable clean deployment, run setup.cmd first." -ForegroundColor Yellow
    $projectPython = ""
}

function Test-PortInUse {
    param([int]$Port)
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync("127.0.0.1", $Port)
        return $task.Wait(250) -and $client.Connected
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}

function Get-ModulePython {
    param([string]$ModuleDirectory)
    if ($projectPython) {
        return $projectPython
    }
    $venvPython = Join-Path $ModuleDirectory ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython) {
        return $venvPython
    }
    $python = Get-Command python -ErrorAction Stop
    return $python.Source
}

function Test-ModuleDependencies {
    param(
        [string]$Name,
        [string]$Python,
        [string]$Imports
    )
    $previousErrorAction = $ErrorActionPreference
    $exitCode = 1
    try {
        $ErrorActionPreference = "SilentlyContinue"
        & $Python -c "import $Imports" 1>$null 2>$null
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousErrorAction
    }
    if ($exitCode -ne 0) {
        throw "$Name dependencies are incomplete. Run setup.cmd or setup.ps1 first."
    }
}

function Start-ManagedProcess {
    param(
        [string]$Name,
        [string]$WorkingDirectory,
        [string[]]$Arguments,
        [int]$Port
    )
    $python = Get-ModulePython -ModuleDirectory $WorkingDirectory
    $stdout = Join-Path $logDir "$Name.out.log"
    $stderr = Join-Path $logDir "$Name.err.log"
    $process = Start-Process `
        -FilePath $python `
        -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -RedirectStandardOutput $stdout `
        -RedirectStandardError $stderr `
        -WindowStyle $(if ($VisibleWindows) { "Normal" } else { "Hidden" }) `
        -PassThru
    return [PSCustomObject]@{
        name = $Name
        port = $Port
        pid = $process.Id
        started_at = $process.StartTime.ToUniversalTime().ToString("o")
        workdir = $WorkingDirectory
    }
}

function Wait-Service {
    param(
        [string]$Name,
        [string]$Url,
        [int]$TimeoutSeconds = 45
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 450
        }
    }
    return $false
}

$definitions = @(
    @{
        name = "cax"
        port = 8101
        workdir = (Join-Path $root "modules\cax")
        args = @("-m", "uvicorn", "cax_pipeline.api:create_app", "--factory", "--host", "127.0.0.1", "--port", "8101")
        health = "http://127.0.0.1:8101/api/health"
        imports = "fastapi, uvicorn, OCP, h5py, matplotlib, pydantic, vtk"
    },
    @{
        name = "document"
        port = 8102
        workdir = (Join-Path $root "modules\document")
        args = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8102")
        health = "http://127.0.0.1:8102/health"
        imports = "fastapi, uvicorn, fitz, jsonschema, markitdown, multipart, PIL"
    },
    @{
        name = "timeseries"
        port = 8103
        workdir = (Join-Path $root "modules\timeseries")
        args = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8103")
        health = "http://127.0.0.1:8103/health"
        imports = "fastapi, uvicorn, pandas, numpy, pydantic_settings, sqlglot"
    },
    @{
        name = "portal"
        port = 8100
        workdir = (Join-Path $root "portal")
        args = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8100")
        health = "http://127.0.0.1:8100/health"
        imports = "fastapi, uvicorn, httpx, pydantic"
    }
)

Write-Host "Checking service ports..." -ForegroundColor Cyan
foreach ($definition in $definitions) {
    if (Test-PortInUse -Port $definition.port) {
        throw "Port $($definition.port) is already in use. Run .\stop.ps1 or close the conflicting process."
    }
    if (-not (Test-Path -LiteralPath $definition.workdir)) {
        throw "Module directory does not exist: $($definition.workdir)"
    }
    $modulePython = Get-ModulePython -ModuleDirectory $definition.workdir
    Test-ModuleDependencies `
        -Name $definition.name `
        -Python $modulePython `
        -Imports $definition.imports
}

$started = @()
try {
    Write-Host "Starting portal and modules..." -ForegroundColor Cyan
    foreach ($definition in $definitions) {
        $record = Start-ManagedProcess `
            -Name $definition.name `
            -WorkingDirectory $definition.workdir `
            -Arguments $definition.args `
            -Port $definition.port
        $started += $record
        Write-Host "  Started $($definition.name) (PID $($record.pid))"
    }

    $records = @($started | ForEach-Object {
        [ordered]@{
            name = $_.name
            port = $_.port
            pid = $_.pid
            started_at = $_.started_at
            workdir = $_.workdir
        }
    })
    $records | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $pidFile -Encoding UTF8

    Write-Host "Waiting for services..." -ForegroundColor Cyan
    foreach ($definition in $definitions) {
        if (-not (Wait-Service -Name $definition.name -Url $definition.health)) {
            $errorLog = Join-Path $logDir "$($definition.name).err.log"
            $tail = if (Test-Path -LiteralPath $errorLog) {
                Get-Content -LiteralPath $errorLog -Tail 30 -Encoding UTF8
            } else {
                "No error log was produced."
            }
            throw "$($definition.name) failed its health check. Log: $errorLog`n$($tail -join [Environment]::NewLine)"
        }
        Write-Host "  $($definition.name) is ready"
    }

    $url = "http://127.0.0.1:8100"
    Write-Host ""
    Write-Host "System started: $url" -ForegroundColor Green
    if ($OfflineDemo) {
        Write-Host "Demo mode: offline/rule-based" -ForegroundColor Yellow
    }
    Write-Host "Log directory: $logDir"
    Write-Host "Stop command: .\stop.ps1"
    if (-not $NoBrowser) {
        Start-Process $url | Out-Null
    }
}
catch {
    Write-Host ""
    Write-Host "Startup failed: $($_.Exception.Message)" -ForegroundColor Red
    foreach ($record in $started) {
        try {
            Stop-Process -Id $record.pid -ErrorAction SilentlyContinue
        }
        catch {}
    }
    Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
    exit 1
}
