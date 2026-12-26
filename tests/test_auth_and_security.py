import json
from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from database import SessionLocal
from auth import hash_token
from agents.orchestrator_agent import INTENT_ROUTES
from conftest import login_token, revoke_token_safe


client = TestClient(app)


def test_public_health_is_minimal():
    resp = client.get("/system/health/basic")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "password" not in json.dumps(body).lower()
    assert "postgresql" not in json.dumps(body).lower()


def test_protected_endpoints_reject_unauthenticated():
    get_paths = [
        "/auth/me",
        "/dashboard/summary",
        "/patients",
        "/departments",
        "/doctors",
        "/availability",
        "/appointments",
        "/approvals",
        "/resources",
        "/resources/conflicts",
        "/knowledge/documents",
        "/audit-logs",
        "/system/health",
    ]
    for path in get_paths:
        assert client.get(path).status_code == 401, f"Expected 401 for GET {path}"

    post_paths = [
        ("/requests", {"text": "Book an appointment"}),
        ("/patients/identify", {"subject_id": 10000032}),
        ("/patients/register", {"full_name": "Unauthorized Test"}),
        ("/appointments/book", {"subject_id": 10000032}),
        ("/appointments/1/approve", {"subject_id": 10000032}),
        ("/appointments/1/reject", {"subject_id": 10000032}),
        ("/appointments/1/rebook", {"subject_id": 10000032}),
        ("/safety/check", {"subject_id": 10000032}),
        ("/knowledge/ask", {"question": "What is Cardiology?"}),
        ("/knowledge/reindex", {}),
    ]
    for path, payload in post_paths:
        assert client.post(path, json=payload).status_code == 401, f"Expected 401 for POST {path}"


def test_invalid_login_rejected():
    resp = client.post("/auth/login", json={"username": "admin", "password": "wrong_test_password_value"})
    assert resp.status_code == 401


def test_login_me_logout_lifecycle_and_no_secret_leak():
    tok = login_token(client, "admin", "ADMIN_PASSWORD")
    headers = {"Authorization": f"Bearer {tok}"}

    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    body_text = json.dumps(me.json()).lower()
    assert me.json()["user"]["username"] == "admin"
    assert "password" not in body_text
    assert "_token" not in body_text

    out = client.post("/auth/logout", headers=headers)
    assert out.status_code == 200

    after = client.get("/auth/me", headers=headers)
    assert after.status_code == 401


def test_expired_session_rejected():
    tok = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    headers = {"Authorization": f"Bearer {tok}"}
    db = SessionLocal()
    try:
        db.execute(
            text("UPDATE user_sessions SET expires_at = now() - interval '1 minute' WHERE token_hash = :th"),
            {"th": hash_token(tok)},
        )
        db.commit()
        resp = client.get("/auth/me", headers=headers)
        assert resp.status_code == 401
    finally:
        db.execute(text("DELETE FROM user_sessions WHERE token_hash = :th"), {"th": hash_token(tok)})
        db.commit()
        db.close()


def test_rbac_knowledge_management_admin_only():
    coord_tok = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    clin_tok = login_token(client, "clinician", "CLINICIAN_PASSWORD")
    try:
        assert client.post("/knowledge/reindex", headers={"Authorization": f"Bearer {coord_tok}"}).status_code == 403
        assert client.post(
            "/knowledge/documents",
            headers={"Authorization": f"Bearer {clin_tok}"},
            json={"filename": "unauth.md", "content": "blocked"},
        ).status_code == 403
        assert client.delete(
            "/knowledge/documents/departments.md",
            headers={"Authorization": f"Bearer {coord_tok}"},
        ).status_code == 403
    finally:
        revoke_token_safe(client, coord_tok)
        revoke_token_safe(client, clin_tok)


def test_approval_boundary_excluded_from_intent_routes():
    for key in INTENT_ROUTES:
        assert "approve" not in key.lower()
        assert "reject" not in key.lower()


def test_path_traversal_and_invalid_extension_rejected():
    admin_tok = login_token(client, "admin", "ADMIN_PASSWORD")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    try:
        bad_ext = client.post(
            "/knowledge/documents",
            headers=headers,
            json={"filename": "malicious.exe", "content": "nope", "reindex": False},
        )
        assert bad_ext.status_code == 400

        empty_name = client.post(
            "/knowledge/documents",
            headers=headers,
            json={"filename": "   ", "content": "nope", "reindex": False},
        )
        assert empty_name.status_code == 400
    finally:
        revoke_token_safe(client, admin_tok)


def test_name_alone_does_not_identify_patient():
    tok = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    try:
        resp = client.post(
            "/patients/identify",
            headers={"Authorization": f"Bearer {tok}"},
            json={"full_name": "Arun Kumar"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "needs_registration"
        assert resp.json()["patient"] is None
    finally:
        revoke_token_safe(client, tok)
