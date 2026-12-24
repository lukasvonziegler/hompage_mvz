import pytest
from conftest import jpeg

from gallery import db, library


@pytest.fixture
def ids(conn, config):
    for color in ("red", "green", "blue"):
        library.import_bytes(conn, config, jpeg(color=color), f"{color}.jpg")
    return [photo["id"] for photo in db.list_photos(conn)]


def folders(config):
    """Number of originals in each folder below originals/."""
    result = {
        path.name: len(list(path.iterdir()))
        for path in config.originals.iterdir() if path.is_dir()
    }
    return result | {"": sum(p.is_file() for p in config.originals.iterdir())}


def test_umlauts_ignore_case_and_unicode_form(conn):
    db.create_gallery(conn, " Vögel  im Winter")
    for same in ("VÖGEL IM WINTER", "vo\u0308gel im winter"):
        with pytest.raises(db.GalleryExists):
            db.create_gallery(conn, same)
    assert [(g["name"], g["slug"]) for g in db.list_galleries(conn)] == [
        ("Vögel im Winter", "voegel-im-winter")
    ]


def test_slugs_are_unique_and_safe_folder_names(conn):
    for name in ("Käse", "Kaese", "???", "../..", "x" * 500):
        db.create_gallery(conn, name)
    assert sorted(g["slug"] for g in db.list_galleries(conn)) == [
        "galerie", "galerie-2", "kaese", "kaese-2", "x" * 80
    ]


def test_order_is_chosen_by_the_user(conn):
    def names():
        return "".join(g["name"] for g in db.list_galleries(conn))

    c, a, b = (db.create_gallery(conn, name) for name in "CAB")
    assert names() == "CAB"
    db.order_galleries(conn, [b, c, a])
    assert names() == "BCA"
    for wrong in ([b, c], [b, c, a, 999], [a, a, b, c], [a, a, b], []):
        with pytest.raises(db.OutdatedOrder):
            db.order_galleries(conn, wrong)
    assert names() == "BCA"
    db.rename_gallery(conn, c, "X")
    db.create_gallery(conn, "D")
    assert names() == "BXAD"
    db.merge_galleries(conn, b, a)
    assert names() == "XAD"
    db.delete_gallery(conn, a)
    db.create_gallery(conn, "A")
    assert names() == "XDA"


def test_folders_follow_the_galleries(conn, config, ids):
    berg = db.create_gallery(conn, "Berg")
    see = db.create_gallery(conn, "See")
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 3, "berg": 0, "see": 0}

    db.set_gallery(conn, ids[:2], berg)
    db.set_gallery(conn, ids[1:], see)  # the second photo changes gallery
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 0, "berg": 1, "see": 2}

    db.rename_gallery(conn, see, "Zürichsee")
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 0, "berg": 1, "zuerichsee": 2}

    db.merge_galleries(conn, berg, see)
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 0, "zuerichsee": 3}

    db.set_published(conn, ids, True)
    db.delete_gallery(conn, see)
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 3}
    assert len(db.list_photos(conn, state="draft")) == 3
    assert library.arrange_originals(conn, config) == 0


def test_merging_keeps_a_description(conn):
    ids = [db.create_gallery(conn, name) for name in "ABC"]
    db.describe_gallery(conn, ids[0], "from A")
    db.merge_galleries(conn, ids[0], ids[1])
    assert db.find_gallery(conn, "B")["description"] == "from A"
    db.describe_gallery(conn, ids[2], "from C")
    db.merge_galleries(conn, ids[2], ids[1])
    assert db.find_gallery(conn, "B")["description"] == "from A"
    db.merge_galleries(conn, 999, ids[1])
    assert db.find_gallery(conn, "B")["description"] == "from A"


def test_two_galleries_can_swap_names(conn, config, ids):
    first, second = db.create_gallery(conn, "A"), db.create_gallery(conn, "B")
    db.set_gallery(conn, ids[:1], first)
    db.set_gallery(conn, ids[1:], second)
    library.arrange_originals(conn, config)
    db.rename_gallery(conn, first, "C")
    db.rename_gallery(conn, second, "A")
    db.rename_gallery(conn, first, "B")
    library.arrange_originals(conn, config)
    assert folders(config) == {"": 0, "a": 2, "b": 1}


def test_interrupted_move_is_finished_later(conn, config, ids, monkeypatch):
    db.set_gallery(conn, ids, db.create_gallery(conn, "Berg"))
    replace, moves = type(config.originals).replace, []

    def failing(self, target):
        if moves:
            raise OSError("interrupted")
        moves.append(target)
        return replace(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(type(config.originals), "replace", failing)
        with pytest.raises(OSError):
            library.arrange_originals(conn, config)
    assert folders(config) == {"": 2, "berg": 1}
    for photo in db.list_photos(conn):  # still found meanwhile
        assert library.find_original(config, photo).exists()
    assert library.arrange_originals(conn, config) == 2
    assert folders(config) == {"": 0, "berg": 3}


def test_unknown_files_and_folders_are_kept(conn, config, ids):
    (config.originals / "mine").mkdir()
    (config.originals / "mine" / "notes.txt").write_text("keep")
    (config.originals / "old").mkdir()
    (config.originals / "old" / ".DS_Store").write_text("x")
    library.arrange_originals(conn, config)
    assert (config.originals / "mine" / "notes.txt").exists()
    assert not (config.originals / "old").exists()


def test_publishing_needs_a_gallery(conn, ids):
    berg = db.create_gallery(conn, "Berg")
    db.set_gallery(conn, ids[:2], berg)
    with pytest.raises(db.NoGallery):
        db.set_published(conn, ids, True)
    assert db.list_photos(conn, state="published") == []
    db.set_published(conn, ids[:2], True)
    db.set_gallery(conn, ids[:1], None)
    assert [p["id"] for p in db.list_photos(conn, state="published")] == ids[1:2]


def test_filters(conn, ids):
    berg = db.create_gallery(conn, "Berg")
    db.set_gallery(conn, ids[:2], berg)
    db.set_published(conn, ids[:1], True)

    def found(**filters):
        return [p["id"] for p in db.list_photos(conn, **filters)]

    assert found(gallery_id=berg) == ids[:2]
    assert found(gallery_id=berg, state="draft") == ids[1:2]
    assert found(state="unassigned") == ids[2:]
    assert found(state="published") == ids[:1]
    assert found(state="undated") == ids


def test_covers_stay_unique_and_in_their_gallery(conn, config):
    ids = []
    for color in ("red", "green", "blue"):
        library.import_bytes(conn, config, jpeg(color=color), f"{color}.jpg")
        ids.append(conn.execute("SELECT MAX(id) FROM photos").fetchone()[0])
    first, second, third = ids
    berg, see, tal = (db.create_gallery(conn, name) for name in ("Berg", "See", "Tal"))

    def choose(*photo_ids):
        with conn:
            conn.executemany("UPDATE photos SET cover = 1 WHERE id = ?", [(i,) for i in photo_ids])

    def covers():
        return {photo["id"]: photo["gallery_id"] for photo in db.chosen_photos(conn)}

    db.set_gallery(conn, [first], berg)
    db.set_gallery(conn, [second, third], see)
    choose(first, second)
    db.set_gallery(conn, [first], berg)
    assert covers() == {first: berg, second: see}
    db.merge_galleries(conn, see, berg)
    assert covers() == {first: berg}
    db.merge_galleries(conn, berg, tal)
    assert covers() == {first: tal}
    db.set_gallery(conn, [first], None)
    assert covers() == {}
    choose(second)
    db.delete_gallery(conn, tal)
    assert covers() == {}
