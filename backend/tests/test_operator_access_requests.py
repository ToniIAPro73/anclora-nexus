import hashlib
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app


client = TestClient(app)


def test_operator_routes_fail_closed_when_unconfigured(monkeypatch):
    monkeypatch.setattr(settings, "OPERATOR_ACCESS_TOKEN_SHA256", None)
    res = client.get("/api/access-requests/operator/access-requests")
    assert res.status_code == 404


def test_operator_routes_reject_invalid_token(monkeypatch):
    monkeypatch.setattr(
        settings,
        "OPERATOR_ACCESS_TOKEN_SHA256",
        hashlib.sha256(b"expected-secret").hexdigest(),
    )
    res = client.get(
        "/api/access-requests/operator/access-requests",
        headers={"Authorization": "Bearer wrong-secret"},
    )
    assert res.status_code == 401


def test_operator_list_approve_reject_and_notifications(monkeypatch):
    secret = "nexus-operator-test-token"
    monkeypatch.setattr(
        settings,
        "OPERATOR_ACCESS_TOKEN_SHA256",
        hashlib.sha256(secret.encode("utf-8")).hexdigest(),
    )
    headers = {"Authorization": f"Bearer {secret}"}

    sample_rows = [
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "email": "qa.datalab@anclora.local",
            "full_name": "QA DataLab",
            "company_name": "Anclora QA",
            "product": "data_lab",
            "request_type": "access_request",
            "status": "pending",
            "notes": "Need Data Lab access",
            "created_at": "2026-12-17T12:00:00Z",
        },
        {
            "id": "22222222-2222-2222-2222-222222222222",
            "email": "qa.synergi@anclora.local",
            "full_name": "QA Partner",
            "company_name": "Partner Co",
            "product": "synergi",
            "request_type": "partner_admission",
            "status": "pending",
            "use_case": "Partner portal",
            "created_at": "2026-12-17T12:05:00Z",
        },
    ]

    with patch(
        "backend.api.routes.access_requests.access_request_service.list_requests",
        new=AsyncMock(return_value=sample_rows),
    ):
        res = client.get("/api/access-requests/operator/access-requests", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 2
        assert data[0]["category"] == "access"
        assert data[1]["category"] == "collaboration"

    with patch(
        "backend.api.routes.access_requests.access_request_service.get_request",
        new=AsyncMock(return_value=sample_rows[0]),
    ), patch(
        "backend.api.routes.access_requests.access_request_service.approve_request",
        new=AsyncMock(return_value={**sample_rows[0], "status": "approved", "provisioning_status": "invite_ready"}),
    ) as mock_approve:
        res = client.post(
            f"/api/access-requests/operator/access-requests/{sample_rows[0]['id']}/approve",
            headers=headers,
        )
        assert res.status_code == 200
        assert res.json()["status"] == "approved"
        assert mock_approve.await_count == 1

    with patch(
        "backend.api.routes.access_requests.access_request_service.list_operator_notifications",
        new=AsyncMock(return_value={"unreadCount": 1, "notifications": [{"id": sample_rows[0]["id"], "sourceProduct": "nexus"}]}),
    ):
        res = client.get("/api/access-requests/operator/notifications", headers=headers)
        assert res.status_code == 200
        assert res.json()["unreadCount"] == 1
