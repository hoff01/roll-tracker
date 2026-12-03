[CmdletBinding()]
param(
    [ValidateSet("send", "display", "none")]
    [string]$EmailMode = "send",
    [switch]$Demo,
    [switch]$RefreshPublicInDemo,
    [switch]$ListProducts,
    [switch]$Positions,
    [int]$RetryCount = -1,
    [int]$RetrySeconds = -1
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$RequirementsPath = Join-Path $RepoRoot "requirements.txt"
$BloombergRequirementsPath = Join-Path $RepoRoot "requirements-bloomberg.txt"
$BloombergIndexUrl = "https://blpapi.bloomberg.com/repository/releases/python/simple/"
$VenvRoot = Join-Path $env:USERPROFILE "pyenvs"
$VenvPath = Join-Path $VenvRoot "complete-roll-pull"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
$SetupStamp = Join-Path $VenvPath ".requirements.sha256"
$RuntimeRoot = if ($env:COMPLETE_ROLL_PULL_RUNTIME_ROOT) {
    $env:COMPLETE_ROLL_PULL_RUNTIME_ROOT
} elseif ($env:PACE_OF_ROLL_RUNTIME_ROOT) {
    $env:PACE_OF_ROLL_RUNTIME_ROOT
} elseif ($env:LOCALAPPDATA) {
    Join-Path $env:LOCALAPPDATA "CompleteRollPull"
} else {
    Join-Path $env:USERPROFILE "AppData\Local\CompleteRollPull"
}
$VersionCheck = @"
import sys
ok = sys.version_info[:2] in {(3, 11), (3, 12), (3, 13)}
print(sys.version.split()[0])
raise SystemExit(0 if ok else 1)
"@

function Get-CompatiblePython {
    $Candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($Version in @("3.12", "3.11", "3.13")) {
            $Candidates += [PSCustomObject]@{
                Command = "py"
                Prefix = @("-$Version")
                Label = "py -$Version"
            }
        }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $Candidates += [PSCustomObject]@{
            Command = "python"
            Prefix = @()
            Label = "python"
        }
    }
    foreach ($Candidate in $Candidates) {
        $Arguments = @($Candidate.Prefix) + @("-c", $VersionCheck)
        $Output = & $Candidate.Command @Arguments 2>$null
        if ($LASTEXITCODE -eq 0) {
            return [PSCustomObject]@{
                Command = $Candidate.Command
                Prefix = $Candidate.Prefix
                Label = $Candidate.Label
                Version = ($Output | Select-Object -First 1)
            }
        }
    }
    return $null
}

function Test-CompatiblePython([string]$PythonPath) {
    if (-not (Test-Path -LiteralPath $PythonPath)) {
        return $false
    }
    & $PythonPath -c $VersionCheck *> $null
    return $LASTEXITCODE -eq 0
}

function Test-Pip([string]$PythonPath) {
    & $PythonPath -m pip --version *> $null
    return $LASTEXITCODE -eq 0
}

function Test-ManagedDependencies([string]$PythonPath) {
    & $PythonPath -m pip check *> $null
    if ($LASTEXITCODE -ne 0) {
        return $false
    }
    if ($Positions) {
        & $PythonPath -c "import pandas_market_calendars, pypdf" *> $null
    } else {
        & $PythonPath -c "import blpapi, matplotlib, numpy, pandas, pandas_market_calendars, PIL, pypdf, win32com.client" *> $null
    }
    return $LASTEXITCODE -eq 0
}

function Remove-ManagedEnvironment {
    if (-not (Test-Path -LiteralPath $VenvPath)) {
        return
    }
    $FullVenv = [System.IO.Path]::GetFullPath($VenvPath)
    $AllowedRoot = [System.IO.Path]::GetFullPath($VenvRoot)
    $Prefix = $AllowedRoot.TrimEnd([System.IO.Path]::DirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    if (-not $FullVenv.StartsWith($Prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to recreate a Python environment outside $AllowedRoot"
    }
    Write-Host "Rebuilding managed environment: $FullVenv"
    Remove-Item -LiteralPath $FullVenv -Recurse -Force
}

function New-ManagedEnvironment {
    $BasePython = Get-CompatiblePython
    if ($null -eq $BasePython) {
        throw "Python 3.12, 3.11, or 3.13 was not found. Install 64-bit Python 3.12 from python.org and rerun Complete_Roll_Pull.bat."
    }
    New-Item -ItemType Directory -Path $VenvRoot -Force | Out-Null
    Write-Host "Creating $VenvPath with $($BasePython.Label) (Python $($BasePython.Version))"
    $Arguments = @($BasePython.Prefix) + @("-m", "venv", $VenvPath)
    & $BasePython.Command @Arguments
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython)) {
        throw "Python virtual environment creation failed."
    }
}

