[CmdletBinding()]
param(
    [switch]$WhatIf,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$TaskName = "IG_Agent_Worker"

$PythonExe = Join-Path $RepoRoot "venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = Join-Path $RepoRoot "venv\Scripts\python.exe"
}
$WorkerScript = Join-Path $RepoRoot "scripts\run_worker.py"

if ($Uninstall) {
    if ($WhatIf) {
        Write-Host "[WhatIf] Would unregister scheduled task '$TaskName'"
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Unregistered scheduled task '$TaskName'."
    exit 0
}

if (-not (Test-Path $PythonExe)) {
    throw "Python executable not found at $PythonExe"
}
if (-not (Test-Path $WorkerScript)) {
    throw "Worker script not found at $WorkerScript"
}

$CurrentUser = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$WorkerScript`"" `
    -WorkingDirectory $RepoRoot

# Dual trigger: start cleanly at user logon + 15-min watchdog (paired with IgnoreNew so no 409 conflicts)
$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
$TriggerWatchdog = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 15)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

if ($WhatIf) {
    Write-Host "[WhatIf] Would register Windows Scheduled Task '$TaskName':"
    Write-Host "  User              : $CurrentUser"
    Write-Host "  Executable        : $PythonExe"
    Write-Host "  Arguments         : `"$WorkerScript`""
    Write-Host "  WorkingDir        : $RepoRoot"
    Write-Host "  Triggers          : AtLogOn ($CurrentUser) + every 15m watchdog"
    Write-Host "  MultipleInstances : IgnoreNew (prevents duplicate Telegram 409 conflicts)"
    Write-Host "  Battery / TimeCap : AllowStartIfOnBatteries, DontStopIfGoingOnBatteries, ExecutionTimeLimit=PT0S"
    exit 0
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger @($TriggerLogon, $TriggerWatchdog) `
    -Settings $Settings `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Write-Host "Registered and started scheduled task '$TaskName' ($PythonExe running $WorkerScript)."
