"""Database schema and all queries."""

import re
import shutil
import sqlite3
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from PIL import Image

from . import images

SCHEMA_VERSION = 8
EXPOSURE_COLUMNS = ("exposure_time", "aperture", "iso", "focal_length")

GALLERIES = """
CREATE TABLE galleries (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  name_key    TEXT NOT NULL UNIQUE,
  slug        TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL DEFAULT '',
  position    INTEGER NOT NULL DEFAULT 0
);
"""

# Texts of the site. A missing row means the default in config.py.
SETTINGS = """
CREATE TABLE settings (
  name  TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

PHOTOS = """
CREATE TABLE photos (
  id            INTEGER PRIMARY KEY,
  sha256        TEXT NOT NULL UNIQUE,
  key           TEXT NOT NULL UNIQUE,
  original_name TEXT NOT NULL,
  title         TEXT NOT NULL DEFAULT '',
  description   TEXT NOT NULL DEFAULT '',
  taken_at      TEXT,
  width         INTEGER NOT NULL,
  height        INTEGER NOT NULL,
  camera        TEXT,
  lens          TEXT,
  gallery_id    INTEGER REFERENCES galleries(id),
  published     INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
  position      INTEGER,
  imported_at   TEXT NOT NULL,
  exposure_time TEXT,
  aperture      TEXT,
  iso           TEXT,
  focal_length  TEXT,
  crop_ratio    TEXT,
  crop_position REAL NOT NULL DEFAULT 0.5,
  cover         INTEGER NOT NULL DEFAULT 0 CHECK (cover IN (0, 1)),
  wallpaper     INTEGER NOT NULL DEFAULT 0 CHECK (wallpaper IN (0, 1)),
  CHECK (published = 0 OR gallery_id IS NOT NULL)
);
CREATE INDEX photos_by_gallery ON photos (gallery_id);
"""

# At most one cover per gallery and one wallpaper.
ONE_COVER = "CREATE UNIQUE INDEX one_cover ON photos (gallery_id) WHERE cover = 1;"
ONE_WALLPAPER = "CREATE UNIQUE INDEX one_wallpaper ON photos (wallpaper) WHERE wallpaper = 1;"
PHOTOS += f"{ONE_COVER}\n{ONE_WALLPAPER}\n"

# A photo with several tags goes to the tag with the most photos.
TAGS_TO_GALLERIES = f"""
{GALLERIES}
INSERT INTO galleries (id, name, name_key, slug) SELECT id, name, name_key, slug FROM tags;
ALTER TABLE photos RENAME TO old_photos;
{PHOTOS}
INSERT INTO photos (id, sha256, key, original_name, title, description, taken_at,
                    width, height, camera, lens, gallery_id, published, position,
                    imported_at)
SELECT id, sha256, key, original_name, title, description, taken_at,
       width, height, camera, lens, chosen,
       CASE WHEN chosen IS NULL THEN 0 ELSE published END, position, imported_at
FROM (
  SELECT old_photos.*, (
    SELECT tag_id FROM photo_tags AS own WHERE own.photo_id = old_photos.id
    ORDER BY (SELECT COUNT(*) FROM photo_tags AS other WHERE other.tag_id = own.tag_id)
             DESC, tag_id
    LIMIT 1
  ) AS chosen
  FROM old_photos
);
DROP TABLE photo_tags;
DROP TABLE tags;
DROP TABLE old_photos;
"""

SELECT_PHOTOS = (
    "SELECT photos.*, galleries.name AS gallery_name, galleries.slug AS gallery_slug,"
    " galleries.description AS gallery_description,"
    " galleries.position AS gallery_position"
    " FROM photos LEFT JOIN galleries ON galleries.id = photos.gallery_id"
)
NEWEST_FIRST = "ORDER BY taken_at IS NULL, taken_at DESC, key"

STATES = {
    "unassigned": "gallery_id IS NULL",
    "draft": "published = 0",
    "published": "published = 1",
    "undated": "taken_at IS NULL",
}


class GalleryExists(Exception):
    """Two galleries would have the same name."""

    def __init__(self, gallery: sqlite3.Row):
        super().__init__(gallery["name"])
        self.gallery = gallery


class OutdatedOrder(ValueError):
    """Galleries were added or deleted since the page was loaded."""


class NoGallery(ValueError):
    """Only photos in a gallery can be published."""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = _version(conn)
    if version == SCHEMA_VERSION:
        return conn
    if version == 0:
        conn.executescript(
            f"BEGIN IMMEDIATE; {GALLERIES} {PHOTOS} {SETTINGS}"
            f" PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
        )
        return conn
    if version in UPGRADES:
        for old in range(version, SCHEMA_VERSION):
            _upgrade(conn, path, old, UPGRADES[old])
        return conn
    conn.close()
    if version > SCHEMA_VERSION:
        raise RuntimeError(f"{path} was created by a newer version of this program")
    raise RuntimeError(
        f"{path} still uses tags. Close the admin GUI everywhere, then run once: "
        "uv run gallery migrate"
    )


def _upgrade(conn: sqlite3.Connection, path: Path, old: int, change) -> None:
    """One small step to the next version, by itself but after a backup."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if _version(conn) != old:
            return  # another process was faster
        # Read through a second connection: SQLite does not copy a database
        # through the connection that holds its write lock.
        source = sqlite3.connect(path)
        copy = sqlite3.connect(path.with_name(f"{path.name}.v{old}.bak"))
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        change(conn, path)
        conn.execute(f"PRAGMA user_version = {old + 1}")


