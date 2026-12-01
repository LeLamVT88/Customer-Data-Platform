# Shared PowerShell helpers for the Lakehouse launchers.

function Write-Step($Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok($Message) { Write-Host "    OK  $Message" -ForegroundColor Green }
function Write-Warn($Message) { Write-Host "    --  $Message" -ForegroundColor Yellow }
function Write-Fail($Message) { Write-Host "    FAIL  $Message" -ForegroundColor Red }

function Test-TcpPort([int]$Port, [int]$TimeoutMs = 1500) {
    $Client = [System.Net.Sockets.TcpClient]::new()
    try {
        $Connection = $Client.ConnectAsync('127.0.0.1', $Port)
        return $Connection.Wait($TimeoutMs) -and $Client.Connected
    } catch {
        return $false
    } finally {
        $Client.Dispose()
    }
}

function Get-CdpPython {
    <#
    .SYNOPSIS
        Return the interpreter of the project virtual environment.
    #>
    param([string]$RepoRoot)

    $candidates = @(
        (Join-Path $RepoRoot '.venv\Scripts\python.exe'),
        (Join-Path $RepoRoot '.venv\bin\python'),
        (Join-Path $RepoRoot '.venv\bin\python3')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    throw "Virtual environment not found. Create it with: python -m venv .venv"
}

function Get-CdpJdk17 {
    $candidates = @()

    if ($env:CDP_JDK17) { $candidates += $env:CDP_JDK17 }
    if ($env:JAVA_HOME) { $candidates += $env:JAVA_HOME }
    if ($env:JDK17_HOME) { $candidates += $env:JDK17_HOME }

    # The JDK on the PATH is often the one the user already installed.
    $javaOnPath = Get-Command java -ErrorAction SilentlyContinue
    if ($javaOnPath) {
        $resolved = (Resolve-Path $javaOnPath.Source -ErrorAction SilentlyContinue).Path
        if ($resolved) {
            # ...\bin\java.exe -> the home is two levels up.
            $candidates += Split-Path -Parent (Split-Path -Parent $resolved)
        }
    }

    $candidates += @(
        'C:\Program Files\Java\jdk-17',
        'C:\Program Files\Java\jdk-17.0.13',
        'C:\Program Files\Eclipse Adoptium\jdk-17',
        '/usr/lib/jvm/java-17-openjdk-amd64',
        '/usr/lib/jvm/java-17-openjdk',
        '/usr/lib/jvm/temurin-17-jdk-amd64',
        '/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home',
        '/Library/Java/JavaVirtualMachines/jdk-17.jdk/Contents/Home',
        '/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home',
        '/usr/local/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home'
    )

    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        if (-not (Test-Path $candidate)) { continue }
        $version = Get-CdpJavaVersion $candidate
        if ($version -and $version.StartsWith('17')) {
            return (Resolve-Path $candidate).Path
        }
    }

    throw 'JDK 17 not found. Install it, or point CDP_JDK17 at the JDK 17 directory.'
}

function Get-CdpJavaVersion([string]$JdkHome) {
    <#
    .SYNOPSIS
        Read the version of a JDK from its release file.
    #>
    $release = Join-Path $JdkHome 'release'
    if (-not (Test-Path $release)) { return $null }
    $line = Select-String -Path $release -Pattern '^JAVA_VERSION=' | Select-Object -First 1
    if (-not $line) { return $null }
    return ($line.Line -replace '^JAVA_VERSION=', '').Trim('"', ' ')
}

function Get-CdpHadoopHome {
    <#
    .SYNOPSIS
        Return the Hadoop home directory, or nothing when it is not needed.

    .DESCRIPTION
        Windows needs the winutils binaries for the Hadoop native calls.
    Linux and macOS use Spark's bundled Hadoop libraries.
    #>
    param([string]$RepoRoot)

    if (-not ($IsWindows -or $env:OS -eq 'Windows_NT')) { return $null }
    $hadoop = Join-Path $RepoRoot 'tools\hadoop'
    if (Test-Path (Join-Path $hadoop 'bin\winutils.exe')) { return $hadoop }
    throw 'tools\hadoop is missing the winutils binaries. Clone the repository with them included.'
}
