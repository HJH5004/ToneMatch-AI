[CmdletBinding()]
param([switch]$Full)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed ($LASTEXITCODE): $Exe $Arguments"
    }
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Invoke-Checked -Exe "py" -Arguments @("-3.11", "-m", "venv", ".venv")
}
$Python = ".\.venv\Scripts\python.exe"
Invoke-Checked -Exe $Python -Arguments @("-m", "pip", "install", "--upgrade", "pip")
$Package = "."
if ($Full) { $Package = ".[analysis,vst,optimizer,dev]" }
Invoke-Checked -Exe $Python -Arguments @("-m", "pip", "install", "-e", $Package)
Invoke-Checked -Exe $Python -Arguments @("-m", "tonematch", "doctor")
Invoke-Checked -Exe $Python -Arguments @("-m", "unittest", "discover", "-s", "tests", "-v")
