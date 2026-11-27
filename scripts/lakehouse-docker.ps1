<#
.SYNOPSIS
    Start, stop and inspect the lakehouse stack that runs in Docker.

.DESCRIPTION
    The native stack (scripts/lakehouse.ps1) needs PostgreSQL and MinIO
    installed on the machine. This script runs the same two services as
    containers instead, so a teammate only needs Docker.

    Both stacks publish the same ports:
      * catalog  PostgreSQL   127.0.0.1:15434
      * storage  SeaweedFS    127.0.0.1:8333

    The data lives in named Docker volumes, so it survives a restart and is
    not mixed with the native cluster in %LOCALAPPDATA%\cdp-iceberg-catalog.

.EXAMPLE
    .\scripts\lakehouse-docker.ps1 start
    .\scripts\lakehouse-docker.ps1 status
    .\scripts\lakehouse-docker.ps1 stop
#>

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status', 'reset', 'logs')]
    [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ComposeFile = Join-Path $RepoRoot 'config\docker\compose.lakehouse.yml'
$CatalogPort = 15434
$StoragePort = 8333

function Write-Step($Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok($Message) { Write-Host "    OK  $Message" -ForegroundColor Green }
function Write-Warn($Message) { Write-Host "    --  $Message" -ForegroundColor Yellow }
function Write-Fail($Message) { Write-Host "    FAIL  $Message" -ForegroundColor Red }

function Test-TcpPort([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync('127.0.0.1', $Port)
        if (-not $task.Wait(500)) { return $false }
        return $client.Connected
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Invoke-Compose([string[]]$ComposeArgs) {
    # Docker writes progress and warnings to stderr. With
    # $ErrorActionPreference = 'Stop' PowerShell would turn every one of
    # those lines into a terminating error, so the preference is relaxed
    # around the call and the exit code is checked instead.
    $ErrorActionPreference = 'Continue'
    & docker compose -f $ComposeFile @ComposeArgs
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) {
        throw "docker compose $($ComposeArgs -join ' ') failed with exit code $code"
    }
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker is not installed or not on the PATH. Install Docker Desktop first.'
    }
    $ErrorActionPreference = 'Continue'
    & docker info *> $null
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) {
        throw 'Docker is installed but not running. Start Docker Desktop and try again.'
    }
}

function Start-Stack {
    Assert-Docker
    Write-Step 'Starting the lakehouse stack in Docker'
    Invoke-Compose @('up', '-d')
    Write-Step 'Waiting for the services to become healthy'
    for ($i = 0; $i -lt 60; $i++) {
        if ((Test-TcpPort $CatalogPort) -and (Test-TcpPort $StoragePort)) {
            Write-Ok "catalog  PostgreSQL  127.0.0.1:$CatalogPort"
            Write-Ok "storage  SeaweedFS   127.0.0.1:$StoragePort"
            return
        }
        Start-Sleep -Milliseconds 500
    }
    throw 'The stack did not become ready; run ".\scripts\lakehouse-docker.ps1 logs" to see why.'
}

function Stop-Stack {
    Assert-Docker
    Write-Step 'Stopping the lakehouse stack'
    Invoke-Compose @('down')
    Write-Ok 'The stack is stopped'
}

function Show-Status {
    Assert-Docker
    Write-Host ''
    Write-Host 'Lakehouse stack (Docker)' -ForegroundColor Cyan
    Write-Host '-------------------------' -ForegroundColor Cyan
    if (Test-TcpPort $CatalogPort) { Write-Ok "catalog  PostgreSQL  127.0.0.1:$CatalogPort" }
    else { Write-Warn "catalog  PostgreSQL  127.0.0.1:$CatalogPort  (stopped)" }
    if (Test-TcpPort $StoragePort) { Write-Ok "storage  SeaweedFS   127.0.0.1:$StoragePort" }
    else { Write-Warn "storage  SeaweedFS   127.0.0.1:$StoragePort  (stopped)" }
    Write-Host ''
    $ErrorActionPreference = 'Continue'
    & docker compose -f $ComposeFile ps
    $ErrorActionPreference = 'Stop'
}

switch ($Action) {
    'start' { Start-Stack }
    'stop' { Stop-Stack }
    'restart' { Stop-Stack; Start-Stack }
    'status' { Show-Status }
    'reset' {
        Stop-Stack
        Write-Step 'Removing the catalog and the storage volumes'
        Invoke-Compose @('down', '-v')
        Start-Stack
    }
    'logs' { & docker compose -f $ComposeFile logs -f }
}
