# SmartLab Guardian — Service Install
# Run from an elevated PowerShell prompt in the project root.
#
# Prerequisites:
#   pip install -r agent\requirements-windows.txt
#
# Usage:
#   .\scripts\service_install.ps1

#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"

Write-Host "Installing SmartLab Guardian service..." -ForegroundColor Cyan

# Install pywin32 service hooks (only needed once per Python install)
python -c "import win32serviceutil" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing pywin32 requirements..." -ForegroundColor Yellow
    pip install -r agent\requirements-windows.txt
}

python -m agent.service install
if ($LASTEXITCODE -ne 0) {
    Write-Error "Service installation failed."
    exit 1
}

# Register event log source for Windows Event Viewer
try {
    New-EventLog -LogName Application -Source "SmartLabGuardian" -ErrorAction SilentlyContinue
} catch {}

Write-Host "Service installed successfully." -ForegroundColor Green
Write-Host "Start with: .\scripts\service_start.ps1" -ForegroundColor Cyan
