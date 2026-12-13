import uuid

from app.correlation.request_id import (generate_request_id, get_request_id, is_valid_uuid,
                                        reset_request_id, resolve_request_id, set_request_id)


def test_generate_returns_uuid4_and_is_unique():
    a, b = generate_request_id(), generate_request_id()
    assert a != b and uuid.UUID(a).version == 4


def test_is_valid_uuid():
    assert is_valid_uuid(str(uuid.uuid4()))
    for bad in (None, "", "123", "evil\ninjection", "not-a-uuid"):
        assert not is_valid_uuid(bad)


def test_resolve_keeps_valid_incoming():
    rid = str(uuid.uuid4())
    assert resolve_request_id(rid) == rid


def test_resolve_replaces_invalid_or_missing():
    assert resolve_request_id("junk") != "junk"
    uuid.UUID(resolve_request_id(None))


def test_contextvar_set_and_reset():
    assert get_request_id() is None
    token = set_request_id("abc")
    assert get_request_id() == "abc"
    reset_request_id(token)
    assert get_request_id() is None
