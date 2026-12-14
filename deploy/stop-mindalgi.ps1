# Stops Mindalgi's production servers (ports 8000 and 3100), e.g. before updating or to free the ports for development.
foreach ($port in 8000, 3100) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; "stopped the server on port $port" }
}
