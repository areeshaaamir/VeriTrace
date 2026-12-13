import uuid

URL = "/api/v1/ping"


def test_response_has_generated_uuid(client):
    r = client.get("/health")
    assert uuid.UUID(r.headers["X-Request-ID"]).version == 4


def test_each_request_gets_unique_id(client):
    ids = {client.get("/health").headers["X-Request-ID"] for _ in range(5)}
    assert len(ids) == 5


def test_existing_valid_id_is_kept(client):
    rid = str(uuid.uuid4())
    assert client.get("/health", headers={"X-Request-ID": rid}).headers["X-Request-ID"] == rid


def test_invalid_id_is_replaced(client):
    r = client.get("/health", headers={"X-Request-ID": "not-a-uuid<script>"})
    assert r.headers["X-Request-ID"] != "not-a-uuid<script>"
    uuid.UUID(r.headers["X-Request-ID"])


def test_handler_sees_same_id_as_header(client):
    r = client.get(URL)
    assert r.json()["request_id"] == r.headers["X-Request-ID"]


def test_id_not_leaked_between_requests(client):
    rid = str(uuid.uuid4())
    client.get(URL, headers={"X-Request-ID": rid})
    assert client.get(URL).json()["request_id"] != rid


def test_single_id_header_in_response(client):
    assert len(client.get("/health").headers.get_list("x-request-id")) == 1
