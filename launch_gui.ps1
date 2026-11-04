param(
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$appRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $Python) {
    $candidates = @()
    if ($env:CONDA_PREFIX) {
        $candidates += Join-Path $env:CONDA_PREFIX 'python.exe'
    }
    if ($env:USERPROFILE) {
        $candidates += Join-Path $env:USERPROFILE 'miniconda3\envs\holoview\python.exe'
    }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command) {
        $candidates += $command.Source
    }
    $Python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}

if (-not $Python) {
    throw 'Python was not found. Activate the holoview environment or pass -Python C:\path\to\python.exe.'
}

Push-Location $appRoot
try {
    & $Python -m holo_pipeline.gui
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}

