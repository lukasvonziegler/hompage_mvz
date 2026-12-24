import io
import time

import pytest
from conftest import jpeg

from gallery import db, library
from gallery.admin import create_app

LOCAL = {"Origin": "http://localhost"}


@pytest.fixture
def client(config):
    return create_app(config).test_client()


@pytest.fixture
def photos(conn, config):
    for number, color in enumerate(("red", "green", "blue"), 1):
        library.import_bytes(
            conn, config, jpeg(color=color, taken=f"2020:01:0{number} 12:00:00"),
            f"{color}.jpg",
        )
    return db.list_photos(conn)


@pytest.fixture
def berg(conn):
    return db.create_gallery(conn, "Berg")


def wait_for_job(client):
    for _ in range(200):
        job = client.get("/job").json
        if not job["running"]:
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_foreign_requests_are_rejected(client, photos, conn, berg):
    db.set_gallery(conn, [photos[0]["id"]], berg)
    body = {"ids": [photos[0]["id"]], "action": "publish"}
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    for headers in ({}, {"Origin": "http://evil.example"}, {"Origin": "null"}):
        assert client.post("/photos/bulk", json=body, headers=headers).status_code == 403
    assert db.list_photos(conn, state="published") == []
    assert client.post("/photos/bulk", json=body, headers=LOCAL).status_code == 200
    assert len(db.list_photos(conn, state="published")) == 1


def test_bulk_actions(client, photos, conn, config, berg):
    ids = [photo["id"] for photo in photos]

    def bulk(action, status=200, **values):
        response = client.post(
            "/photos/bulk", json={"ids": ids, "action": action} | values, headers=LOCAL
        )
        assert response.status_code == status, response.text

    bulk("publish", 400)
    bulk("move", 400, gallery="999")
    bulk("move", gallery=str(berg))
    assert len(list((config.originals / "berg").iterdir())) == 3
    bulk("publish")
    assert len(db.list_photos(conn, state="published")) == 3
    bulk("unpublish")
    bulk("publish")
    bulk("remove")
    assert len(db.list_photos(conn, state="unassigned")) == 3
    assert len(db.list_photos(conn, state="draft")) == 3
    bulk("delete")
    assert db.list_photos(conn) == [] and len(list(config.trash.iterdir())) == 3


@pytest.mark.parametrize("body", [
    None, [], {"ids": "1", "action": "delete"}, {"ids": [1], "action": "explode"},
    {"ids": [], "action": "delete"}, {"ids": [1], "action": "move", "gallery": ""},
])
def test_invalid_bulk_requests(client, photos, conn, body):
    assert client.post("/photos/bulk", json=body, headers=LOCAL).status_code == 400
    assert len(db.list_photos(conn)) == 3


def test_edit_photo_keeps_time_and_navigates(client, photos, conn, config, berg):
    first, second, _ = photos
    form = {"title": " <b>Hallo</b> ", "description": "Text", "date": "2020-01-03",
            "gallery": berg, "published": "1", "then": "next"}
    response = client.post(f"/photo/{first['key']}?state=unassigned", data=form, headers=LOCAL)
    assert response.location == f"/photo/{second['key']}?state=unassigned"
    saved = db.get_photo(conn, first["key"])
    assert saved["title"] == "<b>Hallo</b>" and saved["published"] == 1
    assert saved["gallery_id"] == berg
    assert library.original_path(config, saved).parent.name == "berg"
    assert saved["taken_at"] == "2020-01-03T12:00:00"
    page = client.get(f"/photo/{first['key']}").text
    assert "&lt;b&gt;Hallo" in page and "<b>Hallo" not in page

    client.post(f"/photo/{first['key']}", data=form | {"date": "2021-05-06"}, headers=LOCAL)
    assert db.get_photo(conn, first["key"])["taken_at"] == "2021-05-06"
    client.post(f"/photo/{first['key']}", data=form | {"date": ""}, headers=LOCAL)
    assert db.get_photo(conn, first["key"])["taken_at"] is None
    bad = client.post(f"/photo/{first['key']}", data=form | {"date": "x"}, headers=LOCAL)
    assert bad.status_code == 400
    bad = client.post(f"/photo/{first['key']}", data=form | {"gallery": ""}, headers=LOCAL)
    assert bad.status_code == 400


def test_photo_outside_the_filter_still_has_neighbours(client, photos, conn, berg):
    db.set_gallery(conn, [photos[1]["id"]], berg)
    page = client.get(f"/photo/{photos[1]['key']}?state=unassigned").text
    assert f"/photo/{photos[0]['key']}?" in page
    assert f"/photo/{photos[2]['key']}?" in page


