<#
.SYNOPSIS
    Installs the RemoteRender agent on a render PC.

.DESCRIPTION
    1. copies the agent to C:\ProgramData\RemoteRender\app;
    2. registers a scheduled task that starts it when the user logs in to Windows
       (in that user's session: 3ds Max needs a desktop);
    3. opens the agent's port in Windows Firewall, only for the addresses in -AllowFrom
       (by default the Tailscale range and the local subnet);
    4. starts the agent and checks that it answers.

    Steps 2 and 3 need an elevated PowerShell. Install-Agent.cmd asks for it.
    Run again to update; run with -Uninstall to remove everything.

.EXAMPLE
    .\Install-Agent.ps1 -Name Render-01

.EXAMPLE
    .\Install-Agent.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string] $Name = $env:COMPUTERNAME,
    [int] $Port = 47800,
    [string] $MaxVersion = '2024',
    [string[]] $AllowFrom = @('100.64.0.0/10', 'LocalSubnet'),
    [string] $InstallDir = (Join-Path $env:ProgramData 'RemoteRender'),
    [string] $User,
    [string] $Address,
    [string] $SharedList,
    [switch] $Uninstall,
    [switch] $NoAutostart,
    [switch] $NoFirewall,
    [switch] $NoStart
)

$ErrorActionPreference = 'Stop'
$taskName = 'RemoteRender agent'
$ruleName = 'RemoteRender agent'
$appDir = Join-Path $InstallDir 'app'
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'src'

function Say([string] $Text) { Write-Host $Text }

