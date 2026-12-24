"""Generating the public website in dist/."""

import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import db, images
from .config import HOME_TEXT, IMAGE_RECIPE, SITE_TITLE, Config
from .files import write_atomic
from .library import WORKERS, Progress, find_original

GENERATED_IMAGE = re.compile(r"[0-9a-f]{12}-r\d+(-c\d+x\d+x\d+x\d+)?-\d+\.webp")


@dataclass
class BuildResult:
    photos: int = 0
    rendered: int = 0
    removed: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        text = (
            f"{self.photos} photos on the site, {self.rendered} newly rendered, "
            f"{self.removed} old images removed"
        )
        if self.failed:
            text += f", {len(self.failed)} FAILED and left out: "
            text += "; ".join(f"{name} ({error})" for name, error in self.failed)
        return text


def image_name(key: str, size: int, crop=None) -> str:
    """The crop is part of the name, so browsers never show an earlier one."""
    part = f"-c{'x'.join(map(str, crop))}" if crop else ""
    return f"{key}-r{IMAGE_RECIPE}{part}-{size}.webp"


def _public_shape(photo) -> tuple[int, int, tuple | None]:
    """Width, height and crop of a photo as shown on the site."""
    width, height = photo["width"], photo["height"]
    crop = images.crop_box(width, height, photo["crop_ratio"], photo["crop_position"])
    if crop:
        left, top, right, bottom = crop
        width, height = right - left, bottom - top
    return width, height, crop


def build(
    conn, config: Config, progress: Progress = lambda done, total: None
) -> BuildResult:
    result = BuildResult()
    photos = db.list_photos(conn, state="published")
    image_folder = config.dist / "img"
    image_folder.mkdir(parents=True, exist_ok=True)

    usable = set()
    progress(0, len(photos))
    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = {pool.submit(_render_photo, config, photo): photo for photo in photos}
        for done, job in enumerate(as_completed(jobs), 1):
            photo = jobs[job]
            try:
                result.rendered += job.result()
                usable.add(photo["key"])
            except Exception as error:  # publish the rest, report this one
                result.failed.append((photo["original_name"], str(error)))
            progress(done, len(photos))

    photos = [photo for photo in photos if photo["key"] in usable]
    result.photos = len(photos)
    data = _export(photos)
    used = {
        Path(image["src"]).name for photo in data["photos"] for image in photo["images"]
    }
    wallpaper = ""
    chosen = next((photo["key"] for photo in photos if photo["wallpaper"]), None)
    if chosen:  # published, so its images exist already
        photo = next(photo for photo in data["photos"] if photo["key"] == chosen)
        wallpaper = _wallpaper_tag(photo["images"], photo["width"], photo["height"])
    elif config.wallpaper.exists():
        try:
            wallpaper, names = _build_wallpaper(config)
            used |= names
        except Exception as error:
            result.failed.append((config.wallpaper.name, str(error)))
    write_atomic(
        config.dist / "photos.json",
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(),
    )
    _write_static_files(config, wallpaper)
    result.removed = _remove_unused(image_folder, used)
    return result


def _render_photo(config: Config, photo) -> bool:
    width, height, crop = _public_shape(photo)

    def load():
        data = find_original(config, photo).read_bytes()
        image = images.to_srgb(images.open_jpeg(data))
        return image.crop(crop) if crop else image

    return _render(config, photo["key"], width, height, load, crop)


def _render(
    config: Config, key: str, width: int, height: int, load, crop=None
) -> bool:
    """Create missing images of a photo. Returns whether there was work to do."""
    missing = [
        (size, path)
        for size in images.target_sizes(width, height)
        if not (path := config.dist / "img" / image_name(key, size, crop)).exists()
    ]
    if not missing:
        return False
    image = load()
    for size, path in reversed(missing):  # largest first, each from the previous
        image = images.resize(image, images.scaled(width, height, size))
        write_atomic(path, images.encode_webp(image))
    return True


def _build_wallpaper(config: Config) -> tuple[str, set[str]]:
    """Render library/wallpaper.jpg. Returns its HTML and the file names."""
    data = config.wallpaper.read_bytes()
    # The prefix gives a name of its own, unrelated to the same photo in the library.
    key = hashlib.sha256(b"wallpaper" + data).hexdigest()[:12]
    image = images.to_srgb(images.open_jpeg(data))
    width, height = image.size
    _render(config, key, width, height, lambda: image)
    sizes = images.target_sizes(width, height)
    names = [image_name(key, size) for size in sizes]
    files = [
        {"src": f"img/{name}", "width": images.scaled(width, height, size)[0]}
        for name, size in zip(names, sizes)
    ]
    return _wallpaper_tag(files, width, height), set(names)


def _wallpaper_tag(files: list[dict], width: int, height: int) -> str:
    srcset = ", ".join(f"{file['src']} {file['width']}w" for file in files)
    # It covers the window, so the longer side decides how wide it is shown.
    shown = f"max(100vw, {round(100 * width / height)}vh)"
    return f'<img id="wallpaper" src="{files[-1]["src"]}" srcset="{srcset}" sizes="{shown}" alt="">'


def _export(photos) -> dict:
    """Public data. Fields are listed one by one so nothing leaks by accident."""
    used = {}
    exported = []
    for photo in photos:
        gallery = used.setdefault(photo["gallery_slug"], {
            "slug": photo["gallery_slug"],
            "name": photo["gallery_name"],
            "description": photo["gallery_description"],
            "cover": None,  # the newest photo
        })
        if photo["cover"]:
            gallery["cover"] = photo["key"]
        width, height, crop = _public_shape(photo)
        exported.append({
            "key": photo["key"],
            "title": photo["title"],
            "description": photo["description"],
            "date": photo["taken_at"][:10] if photo["taken_at"] else None,
            "camera": photo["camera"],
            "lens": photo["lens"],
            "exposure_time": photo["exposure_time"],
            "aperture": photo["aperture"],
            "iso": photo["iso"],
            "focal_length": photo["focal_length"],
            "gallery": photo["gallery_slug"],
            "width": width,
            "height": height,
            "images": [
                {
                    "src": f"img/{image_name(photo['key'], size, crop)}",
                    "width": images.scaled(width, height, size)[0],
                }
                for size in images.target_sizes(width, height)
            ],
        })
    return {
        "galleries": [used[slug] for slug in sorted(used)],
        "photos": exported,
    }


def _write_static_files(config: Config, wallpaper: str) -> None:
    versions = {}
    for name in ("style.css", "layout.js", "app.js"):
        content = (config.site / name).read_bytes()
        write_atomic(config.dist / name, content)
        # A changing address makes browsers load the new version.
        versions[name] = hashlib.sha256(content).hexdigest()[:8]
    for name in ("galerien.html", "index.html"):
        page = (config.site / name).read_text("utf-8")
        page = page.replace("{{WALLPAPER}}", wallpaper)
        page = page.replace("{{SITE_TITLE}}", html.escape(SITE_TITLE))
        page = page.replace("{{HOME_TEXT}}", html.escape(HOME_TEXT))
        for file, version in versions.items():
            page = page.replace(f'"{file}"', f'"{file}?v={version}"')
        write_atomic(config.dist / name, page.encode())


def _remove_unused(image_folder: Path, used: set[str]) -> int:
    removed = 0
    for path in image_folder.iterdir():
        if GENERATED_IMAGE.fullmatch(path.name) and path.name not in used:
            path.unlink()
            removed += 1
    return removed
