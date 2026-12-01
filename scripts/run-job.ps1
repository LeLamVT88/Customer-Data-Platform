<#
.SYNOPSIS
    Run a lakehouse job against the chosen Spark catalog and storage.

.EXAMPLE
    .\scripts\run-job.ps1 -Stack Filesystem admin.query --tables
.EXAMPLE
    .\scripts\run-job.ps1 -Stack Docker admin.apply_ddl --file 01_bronze.sql
.EXAMPLE
    .\scripts\run-job.ps1 -Stack S3 -AwsProfile teamate rees46.verify_bronze
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [Alias('Script')]
    [string]$Job,

    [ValidateSet('Native', 'Docker', 'S3', 'Filesystem')]
    [string]$Stack = 'Native',

    [string]$AwsProfile = 'teamate',

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$JobArgs
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'lakehouse-env.ps1')

$Package = 'src.lakehouse'
$LaunchArgs = @('-m', "$Package.$Job")
if ($Job.EndsWith('.py')) {
    $ScriptPath = (Resolve-Path -LiteralPath $Job).Path
    $PackageDir = Join-Path $RepoRoot 'src/lakehouse'
    # [IO.Path]::GetRelativePath only exists on .NET Core, so the relative
    # path is computed by hand to keep the script usable on Windows
    # PowerShell 5.1.
    $NormalizedDir = $PackageDir.TrimEnd('\', '/')
    if ($ScriptPath.StartsWith("$NormalizedDir\", [StringComparison]::OrdinalIgnoreCase)) {
        $RelativePath = $ScriptPath.Substring($NormalizedDir.Length + 1)
    } else {
        $RelativePath = "..\$ScriptPath"
    }
    if ($RelativePath -match '^\.\.[\\/]' -or [IO.Path]::IsPathRooted($RelativePath)) {
        $LaunchArgs = @($ScriptPath)
    } else {
        $Module = $RelativePath.Substring(0, $RelativePath.Length - 3) -replace '[\\/]', '.'
        $LaunchArgs = @('-m', "$Package.$Module")
    }
}

$Configs = @{
    Native = 'lakehouse-native.conf'
    Docker = 'lakehouse-docker.conf'
    S3 = 'lakehouse-s3.conf'
    Filesystem = 'lakehouse-filesystem.conf'
}
$Python = Get-CdpPython -RepoRoot $RepoRoot
$Jdk17 = Get-CdpJdk17
$HadoopHome = Get-CdpHadoopHome -RepoRoot $RepoRoot
$PathEntries = @((Join-Path $Jdk17 'bin'))
$JobEnvironment = @{
    JAVA_HOME = $Jdk17
    SPARK_LOCAL_IP = '127.0.0.1'
    PYSPARK_PYTHON = $Python
    PYSPARK_DRIVER_PYTHON = $Python
    CDP_SPARK_CONF = Join-Path $RepoRoot "config/spark/$($Configs[$Stack])"
}
if ($HadoopHome) {
    $JobEnvironment.HADOOP_HOME = $HadoopHome
    $PathEntries += Join-Path $HadoopHome 'bin'
}
$JobEnvironment.PATH = ($PathEntries + @($env:PATH)) -join [IO.Path]::PathSeparator

if ($Stack -eq 'Filesystem' -and -not $env:CDP_LOCAL_WAREHOUSE) {
    $JobEnvironment.CDP_LOCAL_WAREHOUSE = Join-Path $RepoRoot 'data/lakehouse/warehouse'
}
if ($Stack -eq 'S3') {
    $Exported = & aws configure export-credentials --profile $AwsProfile --format process 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $Exported) {
        throw "Could not export credentials for AWS profile '$AwsProfile'"
    }
    try {
        $Credentials = $Exported | Out-String | ConvertFrom-Json
    } catch {
        throw "Invalid credential response for AWS profile '$AwsProfile'"
    }
    if (-not $Credentials.AccessKeyId -or -not $Credentials.SecretAccessKey) {
        throw "Incomplete credential response for AWS profile '$AwsProfile'"
    }
    $JobEnvironment.AWS_ACCESS_KEY_ID = $Credentials.AccessKeyId
    $JobEnvironment.AWS_SECRET_ACCESS_KEY = $Credentials.SecretAccessKey
    $JobEnvironment.AWS_SESSION_TOKEN = $Credentials.SessionToken
    $JobEnvironment.AWS_REGION = 'ap-southeast-2'
    $JobEnvironment.AWS_DEFAULT_REGION = 'ap-southeast-2'
}

$PreviousEnvironment = @{}
$RunFromRepo = $LaunchArgs[0] -eq '-m'
if ($RunFromRepo) { Push-Location $RepoRoot }
try {
    foreach ($Name in $JobEnvironment.Keys) {
        $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name)
        [Environment]::SetEnvironmentVariable($Name, $JobEnvironment[$Name])
    }
    $ErrorActionPreference = 'Continue'
    & $Python @LaunchArgs @JobArgs
    $Code = $LASTEXITCODE
} finally {
    foreach ($Name in $PreviousEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($Name, $PreviousEnvironment[$Name])
    }
    if ($RunFromRepo) { Pop-Location }
}
exit $Code
