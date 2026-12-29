"""The Site page: texts, wallpaper and About picture."""

import io

import pytest
from conftest import jpeg

from gallery import builder, db, library, settings
from gallery.admin import create_app

LOCAL = {"Origin": "http://localhost"}


@pytest.fixture
def client(config):
    return create_app(config).test_client()


@pytest.fixture
def photo(conn, config):
    library.import_bytes(conn, config, jpeg(color="red"), "rot.jpg")
    photo = db.list_photos(conn)[0]
    db.set_gallery(conn, [photo["id"]], db.create_gallery(conn, "Berg"))
    db.set_published(conn, [photo["id"]], True)
    library.arrange_originals(conn, config)
    return photo


def save(client, status=302, **changes):
    data = {"site_title": "T", "home_text": "H", "about_text": "A"} | changes
    response = client.post("/site", data=data, headers=LOCAL)
    assert response.status_code == status


def upload(client, name, data, status=302):
    response = client.post(
        f"/site/{name}", data={"file": (io.BytesIO(data), "../x.jpg")}, headers=LOCAL
    )
    assert response.status_code == status


def choose(client, photo, **data):
    gallery = {"gallery": photo["gallery_id"] or 1, "published": "on"}
    client.post(f"/photo/{photo['key']}", data=gallery | data, headers=LOCAL)


def home(conn, config):
    assert builder.build(conn, config).failed == []
    return (config.dist / "index.html").read_text()


def test_texts(client, conn, config):
    assert settings.texts(conn) == settings.DEFAULT_TEXTS
    save(client, site_title="  Neuer \n Titel ", home_text="<b>\r\n{{ABOUT_TEXT}}", about_text="")
    assert settings.texts(conn) == {
        "site_title": "Neuer Titel", "home_text": "<b>\n{{ABOUT_TEXT}}", "about_text": ""
    }
    assert "&lt;b&gt;" in client.get("/site").text
    page = home(conn, config)
    assert "<title>Neuer Titel</title>" in page
    assert "<p>&lt;b&gt;\n{{ABOUT_TEXT}}</p>" in page  # neither HTML nor a placeholder

    save(client, 400, site_title=" ")
    assert settings.texts(conn)["site_title"] == "Neuer Titel"
    save(client, **settings.DEFAULT_TEXTS)
    assert db.get_settings(conn) == {}


def test_pictures(client, conn, config):
    config.about_image.write_bytes(jpeg(color="green"))
    first, second = jpeg(color="blue"), jpeg(color="pink", camera="GeheimCam")
    assert "default picture" in client.get("/site").text
    assert "Use default" not in client.get("/site").text
    upload(client, "about_image", b"broken", 400)
    upload(client, "other", first, 404)
    assert not config.site_pictures.exists()

    upload(client, "about_image", first)
    upload(client, "about_image", second)
    assert client.get("/site/about_image").data == second
    assert [p.read_bytes() for p in config.trash.iterdir()] == [first]
    home(conn, config)
    assert "img/" in (config.dist / "ueber-mich.html").read_text()
    assert all(b"GeheimCam" not in p.read_bytes() for p in (config.dist / "img").iterdir())

    client.post("/site/about_image/reset", headers=LOCAL)
    assert client.get("/site/about_image").data == config.about_image.read_bytes()
    assert {p.read_bytes() for p in config.trash.iterdir()} == {first, second}


def test_last_wallpaper_wins(client, conn, config, photo):
    config.wallpaper.write_bytes(jpeg(color="green"))
    choose(client, photo, wallpaper="on")
    assert "the photo “rot.jpg”" in client.get("/site").text
    chosen = home(conn, config)

    upload(client, "wallpaper", jpeg(color="blue"))
    assert db.chosen_photos(conn) == []
    uploaded = home(conn, config)
    assert uploaded != chosen
    assert 'data-current="The uploaded file"' in client.get(f"/photo/{photo['key']}").text

    choose(client, photo, wallpaper="on")
    assert home(conn, config) == chosen
    db.set_published(conn, [photo["id"]], False)
    page = client.get("/site").text
    assert "still a draft" in page and "Now: the uploaded file" in page
    assert home(conn, config) == uploaded

    client.post("/site/wallpaper/reset", headers=LOCAL)
    assert db.chosen_photos(conn) == []
    assert home(conn, config) not in (chosen, uploaded)


def test_foreign_requests_are_rejected(client, conn, config):
    for url in ("/site", "/site/wallpaper", "/site/wallpaper/reset"):
        assert client.post(url, headers={"Origin": "http://evil.example"}).status_code == 403
