"""Secure file uploads and downloads (SR-13).

- Only allowed file types, checked on the file's real content (its signature), not just its name.
- At most 20 MB.
- Saved under a random name in a folder outside the web root, so a file can never run as code
  or be fetched directly.
- Downloaded only through a view that checks permissions, as an attachment.
"""
import hashlib
import uuid
from pathlib import Path

import filetype
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse


def store_upload(uploaded, subdir):
    if uploaded.size > settings.MAX_UPLOAD_SIZE:
        raise ValidationError("Files must be 20 MB or smaller.")
    ext = Path(uploaded.name).suffix.lower().lstrip(".")
    expected = settings.ALLOWED_UPLOAD_TYPES.get(ext)
    if expected is None:
        raise ValidationError("This file type is not allowed. Allowed: " + ", ".join(sorted(settings.ALLOWED_UPLOAD_TYPES)))
    head = uploaded.read(8192)
    uploaded.seek(0)
    kind = filetype.guess(head)
    if kind is None or kind.mime != expected:
        raise ValidationError("The file's content does not match its extension.")

    stored_name = f"{uuid.uuid4().hex}.{ext}"
    folder = Path(settings.PROTECTED_MEDIA_ROOT) / subdir
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with open(folder / stored_name, "wb") as out:
        for chunk in uploaded.chunks():
            digest.update(chunk)
            out.write(chunk)
    return {
        "file_path": f"{subdir}/{stored_name}",
        "original_name": Path(uploaded.name).name[:255],
        "mime_type": expected,
        "sha256": digest.hexdigest(),
        "size_bytes": uploaded.size,
    }


def protected_download(file_path, download_name):
    """Serve a stored file only after the calling view has checked permissions."""
    root = Path(settings.PROTECTED_MEDIA_ROOT).resolve()
    full = (root / file_path).resolve()
    if root not in full.parents or not full.is_file():   # blocks path traversal
        raise Http404
    if settings.USE_X_ACCEL_REDIRECT:   # production: Nginx streams the file from an internal location
        response = HttpResponse()
        response["X-Accel-Redirect"] = f"/protected/{file_path}"
        response["Content-Type"] = "application/octet-stream"
        response["Content-Disposition"] = f'attachment; filename="{_safe(download_name)}"'
        return response
    return FileResponse(open(full, "rb"), as_attachment=True, filename=_safe(download_name))


def _safe(name):
    return "".join(c for c in name if c.isalnum() or c in "._- ")[:150] or "download"
