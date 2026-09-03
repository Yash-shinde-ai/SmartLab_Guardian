# SmartLab Guardian — Service Uninstall
# Run from an elevated PowerShell prompt in the project root.
#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"

Write-Host "Stopping SmartLab Guardian service (if running)..." -ForegroundColor Yellow
python -m agent.service stop 2>$null

Write-Host "Removing SmartLab Guardian service..." -ForegroundColor Cyan
python -m agent.service remove
if ($LASTEXITCODE -ne 0) {
    Write-Error "Service removal failed."
    exit 1
}

Write-Host "Service removed." -ForegroundColor Green
