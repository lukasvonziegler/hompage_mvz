"""Reading metadata, colour conversion and resizing."""

import io
import math
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageCms, ImageOps

from .config import IMAGE_SIZES, THUMB_SIZE, WEBP_QUALITY

SRGB = ImageCms.createProfile("sRGB")

# Widest and narrowest crop. Beyond it a photo is only a line.
MAX_RATIO = 20

EXIF_SUB_IFD = 0x8769
EXIF_TAKEN_AT = 0x9003
EXIF_CAMERA = 0x0110
EXIF_LENS = 0xA434
EXIF_EXPOSURE_TIME = 0x829A
EXIF_APERTURE = 0x829D
EXIF_ISO = 0x8827
EXIF_FOCAL_LENGTH = 0x920A


@dataclass(frozen=True)
class Metadata:
    taken_at: str | None
    camera: str | None
    lens: str | None
    exposure_time: str | None  # as displayed, like the next three
    aperture: str | None
    iso: str | None
    focal_length: str | None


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
        exposure_time=_exposure_time(_number(details.get(EXIF_EXPOSURE_TIME))),
        aperture=_format("f/{}", _number(details.get(EXIF_APERTURE))),
        iso=_format("{}", _number(details.get(EXIF_ISO))),
        focal_length=_format("{} mm", _number(details.get(EXIF_FOCAL_LENGTH))),
    )


def _number(value) -> float | None:
    """A positive number, or None. Cameras write 0 or 0/0 for unknown values."""
    if isinstance(value, tuple) and value:
        value = value[0]
    try:
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _format(pattern: str, number: float | None) -> str | None:
    """At most one decimal, and none if it is zero."""
    text = f"{number or 0:.1f}".removesuffix(".0")
    return pattern.format(text) if text != "0" else None


def _exposure_time(seconds: float | None) -> str | None:
    """Written as on cameras: 1/250 s, but 0.3 s and longer as a decimal."""
    if seconds is None or seconds >= 0.29:
        return _format("{} s", seconds)
    return f"1/{round(1 / seconds)} s"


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


def parse_ratio(width: str, height: str) -> str:
    """Two entered numbers as stored in the database: 16:9 or 2.35:1."""
    try:
        numbers = float(width), float(height)
    except ValueError:
        raise ValueError("Enter two numbers for the custom ratio") from None
    if not all(0.01 <= number <= 10000 for number in numbers):
        raise ValueError("The numbers of a ratio must be between 0.01 and 10000")
    if not 1 / MAX_RATIO <= numbers[0] / numbers[1] <= MAX_RATIO:
        raise ValueError(f"A ratio can be at most {MAX_RATIO}:1 or 1:{MAX_RATIO}")
    return ":".join(f"{number:.6g}" for number in numbers)


def crop_box(
    width: int, height: int, ratio: str | None, position: float
) -> tuple[int, int, int, int] | None:
    """The largest part of a photo with this ratio: left, top, right, bottom.

    It fills one side of the photo, so one number places it along the other:
    0 is left or top, 0.5 the middle, 1 right or bottom. None if nothing is cut
    off. photo.js draws the same box in the admin GUI.
    """
    if not ratio:
        return None
    across, down = map(float, ratio.split(":"))
    new_width = max(1, min(width, round(height * across / down)))
    new_height = max(1, min(height, round(width * down / across)))
    if (new_width, new_height) == (width, height):
        return None
    left = round((width - new_width) * position)
    top = round((height - new_height) * position)
    return left, top, left + new_width, top + new_height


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
