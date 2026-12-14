# Starts Mindalgi's production servers if they aren't already running. Safe to run more than once.
#   backend : FastAPI on 127.0.0.1:8000 (API, worker, rendering)
#   frontend: Next.js production build on 127.0.0.1:3100 (the Cloudflare Tunnel points here)
# Both listen on this PC only; the public reaches them through the tunnel.
# Logs: backend\data\logs\
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "backend\data\logs"
New-Item -ItemType Directory -Force $logs | Out-Null

function Test-Listening([int]$port) {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}
function Write-Log([string]$msg) {
    Add-Content (Join-Path $logs "start.log") "$(Get-Date -Format s)  $msg"
}

if (Test-Listening 8000) {
    Write-Log "backend already running on 8000"
} else {
    Start-Process (Join-Path $root "backend\.venv\Scripts\python.exe") `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory (Join-Path $root "backend") -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "backend.log") -RedirectStandardError (Join-Path $logs "backend.err.log")
    Write-Log "backend started"
}

if (Test-Listening 3100) {
    Write-Log "frontend already running on 3100"
} else {
    $frontend = Join-Path $root "frontend"
    if (-not (Test-Path (Join-Path $frontend ".next\BUILD_ID"))) {
        Write-Log "frontend NOT started: no production build. Run 'npm run build' in the frontend folder."
        exit 1
    }
    $node = (Get-Command node).Source
    Start-Process $node -ArgumentList (Join-Path $frontend "node_modules\next\dist\bin\next"), "start", "-H", "127.0.0.1", "-p", "3100" `
        -WorkingDirectory $frontend -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "frontend.log") -RedirectStandardError (Join-Path $logs "frontend.err.log")
    Write-Log "frontend started"
}

# Cloudflare Tunnel: makes https://mindalgi.studio reach the frontend above. Config: %USERPROFILE%\.cloudflared\config.yml
$cloudflared = Join-Path $env:USERPROFILE "cloudflared\cloudflared.exe"
if (Get-Process cloudflared -ErrorAction SilentlyContinue) {
    Write-Log "tunnel already running"
} elseif (Test-Path $cloudflared) {
    Start-Process $cloudflared -ArgumentList "tunnel", "--logfile", (Join-Path $logs "tunnel.log"), "run", "mindalgi-pc" -WindowStyle Hidden
    Write-Log "tunnel started"
} else {
    Write-Log "tunnel NOT started: cloudflared isn't installed at $cloudflared"
}
