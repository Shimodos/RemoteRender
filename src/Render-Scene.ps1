<#
.SYNOPSIS
    Renders one 3ds Max scene through Pulze Scene Manager, with nobody at the machine.

.DESCRIPTION
    Starts its own minimized 3ds Max, opens the scene, opens the Scene Manager window,
    presses Batch Render there, waits for the batch to end and closes 3ds Max.

    Scene Manager renders the setups whose render switch (the teapot) is on in the saved
    scene. This script never changes that choice and never saves the scene.

    Works in Windows PowerShell 5.1, so a render node needs nothing installed for it.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File Render-Scene.ps1 -ScenePath "D:\Projects\scene.max"

.NOTES
    Exit codes: 0 rendered, 2 bad arguments, 3 3ds Max or the scene did not open,
    4 Scene Manager window not ready, 5 no setup is switched on, 6 render did not start,
    7 3ds Max died during the render, 8 timed out, 9 rendered but the frames were not saved.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $ScenePath,
    [string] $MaxVersion = '2024',
    [string] $MaxExe,
    [string] $WorkDir,
    [int] $SceneLoadTimeoutMinutes = 30,
    [int] $ManagerTimeoutMinutes = 30,
    [int] $RenderTimeoutHours = 48,
    [int] $PollSeconds = 5,
    # Seconds to wait between the setups showing up and pressing Batch Render. A render started
    # the second the scene is open was seen to abort in Corona while it parsed the scene
    # ("An exception occurred while rendering" in Max.log); started 60 s later it went through.
    [int] $SettleSeconds = 60,
    # A second file to write the log lines to; the agent follows the run by reading it.
    [string] $LogCopy
)

$ErrorActionPreference = 'Stop'

# --- paths -----------------------------------------------------------------------------------

if (-not $MaxExe) { $MaxExe = "C:\Program Files\Autodesk\3ds Max $MaxVersion\3dsmax.exe" }
if (-not $WorkDir) { $WorkDir = Join-Path $env:LOCALAPPDATA 'RemoteRender' }

$runId = Get-Date -Format 'yyyyMMdd-HHmmss'
$runDir = Join-Path $WorkDir "runs\$runId"
$profileDir = Join-Path $WorkDir 'webview'
$bootstrap = Join-Path $PSScriptRoot 'bootstrap.ms'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$logFile = Join-Path $runDir 'run.log'
$resultFile = Join-Path $runDir 'result.json'

$script:max = $null
$started = Get-Date

function Write-Log([string] $Message) {
    $line = '{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    if ($LogCopy) {
        # Opened so that a reader of the file never blocks the write (Add-Content fails
        # while another process has the file open).
        try {
            $bytes = [System.Text.Encoding]::UTF8.GetBytes($line + "`r`n")
            $stream = New-Object System.IO.FileStream($LogCopy, [System.IO.FileMode]::Append,
                [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
            try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Close() }
        } catch { }
    }
}

function Stop-OwnMax {
    # Asks our own 3ds Max to quit; kills it only if it does not.
    if (-not $script:max -or $script:max.HasExited) { return }
    Set-Content -LiteralPath (Join-Path $runDir 'quit.flag') -Value 'quit'
    if (-not $script:max.WaitForExit(60000)) {
        Write-Log '3ds Max did not quit by itself, closing the process'
        try { $script:max.Kill() } catch { }
    }
}

function Complete-Run([int] $Code, [string] $Status, [string] $Message, $Extra) {
    Stop-OwnMax
    $result = [ordered]@{
        status   = $Status
        code     = $Code
        message  = $Message
        scene    = $ScenePath
        started  = $started.ToString('s')
        finished = (Get-Date).ToString('s')
        minutes  = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
        runDir   = $runDir
    }
    if ($Extra) { foreach ($key in $Extra.Keys) { $result[$key] = $Extra[$key] } }
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $resultFile -Encoding UTF8
    Write-Log ("{0}: {1}" -f $Status.ToUpper(), $Message)
    exit $Code
}

# --- the Scene Manager window: a WebView2 page reached through the DevTools protocol ----------

function Get-FreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    return $port
}

