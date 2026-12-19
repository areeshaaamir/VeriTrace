#!/usr/bin/env bash
# Starts the API gateway, the orchestrator (HTTP mode) and the three stub services. Ctrl+C stops all of them.
set -e
cd "$(dirname "$0")"
SERVICE_NAME=image-forensics uvicorn services.stub_apps:image_forensics_app --port 8001 &
SERVICE_NAME=claim-verification uvicorn services.stub_apps:claim_verification_app --port 8002 &
SERVICE_NAME=provenance-tracing uvicorn services.stub_apps:provenance_app --port 8003 &
ORCHESTRATOR_MODE=http uvicorn orchestrator.api:app --port 8000 &
uvicorn gateway.app:app --port 8080 &
trap 'kill $(jobs -p)' INT TERM
echo "Gateway (use this): http://localhost:8080/docs   Orchestrator: http://localhost:8000/docs"
wait
