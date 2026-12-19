# Measures what Windows Defender's real-time scanning costs on this machine: records 60 s of Defender's work, then
# writes 3 CSV files (seconds spent, sorted): processes, file extensions, files. Reads only: changes no Defender
# setting. Needs an administrator PowerShell (Defender's performance recording requires it).
# Use: keep your usual work running (sessions, builds, tests), then run this script. -Out: the folder for the CSV files
# (default: a new folder under your temp folder).
param([string]$Out = '')

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    'Run this from an administrator PowerShell: recording Defender''s work needs it. Nothing was recorded.'
    exit 1
}
if (-not $Out) { $Out = Join-Path $env:TEMP ('defender-report-' + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
New-Item -ItemType Directory -Force $Out | Out-Null
$recording = Join-Path $Out 'defender.etl'
$finished = $false

'Recording Defender for 60 seconds...'
try {
    New-MpPerformanceRecording -RecordTo $recording -Seconds 60 -ErrorAction Stop
    $report = Get-MpPerformanceReport -Path $recording -TopProcesses 15 -TopExtensions 15 -TopFiles 40 -ErrorAction Stop
    $seconds = @{ Name = 'Seconds'; Expression = { [math]::Round($_.TotalDuration.TotalSeconds, 2) } }
    $report.TopProcesses  | Select-Object $seconds, Count, ProcessPath | Sort-Object Seconds -Descending | Export-Csv (Join-Path $Out 'processes.csv') -NoTypeInformation
    $report.TopExtensions | Select-Object $seconds, Count, Extension   | Sort-Object Seconds -Descending | Export-Csv (Join-Path $Out 'extensions.csv') -NoTypeInformation
    $report.TopFiles      | Select-Object $seconds, Count, Path        | Sort-Object Seconds -Descending | Export-Csv (Join-Path $Out 'files.csv') -NoTypeInformation
    $finished = $true
} catch {
    "The measurement stopped: $($_.Exception.Message)"
} finally {
    Remove-Item -LiteralPath $recording -Force -ErrorAction SilentlyContinue  # the raw recording is large
    if (-not $finished) { "Nothing was kept from this run; the recording file is deleted. $Out may hold partial CSV files." }
}
if (-not $finished) { exit 1 }
$top = @(Import-Csv (Join-Path $Out 'processes.csv') | Select-Object -First 5)
if ($top.Count -eq 0 -or -not $top[0].Seconds) {
    'Defender reported no scanning time in these 60 s, or this Windows names the report fields differently: the CSV files are empty.'
} else {
    $top | Format-Table -AutoSize
}
"Saved: $Out (processes.csv, extensions.csv, files.csv)"
