# MDDS — API Gateway and LangGraph Orchestrator

Sprint 1 code of the Misinformation and AI Deepfake Detection System:

* **API Gateway (GW-01)** — gives every request a correlation ID (`X-Request-ID`, UUID) that is
  passed to every downstream FastAPI service and written in every log line, and enforces
  tier-based rate limits (HTTP 429 with `Retry-After` and `X-RateLimit-*` headers).
* **LangGraph Orchestrator (OR-01)** — detects whether a submission is text, an image or both, and
  runs only the AI services that the submission needs.

    web app → gateway :8080 → orchestrator :8000 → image forensics :8001
                                                 → claim verification :8002
                                                 → provenance tracing :8003

| Payload | Services that run | Skipped |
|---|---|---|
| Text only | Claim Verification + Provenance Tracing (in parallel) | Image Forensics |
| Image only | Image Forensics → Provenance Tracing | Claim Verification |
| Image + caption | Image Forensics → Claim Verification + Provenance Tracing | none |
| Empty | nothing (HTTP 422) | all |

Every path ends in an `aggregate` step that builds one verdict, a confidence score and a
`needs_review` flag (true below 60% confidence or when a service failed).

## Run

    pip install -r requirements.txt
    python main.py                 # in-process demo of 6 payloads, writes graph.mmd
    python -m pytest -v            # 38 tests: routing, failures, orchestrator API, gateway
    ./run_services.sh              # gateway + orchestrator + 3 stubs; open http://localhost:8080/docs

Windows: run the four `uvicorn` commands from `run_services.sh` in separate terminals, and
`set ORCHESTRATOR_MODE=http` before starting the orchestrator.

Try it through the gateway:

    curl -i -X POST localhost:8080/api/v1/verify -F "text=Government has announced free laptops for all university students."
    curl -i -X POST localhost:8080/api/v1/verify -F "text=This incident happened in Lahore yesterday." -F "image=@photo.png;type=image/png"
    curl -i -X POST localhost:8080/api/v1/verify -H "X-API-Key: demo-premium-key" -F "text=..."

The response headers show `X-Request-ID` and `X-RateLimit-*`. Search the logs of all five
services for `request_id=<that ID>` to follow one request. Send more than 10 requests in a minute
without a key to get HTTP 429.

## API Gateway settings

| Variable | Default | Meaning |
|---|---|---|
| ORCHESTRATOR_URL | http://localhost:8000 | where the gateway forwards requests |
| RATE_LIMIT_FREE / _STANDARD / _PREMIUM | 10/60, 60/60, 300/60 | requests / seconds per tier |
| GATEWAY_API_KEYS | demo-standard-key:standard,demo-premium-key:premium | API keys and their tier |

Requests without an API key use the free tier and are counted per client IP. The counters are
kept in memory (one gateway instance); with several instances they should move to Redis.

## Layout

    gateway/        app.py (endpoints, forwarding), rate_limit.py (tiers, limiter, 429), config.py
    orchestrator/   state, modality detector, graph, nodes, clients (HTTP + retry), aggregator, API, config
    services/       stub_logic.py (fake rules) + stub_apps.py (FastAPI stubs on ports 8001-8003)
    shared/         contracts.py — request/response models every service must follow (DRAFT)
                    correlation.py — X-Request-ID middleware + log format used by every service
    tests/          test_routing.py, test_failures.py, test_api.py, test_gateway.py

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| ORCHESTRATOR_MODE | local | `local` = call stubs in-process; `http` = call the services |
| IMAGE_FORENSICS_URL / CLAIM_VERIFICATION_URL / PROVENANCE_URL | localhost:8001/8002/8003 | service addresses |
| SERVICE_TIMEOUT | 30 | seconds per service call |
| SERVICE_RETRIES | 1 | extra attempts after a timeout, connection error or 5xx |
| REVIEW_THRESHOLD | 0.6 | below this confidence, the result goes to fact-checker review |
| AI_IMAGE_THRESHOLD | 0.8 | flag an image as AI-generated above this probability |
| UPLOAD_DIR / MAX_IMAGE_MB | uploads / 10 | local stand-in for S3, upload size limit |

## For the service owners

The stubs in `services/` are not real models; they use keyword rules so the system can be
demonstrated end to end. To plug in a real service, keep the endpoint and the response model in
`shared/contracts.py` (`/analyze-image`, `/verify-claim`, `/trace-source`, plus `GET /health`) and
replace the stub logic with model inference. Agree any contract changes with the orchestrator owner.
