from app.proxy import filter_request_headers, filter_response_headers


def test_request_filter_drops_hop_by_hop_and_old_id():
    out = filter_request_headers({"Host": "x", "X-Request-ID": "old", "Content-Length": "3",
                                  "X-API-Key": "k", "Accept": "*/*"})
    assert out == {"X-API-Key": "k", "Accept": "*/*"}


def test_response_filter_drops_encoding_and_id():
    out = filter_response_headers({"content-encoding": "gzip", "x-request-id": "d",
                                   "content-type": "application/json"})
    assert out == {"content-type": "application/json"}
