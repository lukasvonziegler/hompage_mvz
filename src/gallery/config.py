"""Settings and folder locations."""

import os
from dataclasses import dataclass
from pathlib import Path

# Defaults: the Site page of the admin GUI can replace these texts and the two
# pictures below.
SITE_TITLE = "Martin von Ziegler"
HOME_TEXT = "Memories of a beautiful world"
# Line breaks are kept, an empty line starts a new paragraph.
ABOUT_TEXT = "Hier steht bald ein Text über mich und meine Fotografie."

# Longest edge of the public images, in pixels.
IMAGE_SIZES = (400, 800, 1600, 2400)
WEBP_QUALITY = 80
# Increase whenever IMAGE_SIZES, WEBP_QUALITY or the image processing changes,
# so that all images get new names and browsers never show outdated ones.
IMAGE_RECIPE = 2

THUMB_SIZE = 480

ADMIN_PORT = 5050  # macOS uses 5000 for AirPlay
PREVIEW_PORT = 8000

ROOT = Path(__file__).resolve().parents[2]

# Pictures that belong to the site itself, not to the photo library. Both optional.
WALLPAPER = ROOT / "assets" / "wallpaper.jpg"  # home page, while no published photo is chosen
ABOUT_IMAGE = ROOT / "assets" / "about_image.jpg"


@dataclass(frozen=True)
class Config:
    library: Path
    dist: Path
    site: Path = ROOT / "site"
    wallpaper: Path = WALLPAPER
    about_image: Path = ABOUT_IMAGE

    @classmethod
    def from_env(cls) -> "Config":
        """GALLERY_LIBRARY and GALLERY_DIST allow working on a separate copy."""
        return cls(
            library=Path(os.environ.get("GALLERY_LIBRARY", ROOT / "library")).resolve(),
            dist=Path(os.environ.get("GALLERY_DIST", ROOT / "dist")).resolve(),
        )

    @property
    def database(self) -> Path:
        return self.library / "gallery.db"

    @property
    def originals(self) -> Path:
        return self.library / "originals"

    @property
    def thumbs(self) -> Path:
        return self.library / "thumbs"

    @property
    def site_pictures(self) -> Path:
        """Pictures uploaded on the Site page of the admin GUI."""
        return self.library / "site"

    @property
    def trash(self) -> Path:
        return self.library / "trash"

    def create_library(self) -> None:
        for folder in (self.originals, self.thumbs, self.trash):
            folder.mkdir(parents=True, exist_ok=True)
