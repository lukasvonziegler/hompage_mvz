"""Bringing photos into the library and removing them again."""

import hashlib
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import db, images
from .config import Config
from .files import write_atomic

JPEG_SUFFIXES = {".jpg", ".jpeg"}
OTHER_IMAGE_SUFFIXES = {
    ".arw", ".avif", ".cr2", ".cr3", ".dng", ".gif", ".heic", ".heif",
    ".nef", ".orf", ".png", ".raf", ".rw2", ".tif", ".tiff", ".webp",
}
WORKERS = min(6, os.cpu_count() or 1)

Progress = Callable[[int, int], None]


@dataclass
class ImportResult:
    imported: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{len(self.imported)} imported, {len(self.duplicates)} already known, "
            f"{len(self.skipped)} skipped (not JPEG), {len(self.failed)} failed"
        )


def original_path(config: Config, photo) -> Path:
    """Where the original belongs: the folder of its gallery, or none."""
    name = f"{photo['key']}_{photo['original_name']}"
    return config.originals / (photo["gallery_slug"] or "") / name


def find_original(config: Config, photo) -> Path:
    """Where the original is. Differs from original_path after an interrupted move."""
    path = original_path(config, photo)
    if path.exists():
        return path
    pattern = f"{photo['key']}_*"
    for folder_pattern in (pattern, f"*/{pattern}"):
        for other in config.originals.glob(folder_pattern):
            return other
    return path


_arranging = threading.Lock()


def arrange_originals(conn, config: Config) -> int:
    """Make the folders in originals/ match the galleries in the database.

    The database is changed first and decides. Running this again finishes
    whatever an interruption left undone.
    """
    config.create_library()
    moved = 0
    with _arranging:
        slugs = {gallery["slug"] for gallery in db.list_galleries(conn)}
        for slug in slugs:
            (config.originals / slug).mkdir(exist_ok=True)
        for photo in db.list_photos(conn):
            target = original_path(config, photo)
            source = find_original(config, photo)
            if source != target and source.exists():
                target.parent.mkdir(exist_ok=True)
                source.replace(target)
                moved += 1
        for folder in config.originals.iterdir():
            if folder.is_dir() and folder.name not in slugs:
                _remove_if_empty(folder)
    return moved


def _remove_if_empty(folder: Path) -> None:
    content = list(folder.iterdir())
    if all(path.name == ".DS_Store" for path in content):
        for path in content:
            path.unlink()
        folder.rmdir()


def thumb_path(config: Config, key: str) -> Path:
    return config.thumbs / f"{key}.jpg"


class _Importer:
    """Prepares files in several threads; each content hash is handled once."""

    def __init__(self, config: Config, known: set[str]):
        self.config = config
        self.seen = known
        self.lock = threading.Lock()

    def prepare(self, data: bytes, name: str) -> dict | None:
        """Store original and thumbnail. Returns the database row, or None if known."""
        sha256 = hashlib.sha256(data).hexdigest()
        with self.lock:
            if sha256 in self.seen:
                return None
            self.seen.add(sha256)
        try:
            image = images.open_jpeg(data)
            metadata = images.read_metadata(image)
            thumbnail = images.make_thumbnail(image)
            # EXIF orientations 5 to 8 swap width and height.
            turned = image.getexif().get(0x0112, 1) in (5, 6, 7, 8)
            width, height = reversed(image.size) if turned else image.size
            row = {
                "sha256": sha256,
                "key": sha256[:12],
                "original_name": name,
                "taken_at": metadata.taken_at,
                "width": width,
                "height": height,
                "camera": metadata.camera,
                "lens": metadata.lens,
                "exposure_time": metadata.exposure_time,
                "aperture": metadata.aperture,
                "iso": metadata.iso,
                "focal_length": metadata.focal_length,
                "imported_at": datetime.now().isoformat(timespec="seconds"),
            }
            # Without a gallery folder; arrange_originals moves it there.
            write_atomic(original_path(self.config, row | {"gallery_slug": None}), data)
            write_atomic(thumb_path(self.config, row["key"]), thumbnail)
            return row
        except BaseException:
            with self.lock:
                self.seen.discard(sha256)
            raise


def import_bytes(
    conn, config: Config, data: bytes, name: str, gallery_id: int | None = None
) -> ImportResult:
    """Import one uploaded file."""
    result = ImportResult()
    name = Path(name.replace("\\", "/")).name
    if Path(name).suffix.lower() not in JPEG_SUFFIXES:
        result.skipped.append(name)
        return result
    config.create_library()
    importer = _Importer(config, db.known_hashes(conn))
    _record(conn, result, name, gallery_id, lambda: importer.prepare(data, name))
    if gallery_id is not None:
        arrange_originals(conn, config)
    return result


def import_folder(
    conn, config: Config, folder: Path, progress: Progress = lambda done, total: None,
    gallery_id: int | None = None,
) -> ImportResult:
    """Import all JPEGs below a folder. The source files are only read."""
    if not folder.is_dir():
        raise NotADirectoryError(f"Not a folder: {folder}")
    if folder.resolve().is_relative_to(config.library):
        raise ValueError("This folder is the library itself")
    result = ImportResult()
    files = []
    for path in sorted(folder.rglob("*")):
        if path.name.startswith(".") or not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in JPEG_SUFFIXES:
            files.append(path)
        elif suffix in OTHER_IMAGE_SUFFIXES:
            result.skipped.append(str(path.relative_to(folder)))
    config.create_library()
    importer = _Importer(config, db.known_hashes(conn))
    progress(0, len(files))
    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = {
            pool.submit(lambda p: importer.prepare(p.read_bytes(), p.name), path): path
            for path in files
        }
        for done, job in enumerate(as_completed(jobs), 1):
            name = str(jobs[job].relative_to(folder))
            _record(conn, result, name, gallery_id, job.result)
            progress(done, len(files))
    if gallery_id is not None:
        arrange_originals(conn, config)
    return result


def _record(
    conn, result: ImportResult, name: str, gallery_id: int | None, get_row: Callable
) -> None:
    try:
        row = get_row()
        if row is None:
            result.duplicates.append(name)
        else:
            db.insert_photo(conn, row | {"gallery_id": gallery_id})
            result.imported.append(name)
    except Exception as error:  # one bad file must not stop the import
        result.failed.append((name, str(error) or type(error).__name__))


def get_thumbnail(config: Config, photo) -> Path:
    """Path of the admin thumbnail, recreating it if it is missing."""
    path = thumb_path(config, photo["key"])
    if not path.exists():
        image = images.open_jpeg(find_original(config, photo).read_bytes())
        write_atomic(path, images.make_thumbnail(image))
    return path


def delete_photos(conn, config: Config, photo_ids) -> int:
    """Remove photos from the database and move their originals to the trash."""
    config.create_library()
    deleted = 0
    for photo_id in photo_ids:
        with conn:  # undone if moving the original fails
            photo = db.get_photo_by_id(conn, photo_id)
            if photo is None:
                continue
            conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
            original = find_original(config, photo)
            if original.exists():
                original.replace(config.trash / original.name)
        thumb_path(config, photo["key"]).unlink(missing_ok=True)
        deleted += 1
    return deleted
