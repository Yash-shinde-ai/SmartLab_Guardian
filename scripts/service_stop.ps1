# SmartLab Guardian — Service Stop
# Run from an elevated PowerShell prompt in the project root.
#Requires -RunAsAdministrator
python -m agent.service stop
if ($LASTEXITCODE -ne 0) { Write-Error "Service stop failed." }
else { Write-Host "Service stopped." -ForegroundColor Yellow }
