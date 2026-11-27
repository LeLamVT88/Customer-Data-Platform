<#
.SYNOPSIS
    Run the whole Iceberg lakehouse pipeline end to end.

.DESCRIPTION
    The pipeline runs in dependency order. Every step reads the layer below
    and writes the layer above:

      1. Bronze  REES46 CSV, Snowplow web events, business CDC
      2. Silver  standardised, quality flagged, quarantined
      3. Gold    behaviour marts and business marts
      4. Verify  the guarantees of every layer

    The scripts use the sample data in data/ so the run works without the
    source stack. Pass -UseKafka to read the real topics instead.

    Pass -Docker to run against the container stack instead of the native one.
    That stack only needs Docker Desktop, so a teammate without PostgreSQL
    and MinIO installed can still reproduce the run with one command.

.EXAMPLE
    .\scripts\run-pipeline.ps1
    .\scripts\run-pipeline.ps1 -Rebuild
    .\scripts\run-pipeline.ps1 -Docker
#>

[CmdletBinding()]
param(
    [switch]$Rebuild,
    [switch]$UseKafka,
    [switch]$Docker
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Pipeline = Join-Path $RepoRoot 'src\pipelines\lakehouse'
. (Join-Path $PSScriptRoot 'lakehouse-env.ps1')
$Python = Get-CdpPython -RepoRoot $RepoRoot

function Write-Step($Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok($Message) { Write-Host "    OK  $Message" -ForegroundColor Green }
function Write-Fail($Message) { Write-Host "    FAIL  $Message" -ForegroundColor Red }

function Invoke-Job([string]$Script, [string[]]$JobArgs) {
    Write-Host ""
    Write-Step "python $Script $($JobArgs -join ' ')"
    if ($Docker) {
        & .\scripts\run-job-docker.ps1 $Script @JobArgs
    } else {
        & .\scripts\run-job.ps1 $Script @JobArgs
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "$Script failed with exit code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
}

Push-Location $RepoRoot
try {
    Write-Step "Lakehouse pipeline"
    Write-Host "    repo     : $RepoRoot"
    Write-Host "    mode     : $(if ($UseKafka) { 'kafka' } else { 'sample files' })"
    Write-Host "    stack    : $(if ($Docker) { 'docker' } else { 'native' })"

    if ($Docker) {
        # The catalog and the storage have to be up before the DDL runs.
        & .\scripts\lakehouse-docker.ps1 start
        if ($LASTEXITCODE -ne 0) {
            Write-Fail 'The Docker stack did not start'
            exit 1
        }
    }

    # ── 0. DDL ───────────────────────────────────────────────────────────────
    if ($Rebuild) {
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "01_bronze.sql", "--drop")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "02_silver.sql", "--drop")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "03_silver_cdc.sql", "--drop")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "04_gold.sql", "--drop")
    } else {
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "01_bronze.sql")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "02_silver.sql")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "03_silver_cdc.sql")
        Invoke-Job "src\pipelines\lakehouse\apply_ddl.py" @("--file", "04_gold.sql")
    }

    # ── 1. Sample data ──────────────────────────────────────────────────────
    if (-not $UseKafka) {
        Write-Step "Generating the sample data"
        & $Python "$Pipeline\make_sample_rees46.py" --rows 20000
        & $Python "$Pipeline\make_sample_business_cdc.py" --customers 40
        & $Python "$Pipeline\make_sample_web_events.py" --events 200 `
            --identity-links "$RepoRoot\data\demo-cdc\business_cdc.jsonl"
    }

    # ── 2. Bronze ───────────────────────────────────────────────────────────
    Invoke-Job "src\pipelines\lakehouse\ingest_rees46.py" @(
        "--source", "data\REES46\sample.csv", "--batch-id", "rees46-sample-v1")

    if ($UseKafka) {
        Invoke-Job "src\pipelines\lakehouse\ingest_web_events.py" @(
            "--mode", "kafka", "--topic", "cdp.web.good", "--batch-id", "web-kafka-v1")
        Invoke-Job "src\pipelines\lakehouse\ingest_business_cdc.py" @(
            "--mode", "kafka", "--batch-id", "cdc-kafka-v1")
    } else {
        Invoke-Job "src\pipelines\lakehouse\ingest_web_events.py" @(
            "--mode", "file", "--source", "data\demo-events\session-1.tsv",
            "--batch-id", "web-sample-v1")
        Invoke-Job "src\pipelines\lakehouse\ingest_business_cdc.py" @(
            "--mode", "file", "--source", "data\demo-cdc\business_cdc.jsonl",
            "--batch-id", "cdc-sample-v1")
    }

    # ── 3. Silver ───────────────────────────────────────────────────────────
    Invoke-Job "src\pipelines\lakehouse\build_silver_rees46.py" @()
    Invoke-Job "src\pipelines\lakehouse\build_silver_cdc.py" @()
    # The web events depend on the CDC Silver table: the identity proof
    # comes from there.
    Invoke-Job "src\pipelines\lakehouse\build_silver_web_events.py" @()

    # ── 4. Gold ─────────────────────────────────────────────────────────────
    Invoke-Job "src\pipelines\lakehouse\build_gold_behavior.py" @()
    Invoke-Job "src\pipelines\lakehouse\build_gold_business.py" @()

    # ── 5. Verify ───────────────────────────────────────────────────────────
    Invoke-Job "src\pipelines\lakehouse\verify_lakehouse.py" @()
    Invoke-Job "src\pipelines\lakehouse\verify_silver_gold.py" @()

    Write-Host ""
    Write-Ok "The pipeline finished and every guarantee holds"
}
finally {
    Pop-Location
}
