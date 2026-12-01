"""Validated,ordered200DPI pages;no original PDF or page files are persisted."""

import io
import math
from dataclasses import dataclass
from threading import RLock

from PIL import Image

from yrc.core.errors import ServiceError
from yrc.modules.files.validation import IMAGE_PIXELS, PDF_PAGES, verify_document

PDF_LOCK = RLock()


@dataclass(frozen=True)
class Limits:
    dpi: int = 200
    max_pages: int = PDF_PAGES
    max_pixels: int = IMAGE_PIXELS
    max_dimension: int = 10000


def configured_limits(settings):
    return Limits(
        settings.requisition_render_dpi,
        settings.requisition_pdf_max_pages,
        settings.public_image_max_pixels,
        settings.public_image_max_dimension,
    )


def validated_image(data, filename, mime, maximum, limits=None):
    limits = limits or Limits()
    actual = verify_document(data, filename, mime, maximum)
    if actual not in ("image/png", "image/jpeg"):
        raise ServiceError(415, "Only JPEG and PNG images are supported")
    with Image.open(io.BytesIO(data)) as picture:
        if getattr(picture, "n_frames", 1) != 1:
            raise ServiceError(422, "Animated images are unsupported")
        if (
            max(picture.size) > limits.max_dimension
            or picture.width * picture.height > limits.max_pixels
        ):
            raise ServiceError(422, "Image exceeds dimension limit")
        # Direct images are intentionally public and must retain original bytes/metadata.
        return data


def page_count(data, mime, limits=None):
    limits = limits or Limits()
    if mime != "application/pdf":
        return 1
    import fitz

    try:
        with PDF_LOCK, fitz.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or not 1 <= len(document) <= limits.max_pages:
                raise ServiceError(422, "Unsupported PDF encryption or page count")
            return len(document)
    except ServiceError:
        raise
    except Exception as exc:
        raise ServiceError(422, "PDF parsing failed") from exc


def pages(data, filename, mime, maximum, total_maximum, limits=None):
    limits = limits or Limits()
    actual = verify_document(data, filename, mime, maximum)
    if actual != "application/pdf":
        result = validated_image(data, filename, actual, maximum, limits)
        if len(result) > total_maximum:
            raise ServiceError(413, "Rendered document exceeds limit")
        yield result
        return
    import fitz

    total = 0
    try:
        with PDF_LOCK, fitz.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or not 1 <= len(document) <= limits.max_pages:
                raise ServiceError(422, "Unsupported PDF encryption or page count")
            for page in document:
                page.set_cropbox(page.mediabox)
                rect = page.rect
                width, height = (
                    math.ceil(rect.width * limits.dpi / 72),
                    math.ceil(rect.height * limits.dpi / 72),
                )
                if (
                    min(width, height) <= 0
                    or max(width, height) > limits.max_dimension
                    or width * height > limits.max_pixels
                ):
                    raise ServiceError(422, "Rendered PDF page exceeds pixel limit")
                pixmap = page.get_pixmap(
                    dpi=limits.dpi, colorspace=fitz.csRGB, alpha=False, annots=True
                )
                result = pixmap.tobytes("png")
                total += len(result)
                if len(result) > maximum or total > total_maximum:
                    raise ServiceError(413, "Rendered document exceeds limit")
                del pixmap
                yield result
    except ServiceError:
        raise
    except Exception as exc:
        raise ServiceError(422, "PDF rendering failed") from exc
