"""Actual HTTP acceptance with real PostgreSQL;only external Cloudinary is injected.

Run from backend/:python tests/http_public_media_check.py with authorized test env.
Uses the existing disposable-schema fixture and never adds a production mock endpoint.
"""

import importlib.util
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn


def main():
    integration = Path(__file__).parent / "integration"
    sys.path.insert(0, str(integration))
    from donation_support import identity, image_bytes
    from public_media_support import MemoryCloudinary
    from test_public_media_operations import pdf

    from yrc.modules.public_media.provider import get_public_media

    spec = importlib.util.spec_from_file_location("public_pg_fixture", integration / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    patch = pytest.MonkeyPatch()
    with tempfile.TemporaryDirectory(prefix="yrc-public-http-") as temporary:
        fixture = module.api.__wrapped__(patch, Path(temporary))
        api = next(fixture)
        provider = MemoryCloudinary()
        api["app"].dependency_overrides[get_public_media] = lambda: provider
        server = uvicorn.Server(
            uvicorn.Config(
                api["app"],
                uds=str(Path(temporary) / "api.sock"),
                access_log=False,
                log_level="warning",
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        def check(response, status, label):
            if response.status_code != status:
                raise RuntimeError(f"{label}:expected{status},received{response.status_code}")
            print(f"{label}:{status}", flush=True)
            return response

        try:
            deadline = time.monotonic() + 15
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            if not server.started:
                raise RuntimeError("Actual Uvicorn did not start")
            with httpx.Client(
                transport=httpx.HTTPTransport(uds=str(Path(temporary) / "api.sock")),
                base_url="http://localhost",
                timeout=30,
            ) as client:
                check(client.get("/health/live"), 200, "GET /health/live")
                check(client.get("/health/ready"), 200, "GET /health/ready")
                check(client.get("/api/v1/auth/me"), 401, "GET unauthenticated /auth/me")
                login = check(
                    client.post(
                        "/api/v1/auth/login",
                        json={
                            "email": api["accounts"]["Volunteer"]["email"],
                            "password": "test-only-passphrase",
                        },
                    ),
                    200,
                    "POST volunteer login",
                ).json()
                headers = {"Authorization": "Bearer " + login["access_token"]}
                document = check(
                    client.post(
                        "/api/v1/files/requisition-documents?filename=synthetic.pdf",
                        headers={**headers, "Content-Type": "application/pdf"},
                        content=pdf(),
                    ),
                    201,
                    "POST public PDF document",
                ).json()
                assert document["page_count"] == 2 and len(provider.objects) == 2
                request = check(
                    client.post(
                        "/api/v1/requests",
                        headers=headers,
                        json={
                            "requisition_document_id": document["document_id"],
                            "ocr_extraction_id": document["ocr_extraction_id"],
                            "domain_id": api["domain_id"],
                            "patient_name": "Synthetic patient",
                            "required_blood_group": "B+",
                            "component_type": "RDP",
                            "units_required": "2",
                            "hospital_name": "Synthetic hospital",
                        },
                    ),
                    201,
                    "POST reviewed blood request",
                ).json()
                detail = check(
                    client.get("/api/v1/requests/" + request["id"], headers=headers),
                    200,
                    "GET request document pages",
                ).json()
                assert len(detail["requisition_document"]["pages"]) == 2
                page = check(
                    client.get(
                        "/api/v1/files/" + document["pages"][1]["asset_id"] + "/content",
                        headers=headers,
                    ),
                    200,
                    "GET verified second PNG page",
                )
                assert page.content.startswith(b"\x89PNG\r\n\x1a\n")
                login = check(
                    client.post(
                        "/api/v1/auth/login",
                        json={
                            "email": api["accounts"]["Domain Lead"]["email"],
                            "password": "test-only-passphrase",
                        },
                    ),
                    200,
                    "POST Domain Lead login",
                ).json()
                lead = {"Authorization": "Bearer " + login["access_token"]}
                donor = check(
                    client.post(
                        "/api/v1/donors",
                        headers=lead,
                        json={**identity(), "domain_id": api["domain_id"]},
                    ),
                    201,
                    "POST synthetic donor",
                ).json()
                source = image_bytes("JPEG")
                image = check(
                    client.post(
                        "/api/v1/donors/" + donor["id"] + "/image",
                        params={"filename": "synthetic.jpg", "version": 1},
                        headers={**lead, "Content-Type": "image/jpeg"},
                        content=source,
                    ),
                    201,
                    "POST original donor JPEG",
                ).json()
                detail = check(
                    client.get("/api/v1/donors/" + donor["id"], headers=lead),
                    200,
                    "GET donor image URL",
                ).json()
                assert detail["image_url"] == image["image_url"] and image["image_url"].endswith(
                    ".jpg"
                )
                assert source in provider.objects.values()
            print(
                "Actual public-media HTTP workflows passed;external Cloudinary is test-only.",
                flush=True,
            )
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            fixture.close()
            patch.undo()
            if thread.is_alive():
                raise RuntimeError("Uvicorn shutdown failed")


if __name__ == "__main__":
    main()
