# Starts Jarvis when you log in (Task Scheduler, 30 s delay, restarts up to 3 times if it crashes).
# Disable:  powershell -ExecutionPolicy Bypass -File scripts\uninstall-startup.ps1
$Root = Split-Path $PSScriptRoot -Parent
$Pyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$action = New-ScheduledTaskAction -Execute $Pyw -Argument "-m jarvis" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trigger.Delay = "PT30S"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "Jarvis" -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Jarvis voice assistant (personal use). Uses your local Claude Code login." -Force | Out-Null
Write-Host "Jarvis will start 30 s after you log in. Disable with scripts\uninstall-startup.ps1"