function Test-Elevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return ([Security.Principal.WindowsPrincipal] $identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Stop-Agent {
    # Only the agent installed in this folder; a 3ds Max it started is left to finish.
    $pattern = [regex]::Escape((Join-Path $appDir 'agent.py'))
    $running = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='powershell.exe'" |
        Where-Object { $_.CommandLine -and ($_.CommandLine -match $pattern -or
                $_.CommandLine -match [regex]::Escape((Join-Path $appDir 'Start-Agent.ps1'))) -and
            $_.ProcessId -ne $PID }
    foreach ($process in $running) {
        try { Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop } catch { }
    }
}

$needsElevation = -not ($NoAutostart -and $NoFirewall)
if ($needsElevation -and -not (Test-Elevated)) {
    Say 'This needs an elevated PowerShell (the scheduled task and the firewall rule).'
    Say 'Run installer\Install-Agent.cmd, or start PowerShell as administrator.'
    exit 1
}

# The task must run as whoever is logged in at the screen, which is not always the account
# this elevated PowerShell runs under.
if (-not $User) {
    $User = (Get-CimInstance Win32_ComputerSystem).UserName
    if (-not $User) { $User = "$env:USERDOMAIN\$env:USERNAME" }
}

# --- uninstall ---------------------------------------------------------------------------------

if ($Uninstall) {
    if (-not $NoAutostart) {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if ($task) {
            Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
            Say "removed the scheduled task '$taskName'"
        }
    }
    Stop-Agent
    if (-not $NoFirewall) {
        $rule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
        if ($rule) {
            $rule | Remove-NetFirewallRule
            Say "removed the firewall rule '$ruleName'"
        }
    }
    if (Test-Path -LiteralPath $appDir) {
        Start-Sleep -Seconds 1
        Remove-Item -LiteralPath $appDir -Recurse -Force
        Say "removed $appDir"
    }
    Say 'RemoteRender agent is uninstalled. Render logs in %LOCALAPPDATA%\RemoteRender are kept.'
    exit 0
}

# --- checks ------------------------------------------------------------------------------------

$maxDir = "C:\Program Files\Autodesk\3ds Max $MaxVersion"
$python = Join-Path $maxDir 'Python\python.exe'
if (-not (Test-Path -LiteralPath (Join-Path $maxDir '3dsmax.exe'))) { Say "3ds Max $MaxVersion is not installed in $maxDir"; exit 2 }
if (-not (Test-Path -LiteralPath $python)) { Say "The Python of 3ds Max was not found: $python"; exit 2 }
foreach ($file in 'agent.py', 'Render-Scene.ps1', 'bootstrap.ms') {
    if (-not (Test-Path -LiteralPath (Join-Path $source $file))) { Say "Missing $file in $source"; exit 2 }
}
$plugin = Join-Path $env:ProgramData "Autodesk\ApplicationPlugins\SceneManagerMax$MaxVersion"
if (-not (Test-Path -LiteralPath $plugin)) {
    Say "WARNING: Pulze Scene Manager for 3ds Max $MaxVersion was not found ($plugin)."
    Say '         The agent will install, but renders will fail until Scene Manager is there.'
}

# --- 1. files ----------------------------------------------------------------------------------

Stop-Agent
New-Item -ItemType Directory -Force -Path $appDir | Out-Null
foreach ($file in 'agent.py', 'Render-Scene.ps1', 'bootstrap.ms') {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination $appDir -Force
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Start-Agent.ps1') -Destination $appDir -Force
[ordered]@{ name = $Name; port = $Port; maxVersion = $MaxVersion } | ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $appDir 'config.json') -Encoding ASCII
Say "installed to $appDir  (name: $Name, port: $Port, 3ds Max $MaxVersion)"

$startArguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $appDir 'Start-Agent.ps1')`""

# --- 2. start at logon -------------------------------------------------------------------------

if (-not $NoAutostart) {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $startArguments
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
    $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew
    $task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
        -Description 'Starts the RemoteRender agent when the user logs in.'
    Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
    Say "scheduled task '$taskName' starts the agent when $User logs in"
}

# --- 3. firewall -------------------------------------------------------------------------------

if (-not $NoFirewall) {
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP `
        -LocalPort $Port -RemoteAddress $AllowFrom -Profile Any `
        -Description 'Lets the RemoteRender panel reach the agent on this render PC.' | Out-Null
    Say "firewall: port $Port is open for $($AllowFrom -join ', ')"
}

# --- 4. start and check ------------------------------------------------------------------------

if (-not $NoStart) {
    if (-not $NoAutostart) { Start-ScheduledTask -TaskName $taskName }
    else { Start-Process -FilePath 'powershell.exe' -ArgumentList $startArguments -WindowStyle Hidden }

    $answer = $null
    $deadline = (Get-Date).AddSeconds(30)
    while (-not $answer -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        try { $answer = Invoke-RestMethod "http://127.0.0.1:$Port/status" -TimeoutSec 3 } catch { }
    }
    if ($answer -and $answer.agent -eq 'RemoteRender') {
        Say "the agent is running: $($answer.name), version $($answer.version), state $($answer.state)"
    }
    else {
        Say 'WARNING: the agent did not answer in 30 seconds. See %LOCALAPPDATA%\RemoteRender\agent.log'
        exit 3
    }
}

# --- what to type into the panel ---------------------------------------------------------------

$address = $Address
if (-not $address) {
    $tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
    $tailscaleExe = if ($tailscale) { $tailscale.Source } else { 'C:\Program Files\Tailscale\tailscale.exe' }
    if (Test-Path -LiteralPath $tailscaleExe) {
        try { $address = (& $tailscaleExe ip -4 2>$null | Select-Object -First 1) } catch { }
    }
}
Say ''
if ($address) {
    $suffix = if ($Port -ne 47800) { ":$Port" } else { '' }
    $line = "$Name = $address$suffix"
    if ($SharedList) {
        # The list everybody's panel reads: put this PC into it, replacing its earlier line.
        $kept = @()
        if (Test-Path -LiteralPath $SharedList) {
            $kept = @(Get-Content -LiteralPath $SharedList -Encoding UTF8 |
                    Where-Object { ($_ -split '=', 2)[0].Trim() -ne $Name })
        }
        else {
            $kept = @('# Remote Render: the render PCs, one per line:  name = address')
        }
        Set-Content -LiteralPath $SharedList -Value ($kept + $line) -Encoding UTF8
        Say "added to the shared list $SharedList :"
        Say "    $line"
    }
    else {
        Say 'Add this line to the list of render PCs in the Remote Render panel:'
        Say "    $line"
    }
}
else {
    Say 'Tailscale was not found on this PC. In the Remote Render panel add a line'
    Say "    $Name = <the address of this PC on the network shared with the workstations>"
    if ($SharedList) { Say 'The shared list was not changed: run again with -Address <address>.' }
}
Say ''
Say 'Windows has to log this user in by itself after a restart, or the agent will not start'
Say 'until somebody logs in.'
exit 0