def _add_gallery_description(conn: sqlite3.Connection, path: Path) -> None:
    conn.execute("ALTER TABLE galleries ADD COLUMN description TEXT NOT NULL DEFAULT ''")


def _add_exposure(conn: sqlite3.Connection, path: Path) -> None:
    for column in EXPOSURE_COLUMNS:
        conn.execute(f"ALTER TABLE photos ADD COLUMN {column} TEXT")
    _fill_exposure(conn, path)


def _fill_exposure(conn: sqlite3.Connection, path: Path) -> None:
    """Read the exposure of photos imported before it was stored."""
    originals = {
        file.name.split("_")[0]: file
        for file in (path.parent / "originals").rglob("*_*") if file.is_file()
    }
    for photo_id, key in conn.execute("SELECT id, key FROM photos").fetchall():
        try:
            with Image.open(originals[key]) as image:
                metadata = images.read_metadata(image)
        except (KeyError, OSError):
            continue  # missing or unreadable original: the values stay empty
        conn.execute(
            "UPDATE photos SET exposure_time = ?, aperture = ?, iso = ?,"
            " focal_length = ? WHERE id = ?",
            (metadata.exposure_time, metadata.aperture, metadata.iso,
             metadata.focal_length, photo_id),
        )


def _add_crop(conn: sqlite3.Connection, path: Path) -> None:
    conn.execute("ALTER TABLE photos ADD COLUMN crop_ratio TEXT")
    conn.execute("ALTER TABLE photos ADD COLUMN crop_position REAL NOT NULL DEFAULT 0.5")


def _add_choices(conn: sqlite3.Connection, path: Path) -> None:
    for column in ("cover", "wallpaper"):
        conn.execute(
            f"ALTER TABLE photos ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
            f" CHECK ({column} IN (0, 1))"
        )
    conn.execute(ONE_COVER)
    conn.execute(ONE_WALLPAPER)


