"""Launch the actual API process against the migrated test DB and send real HTTP."""

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from yrc.core.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18000)
    parser.add_argument("--log-path", type=Path)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise RuntimeError("Use an unprivileged local probe port")
    if get_settings().environment != "test" or os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
        raise RuntimeError("HTTP smoke checks require explicit test configuration")
    root = Path(__file__).resolve().parents[1]
    artifacts = root / "ci-artifacts"
    if args.log_path is None:
        artifacts.mkdir(exist_ok=True)
        log_path = artifacts / "api-startup.log"
        log_file = log_path.open("w")
    else:
        log_path = args.log_path
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        log_file = os.fdopen(fd, "w")
    with log_file as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "yrc.main:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(args.port),
            ],
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=2
            ) as client:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("API exited before startup; see api-startup.log")
                    try:
                        if client.get("/health/live").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Actual API startup timed out")
                for path, expected_status, expected_body in (
                    ("/health/live", 200, {"status": "ok"}),
                    ("/health/ready", 200, {"status": "ready"}),
                    ("/api/v1/auth/me", 401, None),
                ):
                    response = client.get(path)
                    if response.status_code != expected_status:
                        raise RuntimeError(
                            f"{path}: expected {expected_status}, received {response.status_code}"
                        )
                    if expected_body is not None and response.json() != expected_body:
                        raise RuntimeError(f"{path}: unexpected response body")
                    print(f"GET {path}: {response.status_code}", flush=True)
            print("Actual Uvicorn startup and HTTP checks succeeded", flush=True)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise RuntimeError("API did not shut down gracefully") from None
        # Some Uvicorn versions re-raise SIGTERM after completing graceful shutdown.
        if process.returncode not in (0, -signal.SIGTERM):
            raise RuntimeError(f"API exited with status {process.returncode}")


if __name__ == "__main__":
    main()
