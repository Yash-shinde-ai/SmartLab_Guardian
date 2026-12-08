<#
.SYNOPSIS
  Installs the SmartLab Guardian agent on a lab PC (task 36).

.DESCRIPTION
  1. Copies the agent to C:\Program Files\SmartLabGuardian and creates a private Python environment.
  2. Writes the PC's configuration (from the dashboard's "Enroll Workstations" page) to
     C:\ProgramData\SmartLabGuardian\agent.env, readable only by SYSTEM and Administrators,
     so students cannot read the workstation credential.
  3. Installs and starts the Windows service (auto-start, restarts itself if it crashes).
  4. Starts the student UI (raise hand, instructor messages, exam banner) at every sign-in.

  Safety: shutdown execution and app enforcement stay OFF unless you pass -EnableShutdown / -EnableEnforcement.

.EXAMPLE
  # Save the config shown after enrolling the PC as agent.env, then in an elevated PowerShell:
  .\scripts\install-agent.ps1 -ConfigFile .\agent.env -BackendUrl https://smartlab.college.edu
#>
#Requires -RunAsAdministrator
param(
  [Parameter(Mandatory = $true)][string]$ConfigFile,
  [string]$BackendUrl = "",
  [string]$InstallDir = "$env:ProgramFiles\SmartLabGuardian",
  [string]$Python = "python",
  [string]$CaBundle = "",
  [switch]$EnableShutdown,
  [switch]$EnableEnforcement,
  [switch]$EnableVision
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $env:ProgramData "SmartLabGuardian"

function Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }

if (-not (Test-Path $ConfigFile)) { throw "Config file not found: $ConfigFile" }
$config = Get-Content $ConfigFile | Where-Object { $_ -match '^\s*SMARTLAB_[A-Z_]+=' }
foreach ($required in "SMARTLAB_DEVICE_ID", "SMARTLAB_AGENT_TOKEN") {
  if (-not ($config | Where-Object { $_ -like "$required=*" })) { throw "$ConfigFile is missing $required. Use the config from the Enroll Workstations page." }
}

Step "Copying agent to $InstallDir"
New-Item -ItemType Directory -Force $InstallDir | Out-Null
robocopy (Join-Path $Repo "agent") (Join-Path $InstallDir "agent") /MIR /XD __pycache__ data tests /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying the agent failed (robocopy $LASTEXITCODE)" }

Step "Creating Python environment"
$Venv = Join-Path $InstallDir ".venv"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) { & $Python -m venv $Venv }
$Py = Join-Path $Venv "Scripts\python.exe"
& $Py -m pip install --quiet --upgrade pip
& $Py -m pip install --quiet -r (Join-Path $InstallDir "agent\requirements.txt") -r (Join-Path $InstallDir "agent\requirements-windows.txt")
if ($EnableVision) { & $Py -m pip install --quiet "opencv-python-headless>=4.9,<5" }
& $Py -m pywin32_postinstall -install 2>$null | Out-Null

Step "Writing protected configuration to $DataDir"
New-Item -ItemType Directory -Force $DataDir | Out-Null
$lines = @($config | Where-Object { $_ -notmatch '^(SMARTLAB_BUFFER_PATH|SMARTLAB_SHUTDOWN_EXECUTION_ENABLED|SMARTLAB_ENFORCEMENT_ENABLED|SMARTLAB_VISION_ENABLED)=' })
if ($BackendUrl) { $lines = @($lines | Where-Object { $_ -notlike "SMARTLAB_BACKEND_URL=*" }) + "SMARTLAB_BACKEND_URL=$BackendUrl" }
if ($CaBundle) { Copy-Item $CaBundle (Join-Path $DataDir "lab-ca.pem") -Force; $lines += "SMARTLAB_CA_BUNDLE=$(Join-Path $DataDir 'lab-ca.pem')" }
$lines += "SMARTLAB_BUFFER_PATH=$(Join-Path $DataDir 'events.jsonl')"
$lines += "SMARTLAB_SHUTDOWN_EXECUTION_ENABLED=$(if ($EnableShutdown) { 'true' } else { 'false' })"
$lines += "SMARTLAB_ENFORCEMENT_ENABLED=$(if ($EnableEnforcement) { 'true' } else { 'false' })"
$lines += "SMARTLAB_VISION_ENABLED=$(if ($EnableVision) { 'true' } else { 'false' })"
$envFile = Join-Path $DataDir "agent.env"
Set-Content -Path $envFile -Value $lines -Encoding utf8
# Only SYSTEM (the service) and Administrators may read the credential.
icacls $DataDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null

Step "Installing the Windows service"
Push-Location $InstallDir
try {
  $existing = Get-Service -Name SmartLabGuardian -ErrorAction SilentlyContinue
  if ($existing) { if ($existing.Status -ne 'Stopped') { Stop-Service SmartLabGuardian -Force }; & $Py -m agent.service uninstall | Out-Null }
  & $Py -m agent.service install
  if ($LASTEXITCODE -ne 0) { throw "Service installation failed" }
} finally { Pop-Location }
sc.exe config SmartLabGuardian start= auto | Out-Null
sc.exe failure SmartLabGuardian reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
[Environment]::SetEnvironmentVariable("PYTHONPATH", $InstallDir, "Machine")

Step "Registering the student UI to start at every sign-in"
$Pyw = Join-Path $Venv "Scripts\pythonw.exe"
$action = New-ScheduledTaskAction -Execute $Pyw -Argument "-m agent.ui" -WorkingDirectory $InstallDir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$principal = New-ScheduledTaskPrincipal -GroupId "S-1-5-32-545" -RunLevel Limited
Register-ScheduledTask -TaskName "SmartLab Guardian UI" -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null

Step "Starting the service"
Start-Service SmartLabGuardian
Start-Sleep -Seconds 3
Get-Service SmartLabGuardian | Format-Table -AutoSize Name, Status, StartType
Write-Host "Installed. The PC appears online in the dashboard within a few seconds." -ForegroundColor Green
Write-Host "Delete $ConfigFile now - the protected copy lives in $DataDir." -ForegroundColor Yellow
