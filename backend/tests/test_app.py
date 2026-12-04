import sys
import os
from unittest.mock import MagicMock

import pytest

# Ensure Python can find the backend module
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import run
import server

app = run.app


def test_root_endpoint_reports_api_status():
    response = app.test_client().get("/")

    assert response.status_code == 200
    assert response.get_json() == {
        "status": "success",
        "message": "Lechon De Jay API is running.",
    }


# Checks the health endpoint. Expected: HTTP 200 with {"status": "ok"}.
def test_health_endpoint():
    client = app.test_client()
    response = client.get('/health')
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_vercel_entrypoint_exports_existing_flask_app():
    assert server.app is app


def test_database_port_is_an_integer():
    from config import Config

    assert isinstance(Config.DB_PORT, int)


def test_session_lifetime_is_five_minutes_and_refreshes_on_request():
    from datetime import timedelta

    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(
        minutes=run.SESSION_LIFETIME_MINUTES
    )
    assert run.SESSION_LIFETIME_MINUTES == 5
    assert app.config["SESSION_REFRESH_EACH_REQUEST"] is True


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5500",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ],
)
def test_local_frontend_origins_can_use_session_api(origin):
    response = app.test_client().get("/health", headers={"Origin": origin})

    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Access-Control-Allow-Credentials"] == "true"


# Ensures cross-origin JSON POST preflights include a browser cache duration.
def test_json_post_preflight_is_cached():
    origin = "http://localhost:5500"
    response = app.test_client().options(
        "/transactions/checkout",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Access-Control-Max-Age"] == "600"


# Checks unauthenticated status and role restrictions for auth endpoints.
def test_auth_endpoints_report_unauthenticated_and_reject_disallowed_users(monkeypatch):
    from app.services import auth_service

    client = app.test_client()
    me_response = client.get("/auth/me")
    assert me_response.status_code == 200
    assert me_response.get_json() == {
        "success": False,
        "message": "Login required",
        "authenticated": False,
    }
    assert client.post("/auth/logout").status_code == 401

    monkeypatch.setattr(
        auth_service,
        "_get_account",
        lambda user_id: {
            "user_id": user_id,
            "full_name": "Test User",
            "username": "test",
            "role": "Manager",
            "account_status": "Active",
        },
    )
    with client.session_transaction() as session:
        session["user_id"] = 1

    assert client.get("/auth/me").status_code == 403
    assert client.post("/auth/logout").status_code == 403


# Checks allowed roles. Expected: Cashier/Admin can view /me and logout clears the session.
@pytest.mark.parametrize("role", ["Cashier", "Admin"])
def test_cashier_and_admin_can_access_auth_endpoints(monkeypatch, role):
    from app.services import auth_service

    monkeypatch.setattr(
        auth_service,
        "_get_account",
        lambda user_id: {
            "user_id": user_id,
            "full_name": "Test User",
            "username": "test",
            "role": role,
            "account_status": "Active",
        },
    )
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = 1

    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.get_json()["role"] == role
    assert response.get_json()["account_status"] == "Active"
    assert list(response.get_json()) == [
        "success",
        "message",
        "full_name",
        "role",
        "user_id",
        "username",
        "account_status",
        "authenticated",
    ]

    response = client.post("/auth/logout")
    assert response.status_code == 200
    assert list(response.get_json()) == ["success", "message"]
    with client.session_transaction() as session:
        assert "user_id" not in session


# Checks public login. Expected: HTTP 200, a session is created, and no password hash is returned.
def test_login_is_public_and_creates_session(monkeypatch):
    from app.routes import auth

    monkeypatch.setattr(
        auth,
        "authenticate",
        lambda username, password: {
            "user_id": 1,
            "username": username,
            "full_name": "Test User",
            "role": "Cashier",
            "account_status": "Active",
            "password_hash": "not-returned",
        },
    )
    client = app.test_client()

    response = client.post(
        "/auth/login",
        json={"username": "test", "password": "password"},
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == "Login successful"
    assert list(response.get_json()) == [
        "success",
        "message",
        "full_name",
        "role",
        "user_id",
        "username",
        "account_status",
    ]
    assert "password_hash" not in response.get_json()
    with client.session_transaction() as session:
        assert session["user_id"] == 1
        assert session["role"] == "Cashier"
        assert session.permanent is True


# Checks database probe failures. Expected: HTTP 503 with a generic message, not internal error details.
def test_database_test_hides_error_details(monkeypatch):
    def fail_probe(sql):
        raise RuntimeError("private database details")

    monkeypatch.setattr(run, "fetch_one", fail_probe)
    response = app.test_client().get("/database-test")

    assert response.status_code == 503
    assert response.get_json() == {
        "status": "error",
        "message": "Database unavailable.",
    }


# Checks transaction/error handling. Expected: commit or rollback correctly; unknown trigger text is replaced with a safe 400.
def test_db_transaction_commits_or_rolls_back_safely(monkeypatch):
    from app.services import database_service

    success_cursor = MagicMock()
    success_connection = MagicMock()
    success_connection.cursor.return_value = success_cursor
    error_cursor = MagicMock()
    error_connection = MagicMock()
    error_connection.cursor.return_value = error_cursor
    connections = iter((success_connection, error_connection))
    monkeypatch.setattr(database_service, "get_connection", lambda: next(connections))

    with database_service.db_transaction() as transaction_cursor:
        assert transaction_cursor is success_cursor

    success_connection.commit.assert_called_once()
    success_connection.rollback.assert_not_called()
    success_cursor.close.assert_called_once()
    success_connection.close.assert_called_once()

    with pytest.raises(database_service.DatabaseError) as error:
        with database_service.db_transaction():
            raise database_service.mysql.connector.Error(
                msg="duplicate key details",
                errno=1062,
            )

    assert error.value.status == 409
    assert error.value.message == "That value already exists."
    error_connection.rollback.assert_called_once()
    error_connection.commit.assert_not_called()
    error_cursor.close.assert_called_once()
    error_connection.close.assert_called_once()

    username_conflict = database_service.translate_error(
        database_service.mysql.connector.Error(
            msg="Duplicate entry 'test_003' for key 'users.username'",
            errno=1062,
        )
    )
    assert username_conflict.status == 409
    assert username_conflict.message == (
        "Username already exists. Please choose a different username."
    )

    approved_signal = database_service.translate_error(
        database_service.mysql.connector.Error(
            msg="Not enough stock for this movement.",
            errno=1644,
        )
    )
    assert approved_signal.message == "Not enough stock for this movement."

    unknown_signal = database_service.translate_error(
        database_service.mysql.connector.Error(
            msg="private database details",
            errno=1644,
        )
    )
    assert unknown_signal.status == 400
    assert unknown_signal.message == "The operation was rejected by a business rule."


# Ensures queries reuse the lazily initialized connection pool.
def test_get_connection_reuses_pool(monkeypatch):
    from app.services import database_service

    pool = MagicMock()
    pool_factory = MagicMock(return_value=pool)
    monkeypatch.setattr(database_service, "_connection_pool", None)
    monkeypatch.setattr(database_service, "MySQLConnectionPool", pool_factory)

    first = database_service.get_connection()
    second = database_service.get_connection()

    assert first is pool.get_connection.return_value
    assert second is first
    pool_factory.assert_called_once()
    assert pool_factory.call_args.kwargs["pool_size"] == 2