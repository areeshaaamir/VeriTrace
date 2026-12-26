# services/gateway (OR-10)

Correlation request IDs + tier-based rate limiting + proxy to downstream services.
Full write-up: docs/OR-10_Implementation_Guide.md

    pip install -r requirements.txt
    pytest -v                      # all tests, no Redis needed
    uvicorn app.main:app --port 8000

Demo:

    curl -i localhost:8000/api/v1/ping
    for i in 1 2 3 4 5 6; do curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/v1/ping; done   # 200 x5, 429
    curl -i -H "X-API-Key: premium-key-123" localhost:8000/api/v1/ping

## Verdict cache: POST /api/v1/verify

See the README in the main project folder.
