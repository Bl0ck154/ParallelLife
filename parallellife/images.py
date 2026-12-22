"""Shared raster validation and thumbnails for local and generated images."""
from pathlib import Path

from PIL import Image, ImageOps


def decode(path: Path) -> Image.Image:
    with Image.open(path) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 64_000_000:
            raise ValueError("Invalid PNG/JPEG.")
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")


def thumbnail(path: Path, size: tuple[int, int], centering=(0.5, 0.5)) -> Image.Image:
    """A small cropped copy. JPEGs are decoded at a reduced scale, many times faster than in full."""
    with Image.open(path) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 64_000_000:
            raise ValueError("Invalid PNG/JPEG.")
        image.draft("RGB", (max(size) * 2, max(size) * 2))
        return ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), size,
                            method=Image.Resampling.LANCZOS, centering=centering)
