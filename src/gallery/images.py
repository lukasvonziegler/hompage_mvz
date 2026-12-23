"""Reading metadata, colour conversion and resizing."""

import io
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageCms, ImageOps

from .config import IMAGE_SIZES, THUMB_SIZE, WEBP_QUALITY

SRGB = ImageCms.createProfile("sRGB")

EXIF_SUB_IFD = 0x8769
EXIF_TAKEN_AT = 0x9003
EXIF_CAMERA = 0x0110
EXIF_LENS = 0xA434


@dataclass(frozen=True)
class Metadata:
    taken_at: str | None
    camera: str | None
    lens: str | None


def open_jpeg(data: bytes) -> Image.Image:
    """Open and fully decode a JPEG, so damaged files raise an error here."""
    image = Image.open(io.BytesIO(data), formats=("JPEG", "MPO"))
    image.load()
    return image


def read_metadata(image: Image.Image) -> Metadata:
    exif = image.getexif()
    details = exif.get_ifd(EXIF_SUB_IFD)
    return Metadata(
        taken_at=_parse_date(details.get(EXIF_TAKEN_AT)),
        camera=_clean(exif.get(EXIF_CAMERA)),
        lens=_clean(details.get(EXIF_LENS)),
    )


def _clean(value) -> str | None:
    if not isinstance(value, str):
        return None
    return value.split("\0")[0].strip() or None


def _parse_date(value) -> str | None:
    try:
        return datetime.strptime(_clean(value) or "", "%Y:%m:%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def to_srgb(image: Image.Image) -> Image.Image:
    """Return an upright sRGB copy without any metadata."""
    profile = image.info.get("icc_profile")
    image = ImageOps.exif_transpose(image)
    if profile:
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            image = ImageCms.profileToProfile(image, source, SRGB, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            pass  # unusable profile: treat the image as sRGB
    image = image.convert("RGB")
    image.info = {}
    return image


def target_sizes(width: int, height: int) -> list[int]:
    """Longest edges to generate. Never larger than the photo itself."""
    longest = max(width, height)
    sizes = [size for size in IMAGE_SIZES if size < longest]
    if len(sizes) < len(IMAGE_SIZES):
        sizes.append(longest)
    return sizes


def scaled(width: int, height: int, longest: int) -> tuple[int, int]:
    factor = min(1, longest / max(width, height))
    return max(1, round(width * factor)), max(1, round(height * factor))


def resize(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    if size == image.size:
        return image
    return image.resize(size, Image.Resampling.LANCZOS)


def encode_webp(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=WEBP_QUALITY)
    return buffer.getvalue()


def make_thumbnail(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image = to_srgb(image)
    size = scaled(*image.size, THUMB_SIZE)
    resize(image, size).save(buffer, "JPEG", quality=80)
    return buffer.getvalue()
