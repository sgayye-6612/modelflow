import httpx

# ONE shared HTTP client for all provider calls: it reuses TCP/TLS connections (much faster).
http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
)
