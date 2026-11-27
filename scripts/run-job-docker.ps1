<#
.SYNOPSIS
    Run a lakehouse job against the Docker stack.

.DESCRIPTION
    Same as scripts/run-job.ps1, but the Spark configuration points at the
    containers started by scripts/lakehouse-docker.ps1. The catalog and the
    object storage are then reached over the same ports as the native stack
    (15434 and 9000), so the jobs themselves need no changes.

    Use this script when the native PostgreSQL and MinIO are not installed on
    the machine, for example on a teammate laptop.

.EXAMPLE
    .\scripts\run-job-docker.ps1 src\pipelines\lakehouse\apply_ddl.py --file 01_bronze.sql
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

if (-not (Test-Path $Python)) { throw "Virtual environment not found: $Python" }
if (-not (Test-Path $Script)) { throw "Script not found: $Script" }
if (-not (Test-Path $Jdk17)) { throw "JDK 17 not found: $Jdk17" }

$env:JAVA_HOME = $Jdk17
$env:HADOOP_HOME = $HadoopHome
$env:PATH = "$Jdk17\bin;$HadoopHome\bin;$env:PATH"
$env:SPARK_LOCAL_IP = '127.0.0.1'
$env:PYSPARK_PYTHON = $Python
$env:PYSPARK_DRIVER_PYTHON = $Python

# The Docker stack exposes the catalog on 15434 and the storage on 9000, so
# only the configuration file differs from the native run.
$env:CDP_SPARK_CONF = Join-Path $RepoRoot 'config\spark\lakehouse-docker.conf'

# Spark logs to stderr; with $ErrorActionPreference = 'Stop' PowerShell would
# treat every log line as a terminating error. Relax it just around the call.
$ErrorActionPreference = 'Continue'
& $Python $Script @JobArgs
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
exit $code