def _add_gallery_order(conn: sqlite3.Connection, path: Path) -> None:
    conn.execute("ALTER TABLE galleries ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
    _order_by_name(conn)


def _add_settings(conn: sqlite3.Connection, path: Path) -> None:
    conn.execute(SETTINGS)


def _order_by_name(conn: sqlite3.Connection) -> None:
    """The order in which galleries were shown before it could be chosen."""
    rows = conn.execute("SELECT id, name FROM galleries").fetchall()
    _save_order(conn, [row[0] for row in sorted(rows, key=lambda row: slugify(row[1]))])


# The step from each version to the next one.
UPGRADES = {
    2: _add_gallery_description, 3: _add_exposure, 4: _add_crop, 5: _add_choices,
    6: _add_gallery_order, 7: _add_settings,
}


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(path: Path) -> Path | None:
    """Turn tags into galleries. Returns the backup, or None if already done."""
    if not path.exists():
        raise FileNotFoundError(f"No database at {path}")
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        if _version(conn) != 1:
            return None
        backup = path.with_name(f"{path.name}.v1.bak")
        shutil.copy2(path, backup)
        # Foreign keys are off here, as SQLite requires for rebuilding a table.
        conn.executescript(
            f"BEGIN IMMEDIATE; {TAGS_TO_GALLERIES} {SETTINGS}"
            f" PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
        )
        _order_by_name(conn)
        _fill_exposure(conn, path)
        return backup
    finally:
        conn.close()


# --- Photos ---------------------------------------------------------------


def known_hashes(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT sha256 FROM photos")}


def insert_photo(conn, values: dict) -> int:
    columns = ", ".join(values)
    marks = ", ".join(f":{name}" for name in values)
    with conn:
        return conn.execute(
            f"INSERT INTO photos ({columns}) VALUES ({marks})", values
        ).lastrowid


def list_photos(conn, gallery_id: int | None = None, state: str | None = None):
    where, params = ["1"], []
    if gallery_id is not None:
        where.append("gallery_id = ?")
        params.append(gallery_id)
    if state in STATES:
        where.append(STATES[state])
    return conn.execute(
        f"{SELECT_PHOTOS} WHERE {' AND '.join(where)} {NEWEST_FIRST}", params
    ).fetchall()


def get_photo(conn, key: str):
    return conn.execute(f"{SELECT_PHOTOS} WHERE key = ?", (key,)).fetchone()


def get_photo_by_id(conn, photo_id: int):
    return conn.execute(f"{SELECT_PHOTOS} WHERE photos.id = ?", (photo_id,)).fetchone()


def update_photo(
    conn, photo_id: int, *, title, description, taken_at, published, gallery_id,
    crop_ratio, crop_position, cover, wallpaper
):
    """As cover or wallpaper it replaces the photo that was chosen before."""
    if published and gallery_id is None:
        raise NoGallery("Choose a gallery before publishing this photo")
    cover = cover and gallery_id is not None
    with conn:
        if cover:
            conn.execute("UPDATE photos SET cover = 0 WHERE gallery_id = ?", (gallery_id,))
        if wallpaper:
            conn.execute("UPDATE photos SET wallpaper = 0 WHERE wallpaper = 1")
        conn.execute(
            "UPDATE photos SET title = ?, description = ?, taken_at = ?, published = ?,"
            " gallery_id = ?, crop_ratio = ?, crop_position = ?,"
            " cover = ?, wallpaper = ? WHERE id = ?",
            (title, description, taken_at, int(published), gallery_id, crop_ratio,
             crop_position, int(cover), int(wallpaper), photo_id),
        )


def chosen_photos(conn):
    """The covers of all galleries and the wallpaper."""
    return conn.execute(
        f"{SELECT_PHOTOS} WHERE photos.cover = 1 OR photos.wallpaper = 1"
    ).fetchall()


def clear_wallpaper(conn) -> None:
    with conn:
        conn.execute("UPDATE photos SET wallpaper = 0 WHERE wallpaper = 1")


def set_published(conn, photo_ids: Iterable[int], published: bool) -> None:
    """Changes all of the photos or, if one has no gallery, none of them."""
    try:
        with conn:
            conn.executemany(
                "UPDATE photos SET published = ? WHERE id = ?",
                [(int(published), photo_id) for photo_id in photo_ids],
            )
    except sqlite3.IntegrityError:
        raise NoGallery(
            "Some selected photos have no gallery. Move them to one before publishing."
        ) from None


def set_gallery(conn, photo_ids: Iterable[int], gallery_id: int | None) -> None:
    """Move photos to a gallery. Without a gallery they become drafts.

    A cover belongs to its gallery only, so it does not move along.
    """
    with conn:
        conn.executemany(
            "UPDATE photos SET gallery_id = ?,"
            " published = CASE WHEN ? IS NULL THEN 0 ELSE published END,"
            " cover = CASE WHEN gallery_id IS ? THEN cover ELSE 0 END WHERE id = ?",
            [(gallery_id, gallery_id, gallery_id, photo_id) for photo_id in photo_ids],
        )


# --- Settings of the site ---------------------------------------------------


def get_settings(conn) -> dict[str, str]:
    return dict(conn.execute("SELECT name, value FROM settings").fetchall())


def save_settings(conn, values: dict[str, str | None]) -> None:
    """None removes a setting."""
    with conn:
        for name, value in values.items():
            if value is None:
                conn.execute("DELETE FROM settings WHERE name = ?", (name,))
            else:
                conn.execute(
                    "INSERT INTO settings (name, value) VALUES (?, ?)"
                    " ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                    (name, value),
                )


# --- Galleries ------------------------------------------------------------


def clean_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).split())


