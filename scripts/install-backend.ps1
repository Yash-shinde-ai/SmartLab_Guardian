<#
.SYNOPSIS
  Runs the SmartLab Guardian backend automatically on a Windows server (task 34).

.DESCRIPTION
  Builds the dashboard, applies database migrations and registers a scheduled task that starts the API at boot
  as SYSTEM and restarts it if it stops. The API also serves the dashboard, so one address covers both.
  For HTTPS put Caddy in front (deploy/Caddyfile) or pass -CertFile/-KeyFile to let uvicorn terminate TLS.

.EXAMPLE
  python scripts\generate_secrets.py --origin https://smartlab.college.edu --out deploy\backend.env
  .\scripts\install-backend.ps1 -EnvFile deploy\backend.env -Port 8000
#>
#Requires -RunAsAdministrator
param(
  [Parameter(Mandatory = $true)][string]$EnvFile,
  [int]$Port = 8000,
  [string]$BindHost = "127.0.0.1",
  [string]$CertFile = "",
  [string]$KeyFile = "",
  [switch]$SkipDashboardBuild
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Repo ".venv\Scripts\python.exe"
$EnvPath = (Resolve-Path $EnvFile).Path
if (-not (Test-Path $Py)) { python -m venv (Join-Path $Repo ".venv") }
& $Py -m pip install --quiet -r (Join-Path $Repo "backend\requirements.txt")

if (-not $SkipDashboardBuild) {
  Push-Location (Join-Path $Repo "dashboard"); npm ci; npm run build; Pop-Location
}

# Migrations use the same settings as the API.
Get-Content $EnvPath | Where-Object { $_ -match '^\s*[A-Z_]+=' } | ForEach-Object {
  $k, $v = $_ -split '=', 2; [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), "Process")
}
Push-Location $Repo; & $Py -m alembic upgrade head; Pop-Location

$uvArgs = "-m uvicorn backend.app.main:app --host $BindHost --port $Port --env-file `"$EnvPath`" --proxy-headers --forwarded-allow-ips 127.0.0.1"
if ($CertFile -and $KeyFile) { $uvArgs += " --ssl-certfile `"$CertFile`" --ssl-keyfile `"$KeyFile`"" }
$action = New-ScheduledTaskAction -Execute $Py -Argument $uvArgs -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "SmartLab Guardian Backend" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName "SmartLab Guardian Backend"
icacls $EnvPath /inheritance:r /grant:r "*S-1-5-18:F" "*S-1-5-32-544:F" | Out-Null
Write-Host "Backend registered and started on ${BindHost}:$Port. Health: http://${BindHost}:$Port/health" -ForegroundColor Green
