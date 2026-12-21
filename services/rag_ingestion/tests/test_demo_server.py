from fastapi.testclient import TestClient

from app.demo_server import app


def test_demo_server_end_to_end_pipeline_and_search() -> None:
    client = TestClient(app)

    # Clean start
    reset = client.post("/api/reset")
    assert reset.status_code == 200

    # HTML dashboard loads cleanly
    page = client.get("/")
    assert page.status_code == 200
    assert "RAG Vector Ingestion Studio" in page.text

    # Run full KB-01 -> KB-06 pipeline on built-in sample feed
    ingest = client.post(
        "/api/pipeline/ingest",
        json={
            "source_type": "sample",
            "max_tokens": 25,
            "overlap_tokens": 10,
            "encoder_mode": "offline_demo",
        },
    )
    assert ingest.status_code == 200
    data = ingest.json()

    assert data["kb01"]["new_items_count"] == 5
    assert len(data["kb02"]) == 5
    assert data["kb03"]["unique_count"] == 3
    assert data["kb03"]["duplicate_count"] == 2
    assert len(data["kb04"]) >= 4
    assert data["kb05"]["vector_shape"][1] == 384
    assert data["kb05"]["dtype"] == "float32"
    assert data["kb06"]["is_synced"] is True
    assert data["kb06"]["total_vectors"] == data["kb06"]["total_metadata"] == len(data["kb04"])

    # Search resolves vector IDs to relevant source article metadata
    search = client.post(
        "/api/search",
        json={"query": "bridge structural inspection cables", "top_k": 3, "encoder_mode": "offline_demo"},
    )
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert len(hits) >= 1
    assert "Bridge" in hits[0]["metadata"]["headline"]

    # Re-running same feed deduplicates all 5 items cleanly
    second_run = client.post(
        "/api/pipeline/ingest",
        json={"source_type": "sample", "max_tokens": 25, "overlap_tokens": 10, "encoder_mode": "offline_demo"},
    )
    assert second_run.status_code == 200
    second_data = second_run.json()
    assert second_data["kb03"]["unique_count"] == 0
    assert second_data["kb03"]["duplicate_count"] == 5
    assert second_data["kb06"]["inserted_count"] == 0
    assert second_data["kb06"]["is_synced"] is True