def name_key(name: str) -> str:
    return clean_name(name).casefold()


def slugify(name: str) -> str:
    """Name for addresses and for the folder in originals/."""
    text = name_key(name)
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(umlaut, plain)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text)[:80].strip("-") or "galerie"


def _free_slug(conn, name: str, own_id: int | None = None) -> str:
    base = slug = slugify(name)
    number = 2
    while conn.execute(
        "SELECT 1 FROM galleries WHERE slug = ? AND id IS NOT ?", (slug, own_id)
    ).fetchone():
        slug = f"{base}-{number}"
        number += 1
    return slug


def find_gallery(conn, name: str):
    return conn.execute(
        "SELECT * FROM galleries WHERE name_key = ?", (name_key(name),)
    ).fetchone()


def list_galleries(conn):
    """In the order chosen by the user."""
    rows = conn.execute(
        "SELECT galleries.*, COUNT(photos.id) AS photos,"
        " COALESCE(SUM(photos.published), 0) AS published FROM galleries"
        " LEFT JOIN photos ON photos.gallery_id = galleries.id GROUP BY galleries.id"
    ).fetchall()
    return sorted(rows, key=lambda row: (row["position"], slugify(row["name"])))


def _save_order(conn, gallery_ids: Iterable[int]) -> None:
    conn.executemany(
        "UPDATE galleries SET position = ? WHERE id = ?",
        [(position, gallery_id) for position, gallery_id in enumerate(gallery_ids, 1)],
    )


def order_galleries(conn, gallery_ids: list[int]) -> None:
    """Save a new order, which must contain every gallery once."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = [row[0] for row in conn.execute("SELECT id FROM galleries")]
        if sorted(gallery_ids) != sorted(existing):
            raise OutdatedOrder("The galleries have changed. Reload the page.")
        _save_order(conn, gallery_ids)


def create_gallery(conn, name: str) -> int:
    """New galleries go to the end."""
    if existing := find_gallery(conn, name):
        raise GalleryExists(existing)
    with conn:
        return conn.execute(
            "INSERT INTO galleries (name, name_key, slug, position)"
            " VALUES (?, ?, ?, (SELECT COALESCE(MAX(position), 0) + 1 FROM galleries))",
            (clean_name(name), name_key(name), _free_slug(conn, name)),
        ).lastrowid


def rename_gallery(conn, gallery_id: int, name: str) -> None:
    existing = find_gallery(conn, name)
    if existing and existing["id"] != gallery_id:
        raise GalleryExists(existing)
    with conn:
        conn.execute(
            "UPDATE galleries SET name = ?, name_key = ?, slug = ? WHERE id = ?",
            (clean_name(name), name_key(name), _free_slug(conn, name, gallery_id),
             gallery_id),
        )


def describe_gallery(conn, gallery_id: int, description: str) -> None:
    with conn:
        conn.execute(
            "UPDATE galleries SET description = ? WHERE id = ?",
            (description, gallery_id),
        )


def merge_galleries(conn, source_id: int, target_id: int) -> None:
    """The target keeps its description and cover, or gets missing ones from the source."""
    if source_id == target_id:
        return
    with conn:
        conn.execute(
            "UPDATE photos SET cover = 0 WHERE gallery_id = ? AND EXISTS"
            " (SELECT 1 FROM photos WHERE gallery_id = ? AND cover = 1)",
            (source_id, target_id),
        )
        conn.execute(
            "UPDATE photos SET gallery_id = ? WHERE gallery_id = ?",
            (target_id, source_id),
        )
        conn.execute(
            "UPDATE galleries SET description = COALESCE("
            "(SELECT description FROM galleries WHERE id = ?), '')"
            " WHERE id = ? AND description = ''",
            (source_id, target_id),
        )
        conn.execute("DELETE FROM galleries WHERE id = ?", (source_id,))


def delete_gallery(conn, gallery_id: int) -> None:
    """The photos stay, as drafts without a gallery."""
    with conn:
        conn.execute(
            "UPDATE photos SET gallery_id = NULL, published = 0, cover = 0 WHERE gallery_id = ?",
            (gallery_id,),
        )
        conn.execute("DELETE FROM galleries WHERE id = ?", (gallery_id,))
