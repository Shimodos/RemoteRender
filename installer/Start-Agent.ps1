# Starts the RemoteRender agent with the settings Install-Agent.ps1 wrote next to it.
# Run at logon by the scheduled task "RemoteRender agent", in the session of the logged-in user.

$config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config.json') -Raw | ConvertFrom-Json
$python = "C:\Program Files\Autodesk\3ds Max $($config.maxVersion)\Python\python.exe"

$logDir = Join-Path $env:LOCALAPPDATA 'RemoteRender'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

& $python (Join-Path $PSScriptRoot 'agent.py') `
    --name $config.name --port $config.port --max-version $config.maxVersion `
    --log (Join-Path $logDir 'agent.log')
exit $LASTEXITCODE
