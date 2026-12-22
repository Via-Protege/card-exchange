"""Card photos: validated by content, stored outside the web root under random names."""
import secrets
from pathlib import Path

from fastapi import HTTPException, UploadFile

from ..config import settings

_TYPES = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"))


async def read_image(upload: UploadFile, field: str) -> bytes:
    data = await upload.read(settings.max_image_bytes + 1)
    if len(data) > settings.max_image_bytes:
        raise HTTPException(413, f"{field}: image is larger than 10 MB")
    if not any(data.startswith(magic) for magic, _ in _TYPES):
        raise HTTPException(415, f"{field}: file is not a JPEG or PNG image")
    return data


def save_image(data: bytes) -> str:
    ext = next(e for magic, e in _TYPES if data.startswith(magic))
    name = secrets.token_hex(16) + ext
    root = Path(settings.upload_dir)
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(data)
    return name


def load_image(name: str) -> bytes:
    path = (Path(settings.upload_dir) / name).resolve()
    if path.parent != Path(settings.upload_dir).resolve():
        raise HTTPException(404, "Photo not found")
    return path.read_bytes()