if (-not (Test-Path -LiteralPath $RequirementsPath)) {
    throw "requirements.txt was not found at $RequirementsPath"
}
if (-not (Test-Path -LiteralPath $BloombergRequirementsPath)) {
    throw "requirements-bloomberg.txt was not found at $BloombergRequirementsPath"
}

if ((Test-Path -LiteralPath $VenvPython) -and -not (Test-CompatiblePython $VenvPython)) {
    Remove-Item -LiteralPath $SetupStamp -Force -ErrorAction SilentlyContinue
    Remove-ManagedEnvironment
}
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Remove-Item -LiteralPath $SetupStamp -Force -ErrorAction SilentlyContinue
    New-ManagedEnvironment
}

if (-not (Test-Pip $VenvPython)) {
    Remove-Item -LiteralPath $SetupStamp -Force -ErrorAction SilentlyContinue
    Write-Host "pip is missing; attempting interpreter-scoped repair."
    & $VenvPython -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0 -or -not (Test-Pip $VenvPython)) {
        Remove-ManagedEnvironment
        New-ManagedEnvironment
        & $VenvPython -m ensurepip --upgrade
        if ($LASTEXITCODE -ne 0 -or -not (Test-Pip $VenvPython)) {
            throw "pip repair failed after rebuilding the managed environment."
        }
    }
}

$RequirementsHash = @(
    (Get-FileHash -LiteralPath $RequirementsPath -Algorithm SHA256).Hash
    (Get-FileHash -LiteralPath $BloombergRequirementsPath -Algorithm SHA256).Hash
) -join ":"
$InstalledHash = if (Test-Path -LiteralPath $SetupStamp) {
    (Get-Content -LiteralPath $SetupStamp -Raw).Trim()
} else {
    ""
}
if ($InstalledHash -ne $RequirementsHash -or -not (Test-ManagedDependencies $VenvPython)) {
    Remove-Item -LiteralPath $SetupStamp -Force -ErrorAction SilentlyContinue
    Write-Host "Installing or refreshing Complete Roll Pull dependencies..."
    & $VenvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
    & $VenvPython -m pip install --upgrade -r $RequirementsPath
    if ($LASTEXITCODE -ne 0) { throw "PyPI dependency installation failed." }
    if (-not $Positions) {
        Write-Host "Installing Bloomberg BLPAPI from Bloomberg's official package index..."
        & $VenvPython -m pip install --upgrade --index-url $BloombergIndexUrl -r $BloombergRequirementsPath
        if ($LASTEXITCODE -ne 0) {
            throw "Bloomberg BLPAPI installation failed from $BloombergIndexUrl"
        }
    }
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw "Installed Python dependencies are inconsistent." }
    if (-not (Test-ManagedDependencies $VenvPython)) {
        throw "Installed dependencies could not be imported by the managed Python environment."
    }
    Set-Content -LiteralPath $SetupStamp -Value $RequirementsHash -Encoding ASCII
}

$env:COMPLETE_ROLL_PULL_RUNTIME_ROOT = $RuntimeRoot
$env:PACE_OF_ROLL_RUNTIME_ROOT = $RuntimeRoot
$env:PYTHONUTF8 = "1"
$env:MPLBACKEND = "Agg"
$Arguments = @("-m", "pace_of_roll.cli")
if ($Positions) {
    $Arguments = @("-m", "roll_tracking.cli", "positions", "--output-dir", (Join-Path $RuntimeRoot "fund_positions"))
} elseif ($ListProducts) {
    $Arguments += "--list-products"
} else {
    $Arguments += @("--email-mode", $EmailMode)
    if ($Demo) { $Arguments += "--demo" }
    if ($RefreshPublicInDemo) { $Arguments += "--refresh-public-in-demo" }
    if ($RetryCount -ge 0) { $Arguments += @("--retry-count", "$RetryCount") }
    if ($RetrySeconds -ge 0) { $Arguments += @("--retry-seconds", "$RetrySeconds") }
}

Push-Location $RepoRoot
try {
    & $VenvPython @Arguments
    $ExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($ExitCode -ne 0) {
    throw "Complete Roll Pull exited with code $ExitCode"
}
