"""STUB route used to demo the gateway before real services exist."""
import logging

from fastapi import APIRouter

from ..correlation import get_request_id

router = APIRouter()
log = logging.getLogger("gateway.ping")


@router.api_route("/api/v1/ping", methods=["GET", "POST"])
async def ping():
    log.info("ping handled")
    return {"message": "pong", "request_id": get_request_id()}
