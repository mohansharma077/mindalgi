# Stops Mindalgi's production servers (ports 8000 and 3100) and the Cloudflare Tunnel, e.g. before updating.
# While stopped, visitors to mindalgi.studio see a Cloudflare error page.
foreach ($port in 8000, 3100) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; "stopped the server on port $port" }
}
Get-Process cloudflared -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.Id -Force; "stopped the tunnel" }
