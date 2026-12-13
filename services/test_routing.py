import pytest

from app.proxy import match_route

ROUTES = {"/api/v1/misinfo": "http://m", "/api/v1/misinfo/special": "http://s"}


@pytest.mark.parametrize("path,expected", [
    ("/api/v1/misinfo", "http://m"),
    ("/api/v1/misinfo/x/y", "http://m"),
    ("/api/v1/misinfo/special/a", "http://s"),   # longest prefix wins
    ("/api/v1/misinfo-evil", None),
    ("/other", None),
])
def test_match_route(path, expected):
    assert match_route(path, ROUTES) == expected