function Get-ManagerPage([int] $Port) {
    try { $targets = Invoke-RestMethod "http://127.0.0.1:$Port/json" -TimeoutSec 5 }
    catch { return $null }
    return @($targets) | Where-Object { $_.type -eq 'page' -and $_.url -match 'scenemanager' } | Select-Object -First 1
}

function Invoke-PageScript([string] $SocketUrl, [string] $Expression) {
    # Evaluates one JavaScript expression in the page and returns its (string) value.
    $socket = [System.Net.WebSockets.ClientWebSocket]::new()
    $cancel = [System.Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds(30))
    try {
        $socket.ConnectAsync([Uri] $SocketUrl, $cancel.Token).GetAwaiter().GetResult() | Out-Null
        $request = @{
            id     = 1
            method = 'Runtime.evaluate'
            params = @{ expression = $Expression; returnByValue = $true; awaitPromise = $true }
        } | ConvertTo-Json -Depth 5 -Compress
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($request)
        $socket.SendAsync([ArraySegment[byte]]::new($bytes), 'Text', $true, $cancel.Token).GetAwaiter().GetResult() | Out-Null

        $buffer = [byte[]]::new(1MB)
        $text = [System.Text.StringBuilder]::new()
        while ($true) {
            $text.Clear() | Out-Null
            do {
                $part = $socket.ReceiveAsync([ArraySegment[byte]]::new($buffer), $cancel.Token).GetAwaiter().GetResult()
                $text.Append([System.Text.Encoding]::UTF8.GetString($buffer, 0, $part.Count)) | Out-Null
            } until ($part.EndOfMessage)
            $answer = $text.ToString() | ConvertFrom-Json
            if ($answer.id -eq 1) { break }
        }
        if ($answer.result.exceptionDetails) { throw "page script failed: $($answer.result.exceptionDetails.text)" }
        return $answer.result.result.value
    }
    finally {
        $socket.Dispose()
        $cancel.Dispose()
    }
}

# What the window shows: the setup rows, which of them are switched on, and the progress dialog.
$stateScript = @'
JSON.stringify((function () {
    var rows = Array.prototype.slice.call(document.querySelectorAll('tr.row-area')).map(function (row) {
        var icon = row.querySelector('.render-switch svg');
        var cells = row.querySelectorAll('td');
        var texts = Array.prototype.slice.call(cells).map(function (c) { return (c.innerText || '').trim(); }).filter(function (t) { return t; });
        return { index: texts[0] || '', name: texts[1] || '', camera: texts[2] || '', enabled: !!icon && !icon.classList.contains('render-off') };
    });
    var modal = document.querySelector('.modal.is-active');
    var button = Array.prototype.slice.call(document.querySelectorAll('.toolbar-button')).filter(function (b) { return b.querySelector('svg.render-icon'); })[0];
    return {
        rows: rows,
        button: !!button,
        modal: modal ? (modal.innerText || '').replace(/\s+/g, ' ').trim() : null,
        text: (document.body.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 300)
    };
})())
'@

$clickScript = @'
(function () {
    var button = Array.prototype.slice.call(document.querySelectorAll('.toolbar-button')).filter(function (b) { return b.querySelector('svg.render-icon'); })[0];
    if (!button) { return 'missing'; }
    button.click();
    return 'clicked';
})()
'@

function Get-ManagerState([int] $Port) {
    $page = Get-ManagerPage $Port
    if (-not $page) { return $null }
    try { return (Invoke-PageScript $page.webSocketDebuggerUrl $stateScript) | ConvertFrom-Json }
    catch { return $null }
}

# --- 1. checks -------------------------------------------------------------------------------

if (-not (Test-Path -LiteralPath $ScenePath)) { Complete-Run 2 'error' "scene not found: $ScenePath" }
if (-not (Test-Path -LiteralPath $MaxExe)) { Complete-Run 2 'error' "3ds Max not found: $MaxExe" }
if (-not (Test-Path -LiteralPath $bootstrap)) { Complete-Run 2 'error' "bootstrap.ms not found next to this script" }
$ScenePath = (Resolve-Path -LiteralPath $ScenePath).ProviderPath

# --- 2. start our own 3ds Max ------------------------------------------------------------------

