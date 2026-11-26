<#
.SYNOPSIS
    Run a lakehouse job against the AWS S3 warehouse.

.DESCRIPTION
    Same job runner as scripts/run-job.ps1, but it points Spark at
    config/spark/lakehouse-s3.conf and puts the AWS credentials of an AWS CLI
    profile into the environment.

    The credentials are never written to a file. They are exported into the
    process environment, where the Iceberg AWS SDK picks them up through the
    standard credential chain.

    The default AWS profile is broken on this machine: its SSO session has
    expired. The 'teamate' profile holds a static IAM user key that works.
    The profile is therefore selected explicitly, and its region is
    overridden because the bucket lives in ap-southeast-2 while the profile
    says ap-southeast-1.

.EXAMPLE
    .\scripts\run-job-s3.ps1 src\pipelines\lakehouse\apply_ddl.py --file 01_bronze.sql
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Script,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$JobArgs
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$Jdk17 = 'C:\Program Files\Java\jdk-17'
$HadoopHome = Join-Path $RepoRoot 'tools\hadoop'
$AwsProfile = 'teamate'
$AwsRegion = 'ap-southeast-2'

if (-not (Test-Path $Python)) { throw "Virtual environment not found: $Python" }
if (-not (Test-Path $Script)) { throw "Script not found: $Script" }
if (-not (Test-Path $Jdk17)) { throw "JDK 17 not found: $Jdk17" }

# ── Credentials ──────────────────────────────────────────────────────────────
# aws configure export-credentials prints `export KEY=value` lines. They are
# converted into PowerShell environment variables. The output is never
# echoed, so the secret does not end up in the terminal history.
$exported = & aws configure export-credentials --profile $AwsProfile --format env 2>$null
if ($LASTEXITCODE -ne 0 -or -not $exported) {
    throw "Could not export credentials for AWS profile '$AwsProfile'"
}
foreach ($line in $exported) {
    if ($line -match '^export\s+([A-Za-z0-9_]+)=(.*)$') {
        Set-Item -Path "env:$($Matches[1])" -Value $Matches[2]
    }
}
if (-not $env:AWS_ACCESS_KEY_ID -or -not $env:AWS_SECRET_ACCESS_KEY) {
    throw "AWS credentials were not set in the environment"
}
$env:AWS_REGION = $AwsRegion
$env:AWS_DEFAULT_REGION = $AwsRegion

# ── Spark environment ────────────────────────────────────────────────────────
$env:JAVA_HOME = $Jdk17
$env:HADOOP_HOME = $HadoopHome
$env:PATH = "$Jdk17\bin;$HadoopHome\bin;$env:PATH"
$env:SPARK_LOCAL_IP = '127.0.0.1'
$env:PYSPARK_PYTHON = $Python
$env:PYSPARK_DRIVER_PYTHON = $Python

# This is the switch that moves Spark from MinIO to S3.
$env:CDP_SPARK_CONF = Join-Path $RepoRoot 'config\spark\lakehouse-s3.conf'

# Spark logs to stderr; with $ErrorActionPreference = 'Stop' PowerShell would
# treat every log line as a terminating error. Relax it just around the call.
$ErrorActionPreference = 'Continue'
& $Python $Script @JobArgs
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
exit $code
