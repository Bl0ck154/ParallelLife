"""Shared raster validation for local and generated images."""
from pathlib import Path

from PIL import Image, ImageOps


def decode(path: Path) -> Image.Image:
    with Image.open(path) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 64_000_000:
            raise ValueError("Invalid PNG/JPEG.")
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")