def test_gallery_pages(client, photos, conn, config):
    def post(path, **data):
        return client.post(f"/galleries{path}", data=data, headers=LOCAL)

    assert post("", name="  ").status_code == 400
    assert post("", name="Berg").status_code == 302
    assert (config.originals / "berg").is_dir()
    assert "already exists" in post("", name="BERG").text
    post("", name="Berge")
    berg, berge = (db.find_gallery(conn, name)["id"] for name in ("Berg", "Berge"))
    db.set_gallery(conn, [photos[0]["id"]], berg)
    db.set_gallery(conn, [photos[1]["id"]], berge)
    assert "Merge “Berge” into it" in post(f"/{berge}/rename", name="BERG").text
    assert len(db.list_galleries(conn)) == 2
    assert post(f"/{berge}/merge", target="999").status_code == 400
    post(f"/{berge}/merge", target=berg)
    assert [(g["name"], g["photos"]) for g in db.list_galleries(conn)] == [("Berg", 2)]
    post(f"/{berg}/description", description=" Eins\r\n<b>Zwei</b> ")
    assert db.find_gallery(conn, "Berg")["description"] == "Eins\n<b>Zwei</b>"
    assert "&lt;b&gt;Zwei" in client.get("/galleries").text
    assert post("/999/description", description="x").status_code == 400
    post(f"/{berg}/rename", name="Alpen")
    assert len(list((config.originals / "alpen").iterdir())) == 2
    post(f"/{berg}/delete")
    assert db.list_galleries(conn) == [] and len(db.list_photos(conn)) == 3


def test_order_of_galleries(client, conn):
    first, second = db.create_gallery(conn, "Berg"), db.create_gallery(conn, "See")

    def post(body, headers=LOCAL):
        return client.post("/galleries/order", json=body, headers=headers).status_code

    assert post({"ids": [second, first]}, {}) == 403
    for invalid in (None, [], {}, {"ids": "1"}, {"ids": [str(first), second]}):
        assert post(invalid) == 400
    assert post({"ids": [first]}) == 409
    assert [g["id"] for g in db.list_galleries(conn)] == [first, second]
    assert post({"ids": [second, first]}) == 200
    page = client.get("/galleries").text
    assert page.index("Move See up") < page.index("Move Berg up")


def test_upload_import_build_preview(client, conn, source, berg):
    upload = {"file": (io.BytesIO(jpeg(color="pink")), "x.jpg"), "gallery": berg}
    response = client.post("/import/file", data=upload, headers=LOCAL)
    assert response.json["status"] == "imported"
    (source / "y.jpg").write_bytes(jpeg(color="gold"))
    client.post("/import/folder", data={"folder": str(source), "gallery": berg}, headers=LOCAL)
    assert "1 imported" in wait_for_job(client)["message"]

    db.set_published(conn, [p["id"] for p in db.list_photos(conn)], True)
    client.post("/build", headers=LOCAL)
    assert "2 photos on the site" in wait_for_job(client)["message"]
    assert client.get("/preview/").status_code == 200
    assert len(client.get("/preview/photos.json").json["photos"]) == 2


def test_failed_job_reports_the_error(client):
    client.post("/import/folder", data={"folder": "/does/not/exist"}, headers=LOCAL)
    job = wait_for_job(client)
    assert job["failed"] and "Not a folder" in job["message"]


def test_all_pages_render(client, photos, berg):
    for url in ("/", "/?state=draft", "/?gallery=1", "/?gallery=abc", "/galleries", "/import",
                f"/thumb/{photos[0]['key']}", f"/original/{photos[0]['key']}"):
        assert client.get(url).status_code == 200, url
    assert client.get("/photo/unknown").status_code == 404


def test_photo_format(client, photos, conn):
    url = f"/photo/{photos[0]['key']}"

    def save(status=302, **data):
        assert client.post(url, data=data, headers=LOCAL).status_code == status
        photo = db.get_photo(conn, photos[0]["key"])
        return photo["crop_ratio"], photo["crop_position"]

    assert save() == (None, 0.5)
    assert save(ratio="4:3", crop_position="0.25") == ("4:3", 0.25)
    custom = {"ratio": "custom", "ratio_width": "2.350", "ratio_height": "1"}
    assert save(**custom) == ("2.35:1", 0.5)
    page = client.get(url).text
    assert 'value="2.35"' in page and '<option value="custom" selected>' in page
    for bad in (
        {"ratio": "5:4"}, {"ratio": "3:2", "crop_position": "nan"},
        {"ratio": "3:2", "crop_position": "2"}, custom | {"ratio_height": ""},
        custom | {"ratio_height": "0"}, custom | {"ratio_width": "nan"},
        custom | {"ratio_width": "100"},
    ):
        assert save(400, **bad) == ("2.35:1", 0.5)


def test_choosing_preview_and_wallpaper(client, photos, conn, config, berg):
    first, second, _ = photos
    see = db.create_gallery(conn, "See")

    def save(photo, **data):
        response = client.post(f"/photo/{photo['key']}", data=data, headers=LOCAL)
        assert response.status_code == 302
        return {(p["id"], p["cover"], p["wallpaper"]) for p in db.chosen_photos(conn)}

    def page(photo):
        return client.get(f"/photo/{photo['key']}").text

    assert "data-c" not in page(first)  # nothing to replace
    config.wallpaper.write_bytes(b"x")
    assert "The file assets/wallpaper.jpg" in page(first)
    both = {"cover": "on", "wallpaper": "on"}
    assert save(first, gallery=berg, **both) == {(first["id"], 1, 1)}
    assert "data-c" not in page(first)
    assert 'data-cover="blue.jpg"' in page(second) and "“blue.jpg”" in page(second)
    assert save(second, gallery=berg, **both) == {(second["id"], 1, 1)}
    assert save(first, gallery=see, cover="on") == {(first["id"], 1, 0), (second["id"], 1, 1)}
    assert "Wallpaper</span>" in client.get("/").text
    assert save(first, gallery="", cover="on") == {(second["id"], 1, 1)}  # needs a gallery
    assert save(second, gallery=berg) == set()
    assert config.wallpaper.exists()
