# Stops Jarvis from starting at login (and optionally removes the nightly indexer task).
param([switch]$AlsoNightly)
Unregister-ScheduledTask -TaskName "Jarvis" -Confirm:$false -ErrorAction SilentlyContinue
if ($AlsoNightly) { Unregister-ScheduledTask -TaskName "Jarvis Nightly" -Confirm:$false -ErrorAction SilentlyContinue }
Write-Host "Removed the Jarvis startup task$(if ($AlsoNightly) { ' and the nightly task' })."
