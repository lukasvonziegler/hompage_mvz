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


def wait_for_job(client):
    for _ in range(200):
        job = client.get("/job").json
        if not job["running"]:
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_foreign_requests_are_rejected(client, photos, conn):
    body = {"ids": [photos[0]["id"]], "action": "publish"}
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    for headers in ({}, {"Origin": "http://evil.example"}, {"Origin": "null"}):
        assert client.post("/photos/bulk", json=body, headers=headers).status_code == 403
    assert db.list_photos(conn, state="published") == []
    assert client.post("/photos/bulk", json=body, headers=LOCAL).status_code == 200
    assert len(db.list_photos(conn, state="published")) == 1


def test_bulk_actions(client, photos, conn, config):
    ids = [photo["id"] for photo in photos]

    def bulk(action, tags=""):
        response = client.post(
            "/photos/bulk", json={"ids": ids, "action": action, "tags": tags},
            headers=LOCAL,
        )
        assert response.status_code == 200, response.text

    bulk("add", "Berg, See")
    bulk("remove", "berg")
    assert [t["photos"] for t in db.list_tags(conn)] == [0, 3]
    bulk("publish")
    bulk("unpublish")
    assert len(db.list_photos(conn, state="draft")) == 3
    bulk("delete")
    assert db.list_photos(conn) == [] and len(list(config.trash.iterdir())) == 3


@pytest.mark.parametrize("body", [
    None, [], {"ids": "1", "action": "delete"}, {"ids": [1], "action": "explode"},
    {"ids": [], "action": "delete"}, {"ids": [1], "action": "add", "tags": " , "},
])
def test_invalid_bulk_requests(client, photos, conn, body):
    assert client.post("/photos/bulk", json=body, headers=LOCAL).status_code == 400
    assert len(db.list_photos(conn)) == 3


def test_edit_photo_keeps_time_and_navigates(client, photos, conn):
    first, second, _ = photos
    form = {"title": " <b>Hallo</b> ", "description": "Text", "date": "2020-01-03",
            "tags": "Berg", "published": "1", "then": "next"}
    response = client.post(f"/photo/{first['key']}?state=untagged", data=form, headers=LOCAL)
    assert response.location == f"/photo/{second['key']}?state=untagged"
    saved = db.get_photo(conn, first["key"])
    assert saved["title"] == "<b>Hallo</b>" and saved["published"] == 1
    assert saved["taken_at"] == "2020-01-03T12:00:00"
    page = client.get(f"/photo/{first['key']}").text
    assert "&lt;b&gt;Hallo" in page and "<b>Hallo" not in page

    client.post(f"/photo/{first['key']}", data=form | {"date": "2021-05-06"}, headers=LOCAL)
    assert db.get_photo(conn, first["key"])["taken_at"] == "2021-05-06"
    client.post(f"/photo/{first['key']}", data=form | {"date": ""}, headers=LOCAL)
    assert db.get_photo(conn, first["key"])["taken_at"] is None
    bad = client.post(f"/photo/{first['key']}", data=form | {"date": "x"}, headers=LOCAL)
    assert bad.status_code == 400


def test_photo_outside_the_filter_still_has_neighbours(client, photos, conn):
    db.add_tags(conn, [photos[1]["id"]], ["Berg"])
    page = client.get(f"/photo/{photos[1]['key']}?state=untagged").text
    assert f"/photo/{photos[0]['key']}?" in page
    assert f"/photo/{photos[2]['key']}?" in page


def test_tag_pages(client, photos, conn):
    db.add_tags(conn, [photos[0]["id"]], ["Berg"])
    db.add_tags(conn, [photos[1]["id"]], ["Berge"])
    berge = db.find_tag(conn, "Berge")["id"]
    page = client.post(f"/tags/{berge}/rename", data={"name": "BERG"}, headers=LOCAL)
    assert "already exists" in page.text and len(db.list_tags(conn)) == 2
    berg = db.find_tag(conn, "Berg")["id"]
    client.post(f"/tags/{berge}/merge", data={"target": berg}, headers=LOCAL)
    assert [(t["name"], t["photos"]) for t in db.list_tags(conn)] == [("Berg", 2)]
    client.post(f"/tags/{berg}/delete", headers=LOCAL)
    assert db.list_tags(conn) == []


def test_upload_import_build_preview(client, conn, source):
    upload = {"file": (io.BytesIO(jpeg(color="pink")), "x.jpg")}
    response = client.post("/import/file", data=upload, headers=LOCAL)
    assert response.json["status"] == "imported"
    (source / "y.jpg").write_bytes(jpeg(color="gold"))
    client.post("/import/folder", data={"folder": str(source)}, headers=LOCAL)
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


def test_all_pages_render(client, photos):
    for url in ("/", "/?state=draft", "/?tag=1", "/?tag=abc", "/tags", "/import",
                f"/thumb/{photos[0]['key']}", f"/original/{photos[0]['key']}"):
        assert client.get(url).status_code == 200, url
    assert client.get("/photo/unknown").status_code == 404
