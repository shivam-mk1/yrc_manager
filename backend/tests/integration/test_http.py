"""Real HTTP over a local Unix socket; no mocked transport or database.

Uses the same isolated, migrated PostgreSQL schema as other integration tests.
Unix sockets avoid requiring a public listener or Docker privileges.
"""
import threading
import time

import pytest

pytestmark = pytest.mark.integration


def test_actual_uvicorn_http_startup_authentication_and_readiness(api, tmp_path):
    import httpx
    import uvicorn

    # /tmp keeps paths below the Unix socket length limit on long workspace paths.
    socket_path = tmp_path / "api.sock"
    server = uvicorn.Server(uvicorn.Config(
        api["app"], uds=str(socket_path), log_level="info", access_log=False,
    ))
    worker = threading.Thread(target=server.run, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, "Actual Uvicorn startup did not complete"
        with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket_path)),
                          base_url="http://localhost", timeout=5) as client:
            assert client.get("/health/live").status_code == 200
            assert client.get("/health/ready").status_code == 200
            assert client.get("/api/v1/auth/me").status_code == 401
            signed_in = client.post("/api/v1/auth/login", json={
                "email": api["accounts"]["Volunteer"]["email"],
                "password": "test-only-passphrase",
            })
            assert signed_in.status_code == 200
            headers = {"Authorization": "Bearer " + signed_in.json()["access_token"]}
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
            assert client.get("/api/v1/users", headers=headers).status_code == 403
            assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    finally:
        server.should_exit = True
        worker.join(timeout=10)
        assert not worker.is_alive(), "Uvicorn did not shut down cleanly"
