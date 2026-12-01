"""Public images only;SDK credentials never escape the server-side adapter."""

import io
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.request import HTTPRedirectHandler, Request, build_opener

from yrc.core.config import get_settings
from yrc.core.errors import ServiceError

PUBLIC_ID = re.compile(r"yrc/(donor-images|requisition-pages)/[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class Uploaded:
    public_id: str
    secure_url: str


class PublicMedia(Protocol):
    def upload(self, data: bytes, public_id: str, mime: str = "image/png") -> Uploaded: ...
    def read(self, public_id: str, secure_url: str, maximum: int) -> bytes: ...
    def delete(self, public_id: str) -> None: ...


def valid_id(value):
    if not PUBLIC_ID.fullmatch(value):
        raise ValueError("Invalid public image identifier")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Public media redirects are not supported")


class CloudinaryMedia:
    def __init__(self, settings):
        self.cloud = settings.cloudinary_cloud_name
        self.folder_mode = settings.cloudinary_folder_mode
        self._options = {
            "cloud_name": self.cloud,
            "api_key": settings.cloudinary_api_key.get_secret_value(),
            "api_secret": settings.cloudinary_api_secret.get_secret_value(),
        }
        if not self.cloud or not self._options["api_key"] or not self._options["api_secret"]:
            raise ValueError("Cloudinary credentials required")

    def validate_url(self, public_id, url):
        valid_id(public_id)
        pattern = (
            r"https://res\.cloudinary\.com/"
            + re.escape(self.cloud)
            + r"/image/upload/v[0-9]+/"
            + re.escape(public_id)
            + r"\.(png|jpg|jpeg)\Z"
        )
        if not isinstance(url, str) or not re.fullmatch(pattern, url):
            raise ValueError("Invalid Cloudinary HTTPS image URL")

    def upload(self, data, public_id, mime="image/png"):
        import cloudinary.uploader

        valid_id(public_id)
        if mime not in {"image/png", "image/jpeg"}:
            raise ValueError("Public images must be PNG or JPEG")
        expected_formats = {"png"} if mime == "image/png" else {"jpg", "jpeg"}
        folder_options = (
            {
                "asset_folder": public_id.rsplit("/", 1)[0],
                "use_asset_folder_as_public_id_prefix": False,
            }
            if self.folder_mode == "dynamic"
            else {}
        )
        result = cloudinary.uploader.upload(
            io.BytesIO(data),
            public_id=public_id,
            resource_type="image",
            type="upload",
            overwrite=False,
            unique_filename=False,
            use_filename=False,
            timeout=15,
            **folder_options,
            **self._options,
        )
        if (
            result.get("public_id") != public_id
            or result.get("resource_type") != "image"
            or result.get("format") not in expected_formats
        ):
            raise ValueError("Unexpected Cloudinary image response")
        self.validate_url(public_id, result.get("secure_url"))
        return Uploaded(public_id, result["secure_url"])

    def read(self, public_id, secure_url, maximum):
        self.validate_url(public_id, secure_url)
        with build_opener(NoRedirect()).open(Request(secure_url), timeout=15) as response:
            data = response.read(maximum + 1)
        if len(data) > maximum:
            raise ValueError("Public image exceeds limit")
        return data

    def delete(self, public_id):
        import cloudinary.uploader

        valid_id(public_id)
        result = cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            type="upload",
            invalidate=True,
            timeout=15,
            **self._options,
        )
        if result.get("result") not in {"ok", "not found"}:
            raise RuntimeError("Cloudinary deletion not confirmed")


def get_public_media() -> PublicMedia | None:
    settings = get_settings()
    if settings.public_media_backend == "disabled":
        return None
    try:
        return CloudinaryMedia(settings)
    except Exception as exc:
        raise ServiceError(503, "Public media provider unavailable") from exc
