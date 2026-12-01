import io

import fitz
import pytest
from PIL import Image
from pydantic import ValidationError

from yrc.core.config import Settings
from yrc.core.errors import ServiceError
from yrc.modules.public_media.provider import CloudinaryMedia
from yrc.modules.public_media.rendering import pages, validated_image


def configuration(**changes):
    return Settings(
        database_url="postgresql+psycopg://u@localhost/test",
        public_media_backend="cloudinary",
        CLOUDINARY_CLOUD_NAME="synthetic",
        CLOUDINARY_API_KEY="test-api-key",
        CLOUDINARY_API_SECRET="test-api-secret",
        **changes,
    )


def pdf(count=2, rotate=False):
    with fitz.open() as doc:
        for index in range(count):
            page = doc.new_page(width=180, height=250)
            page.insert_text((10, 30), f"Synthetic page {index + 1}")
            if rotate and index == 0:
                page.set_rotation(90)
        return doc.tobytes()


@pytest.mark.parametrize("folder_mode", ["dynamic", "fixed"])
def test_official_sdk_upload_arguments_and_https_response(monkeypatch, folder_mode):
    import cloudinary.uploader

    provider = CloudinaryMedia(configuration(cloudinary_folder_mode=folder_mode))
    public_id = "yrc/requisition-pages/" + "a" * 64
    captured = {}

    def upload(data, **kwargs):
        captured.update(kwargs)
        assert data.read() == b"synthetic-image"
        return {
            "public_id": public_id,
            "resource_type": "image",
            "format": "png",
            "secure_url": f"https://res.cloudinary.com/synthetic/image/upload/v1/{public_id}.png",
        }

    monkeypatch.setattr(cloudinary.uploader, "upload", upload)
    value = provider.upload(b"synthetic-image", public_id)
    assert value.public_id == public_id and value.secure_url.startswith("https://")
    assert captured["resource_type"] == "image" and captured["type"] == "upload"
    assert not captured["overwrite"] and not captured["use_filename"]
    assert captured["api_secret"] == "test-api-secret"
    if folder_mode == "dynamic":
        assert captured["asset_folder"] == "yrc/requisition-pages"
        assert captured["use_asset_folder_as_public_id_prefix"] is False
    else:
        assert "asset_folder" not in captured
    assert "test-api-secret" not in repr(configuration())


@pytest.mark.parametrize("result", ["ok", "not found", "error"])
def test_provider_deletion_requires_confirmation(monkeypatch, result):
    import cloudinary.uploader

    captured = {}

    def destroy(public_id, **kwargs):
        captured.update(kwargs)
        return {"result": result}

    monkeypatch.setattr(cloudinary.uploader, "destroy", destroy)
    provider = CloudinaryMedia(configuration())
    if result == "error":
        with pytest.raises(RuntimeError):
            provider.delete("yrc/donor-images/" + "a" * 64)
    else:
        provider.delete("yrc/donor-images/" + "a" * 64)
    assert captured["invalidate"] and captured["resource_type"] == "image"


@pytest.mark.parametrize(
    "url",
    [
        "http://res.cloudinary.com/synthetic/image/upload/v1/yrc/donor-images/" + "a" * 64 + ".png",
        "https://other.invalid/a.png",
        "https://res.cloudinary.com/other/image/upload/v1/x.png",
        "https://res.cloudinary.com/synthetic/image/upload/v1/yrc/donor-images/"
        + "a" * 64
        + ".png?secret=x",
    ],
)
def test_cloudinary_url_validation_rejects_unsafe_or_other_cloud_delivery(url):
    with pytest.raises(ValueError):
        CloudinaryMedia(configuration()).validate_url("yrc/donor-images/" + "a" * 64, url)


def test_enabled_provider_requires_complete_credentials():
    with pytest.raises(ValidationError, match="credentials are incomplete"):
        Settings(
            database_url="postgresql+psycopg://u@localhost/test",
            public_media_backend="cloudinary",
            CLOUDINARY_CLOUD_NAME="",
            CLOUDINARY_API_KEY="",
            CLOUDINARY_API_SECRET="",
        )


def test_multi_page_pdf_is_rendered_at_200dpi_in_order_with_rotation():
    rendered = list(
        pages(pdf(rotate=True), "slip.pdf", "application/pdf", 10 * 1024 * 1024, 50 * 1024 * 1024)
    )
    assert len(rendered) == 2 and all(data.startswith(b"\x89PNG\r\n\x1a\n") for data in rendered)
    with (
        Image.open(io.BytesIO(rendered[0])) as first,
        Image.open(io.BytesIO(rendered[1])) as second,
    ):
        assert first.size == (695, 500) and second.size == (500, 695)
        assert first.mode == second.mode == "RGB"
        assert first.getpixel((0, 0)) == (255, 255, 255)
    assert rendered[0] != rendered[1]


