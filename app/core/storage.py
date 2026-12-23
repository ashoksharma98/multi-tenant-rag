"""
Uploaded files, in a directory shared by the API and the worker (a mounted
volume in Compose). Only this module touches it, so moving to S3-compatible
storage means replacing these three functions.
"""

import os
import uuid
from pathlib import Path

from app.core.config import settings


def storage_key(tenant_id: uuid.UUID, document_id: uuid.UUID) -> str:
    """Made of ids only: nothing a user typed can reach the file system."""
    return f"{tenant_id}/{document_id}"


def _path(key: str) -> Path:
    root = Path(settings.STORAGE_DIR).resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError("Storage key points outside the storage directory.")
    return path


def save(key: str, data: bytes) -> None:
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write aside, then rename: a reader never sees half a file.
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read(key: str) -> bytes:
    return _path(key).read_bytes()


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)
