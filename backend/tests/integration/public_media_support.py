"""Deterministic external Cloudinary boundary;never used by production code."""

from yrc.modules.public_media.provider import Uploaded


class MemoryCloudinary:
    """Only external SDK/network is replaced;images,rendering,SQL and transactions are real."""

    def __init__(self):
        self.objects = {}
        self.uploads = []
        self.deleted = []
        self.reads = []
        self.fail_page = None
        self.fail_read = False
        self.fail_delete = False

    def upload(self, data, public_id, mime="image/png"):
        self.uploads.append(public_id)
        if len(self.uploads) == self.fail_page:
            raise OSError("synthetic provider failure")
        self.objects[public_id] = data
        return Uploaded(
            public_id,
            f"https://res.cloudinary.com/synthetic/image/upload/v1/{public_id}."
            + ("jpg" if mime == "image/jpeg" else "png"),
        )

    def read(self, public_id, secure_url, maximum):
        self.reads.append(public_id)
        if self.fail_read:
            raise OSError("synthetic read failure")
        return self.objects[public_id]

    def delete(self, public_id):
        if self.fail_delete:
            raise OSError("synthetic deletion failure")
        self.objects.pop(public_id, None)
        self.deleted.append(public_id)
