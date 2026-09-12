# SmartLab Guardian — Service Start
# Run from an elevated PowerShell prompt in the project root.
#Requires -RunAsAdministrator
python -m agent.service start
if ($LASTEXITCODE -ne 0) { Write-Error "Service start failed." }
else { Write-Host "Service started." -ForegroundColor Green }
