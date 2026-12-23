import pytest
from conftest import jpeg

from gallery import db, library


@pytest.fixture
def ids(conn, config):
    for color in ("red", "green", "blue"):
        library.import_bytes(conn, config, jpeg(color=color), f"{color}.jpg")
    return [photo["id"] for photo in db.list_photos(conn)]


def names(conn, photo_id):
    return [tag["name"] for tag in db.tags_by_photo(conn).get(photo_id, [])]


def tag_id(conn, name):
    return db.find_tag(conn, name)["id"]


def test_umlauts_ignore_case_and_unicode_form(conn, ids):
    db.add_tags(conn, ids, ["Vögel"])
    db.add_tags(conn, ids, ["VÖGEL", "vo\u0308gel", "  vögel "])
    assert [(t["name"], t["slug"], t["photos"]) for t in db.list_tags(conn)] == [
        ("Vögel", "voegel", 3)
    ]


def test_split_names():
    assert db.split_names(" Berg, , berg,Neuer  Schnee ,") == ["Berg", "Neuer Schnee"]


def test_slugs_stay_unique(conn, ids):
    db.add_tags(conn, ids, ["Käse", "Kaese", "???"])
    assert sorted(t["slug"] for t in db.list_tags(conn)) == ["kaese", "kaese-2", "tag"]


def test_remove(conn, ids):
    db.add_tags(conn, ids, ["Berg", "See"])
    db.remove_tags(conn, ids[:1], ["berg", "unknown"])
    assert names(conn, ids[0]) == ["See"]
    assert names(conn, ids[1]) == ["Berg", "See"]


def test_rename(conn, ids):
    db.add_tags(conn, ids, ["berg", "See"])
    db.rename_tag(conn, tag_id(conn, "berg"), "Berg")
    assert db.find_tag(conn, "berg")["name"] == "Berg"
    assert db.find_tag(conn, "berg")["slug"] == "berg"
    with pytest.raises(db.TagExists):
        db.rename_tag(conn, tag_id(conn, "berg"), "SEE")


def test_merge_without_double_entries(conn, ids):
    db.add_tags(conn, ids[:2], ["Berge"])
    db.add_tags(conn, ids[1:], ["Berg"])
    db.merge_tags(conn, tag_id(conn, "Berge"), tag_id(conn, "Berg"))
    assert [(t["name"], t["photos"]) for t in db.list_tags(conn)] == [("Berg", 3)]
    db.merge_tags(conn, tag_id(conn, "Berg"), tag_id(conn, "Berg"))
    assert db.list_tags(conn)[0]["photos"] == 3


def test_delete(conn, ids):
    db.add_tags(conn, ids, ["Berg"])
    db.delete_tag(conn, tag_id(conn, "Berg"))
    assert db.list_tags(conn) == [] and len(db.list_photos(conn)) == 3


def test_filters(conn, ids):
    db.add_tags(conn, ids[:1], ["Berg"])
    db.set_published(conn, ids[:2], True)

    def found(**filters):
        return [p["id"] for p in db.list_photos(conn, **filters)]

    assert found(tag_id=tag_id(conn, "Berg")) == ids[:1]
    assert found(state="untagged") == ids[1:]
    assert found(state="draft") == ids[2:]
    assert found(state="published") == ids[:2]
    assert found(state="undated") == ids
