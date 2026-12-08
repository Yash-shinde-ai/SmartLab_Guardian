<#
.SYNOPSIS
  Removes the SmartLab Guardian agent from a lab PC. Decommission the PC in the dashboard as well.
#>
#Requires -RunAsAdministrator
param([string]$InstallDir = "$env:ProgramFiles\SmartLabGuardian", [switch]$KeepConfig)
$ErrorActionPreference = "Continue"
$Py = Join-Path $InstallDir ".venv\Scripts\python.exe"
if (Get-Service SmartLabGuardian -ErrorAction SilentlyContinue) {
  Stop-Service SmartLabGuardian -Force
  Push-Location $InstallDir; & $Py -m agent.service uninstall; Pop-Location
}
Unregister-ScheduledTask -TaskName "SmartLab Guardian UI" -Confirm:$false -ErrorAction SilentlyContinue
[Environment]::SetEnvironmentVariable("PYTHONPATH", $null, "Machine")
Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
if (-not $KeepConfig) { Remove-Item -Recurse -Force (Join-Path $env:ProgramData "SmartLabGuardian") -ErrorAction SilentlyContinue }
Write-Host "SmartLab Guardian agent removed." -ForegroundColor Green
