from starlette.requests import Request

from app.identity import resolve_identity


def make_request(headers=None, client=("1.2.3.4", 5000)):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": client, "method": "GET",
                    "path": "/", "query_string": b""})


def test_valid_key_resolves_user_and_tier():
    assert resolve_identity(make_request({"X-API-Key": "premium-key-123"})) == (
        "user:user-premium-1", "premium")


def test_unknown_key_is_anonymous_by_ip():
    assert resolve_identity(make_request({"X-API-Key": "nope"})) == ("ip:1.2.3.4", "anonymous")


def test_no_key_is_anonymous_by_ip():
    assert resolve_identity(make_request()) == ("ip:1.2.3.4", "anonymous")


def test_missing_client_is_handled():
    assert resolve_identity(make_request(client=None)) == ("ip:unknown", "anonymous")
