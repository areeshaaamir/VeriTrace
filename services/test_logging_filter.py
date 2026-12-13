import logging

from app.correlation.logging_filter import RequestIdFilter
from app.correlation.request_id import reset_request_id, set_request_id


def make_record():
    return logging.LogRecord("t", logging.INFO, __file__, 1, "msg", (), None)


def test_filter_adds_dash_when_no_id():
    rec = make_record()
    assert RequestIdFilter().filter(rec) is True
    assert rec.request_id == "-"


def test_filter_adds_current_id():
    token = set_request_id("rid-1")
    try:
        rec = make_record()
        RequestIdFilter().filter(rec)
        assert rec.request_id == "rid-1"
    finally:
        reset_request_id(token)


def test_log_inside_request_carries_id(client):
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    h = Capture()
    h.addFilter(RequestIdFilter())
    logger = logging.getLogger("gateway.ping")
    logger.addHandler(h)
    logger.setLevel(logging.INFO)
    try:
        r = client.get("/api/v1/ping")
    finally:
        logger.removeHandler(h)
    assert records and records[0].request_id == r.headers["X-Request-ID"]
