"""From tags (version 1) to galleries (2), their descriptions (3), exposure (4),
crop (5), chosen pictures (6), the order of galleries (7) and settings (8)."""

import re
import sqlite3

import pytest
from conftest import jpeg

from gallery import cli, db, library

VERSION_1 = """
CREATE TABLE photos (
  id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, key TEXT NOT NULL UNIQUE,
  original_name TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '', taken_at TEXT, width INTEGER NOT NULL,
  height INTEGER NOT NULL, camera TEXT, lens TEXT,
  published INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
  position INTEGER, imported_at TEXT NOT NULL
);
CREATE TABLE tags (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
  slug TEXT NOT NULL UNIQUE
);
CREATE TABLE photo_tags (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (photo_id, tag_id)
);
CREATE INDEX photo_tags_by_tag ON photo_tags (tag_id);
INSERT INTO tags VALUES (1, 'Berg', 'berg', 'berg'), (2, 'Reise 2', 'reise 2', 'reise-2');
PRAGMA user_version = 1;
"""
VERSION_6_GALLERIES = db.GALLERIES.replace(
    ",\n  position    INTEGER NOT NULL DEFAULT 0", ""
)
VERSION_2_GALLERIES = VERSION_6_GALLERIES.replace(
    ",\n  description TEXT NOT NULL DEFAULT ''", ""
)
VERSION_5_PHOTOS = re.sub(r"  (cover|wallpaper) .*\n|CREATE UNIQUE .*\n", "", db.PHOTOS)
VERSION_4_PHOTOS = re.sub(r"  (crop_ratio|crop_position) .*\n", "", VERSION_5_PHOTOS)
VERSION_3_PHOTOS = re.sub(
    r"  (exposure_time|aperture|iso|focal_length) .*\n", "", VERSION_4_PHOTOS
)


@pytest.fixture
def old(config):
    """Photos: 1 Berg, 2 both, 3 and 4 Reise 2 (4 is a draft), 5 no tag."""
    config.create_library()
    raw = sqlite3.connect(config.database)
    raw.executescript(VERSION_1)
    for number in range(1, 6):
        raw.execute(
            "INSERT INTO photos VALUES (?, ?, ?, ?, 'T', 'D', '2020-01-01T10:00:00',"
            " 30, 20, 'Cam', 'Lens', ?, NULL, '2021')",
            (number, f"hash{number}", f"key{number}", f"{number}.jpg", number != 4),
        )
        (config.originals / f"key{number}_{number}.jpg").write_text(str(number))
    raw.executemany(
        "INSERT INTO photo_tags VALUES (?, ?)", [(1, 1), (2, 1), (2, 2), (3, 2), (4, 2)]
    )
    raw.commit()
    raw.close()


def test_other_commands_wait_for_the_migration(old, config):
    before = config.database.read_bytes()
    with pytest.raises(RuntimeError, match="gallery migrate"):
        db.connect(config.database)
    assert config.database.read_bytes() == before


def test_migration(old, config, capsys):
    before = config.database.read_bytes()
    assert cli.run_migrate(config, None) == 0
    assert "Reise 2: 3 photos, 2 published" in capsys.readouterr().out

    conn = db.connect(config.database)
    photos = sorted(db.list_photos(conn), key=lambda photo: photo["id"])
    assert [(p["gallery_name"], p["published"]) for p in photos] == [
        ("Berg", 1), ("Reise 2", 1), ("Reise 2", 1), ("Reise 2", 0), (None, 0)
    ]
    assert {(p["title"], p["description"], p["camera"], p["lens"]) for p in photos} == {
        ("T", "D", "Cam", "Lens")
    }
    for photo in photos:
        path = library.original_path(config, photo)
        assert path.read_text() == str(photo["id"])
    assert [(g["name"], g["position"]) for g in db.list_galleries(conn)] == [
        ("Berg", 1), ("Reise 2", 2)
    ]
    assert db.get_settings(conn) == {}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()

    backup = config.library / "gallery.db.v1.bak"
    assert backup.read_bytes() == before
    assert cli.run_migrate(config, None) == 0  # harmless when repeated
    assert backup.read_bytes() == before


def test_failed_migration_changes_nothing(old, config, monkeypatch):
    monkeypatch.setattr(db, "TAGS_TO_GALLERIES", db.TAGS_TO_GALLERIES + "broken;")
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(config.database)
    raw = sqlite3.connect(config.database)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 1
    assert raw.execute("SELECT COUNT(*) FROM photo_tags").fetchone()[0] == 5
    raw.close()


def test_migration_needs_a_database(config):
    with pytest.raises(FileNotFoundError):
        db.migrate(config.database)
    assert not config.database.exists()