$port = Get-FreePort
$env:RR_SCENE = $ScenePath
$env:RR_RUN_DIR = $runDir
# The Scene Manager window is a WebView2 page; these two make it reachable for this script only,
# in a browser profile of its own, so a Scene Manager the user has open elsewhere is not affected.
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-port=$port"
$env:WEBVIEW2_USER_DATA_FOLDER = $profileDir

Write-Log "scene: $ScenePath"
Write-Log "starting 3ds Max $MaxVersion (minimized), control port $port"
$script:max = Start-Process -FilePath $MaxExe -ArgumentList '-silent', '-mi', '-U', 'MAXScript', "`"$bootstrap`"" -PassThru
Write-Log "3ds Max pid $($script:max.Id)"

# --- 3. wait for the scene and the Scene Manager window ----------------------------------------

$deadline = (Get-Date).AddMinutes($SceneLoadTimeoutMinutes)
while ($true) {
    if (Test-Path -LiteralPath (Join-Path $runDir 'sm_started.flag')) { break }
    if (Test-Path -LiteralPath (Join-Path $runDir 'load_failed.flag')) {
        Complete-Run 3 'error' ('3ds Max could not open the scene. ' + (Get-Content -LiteralPath (Join-Path $runDir 'load_failed.flag') -Raw))
    }
    if (Test-Path -LiteralPath (Join-Path $runDir 'sm_failed.flag')) {
        Complete-Run 4 'error' ('Scene Manager did not start. ' + (Get-Content -LiteralPath (Join-Path $runDir 'sm_failed.flag') -Raw))
    }
    if ($script:max.HasExited) { Complete-Run 3 'error' '3ds Max closed before the scene was open' }
    if ((Get-Date) -gt $deadline) { Complete-Run 8 'error' "scene was not open after $SceneLoadTimeoutMinutes minutes" }
    Start-Sleep -Seconds 2
}
Write-Log 'scene is open, Scene Manager window requested'

# The window may come up asking to log in instead of showing the setups (Scene Manager asks
# for that from time to time). Nothing here can log in for the user, so the script says so
# -- the line starting with "attention:" is shown in the panel -- and keeps waiting: once
# somebody logs in on this PC the render goes on by itself.
$state = $null
$opened = Get-Date
$deadline = $opened.AddMinutes($ManagerTimeoutMinutes)
$attention = ''
while ($true) {
    $state = Get-ManagerState $port
    if ($state -and $state.button -and @($state.rows).Count -gt 0) { break }
    if ($script:max.HasExited) { Complete-Run 3 'error' '3ds Max closed while Scene Manager was opening' }
    $waited = ((Get-Date) - $opened).TotalSeconds
    if ($state -and $state.text -match 'There are no setups' -and $waited -gt 45) {
        Complete-Run 5 'error' 'this scene has no Scene Manager setups'
    }
    if ($state -and $state.text -notmatch 'Setup List' -and $waited -gt 20 -and $attention -ne $state.text) {
        $attention = $state.text
        Write-Log "attention: Scene Manager is not showing the setups, it may be asking to log in. Window text: $attention"
    }
    if ((Get-Date) -gt $deadline) {
        $seen = if ($state) { $state.text } else { 'the window could not be reached' }
        Complete-Run 4 'error' "Scene Manager showed no setups after $ManagerTimeoutMinutes minutes. Window text: $seen"
    }
    Start-Sleep -Seconds 3
}

$rows = @($state.rows)
$enabled = @($rows | Where-Object { $_.enabled })
Write-Log ("setups in the scene: {0}, switched on for render: {1}" -f $rows.Count, $enabled.Count)
foreach ($row in $enabled) { Write-Log ("  render: #{0} {1} [{2}]" -f $row.index, $row.name, $row.camera) }
$setupNames = @($enabled | ForEach-Object { $_.name })

if ($enabled.Count -eq 0) { Complete-Run 5 'error' 'no setup is switched on for render in this scene' @{ setups = $setupNames } }

# --- 4. press Batch Render ---------------------------------------------------------------------

if ($SettleSeconds -gt 0) {
    Write-Log "waiting $SettleSeconds s before pressing Batch Render"
    Start-Sleep -Seconds $SettleSeconds
    if ($script:max.HasExited) { Complete-Run 7 'error' '3ds Max closed before the render was started' @{ setups = $setupNames } }
}

$page = Get-ManagerPage $port
$clicked =Invoke-PageScript $page.webSocketDebuggerUrl $clickScript
if ($clicked -ne 'clicked') { Complete-Run 6 'error' 'Batch Render button was not found' @{ setups = $setupNames } }
Write-Log 'Batch Render pressed'

$deadline = (Get-Date).AddMinutes(3)
while ($true) {
    $state = Get-ManagerState $port
    if ($state -and $state.modal) { break }
    if ($script:max.HasExited) { Complete-Run 7 'error' '3ds Max closed right after Batch Render' @{ setups = $setupNames } }
    if ((Get-Date) -gt $deadline) { Complete-Run 6 'error' 'the render progress window did not appear' @{ setups = $setupNames } }
    Start-Sleep -Seconds 2
}

# --- 5. wait for the batch to end --------------------------------------------------------------

# The progress window reads "Batch Render Current Task: Rendering [camera][N / M] Cancel".
# It is gone when the batch is over; two empty readings in a row count as the end.
$deadline = (Get-Date).AddHours($RenderTimeoutHours)
$lastModal = ''
$emptyReadings = 0
$silentSince = $null
$total = $enabled.Count

while ($true) {
    if ($script:max.HasExited) { Complete-Run 7 'error' "3ds Max closed during the render (last seen: $lastModal)" @{ setups = $setupNames } }
    if ((Get-Date) -gt $deadline) { Complete-Run 8 'error' "render still running after $RenderTimeoutHours hours (last seen: $lastModal)" @{ setups = $setupNames } }

    $state = Get-ManagerState $port
    if (-not $state) {
        # 3ds Max is busy rendering and the window may not answer for a while; that is normal.
        if (-not $silentSince) { $silentSince = Get-Date }
        $emptyReadings = 0
    }
    else {
        $silentSince = $null
        if ($state.modal) {
            $emptyReadings = 0
            if ($state.modal -ne $lastModal) {
                $lastModal = $state.modal
                if ($lastModal -match '\[(\d+)\s*/\s*(\d+)\]') { $total = [int] $Matches[2] }
                Write-Log "progress: $lastModal"
            }
        }
        else {
            $emptyReadings++
            if ($emptyReadings -ge 2) { break }
        }
    }
    Start-Sleep -Seconds $PollSeconds
}

# --- 6. are the frames there? ------------------------------------------------------------------

# The progress window closing only says that Scene Manager is done. bootstrap.ms noted, before
# every render, where 3ds Max was about to save the frame: check those files.
$expected = @()
$notSaving = 0
$outputsLog = Join-Path $runDir 'outputs.log'
if (Test-Path -LiteralPath $outputsLog) {
    foreach ($line in (Get-Content -LiteralPath $outputsLog)) {
        $parts = $line -split '\|', 2
        if ($parts.Count -lt 2) { continue }
        if ($parts[0] -ne 'true' -or -not $parts[1].Trim()) { $notSaving++; continue }
        if ($expected -notcontains $parts[1].Trim()) { $expected += $parts[1].Trim() }
    }
}
$missing = @()
foreach ($file in $expected) {
    $item = Get-Item -LiteralPath $file -ErrorAction SilentlyContinue
    if ($item -and $item.LastWriteTime -ge $started) { Write-Log "output: saved    $file" }
    else { $missing += $file; Write-Log "output: MISSING  $file" }
}
if ($notSaving) { Write-Log "output: $notSaving render(s) ran with saving to a file switched off in 3ds Max" }
$files = @{ setups = $setupNames; rendered = $total; outputs = $expected; missing = $missing }

if ($missing.Count) {
    Complete-Run 9 'error' "rendered, but $($missing.Count) of $($expected.Count) frames were not saved, e.g. $($missing[0])" $files
}
if (-not $expected.Count) {
    Complete-Run 9 'error' "rendered $total setup(s), but 3ds Max was not saving the frames to files" $files
}
Complete-Run 0 'done' "rendered $total setup(s), $($expected.Count) frame(s) saved" $files
