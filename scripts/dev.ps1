# Windows PowerShell 5.1 / PowerShell 7. Default mode is read-only diagnosis.
[CmdletBinding()]
param(
    [ValidateSet('Diagnose', 'Start', 'Stop', 'Api', 'Web')]
    [string]$Mode = 'Diagnose',
    [ValidateRange(1024, 65535)][int]$ApiPort = 8000,
    [ValidateRange(1024, 65535)][int]$WebPort = 5173,
    [switch]$InitializeDemo,
    [switch]$InstallDependencies,
    [switch]$StopLegacyContainers
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$ScriptFile = Join-Path $PSScriptRoot 'dev.ps1'
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$RunDir = Join-Path $ProjectRoot '.dev-run'
$StateFile = Join-Path $RunDir "state-$ApiPort-$WebPort.json"
$Managed = @()
Set-Location -LiteralPath $ProjectRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Program $($Arguments -join ' ')" }
}

function Get-Listeners {
    param([int]$Port)
    return @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

function Test-ProjectListener {
    param([int]$Port)
    $ids = @(Get-Listeners $Port)
    if (-not $ids.Count) { return $false }
    foreach ($listenerId in $ids) {
        $related = $false
        $ancestorId = $listenerId
        $visited = @{}
        # uvicorn reload workers may use the base Python path; follow their launcher.
        for ($depth = 0; $depth -lt 8 -and $ancestorId -and -not $visited.ContainsKey($ancestorId); $depth++) {
            $visited[$ancestorId] = $true
            $info = Get-CimInstance Win32_Process -Filter "ProcessId=$ancestorId"
            if (-not $info) { break }
            if ($info.CommandLine -and $info.CommandLine.IndexOf($ProjectRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
                $related = $true
                break
            }
            $ancestorId = $info.ParentProcessId
        }
        if (-not $related) {
            throw "Port $Port is used by another process (PID $listenerId). Stop it manually, or use other -ApiPort/-WebPort values."
        }
    }
    return $true
}

function Get-Json {
    param([string]$Url)
    return (Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 3).Content | ConvertFrom-Json
}

function Wait-Service {
    param([string]$Role)
    $deadline = (Get-Date).AddSeconds(45)
    do {
        try {
            if ($Role -eq 'Api') {
                $health = Get-Json "http://127.0.0.1:$ApiPort/healthz"
                $schema = Get-Json "http://127.0.0.1:$ApiPort/api/openapi.json"
                if ($health.status -eq 'ok' -and $schema.info.title -eq 'KTrack API') { return }
            } else {
                $html = (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$WebPort/login?mock=0" -TimeoutSec 3).Content
                if ($html -match '/@vite/client' -and $html -match '/src/main.ts') { return }
            }
        } catch { }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    throw "$Role did not become ready. Read logs under $RunDir."
}

function Read-State {
    if (Test-Path -LiteralPath $StateFile) {
        $state = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json
        if ($state.root -ne $ProjectRoot) { throw 'Managed state belongs to another project.' }
        return @($state.processes)
    }
    return @()
}

function Save-State {
    $body = @{ root = $ProjectRoot; api_port = $ApiPort; web_port = $WebPort; processes = @($script:Managed) }
    $body | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $StateFile -Encoding UTF8
}

function Stop-Managed {
    foreach ($item in @(Read-State)) {
        $process = Get-Process -Id $item.id -ErrorAction SilentlyContinue
        if (-not $process) { continue }
        $info = Get-CimInstance Win32_Process -Filter "ProcessId=$($item.id)"
        if ($process.StartTime.ToUniversalTime().Ticks.ToString() -ne $item.started -or
            -not $info.CommandLine -or $info.CommandLine.IndexOf($ScriptFile, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
            Write-Warning "PID $($item.id) no longer matches the recorded process. It was not stopped."
            continue
        }
        Invoke-Checked 'taskkill.exe' @('/PID', [string]$item.id, '/T', '/F')
    }
    if (Test-Path -LiteralPath $StateFile) { Remove-Item -LiteralPath $StateFile }
    Write-Host 'Stopped only processes launched by this script. Database/cache and manual servers were retained.'
}

function Start-Managed {
    param([string]$Role)
    $outFile = Join-Path $RunDir "$Role-$ApiPort-$WebPort.out.log"
    $errFile = Join-Path $RunDir "$Role-$ApiPort-$WebPort.err.log"
    $shell = Join-Path $PSHOME 'powershell.exe'
    if (-not (Test-Path -LiteralPath $shell)) { $shell = Join-Path $PSHOME 'pwsh.exe' }
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $ScriptFile + '"'),
        '-Mode', $Role, '-ApiPort', [string]$ApiPort, '-WebPort', [string]$WebPort)
    $process = Start-Process -FilePath $shell -ArgumentList $arguments -WindowStyle Hidden -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $outFile -RedirectStandardError $errFile -PassThru
    $script:Managed += @{id = $process.Id; role = $Role; started = $process.StartTime.ToUniversalTime().Ticks.ToString()}
    Save-State
    Wait-Service $Role
}

function Show-Diagnosis {
    $failed = $false
    foreach ($name in @('git', 'uv', 'docker', 'node', 'npm.cmd')) {
        if (Get-Command $name -ErrorAction SilentlyContinue) { Write-Host "[OK] $name" }
        else { Write-Warning "[MISSING] $name"; $failed = $true }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot '.env'))) { Write-Warning 'Missing .env. Start mode creates it from .env.example.'; $failed = $true }
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        & docker info --format '{{.ServerVersion}}' 2>$null | Out-Host
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Docker engine is not ready. Open Docker Desktop first.'; $failed = $true }
        else { & docker compose ps | Out-Host }
    }
    foreach ($port in @($ApiPort, $WebPort)) {
        $ids = @(Get-Listeners $port)
        Write-Host "Port $port listeners: $($ids -join ', ')"
    }
    if (Test-Path -LiteralPath $Python) {
        & $Python 'backend/scripts/dev_status.py' | Out-Host
        if ($LASTEXITCODE -ne 0) { $failed = $true; Write-Warning 'Database/Redis/migrations not ready. See status above; use Start -InitializeDemo on a development database.' }
    } else { $failed = $true; Write-Warning 'Missing .venv. Start mode can install dependencies with uv.' }
    if ($failed) { return 1 }
    return 0
}

