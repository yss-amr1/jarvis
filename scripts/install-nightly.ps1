# Registers "Jarvis Nightly": daily at 01:00, only on AC power, below-normal priority, max 6 h.
# It does nothing until you set [nightly] approved = true in config.toml (review: python -m jarvis.nightly --dry-run).
# Remove with:  Unregister-ScheduledTask -TaskName "Jarvis Nightly" -Confirm:$false
$Root = Split-Path $PSScriptRoot -Parent
$Pyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$action = New-ScheduledTaskAction -Execute $Pyw -Argument "-m jarvis.nightly" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -Daily -At 01:00
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries:$false -DontStopIfGoingOnBatteries:$false `
    -ExecutionTimeLimit (New-TimeSpan -Hours 6) -StartWhenAvailable:$false -Priority 7 -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "Jarvis Nightly" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Jarvis: index your files into local memory with Ollama (01:00-07:00)" -Force | Out-Null
Write-Host "Registered scheduled task 'Jarvis Nightly' (daily 01:00, AC power only)."