def test_rendering_preserves_full_page_instead_of_silently_cropping_edges():
    with fitz.open() as doc:
        page = doc.new_page(width=180, height=250)
        page.set_cropbox(fitz.Rect(20, 20, 160, 230))
        data = doc.tobytes()
    image = next(pages(data, "slip.pdf", "application/pdf", 10 * 1024 * 1024, 50 * 1024 * 1024))
    with Image.open(io.BytesIO(image)) as page:
        assert page.size == (500, 695)


@pytest.mark.parametrize("case", ["empty", "page_limit", "encrypted", "pixel_limit", "total_bytes"])
def test_rendering_limits_fail_explicitly(case):
    data = pdf(11 if case == "page_limit" else 1)
    if case == "empty":
        data = b""
    if case == "encrypted":
        with fitz.open(stream=data, filetype="pdf") as doc:
            data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="test", user_pw="test")
    if case == "pixel_limit":
        with fitz.open() as doc:
            doc.new_page(width=10000, height=10000)
            data = doc.tobytes()
    with pytest.raises(ServiceError):
        list(
            pages(
                data,
                "slip.pdf",
                "application/pdf",
                10 * 1024 * 1024,
                10 if case == "total_bytes" else 50 * 1024 * 1024,
            )
        )


def test_direct_images_keep_original_bytes_and_metadata():
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("private", "synthetic contact")
    output = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(output, "PNG", pnginfo=info)
    result = validated_image(output.getvalue(), "slip.png", "image/png", 10000)
    with Image.open(io.BytesIO(result)) as image:
        assert image.info["private"] == "synthetic contact" and image.size == (4, 4)
    assert result == output.getvalue()


def test_transparent_direct_image_bytes_are_preserved():
    source = io.BytesIO()
    Image.new("RGBA", (4, 4), (100, 10, 30, 0)).save(source, "PNG")
    rendered = validated_image(source.getvalue(), "page.png", "image/png", 10000)
    with Image.open(io.BytesIO(rendered)) as picture:
        assert picture.mode == "RGBA" and picture.getpixel((0, 0)) == (100, 10, 30, 0)
    assert rendered == source.getvalue()


def test_cloudinary_sdk_failure_is_not_translated_to_success(monkeypatch):
    import cloudinary.uploader

    def failure(*args, **kwargs):
        raise OSError("Synthetic network failure")

    monkeypatch.setattr(cloudinary.uploader, "upload", failure)
    with pytest.raises(OSError):
        CloudinaryMedia(configuration()).upload(b"image", "yrc/donor-images/" + "a" * 64)


def test_access_logs_keep_route_status_and_remove_sensitive_query_parameters():
    import logging

    from yrc.core.logging import AccessQueryFilter

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        1,
        "%s %s %s %s %s",
        (
            "127.0.0.1",
            "POST",
            "/api/v1/files/requisition-documents?filename=private-patient.pdf",
            "1.1",
            201,
        ),
        None,
    )
    assert AccessQueryFilter().filter(record)
    assert "private-patient" not in record.getMessage()
    assert (
        "/api/v1/files/requisition-documents" in record.getMessage()
        and "201" in record.getMessage()
    )


def test_animated_png_is_rejected_instead_of_silently_dropping_frames():
    source = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(
        source,
        "PNG",
        save_all=True,
        append_images=[Image.new("RGB", (8, 8), "black")],
        duration=100,
    )
    with pytest.raises(ServiceError, match="Animated"):
        validated_image(source.getvalue(), "slip.png", "image/png", 10000)


def test_pdf_render_dpi_is_configurable_and_default_remains_200():
    from yrc.modules.public_media.rendering import Limits

    assert Limits().dpi == 200
    output = list(
        pages(
            pdf(1),
            "slip.pdf",
            "application/pdf",
            10 * 1024 * 1024,
            50 * 1024 * 1024,
            Limits(dpi=144),
        )
    )
    with Image.open(io.BytesIO(output[0])) as picture:
        assert picture.size == (360, 500)


@pytest.mark.parametrize(
    "field,value",
    [
        ("requisition_pdf_max_pages", 11),
        ("public_image_max_pixels", 16000001),
        ("public_image_max_dimension", 10001),
        ("requisition_render_dpi", 0),
        ("requisition_render_dpi", 301),
    ],
)
def test_renderer_settings_cannot_exceed_database_resource_ceilings(field, value):
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql+psycopg://u@localhost/test", **{field: value})


def test_official_sdk_direct_jpeg_upload_has_no_format_or_incoming_transform(monkeypatch):
    import cloudinary.uploader

    source = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(source, "JPEG")
    public_id = "yrc/donor-images/" + "c" * 64

    def upload(data, **kwargs):
        assert data.read() == source.getvalue()
        assert "format" not in kwargs and "transformation" not in kwargs
        return {
            "public_id": public_id,
            "resource_type": "image",
            "format": "jpg",
            "secure_url": f"https://res.cloudinary.com/synthetic/image/upload/v1/{public_id}.jpg",
        }

    monkeypatch.setattr(cloudinary.uploader, "upload", upload)
    result = CloudinaryMedia(configuration()).upload(source.getvalue(), public_id, "image/jpeg")
    assert result.secure_url.endswith(".jpg")
