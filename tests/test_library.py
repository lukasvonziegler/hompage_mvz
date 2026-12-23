import sqlite3

import pytest
from conftest import jpeg

from gallery import db, library


def test_import_folder(conn, config, source):
    (source / "sub").mkdir()
    first = jpeg(color="red", taken="2017:07:14 10:20:30", camera="Canon\0\0",
                 lens="EF 100mm\0\0\0")
    (source / "a.jpg").write_bytes(first)
    (source / "sub" / "B.JPG").write_bytes(jpeg(color="blue"))
    (source / "copy.jpeg").write_bytes(first)
    (source / "broken.jpg").write_bytes(first[: len(first) // 2])
    (source / "raw.CR2").write_bytes(b"x")
    (source / ".DS_Store").write_bytes(b"x")
    before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}

    result = library.import_folder(conn, config, source)

    assert (len(result.imported), len(result.duplicates)) == (2, 1)
    assert result.skipped == ["raw.CR2"]
    assert [name for name, _ in result.failed] == ["broken.jpg"]
    assert {p: p.read_bytes() for p in source.rglob("*") if p.is_file()} == before

    dated, undated = db.list_photos(conn)
    assert dated["taken_at"] == "2017-07-14T10:20:30"
    assert (dated["camera"], dated["lens"]) == ("Canon", "EF 100mm")
    assert undated["taken_at"] is None
    assert dated["published"] == undated["published"] == 0
    assert library.original_path(config, dated).read_bytes() == first
    assert len(list(config.originals.iterdir())) == 2

    again = library.import_folder(conn, config, source)
    assert (len(again.imported), len(again.duplicates)) == (0, 3)


def test_invalid_date_becomes_none(conn, config):
    library.import_bytes(conn, config, jpeg(taken="0000:00:00 00:00:00"), "a.jpg")
    assert db.list_photos(conn)[0]["taken_at"] is None


def test_rotated_photo_has_upright_dimensions(conn, config):
    library.import_bytes(conn, config, jpeg((300, 200), orientation=6), "a.jpg")
    photo = db.list_photos(conn)[0]
    assert (photo["width"], photo["height"]) == (200, 300)


def test_uploaded_name_cannot_leave_the_library(conn, config):
    library.import_bytes(conn, config, jpeg(), "../../evil.jpg")
    photo = db.list_photos(conn)[0]
    assert photo["original_name"] == "evil.jpg"
    assert library.original_path(config, photo).parent == config.originals


def test_library_cannot_import_itself(conn, config):
    config.create_library()
    with pytest.raises(ValueError):
        library.import_folder(conn, config, config.originals)


def test_delete_keeps_original_in_trash(conn, config):
    data = jpeg()
    library.import_bytes(conn, config, data, "a.jpg")
    photo = db.list_photos(conn)[0]
    db.set_gallery(conn, [photo["id"]], db.create_gallery(conn, "Berg"))
    library.arrange_originals(conn, config)

    assert library.delete_photos(conn, config, [photo["id"], 999]) == 1

    assert db.list_photos(conn) == []
    assert db.list_galleries(conn)[0]["photos"] == 0
    assert [p.read_bytes() for p in config.trash.iterdir()] == [data]
    assert not list(config.originals.rglob("*.jpg"))
    assert not list(config.thumbs.iterdir())
    assert library.import_bytes(conn, config, data, "a.jpg").imported == ["a.jpg"]


def test_import_into_a_gallery(conn, config, source):
    berg = db.create_gallery(conn, "Berg")
    (source / "a.jpg").write_bytes(jpeg(color="red"))
    library.import_folder(conn, config, source, gallery_id=berg)
    library.import_bytes(conn, config, jpeg(color="blue"), "b.jpg", berg)
    assert [(p["gallery_id"], p["published"]) for p in db.list_photos(conn)] == [
        (berg, 0), (berg, 0)
    ]
    assert len(list((config.originals / "berg").iterdir())) == 2


def test_missing_thumbnail_is_recreated(conn, config):
    library.import_bytes(conn, config, jpeg(), "a.jpg")
    photo = db.list_photos(conn)[0]
    library.thumb_path(config, photo["key"]).unlink()
    assert library.get_thumbnail(config, photo).exists()


def test_newer_database_is_refused(config):
    config.library.mkdir()
    raw = sqlite3.connect(config.database)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(RuntimeError):
        db.connect(config.database)


@pytest.mark.parametrize("exposure, expected", [
    ((1 / 60, 4.0, 800, 10.0), ("1/60 s", "f/4", "800", "10 mm")),
    ((0.25, 5.6, 100, 4.25), ("1/4 s", "f/5.6", "100", "4.2 mm")),
    ((1 / 3, 22.0, 100, 16.0), ("0.3 s", "f/22", "100", "16 mm")),
    ((30.0, 9.0, 100, 22.0), ("30 s", "f/9", "100", "22 mm")),
    ((0.0, 0.0, 0, 0.0), (None, None, None, None)),
])
def test_exposure(conn, config, exposure, expected):
    library.import_bytes(conn, config, jpeg(exposure=exposure), "a.jpg")
    photo = db.list_photos(conn)[0]
    assert tuple(photo[name] for name in db.EXPOSURE_COLUMNS) == expected
