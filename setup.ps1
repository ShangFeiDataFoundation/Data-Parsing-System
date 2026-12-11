param(
    [string]$PythonCommand = "",
    [string]$WheelDir = "",
    [switch]$Recreate,
    [switch]$SkipOp2
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv"
$venvPython = Join-Path $venv "Scripts\python.exe"
$requirements = Join-Path $root "requirements-demo.txt"
$op2Requirements = Join-Path $root "requirements-demo-op2.txt"
$wheelPath = ""

if (-not (Test-Path -LiteralPath $requirements)) {
    throw "Missing dependency file: $requirements"
}
if (-not $SkipOp2 -and -not (Test-Path -LiteralPath $op2Requirements)) {
    Write-Warning "Optional OP2 requirements were not found. OP2 installation will be skipped."
    $SkipOp2 = $true
}
if ($WheelDir) {
    $wheelPath = if ([System.IO.Path]::IsPathRooted($WheelDir)) {
        [System.IO.Path]::GetFullPath($WheelDir)
    } else {
        [System.IO.Path]::GetFullPath((Join-Path $root $WheelDir))
    }
    if (-not (Test-Path -LiteralPath $wheelPath -PathType Container)) {
        throw "Offline wheel directory does not exist: $wheelPath"
    }
}

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Test-PythonRuntime {
    param(
        [string]$Executable,
        [string[]]$Prefix = @()
    )
    $probe = "import struct, sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) and struct.calcsize('P') == 8 else 1)"
    $previousErrorAction = $ErrorActionPreference
    $exitCode = 1
    try {
        $ErrorActionPreference = "SilentlyContinue"
        & $Executable @Prefix -c $probe 1>$null 2>$null
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousErrorAction
    }
    return $exitCode -eq 0
}

function Find-BasePython {
    if ($PythonCommand) {
        $command = Get-Command $PythonCommand -ErrorAction Stop
        if (-not (Test-PythonRuntime -Executable $command.Source)) {
            throw "Unsupported Python: $($command.Source). Use 64-bit Python 3.12 (3.10-3.13 are supported)."
        }
        return [PSCustomObject]@{
            executable = $command.Source
            prefix = @()
        }
    }

    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($version in @("3.12", "3.11", "3.13", "3.10")) {
            $prefix = @("-$version")
            if (Test-PythonRuntime -Executable $py.Source -Prefix $prefix) {
                return [PSCustomObject]@{
                    executable = $py.Source
                    prefix = $prefix
                }
            }
        }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python -and (Test-PythonRuntime -Executable $python.Source)) {
        return [PSCustomObject]@{
            executable = $python.Source
            prefix = @()
        }
    }

    throw "No 64-bit Python 3.10-3.13 was found. Install Python 3.12 and enable Add Python to PATH."
}

function Invoke-VenvPip {
    param([string[]]$Arguments)
    $baseArguments = @("-m", "pip") + $Arguments
    & $venvPython @baseArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency installation failed: python -m pip $($Arguments -join ' ')"
    }
}

Write-Host "Data-Parsing-System local deployment setup" -ForegroundColor Green
Write-Host "Project: $root"

if ((Test-Path -LiteralPath $venvPython) -and -not $Recreate) {
    Write-Step "Reusing existing virtual environment"
} else {
    if ($Recreate -and (Test-Path -LiteralPath $venv)) {
        $rootFull = [System.IO.Path]::GetFullPath($root)
        $venvFull = [System.IO.Path]::GetFullPath($venv)
        if (-not $venvFull.StartsWith($rootFull + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to remove a path outside the project: $venvFull"
        }
        Write-Step "Removing the previous virtual environment"
        Remove-Item -LiteralPath $venv -Recurse -Force
    }

    $base = Find-BasePython
    Write-Step "Creating .venv"
    $createArguments = @($base.prefix) + @("-m", "venv", $venv)
    & $base.executable @createArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the virtual environment. Verify that the Python venv module is available."
    }
}

if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "Python was not found after creating the virtual environment: $venvPython"
}

if ($WheelDir) {
    Write-Step "Using offline wheels from $wheelPath"
    $installOptions = @(
        "install",
        "--no-index",
        "--find-links",
        $wheelPath,
        "--disable-pip-version-check",
        "-r",
        $requirements
    )
} else {
    Write-Step "Installing demo dependencies (first installation may take several minutes)"
    Invoke-VenvPip -Arguments @(
        "install",
        "--upgrade",
        "--prefer-binary",
        "--disable-pip-version-check",
        "pip",
        "setuptools",
        "wheel"
    )
    $installOptions = @(
        "install",
        "--prefer-binary",
        "--disable-pip-version-check",
        "-r",
        $requirements
    )
}

Invoke-VenvPip -Arguments $installOptions

if (-not $SkipOp2) {
    Write-Step "Installing optional Nastran OP2 reader"
    $op2Options = @(
        "install",
        "--no-deps",
        "--disable-pip-version-check"
    )
    if ($WheelDir) {
        $op2Options += @("--no-index", "--find-links", $wheelPath)
    }
    $op2Options += @("-r", $op2Requirements)
    try {
        Invoke-VenvPip -Arguments $op2Options
    } catch {
        Write-Warning "The optional OP2 reader was not installed. The other demo data remains usable. $($_.Exception.Message)"
    }
}

Write-Step "Checking runtime imports"
$check = "import fastapi, uvicorn, httpx, pydantic, pydantic_settings, jsonschema, multipart, PIL, pypdf, fitz, markitdown, OCP, numpy, pandas, matplotlib, vtk, h5py, sqlglot, pyarrow, openpyxl"
& $venvPython -c $check
if ($LASTEXITCODE -ne 0) {
    throw "Runtime import check failed. Review the error above or rerun setup.ps1 -Recreate."
}

Write-Host ""
Write-Host "Deployment is ready." -ForegroundColor Green
Write-Host "Online/API demo: .\start-system.cmd"
Write-Host "Offline/rule-based demo: .\start-offline-demo.cmd"
Write-Host "Full guide: DEPLOYMENT.md"
