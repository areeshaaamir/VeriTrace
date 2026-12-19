"""Settings, read from environment variables so nothing is hard-coded."""
import os


def _f(name, default):
    return float(os.getenv(name, default))


MODE = os.getenv("ORCHESTRATOR_MODE", "local")          # "local" = in-process stubs, "http" = call services
IMAGE_FORENSICS_URL = os.getenv("IMAGE_FORENSICS_URL", "http://localhost:8001")
CLAIM_VERIFICATION_URL = os.getenv("CLAIM_VERIFICATION_URL", "http://localhost:8002")
PROVENANCE_URL = os.getenv("PROVENANCE_URL", "http://localhost:8003")
SERVICE_TIMEOUT = _f("SERVICE_TIMEOUT", 30)              # seconds per call (OR-03)
SERVICE_RETRIES = int(os.getenv("SERVICE_RETRIES", 1))  # extra attempts after the first (OR-03)
REVIEW_THRESHOLD = _f("REVIEW_THRESHOLD", 0.6)           # below this, send to fact-checker review (FR-01)
AI_IMAGE_THRESHOLD = _f("AI_IMAGE_THRESHOLD", 0.8)       # flag as AI-generated above this (IF-01)
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")         # local stand-in for the S3 bucket
MAX_IMAGE_MB = _f("MAX_IMAGE_MB", 10)
