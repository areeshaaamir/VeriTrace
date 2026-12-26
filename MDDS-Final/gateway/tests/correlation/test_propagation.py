from app.correlation.propagation import outgoing_headers
from app.correlation.request_id import reset_request_id, set_request_id


def test_no_id_no_header():
    assert outgoing_headers() == {}


def test_adds_current_id():
    token = set_request_id("rid-9")
    try:
        assert outgoing_headers({"A": "b"}) == {"A": "b", "X-Request-ID": "rid-9"}
    finally:
        reset_request_id(token)


def test_does_not_mutate_input():
    token = set_request_id("rid-9")
    original = {"A": "b"}
    try:
        outgoing_headers(original)
    finally:
        reset_request_id(token)
    assert original == {"A": "b"}
