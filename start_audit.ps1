# Start the local-model audit in the background. Safe to run again: a job that
# is already running is left alone. See audit_books.py; results land in
# output\audit\REPORT.md.
#
#   .\start_audit.ps1          start (or resume)
#   .\start_audit.ps1 -Stop    let the jobs finish their passage and exit
param([switch]$Stop)

$repo = $PSScriptRoot
$audit = Join-Path $repo 'output\audit'
New-Item -ItemType Directory -Force $audit | Out-Null
$stopFile = Join-Path $audit 'STOP'

if ($Stop) {
    New-Item -ItemType File -Force $stopFile | Out-Null
    'Stopping. The jobs exit within a minute or so.'
    return
}
if (Test-Path $stopFile) { Remove-Item $stopFile }

# Started through WMI so the jobs outlive the window that launched them.
function Start-Detached([string]$command) {
    $made = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = "cmd.exe /c $command"; CurrentDirectory = $repo }
    if ($made.ReturnValue -ne 0) { throw "could not start: $command" }
}

function Test-Server([int]$port) {
    try { Invoke-RestMethod "http://127.0.0.1:$port/api/version" -TimeoutSec 5 | Out-Null; $true }
    catch { $false }
}

if (-not (Test-Server 11434)) { throw 'Ollama is not running. Start the Ollama app first.' }

# A second server pinned to the first CUDA card, so each model has its own.
if (-not (Test-Server 11435)) {
    $models = [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User')
    $set = 'set CUDA_VISIBLE_DEVICES=0&& set OLLAMA_VULKAN=0&& set OLLAMA_HOST=127.0.0.1:11435&& '
    if ($models) { $set += "set OLLAMA_MODELS=$models&& " }
    Start-Detached "$set ollama serve > `"$audit\ollama-11435.log`" 2>&1"
    foreach ($i in 1..30) { if (Test-Server 11435) { break }; Start-Sleep 1 }
    if (-not (Test-Server 11435)) { throw 'The second Ollama server did not start.' }
}

$python = (Get-Command python).Source
$jobs = @(
    # The reader does nearly all the work, so it gets the steadier card.
    @{ Name = 'audit'; Args = '--host http://127.0.0.1:11435 --model qwen3:14b --keep-awake' }
    @{ Name = 'confirm'; Args = '--host http://127.0.0.1:11434 --model gemma3:12b' }
)
foreach ($job in $jobs) {
    $running = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
        Where-Object { $_.CommandLine -match "audit_books\.py`"? $($job.Name)\b" }
    if ($running) { "$($job.Name) is already running (process $($running[0].ProcessId))."; continue }
    Start-Detached "`"`"$python`" -u audit_books.py $($job.Name) $($job.Args) >> `"$audit\$($job.Name).log`" 2>&1`""
    "$($job.Name) started."
}
"Report: $audit\REPORT.md"
