<#
.SYNOPSIS
    Run a lakehouse job with the correct Java, Hadoop and Spark environment.

.DESCRIPTION
    PySpark on Windows needs three environment variables that are easy to get
    wrong:
      * JAVA_HOME must point at JDK 17 (the default JDK 21 breaks Spark 3.5)
      * HADOOP_HOME must point at a directory containing bin\winutils.exe
      * SPARK_LOCAL_IP avoids hostname resolution failures in local mode

.EXAMPLE
    .\scripts\run-job.ps1 src\pipelines\lakehouse\check_environment.py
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
. (Join-Path $PSScriptRoot 'lakehouse-env.ps1')

$Python = Get-CdpPython -RepoRoot $RepoRoot
$Jdk17 = Get-CdpJdk17 -RepoRoot $RepoRoot
$HadoopHome = Get-CdpHadoopHome -RepoRoot $RepoRoot

if (-not (Test-Path $Script)) { throw "Script not found: $Script" }

$env:JAVA_HOME = $Jdk17
if ($HadoopHome) {
    $env:HADOOP_HOME = $HadoopHome
    $env:PATH = "$Jdk17\bin;$HadoopHome\bin;$env:PATH"
} else {
    $env:PATH = "$Jdk17\bin;$env:PATH"
}
$env:SPARK_LOCAL_IP = '127.0.0.1'
$env:PYSPARK_PYTHON = $Python
$env:PYSPARK_DRIVER_PYTHON = $Python

# This is the switch that keeps the job on the local MinIO stack. It is set
# explicitly, because a leftover CDP_SPARK_CONF in the shell would silently
# send the local run to S3.
$env:CDP_SPARK_CONF = Join-Path $RepoRoot 'config\spark\lakehouse.conf'

# Spark logs to stderr; with $ErrorActionPreference = 'Stop' PowerShell would
# treat every log line as a terminating error. Relax it just around the call.
$ErrorActionPreference = 'Continue'
& $Python $Script @JobArgs
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
exit $code
