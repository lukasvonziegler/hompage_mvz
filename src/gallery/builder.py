"""Generating the public website in dist/."""

import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import db, images
from .config import IMAGE_RECIPE, SITE_TITLE, Config
from .files import write_atomic
from .library import WORKERS, Progress, original_path

GENERATED_IMAGE = re.compile(r"[0-9a-f]{12}-r\d+-\d+\.webp")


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


def image_name(key: str, size: int) -> str:
    return f"{key}-r{IMAGE_RECIPE}-{size}.webp"


def build(
    conn, config: Config, progress: Progress = lambda done, total: None
) -> BuildResult:
    result = BuildResult()
    photos = db.list_photos(conn, state="published")
    photo_tags = db.tags_by_photo(conn)
    image_folder = config.dist / "img"
    image_folder.mkdir(parents=True, exist_ok=True)

    usable = set()
    progress(0, len(photos))
    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = {pool.submit(_render, config, photo): photo for photo in photos}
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
    data = _export(photos, photo_tags)
    write_atomic(
        config.dist / "photos.json",
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(),
    )
    _write_static_files(config)
    result.removed = _remove_unused(image_folder, data)
    return result


def _render(config: Config, photo) -> bool:
    """Create missing images of a photo. Returns whether there was work to do."""
    missing = [
        (size, path)
        for size in images.target_sizes(photo["width"], photo["height"])
        if not (path := config.dist / "img" / image_name(photo["key"], size)).exists()
    ]
    if not missing:
        return False
    image = images.to_srgb(images.open_jpeg(original_path(config, photo).read_bytes()))
    for size, path in reversed(missing):  # largest first, each from the previous
        exact = images.scaled(photo["width"], photo["height"], size)
        image = images.resize(image, exact)
        write_atomic(path, images.encode_webp(image))
    return True


def _export(photos, photo_tags) -> dict:
    """Public data. Fields are listed one by one so nothing leaks by accident."""
    used = {}
    exported = []
    for photo in photos:
        tags = photo_tags.get(photo["id"], [])
        used.update({tag["slug"]: tag["name"] for tag in tags})
        width, height = photo["width"], photo["height"]
        exported.append({
            "key": photo["key"],
            "title": photo["title"],
            "description": photo["description"],
            "date": photo["taken_at"][:10] if photo["taken_at"] else None,
            "tags": [tag["slug"] for tag in tags],
            "width": width,
            "height": height,
            "images": [
                {
                    "src": f"img/{image_name(photo['key'], size)}",
                    "width": images.scaled(width, height, size)[0],
                }
                for size in images.target_sizes(width, height)
            ],
        })
    return {
        "tags": [{"slug": slug, "name": used[slug]} for slug in sorted(used)],
        "photos": exported,
    }


def _write_static_files(config: Config) -> None:
    page = (config.site / "index.html").read_text("utf-8")
    page = page.replace("{{SITE_TITLE}}", html.escape(SITE_TITLE))
    for name in ("style.css", "app.js"):
        content = (config.site / name).read_bytes()
        write_atomic(config.dist / name, content)
        # A changing address makes browsers load the new version.
        version = hashlib.sha256(content).hexdigest()[:8]
        page = page.replace(f'"{name}"', f'"{name}?v={version}"')
    write_atomic(config.dist / "index.html", page.encode())


def _remove_unused(image_folder: Path, data: dict) -> int:
    used = {
        Path(image["src"]).name for photo in data["photos"] for image in photo["images"]
    }
    removed = 0
    for path in image_folder.iterdir():
        if GENERATED_IMAGE.fullmatch(path.name) and path.name not in used:
            path.unlink()
            removed += 1
    return removed
