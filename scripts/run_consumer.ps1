# 启动 MQ consumer 进程
# 用法: powershell -ExecutionPolicy Bypass -File scripts/run_consumer.ps1
$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Resolve-Path "$ScriptDir/.."
$BackendDir = Join-Path $RootDir "backend"

if (-not (Test-Path (Join-Path $BackendDir ".venv"))) {
    Write-Host "[run_consumer] 未检测到 backend\.venv,请先 python -m venv backend\.venv && pip install -r backend\requirements.txt" -ForegroundColor Red
    exit 1
}

$venvActivate = Join-Path $BackendDir ".venv\Scripts\Activate.ps1"
& $venvActivate

Set-Location $BackendDir
python -m app.consumer_main