def test_description_column_is_added_with_a_backup(config):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.executescript(
        VERSION_2_GALLERIES + VERSION_3_PHOTOS
        + "INSERT INTO galleries VALUES (1, 'Berg', 'berg', 'berg');"
        "INSERT INTO photos (sha256, key, original_name, width, height, gallery_id,"
        " published, imported_at) VALUES ('h', 'k', 'a.jpg', 3, 2, 1, 1, '2021');"
        "PRAGMA user_version = 2;"
    )
    raw.close()

    conn = db.connect(config.database)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    gallery = db.list_galleries(conn)[0]
    assert (gallery["name"], gallery["description"], gallery["published"]) == ("Berg", "", 1)
    conn.close()

    backup = sqlite3.connect(config.library / "gallery.db.v2.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 2
    assert backup.execute("SELECT * FROM galleries").fetchall() == [
        (1, "Berg", "berg", "berg")
    ]
    assert backup.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 1
    backup.close()


def test_exposure_is_read_from_the_originals(config):
    config.create_library()
    raw = sqlite3.connect(config.database)
    raw.executescript(VERSION_6_GALLERIES + VERSION_3_PHOTOS + "PRAGMA user_version = 3;")
    raw.execute("INSERT INTO galleries VALUES (1, 'Berg', 'berg', 'berg', '')")
    raw.executemany(
        "INSERT INTO photos (sha256, key, original_name, title, width, height,"
        " gallery_id, imported_at) VALUES (?1, ?1, 'a_b.jpg', 'T', 3, 2, ?2, '2021')",
        [("k1", 1), ("k2", None), ("k3", None), ("k4", None)],
    )
    raw.commit()
    raw.close()
    (config.originals / "berg").mkdir()
    data = jpeg(exposure=(0.004, 6.3, 200, 100.0))
    (config.originals / "berg" / "k1_a_b.jpg").write_bytes(data)
    (config.originals / "k2_a_b.jpg").write_bytes(jpeg())
    (config.originals / "k3_a_b.jpg").write_bytes(b"damaged")  # and k4 is missing

    conn = db.connect(config.database)
    photos = {photo["key"]: photo for photo in db.list_photos(conn)}
    conn.close()
    assert [photos["k1"][name] for name in db.EXPOSURE_COLUMNS] == [
        "1/250 s", "f/6.3", "200", "100 mm"
    ]
    for key in ("k2", "k3", "k4"):
        assert [photos[key][name] for name in db.EXPOSURE_COLUMNS] == [None] * 4
    assert {photo["title"] for photo in photos.values()} == {"T"}
    assert (config.originals / "berg" / "k1_a_b.jpg").read_bytes() == data

    backup = sqlite3.connect(config.library / "gallery.db.v3.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 3
    backup.close()


def test_photos_stay_uncropped_when_the_crop_is_added(config):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.executescript(
        VERSION_6_GALLERIES + VERSION_4_PHOTOS
        + "INSERT INTO photos (sha256, key, original_name, width, height, iso, imported_at)"
        " VALUES ('h', 'k', 'a.jpg', 3, 2, '200', '2021'); PRAGMA user_version = 4;"
    )
    raw.close()
    conn = db.connect(config.database)
    photo = db.get_photo(conn, "k")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    conn.close()
    assert (photo["iso"], photo["crop_ratio"], photo["crop_position"]) == ("200", None, 0.5)
    assert (photo["cover"], photo["wallpaper"]) == (0, 0)
    assert (config.library / "gallery.db.v4.bak").exists()
    assert (config.library / "gallery.db.v5.bak").exists()


def test_order_starts_by_name_with_a_backup(config):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.executescript(VERSION_6_GALLERIES + db.PHOTOS + "PRAGMA user_version = 6;")
    raw.executemany(
        "INSERT INTO galleries VALUES (?1, ?2, ?2, ?2, 'D')",
        [(1, "Zug"), (2, "Österreich"), (3, "Berg")],
    )
    raw.commit()
    raw.close()
    conn = db.connect(config.database)
    assert [(g["name"], g["position"], g["description"]) for g in db.list_galleries(conn)] == [
        ("Berg", 1, "D"), ("Österreich", 2, "D"), ("Zug", 3, "D")
    ]
    conn.close()
    backup = sqlite3.connect(config.library / "gallery.db.v6.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 6
    assert backup.execute("SELECT COUNT(*) FROM galleries").fetchone()[0] == 3
    backup.close()


def test_settings_are_added_with_a_backup(config):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.executescript(
        db.GALLERIES + db.PHOTOS
        + "INSERT INTO galleries VALUES (1, 'Berg', 'berg', 'berg', 'D', 1);"
        "INSERT INTO photos (sha256, key, original_name, title, width, height, gallery_id,"
        " published, imported_at, wallpaper) VALUES ('h', 'k', 'a.jpg', 'T', 3, 2, 1, 1, '2021', 1);"
        "PRAGMA user_version = 7;"
    )
    before = [tuple(raw.execute(f"SELECT * FROM {t}").fetchone()) for t in ("photos", "galleries")]
    raw.close()
    conn = db.connect(config.database)
    after = [tuple(conn.execute(f"SELECT * FROM {t}").fetchone()) for t in ("photos", "galleries")]
    assert after == before and db.get_settings(conn) == {}
    conn.close()
    backup = sqlite3.connect(config.library / "gallery.db.v7.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 7
    assert backup.execute("SELECT title FROM photos").fetchall() == [("T",)]
    backup.close()


def test_upgraded_and_new_databases_are_equal(config, tmp_path):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.executescript(VERSION_6_GALLERIES + VERSION_5_PHOTOS + "PRAGMA user_version = 5;")
    raw.close()

    def shape(path):
        conn = db.connect(path)
        columns = {
            (table, *tuple(row)[1:5]) for table in ("photos", "galleries", "settings")
            for row in conn.execute(f"PRAGMA table_info({table})")
        }
        indexes = {tuple(row)[1:] for row in conn.execute("PRAGMA index_list(photos)")}
        conn.close()
        return columns, indexes

    assert shape(config.database) == shape(tmp_path / "new.db")
