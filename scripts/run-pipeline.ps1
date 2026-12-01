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

    The stack selects the catalog and the storage:

      Native      PostgreSQL and MinIO installed on the machine
      Docker      the same two services as containers
      Filesystem  the Iceberg Hadoop catalog on a local folder, which needs
                  no service at all and no administrator rights

.EXAMPLE
    .\scripts\run-pipeline.ps1
    .\scripts\run-pipeline.ps1 -Rebuild
    .\scripts\run-pipeline.ps1 -Docker
    .\scripts\run-pipeline.ps1 -Stack Filesystem
#>

[CmdletBinding()]
param(
    [switch]$Rebuild,
    [switch]$UseKafka,

    [ValidateSet('Native', 'Docker', 'Filesystem')]
    [string]$Stack = 'Native',

    # Kept for compatibility with the earlier flag.
    [switch]$Docker
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Package = 'src.lakehouse'
if ($Docker -and $Stack -eq 'Native') { $Stack = 'Docker' }
. (Join-Path $PSScriptRoot 'lakehouse-env.ps1')
$Python = Get-CdpPython -RepoRoot $RepoRoot

function Invoke-Job([string]$Job, [string[]]$JobArgs) {
    Write-Host ""
    Write-Step "python -m $Package.$Job $($JobArgs -join ' ')"
    & .\scripts\run-job.ps1 -Stack $Stack $Job @JobArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "$Job failed with exit code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
}

Push-Location $RepoRoot
try {
    Write-Step "Lakehouse pipeline"
    Write-Host "    repo     : $RepoRoot"
    Write-Host "    mode     : $(if ($UseKafka) { 'kafka' } else { 'sample files' })"
    Write-Host "    stack    : $Stack"

    if ($Stack -eq 'Docker') {
        # The catalog and the storage have to be up before the DDL runs.
        & .\scripts\lakehouse-docker.ps1 start
        if ($LASTEXITCODE -ne 0) {
            Write-Fail 'The Docker stack did not start'
            exit 1
        }
    }

    # ── 0. DDL ───────────────────────────────────────────────────────────────
    foreach ($File in @('01_bronze.sql', '02_silver.sql', '03_silver_cdc.sql', '04_gold.sql')) {
        $DdlArgs = @('--file', $File)
        if ($Rebuild) { $DdlArgs += '--drop' }
        Invoke-Job 'admin.apply_ddl' $DdlArgs
    }

    # ── 1. Sample data ──────────────────────────────────────────────────────
    # The website can use Kafka while REES46 continues to use the CSV sample.
    if (-not $UseKafka -or -not (Test-Path 'data/REES46/sample.csv')) {
        & $Python -m "$Package.rees46.make_sample" --rows 20000
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if (-not $UseKafka) {
        Write-Step "Generating the website sample data"
        & $Python -m "$Package.website.samples.make_cdc" --customers 40
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $Python -m "$Package.website.samples.make_events" --events 200 --identity-links 'data/demo-cdc/business_cdc.jsonl'
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    # ── 2. Bronze ───────────────────────────────────────────────────────────
    Invoke-Job "rees46.ingest" @(
        "--source", "data/REES46/sample.csv", "--batch-id", "rees46-sample-v1")

    if ($UseKafka) {
        Invoke-Job "website.bronze.ingest_events" @(
            "--mode", "kafka", "--topic", "cdp.web.good", "--batch-id", "web-kafka-v1")
        Invoke-Job "website.bronze.ingest_cdc" @(
            "--mode", "kafka", "--batch-id", "cdc-kafka-v1")
    } else {
        Invoke-Job "website.bronze.ingest_events" @(
            "--mode", "file", "--source", "data/demo-events/session-1.tsv",
            "--batch-id", "web-sample-v1")
        Invoke-Job "website.bronze.ingest_cdc" @(
            "--mode", "file", "--source", "data/demo-cdc/business_cdc.jsonl",
            "--batch-id", "cdc-sample-v1")
    }

    # ── 3. Silver ───────────────────────────────────────────────────────────
    Invoke-Job "rees46.build_silver" @()
    Invoke-Job "website.silver.build_cdc" @()
    # The web events depend on the CDC Silver table: the identity proof
    # comes from there.
    Invoke-Job "website.silver.build_events" @()

    # ── 4. Gold ─────────────────────────────────────────────────────────────
    Invoke-Job "website.gold.build_behavior" @()
    Invoke-Job "website.gold.build_business" @()

    # ── 5. Verify ───────────────────────────────────────────────────────────
    Invoke-Job "checks.verify_bronze" @()
    Invoke-Job "checks.verify_silver_gold" @()

    Write-Host ""
    Write-Ok "The pipeline finished and every guarantee holds"
}
finally {
    Pop-Location
}