try {
    if ($ApiPort -eq $WebPort) { throw 'API and web ports must be different.' }
    if ($Mode -eq 'Api') {
        Invoke-Checked $Python @('-m', 'uvicorn', 'ktrack.main:app', '--app-dir', 'backend/src', '--host', '127.0.0.1', '--port', [string]$ApiPort, '--reload')
        exit 0
    }
    if ($Mode -eq 'Web') {
        Set-Location -LiteralPath (Join-Path $ProjectRoot 'frontend')
        $env:VITE_USE_MOCK = 'false'
        $env:VITE_DEV_API_TARGET = "http://127.0.0.1:$ApiPort"
        Invoke-Checked 'npm.cmd' @('run', 'dev', '--', '--host', '127.0.0.1', '--port', [string]$WebPort, '--strictPort')
        exit 0
    }
    if ($Mode -eq 'Stop') { Stop-Managed; exit 0 }
    if ($Mode -eq 'Diagnose') {
        # Native diagnostic output must not become the function's numeric return value.
        $result = Show-Diagnosis
        if (@($result)[-1] -eq 1) { exit 1 }
        exit 0
    }
    foreach ($name in @('docker', 'node', 'npm.cmd')) {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "Missing $name. Install it and reopen your terminal." }
    }
    & docker info --format '{{.ServerVersion}}' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Open Docker Desktop and wait for its engine to be ready.' }
    if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
    if ($StopLegacyContainers) { Invoke-Checked 'docker' @('compose', 'stop', 'web', 'api') }
    $reuseApi = Test-ProjectListener $ApiPort
    $reuseWeb = Test-ProjectListener $WebPort
    if ($InstallDependencies -or -not (Test-Path -LiteralPath $Python)) { Invoke-Checked 'uv' @('sync', '--locked', '--extra', 'dev') }
    if ($InstallDependencies -or -not (Test-Path -LiteralPath 'frontend/node_modules/.bin/vite.cmd')) {
        Push-Location -LiteralPath 'frontend'
        try { Invoke-Checked 'npm.cmd' @('ci') } finally { Pop-Location }
    }
    Invoke-Checked 'docker' @('compose', 'up', '-d', '--wait', '--wait-timeout', '60', 'db', 'cache')
    if ($InitializeDemo) {
        Invoke-Checked $Python @('-m', 'alembic', '-c', 'backend/alembic.ini', 'upgrade', 'head')
        Invoke-Checked $Python @('backend/scripts/seed_demo_extended.py', '--bootstrap', '--apply')
    }
    Invoke-Checked $Python @('backend/scripts/dev_status.py')
    New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
    $script:Managed = @(Read-State)
    if ($reuseApi) { Wait-Service 'Api'; Write-Host "Reusing project API on $ApiPort." } else { Start-Managed 'Api' }
    if ($reuseWeb) {
        Wait-Service 'Web'
        Write-Warning "Reusing project Vite on $WebPort. Ensure it was started with VITE_USE_MOCK=false and proxy target port $ApiPort."
    } else { Start-Managed 'Web' }
    Write-Host "Ready: http://127.0.0.1:$WebPort/login?mock=0"
    Write-Host "API docs: http://127.0.0.1:$ApiPort/api/docs"
    Write-Host "Logs: $RunDir"
} catch {
    Write-Error -Message $_.Exception.Message -ErrorAction Continue
    Write-Host 'No existing user data or unrelated processes were removed. Use -Mode Diagnose, and inspect .dev-run logs if a managed process was launched.'
    exit 1
}
