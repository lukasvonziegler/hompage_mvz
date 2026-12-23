"""Database schema and all queries."""

import re
import shutil
import sqlite3
import unicodedata
from collections.abc import Iterable
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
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
  published     INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
  position      INTEGER,
  imported_at   TEXT NOT NULL
);
CREATE TABLE tags (
  id       INTEGER PRIMARY KEY,
  name     TEXT NOT NULL,
  name_key TEXT NOT NULL UNIQUE,
  slug     TEXT NOT NULL UNIQUE
);
CREATE TABLE photo_tags (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  tag_id   INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (photo_id, tag_id)
);
CREATE INDEX photo_tags_by_tag ON photo_tags (tag_id);
"""

NEWEST_FIRST = "ORDER BY taken_at IS NULL, taken_at DESC, key"

STATES = {
    "untagged": "NOT EXISTS (SELECT 1 FROM photo_tags WHERE photo_id = photos.id)",
    "draft": "published = 0",
    "published": "published = 1",
    "undated": "taken_at IS NULL",
}


class TagExists(Exception):
    """Renaming would give two tags the same name."""

    def __init__(self, tag: sqlite3.Row):
        super().__init__(tag["name"])
        self.tag = tag


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(f"{path} was created by a newer version of this program")
    if version < SCHEMA_VERSION:
        _migrate(conn, path, version)
    return conn


def _migrate(conn: sqlite3.Connection, path: Path, version: int) -> None:
    if version > 0:
        shutil.copy2(path, path.with_name(f"{path.name}.v{version}.bak"))
    # Future migrations: add "if version < 2:" and so on below.
    if version < 1:
        conn.executescript(f"BEGIN IMMEDIATE; {SCHEMA} PRAGMA user_version = 1; COMMIT;")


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


def list_photos(conn, tag_id: int | None = None, state: str | None = None):
    where, params = ["1"], []
    if tag_id is not None:
        where.append("id IN (SELECT photo_id FROM photo_tags WHERE tag_id = ?)")
        params.append(tag_id)
    if state in STATES:
        where.append(STATES[state])
    return conn.execute(
        f"SELECT * FROM photos WHERE {' AND '.join(where)} {NEWEST_FIRST}", params
    ).fetchall()


def get_photo(conn, key: str):
    return conn.execute("SELECT * FROM photos WHERE key = ?", (key,)).fetchone()


def update_photo(conn, photo_id: int, *, title, description, taken_at, published, tags):
    with conn:
        conn.execute(
            "UPDATE photos SET title = ?, description = ?, taken_at = ?, published = ?"
            " WHERE id = ?",
            (title, description, taken_at, int(published), photo_id),
        )
        conn.execute("DELETE FROM photo_tags WHERE photo_id = ?", (photo_id,))
        _link_tags(conn, [photo_id], tags)


def set_published(conn, photo_ids: Iterable[int], published: bool) -> None:
    with conn:
        conn.executemany(
            "UPDATE photos SET published = ? WHERE id = ?",
            [(int(published), photo_id) for photo_id in photo_ids],
        )


# --- Tags -----------------------------------------------------------------


def clean_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).split())


def name_key(name: str) -> str:
    return clean_name(name).casefold()


def split_names(text: str) -> list[str]:
    """Split comma-separated tag names, dropping blanks and repetitions."""
    names = {name_key(part): clean_name(part) for part in reversed(text.split(","))}
    names.pop("", None)
    return list(reversed(names.values()))


def slugify(name: str) -> str:
    text = name_key(name)
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(umlaut, plain)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "tag"


def _free_slug(conn, name: str, own_id: int | None = None) -> str:
    base = slug = slugify(name)
    number = 2
    while conn.execute(
        "SELECT 1 FROM tags WHERE slug = ? AND id IS NOT ?", (slug, own_id)
    ).fetchone():
        slug = f"{base}-{number}"
        number += 1
    return slug


def find_tag(conn, name: str):
    return conn.execute(
        "SELECT * FROM tags WHERE name_key = ?", (name_key(name),)
    ).fetchone()


def _link_tags(conn, photo_ids: Iterable[int], names: Iterable[str]) -> None:
    photo_ids = list(photo_ids)
    for name in names:
        tag = find_tag(conn, name)
        tag_id = tag["id"] if tag else conn.execute(
            "INSERT INTO tags (name, name_key, slug) VALUES (?, ?, ?)",
            (clean_name(name), name_key(name), _free_slug(conn, name)),
        ).lastrowid
        conn.executemany(
            "INSERT OR IGNORE INTO photo_tags (photo_id, tag_id) VALUES (?, ?)",
            [(photo_id, tag_id) for photo_id in photo_ids],
        )


def add_tags(conn, photo_ids: Iterable[int], names: Iterable[str]) -> None:
    with conn:
        _link_tags(conn, photo_ids, names)


def remove_tags(conn, photo_ids: Iterable[int], names: Iterable[str]) -> None:
    photo_ids = list(photo_ids)
    with conn:
        for name in names:
            if tag := find_tag(conn, name):
                conn.executemany(
                    "DELETE FROM photo_tags WHERE photo_id = ? AND tag_id = ?",
                    [(photo_id, tag["id"]) for photo_id in photo_ids],
                )


def list_tags(conn):
    rows = conn.execute(
        "SELECT tags.*, COUNT(photo_tags.photo_id) AS photos FROM tags"
        " LEFT JOIN photo_tags ON photo_tags.tag_id = tags.id GROUP BY tags.id"
    ).fetchall()
    return sorted(rows, key=lambda tag: slugify(tag["name"]))


def tags_by_photo(conn) -> dict[int, list[sqlite3.Row]]:
    result: dict[int, list[sqlite3.Row]] = {}
    for row in conn.execute(
        "SELECT photo_tags.photo_id, tags.* FROM photo_tags"
        " JOIN tags ON tags.id = photo_tags.tag_id ORDER BY tags.slug"
    ):
        result.setdefault(row["photo_id"], []).append(row)
    return result


def rename_tag(conn, tag_id: int, name: str) -> None:
    existing = find_tag(conn, name)
    if existing and existing["id"] != tag_id:
        raise TagExists(existing)
    with conn:
        conn.execute(
            "UPDATE tags SET name = ?, name_key = ?, slug = ? WHERE id = ?",
            (clean_name(name), name_key(name), _free_slug(conn, name, tag_id), tag_id),
        )


def merge_tags(conn, source_id: int, target_id: int) -> None:
    if source_id == target_id:
        return
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO photo_tags (photo_id, tag_id)"
            " SELECT photo_id, ? FROM photo_tags WHERE tag_id = ?",
            (target_id, source_id),
        )
        conn.execute("DELETE FROM tags WHERE id = ?", (source_id,))


def delete_tag(conn, tag_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
