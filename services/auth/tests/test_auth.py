import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base, get_db
from app.main import app

SQLALCHEMY_TEST_URL = "sqlite:///./test_veritrace_auth.db"
engine = create_engine(SQLALCHEMY_TEST_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_and_teardown_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def test_vf9_and_vf10_registration_and_privacy_consent():
    # VF-10: Reject when privacy notice is not accepted
    res_no_consent = client.post(
        "/auth/register",
        json={
            "name": "Fatima Shahzad",
            "email": "fatima@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": False,
        },
    )
    assert res_no_consent.status_code == 422

    # VF-9 & VF-10: Valid registration records consent_timestamp and hashes password
    res_ok = client.post(
        "/auth/register",
        json={
            "name": "Fatima Shahzad",
            "email": "fatima@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": True,
        },
    )
    assert res_ok.status_code == 201
    data = res_ok.json()
    assert data["email"] == "fatima@veritrace.io"
    assert data["role"] == "citizen"
    assert data["consent_timestamp"] is not None
    assert "password" not in data

    # VF-9: Duplicate email rejected with clear message
    res_dup = client.post(
        "/auth/register",
        json={
            "name": "Fatima Duplicate",
            "email": "fatima@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": True,
        },
    )
    assert res_dup.status_code == 409
    assert "already exists" in res_dup.json()["detail"]


def test_vf11_jwt_login_and_non_revealing_error():
    client.post(
        "/auth/register",
        json={
            "name": "Analyst User",
            "email": "analyst@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": True,
            "role": "osint_analyst",
        },
    )

    # VF-11: Non-revealing error on wrong password or unknown email
    bad_pw = client.post(
        "/auth/login",
        json={"email": "analyst@veritrace.io", "password": "WrongPassword1!"},
    )
    bad_email = client.post(
        "/auth/login",
        json={"email": "unknown@veritrace.io", "password": "StrongPassword1!"},
    )
    assert bad_pw.status_code == 401
    assert bad_email.status_code == 401
    assert bad_pw.json()["detail"] == bad_email.json()["detail"] == "Invalid email or password."

    # VF-11: Valid login returns JWT token
    login_ok = client.post(
        "/auth/login",
        json={"email": "analyst@veritrace.io", "password": "StrongPassword1!"},
    )
    assert login_ok.status_code == 200
    assert "access_token" in login_ok.json()


def test_vf12_rbac_enforcement_403():
    # Register standard citizen
    client.post(
        "/auth/register",
        json={
            "name": "Citizen User",
            "email": "citizen@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": True,
            "role": "citizen",
        },
    )
    citizen_token = client.post(
        "/auth/login",
        json={"email": "citizen@veritrace.io", "password": "StrongPassword1!"},
    ).json()["access_token"]

    # VF-12: Citizen blocked with HTTP 403 from professional forensic workspace
    forbidden_res = client.get(
        "/forensics/pro-workspace",
        headers={"Authorization": f"Bearer {citizen_token}"},
    )
    assert forbidden_res.status_code == 403

    # Register Journalist and verify access
    client.post(
        "/auth/register",
        json={
            "name": "Journalist User",
            "email": "journalist@veritrace.io",
            "password": "StrongPassword1!",
            "privacy_accepted": True,
            "role": "journalist",
        },
    )
    journalist_token = client.post(
        "/auth/login",
        json={"email": "journalist@veritrace.io", "password": "StrongPassword1!"},
    ).json()["access_token"]

    allowed_res = client.get(
        "/forensics/pro-workspace",
        headers={"Authorization": f"Bearer {journalist_token}"},
    )
    assert allowed_res.status_code == 200
    assert allowed_res.json()["role"] == "journalist"

    