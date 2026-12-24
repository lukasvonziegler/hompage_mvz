import io

import pytest
from PIL import Image

from gallery import db
from gallery.config import Config


def jpeg(size=(300, 200), color="teal", *, taken=None, camera=None, lens=None,
         orientation=None, icc=None, exposure=None) -> bytes:
    exif = Image.Exif()
    if camera:
        exif[0x0110] = camera
    if orientation:
        exif[0x0112] = orientation
    details = exif.get_ifd(0x8769)
    if taken:
        details[0x9003] = taken
    if lens:
        details[0xA434] = lens
    if exposure:  # seconds, f-number, ISO, millimetres
        details.update(zip((0x829A, 0x829D, 0x8827, 0x920A), exposure))
    buffer = io.BytesIO()
    options = {"icc_profile": icc} if icc else {}
    Image.new("RGB", size, color).save(
        buffer, "JPEG", exif=exif, quality=95, **options
    )
    return buffer.getvalue()


@pytest.fixture
def config(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    return Config(
        library=tmp_path / "library",
        dist=tmp_path / "dist",
        wallpaper=assets / "wallpaper.jpg",
        about_image=assets / "about_image.jpg",
    )


@pytest.fixture
def conn(config):
    connection = db.connect(config.database)
    yield connection
    connection.close()


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    return folder
