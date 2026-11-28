import io
import warnings
from pathlib import PurePath

from PIL import Image
from pypdf import PdfReader

from yrc.core.errors import ServiceError

IMAGE_PIXELS = 16_000_000
PDF_PAGES = 10


def verify_document(data: bytes, filename: str, claimed_mime: str, max_bytes: int) -> str:
    if len(data) > max_bytes:
        raise ServiceError(413, "Document exceeds upload limit")
    if not data:
        raise ServiceError(422, "Document is empty")
    if len(filename) > 255 or not filename or any(ord(c) < 32 for c in filename) \
            or any(c in filename for c in ("/", "\\")) or filename in {".", ".."}:
        raise ServiceError(422, "Invalid document filename")
    extension = PurePath(filename).suffix.lower()
    allowed = {".pdf": "application/pdf", ".png": "image/png",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
    mime = allowed.get(extension)
    if mime is None or claimed_mime.split(";", 1)[0].strip().lower() != mime:
        raise ServiceError(415, "Supported types: PDF, PNG and JPEG with matching MIME")
    try:
        if mime == "application/pdf":
            if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
                raise ValueError("Invalid PDF signature")
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= PDF_PAGES:
                raise ValueError("Encrypted PDF or page limit")
            root = reader.trailer["/Root"]
            # Disallow actions, forms, scripts and embedded attachments, including indirect objects.
            seen = set()

            def inspect_pdf(value, depth=0):
                if depth > 50:
                    raise ValueError("PDF nesting limit")
                identity = id(value)
                if identity in seen:
                    return
                seen.add(identity)
                if len(seen) > 20_000:
                    raise ValueError("PDF object limit")
                if hasattr(value, "get_object"):
                    resolved = value.get_object()
                    if resolved is not value:
                        return inspect_pdf(resolved, depth + 1)
                if isinstance(value, dict):
                    forbidden = {"/JS", "/JavaScript", "/OpenAction", "/AA", "/Launch",
                                 "/EmbeddedFiles", "/RichMedia", "/AcroForm", "/XFA", "/A"}
                    if forbidden.intersection(value):
                        raise ValueError("Active PDF content is unsupported")
                    for child in value.values():
                        inspect_pdf(child, depth + 1)
                elif isinstance(value, list):
                    for child in value:
                        inspect_pdf(child, depth + 1)

            inspect_pdf(root)
        else:
            signature = b"\x89PNG\r\n\x1a\n" if mime == "image/png" else b"\xff\xd8\xff"
            if not data.startswith(signature):
                raise ValueError("Invalid image signature")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as picture:
                    expected = "PNG" if mime == "image/png" else "JPEG"
                    if picture.format != expected or picture.width * picture.height > IMAGE_PIXELS:
                        raise ValueError("Invalid image format or pixel limit")
                    picture.verify()
                with Image.open(io.BytesIO(data)) as picture:
                    picture.load()
    except Exception as exc:
        raise ServiceError(422, "Document is malformed, unsafe or exceeds parser limits") from exc
    return mime
