[CmdletBinding()]
param(
    [switch]$Start,
    [switch]$Stop,
    [switch]$Restart,
    [switch]$Follow,
    [int]$Lines = 30
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$TaskName = "IG_Agent_Worker"
$LogPath = Join-Path $RepoRoot "_cache\worker.log"
$LockPath = Join-Path $RepoRoot "_cache\worker.lock"
$PythonExe = Join-Path $RepoRoot "venv\Scripts\pythonw.exe"
$WorkerScript = Join-Path $RepoRoot "scripts\run_worker.py"

function Get-WorkerProcesses {
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*run_worker.py*" }
}

if ($Stop -or $Restart) {
    $procs = @(Get-WorkerProcesses)
    if ($procs.Count -eq 0) {
        Write-Host "No running run_worker.py process found."
    } else {
        foreach ($p in $procs) {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "Stopped run_worker.py (PID $($p.ProcessId))."
        }
    }
    if (Test-Path $LockPath) {
        Remove-Item $LockPath -Force -ErrorAction SilentlyContinue
    }
}

if ($Start -or $Restart) {
    $running = @(Get-WorkerProcesses)
    if ($running.Count -gt 0) {
        Write-Host "Worker is already running (PID $($running[0].ProcessId))."
    } else {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            Start-ScheduledTask -TaskName $TaskName
            Start-Sleep -Seconds 2
            Write-Host "Triggered scheduled task '$TaskName'."
        } else {
            Start-Process -FilePath $PythonExe -ArgumentList "`"$WorkerScript`"" -WorkingDirectory $RepoRoot -WindowStyle Hidden
            Start-Sleep -Seconds 2
            Write-Host "Started headless worker via pythonw.exe."
        }
    }
}

$taskInfo = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
$activeProcs = @(Get-WorkerProcesses)

Write-Host "=== IG_Agent Worker Status ==="
if ($taskInfo) {
    Write-Host "Scheduled Task : $TaskName ($($taskInfo.State))"
} else {
    Write-Host "Scheduled Task : Not installed (run scripts\install_tasks.ps1 to enable auto-start)"
}

if ($activeProcs.Count -gt 0) {
    $pids = ($activeProcs | ForEach-Object { $_.ProcessId }) -join ", "
    Write-Host "Worker Process : RUNNING (PID: $pids)"
} else {
    Write-Host "Worker Process : STOPPED"
}

if (Test-Path $LockPath) {
    Write-Host "Lockfile       : $LockPath"
} else {
    Write-Host "Lockfile       : None"
}

Write-Host "`n--- Last $Lines lines of _cache\worker.log ---"
if (Test-Path $LogPath) {
    if ($Follow) {
        Get-Content $LogPath -Tail $Lines -Wait
    } else {
        Get-Content $LogPath -Tail $Lines
    }
} else {
    Write-Host "(No worker.log yet)"
}
