import io
import json

import pytest
from conftest import jpeg
from PIL import Image, ImageCms

from gallery import builder, db, images, library, settings


def add(conn, config, name, *, published=True, gallery="Alle", **options):
    library.import_bytes(conn, config, jpeg(**options), name)
    photo = next(p for p in db.list_photos(conn) if p["original_name"] == name)
    found = db.find_gallery(conn, gallery)
    gallery_id = found["id"] if found else db.create_gallery(conn, gallery)
    db.set_gallery(conn, [photo["id"]], gallery_id)
    library.arrange_originals(conn, config)
    db.set_published(conn, [photo["id"]], published)
    return db.get_photo(conn, photo["key"])


def dist_text(config):
    return "".join(
        p.name + (p.read_text() if p.suffix != ".webp" else "")
        for p in config.dist.rglob("*") if p.is_file()
    )


def test_drafts_and_private_fields_stay_local(conn, config):
    public = add(conn, config, "geheim-name.jpg", color="red", gallery="Offen",
                 taken="2017:07:14 10:20:30", camera="Cam", lens="Lens")
    draft = add(conn, config, "entwurf.jpg", published=False, gallery="Privat")
    db.describe_gallery(conn, public["gallery_id"], "Text")
    db.describe_gallery(conn, draft["gallery_id"], "Privater Text")
    result = builder.build(conn, config)
    assert (result.photos, result.failed) == (1, [])

    data = json.loads((config.dist / "photos.json").read_text())
    assert data["galleries"] == [
        {"slug": "offen", "name": "Offen", "description": "Text", "cover": None}
    ]
    assert set(data["photos"][0]) == {
        "key", "title", "description", "date", "camera", "lens", "exposure_time",
        "aperture", "iso", "focal_length", "gallery", "width", "height", "images"
    }
    assert (data["photos"][0]["camera"], data["photos"][0]["lens"]) == ("Cam", "Lens")
    assert data["photos"][0]["date"] == "2017-07-14"
    text = dist_text(config)
    assert public["key"] in text
    for private in (draft["key"], "entwurf", "Privat", "privat", "geheim", "Geheim", "10:20"):
        assert private not in text


def test_galleries_are_in_the_chosen_order(conn, config):
    ids = [
        add(conn, config, f"{name}.jpg", color=color, gallery=name, published=name != "Entwurf")
        ["gallery_id"]
        for name, color in (("Berg", "red"), ("Entwurf", "green"), ("See", "blue"), ("Tal", "pink"))
    ]
    db.order_galleries(conn, [ids[3], ids[1], ids[0], ids[2]])
    builder.build(conn, config)
    data = json.loads((config.dist / "photos.json").read_text())
    assert [gallery["name"] for gallery in data["galleries"]] == ["Tal", "Berg", "See"]


def test_images_carry_no_metadata(conn, config):
    add(conn, config, "a.jpg", taken="2017:07:14 10:20:30", camera="Cam",
        icc=ImageCms.ImageCmsProfile(images.SRGB).tobytes())
    builder.build(conn, config)
    files = list((config.dist / "img").iterdir())
    assert files
    for path in files:
        with Image.open(path) as image:
            assert not image.getexif()
            assert not {"exif", "icc_profile", "xmp"} & set(image.info)


def test_foreign_colour_profile_is_converted():
    # LAB primaries are far from sRGB; a different-gamma profile must change values.
    buffer = Image.new("RGB", (8, 8), (200, 100, 50))
    buffer.info["icc_profile"] = _adobe_like_profile()
    red, green, blue = images.to_srgb(buffer).getpixel((0, 0))
    # Adobe RGB (200, 100, 50) is a more saturated red in sRGB.
    assert red > 215 and abs(green - 100) < 8 and blue < 50


def _adobe_like_profile() -> bytes:
    """Minimal matrix profile with the Adobe RGB (1998) primaries, gamma 2.2."""
    import struct

    def fixed(value):
        return struct.pack(">i", round(value * 65536))

    def xyz(*values):
        return b"XYZ \0\0\0\0" + b"".join(map(fixed, values))

    curve = b"curv\0\0\0\0" + struct.pack(">IH", 1, round(2.19921875 * 256)) + b"\0\0"
    text = b"desc\0\0\0\0" + struct.pack(">I", 5) + b"Test\0" + b"\0" * 79
    tags = {
        b"desc": text,
        b"cprt": b"text\0\0\0\0None\0\0\0\0",
        b"wtpt": xyz(0.9642, 1.0, 0.8249),
        b"rXYZ": xyz(0.60974, 0.31111, 0.01947),
        b"gXYZ": xyz(0.20528, 0.62567, 0.06087),
        b"bXYZ": xyz(0.14919, 0.06322, 0.74457),
        b"rTRC": curve, b"gTRC": curve, b"bTRC": curve,
    }
    offset = 128 + 4 + 12 * len(tags)
    table, body = struct.pack(">I", len(tags)), b""
    for name, content in tags.items():
        content += b"\0" * (-len(content) % 4)
        table += name + struct.pack(">II", offset + len(body), len(content))
        body += content
    header = (
        struct.pack(">I", offset + len(body)) + b"\0\0\0\0" + b"\x02\x10\0\0"
        + b"mntrRGB XYZ " + struct.pack(">6H", 2020, 1, 1, 0, 0, 0) + b"acsp"
        + b"\0" * 28 + fixed(0.9642) + fixed(1.0) + fixed(0.8249)
    )
    return header.ljust(128, b"\0") + table + body


@pytest.mark.parametrize("size, expected", [
    ((300, 200), [300]),
    ((400, 200), [400]),
    ((1000, 1500), [400, 800, 1500]),
    ((2400, 1600), [400, 800, 1600, 2400]),
    ((6000, 4000), [400, 800, 1600, 2400]),
])
def test_never_enlarged(size, expected):
    assert images.target_sizes(*size) == expected


def test_image_files_match_the_data(conn, config):
    add(conn, config, "tall.jpg", size=(600, 901), orientation=1)
    add(conn, config, "turned.jpg", size=(900, 600), orientation=6)
    builder.build(conn, config)
    data = json.loads((config.dist / "photos.json").read_text())
    for photo in data["photos"]:
        for entry in photo["images"]:
            with Image.open(config.dist / entry["src"]) as image:
                assert image.width == entry["width"]
                assert image.height > image.width


def test_second_build_and_unpublishing(conn, config):
    photo = add(conn, config, "a.jpg", color="red")
    add(conn, config, "b.jpg", color="blue")
    assert builder.build(conn, config).rendered == 2
    assert builder.build(conn, config).rendered == 0

    foreign = [config.dist / "img" / "notes.webp", config.dist / "CNAME"]
    for path in foreign:
        path.write_text("keep")
    db.set_published(conn, [photo["id"]], False)
    result = builder.build(conn, config)
    assert (result.photos, result.removed) == (1, 1)
    assert not list((config.dist / "img").glob(f"{photo['key']}*"))
    assert all(path.exists() for path in foreign)


def test_missing_original_is_reported_and_left_out(conn, config):
    photo = add(conn, config, "a.jpg", color="red")
    add(conn, config, "b.jpg", color="blue")
    library.original_path(config, photo).unlink()
    result = builder.build(conn, config)
    assert result.photos == 1
    assert [name for name, _ in result.failed] == ["a.jpg"]


def test_pages_are_complete(conn, config):
    builder.build(conn, config)
    for name in ("index.html", "ueber-mich.html", "galerien.html"):
        page = (config.dist / name).read_text()
        assert "{{" not in page and "style.css?v=" in page
    assert "app.js?v=" in page
    assert "ß" not in dist_text(config)


def test_wallpaper(conn, config):
    home = config.dist / "index.html"
    assert builder.build(conn, config).failed == []  # it is optional
    assert "<img" not in home.read_text()

    data = jpeg((900, 600), camera="GeheimCam")
    library.import_bytes(conn, config, data, "draft.jpg")
    config.wallpaper.write_bytes(data)
    builder.build(conn, config)
    files = sorted(path.name for path in (config.dist / "img").iterdir())
    assert len(files) == 3 and all(name in home.read_text() for name in files)
    # The same photo is a draft in the library, which must not show.
    assert db.list_photos(conn)[0]["key"] not in dist_text(config)
    with Image.open(config.dist / "img" / files[0]) as image:
        assert not image.getexif()

    config.wallpaper.write_bytes(jpeg((300, 200)))
    assert builder.build(conn, config).removed == 3
    config.wallpaper.write_bytes(b"broken")
    result = builder.build(conn, config)
    assert [name for name, _ in result.failed] == ["wallpaper.jpg"]
    assert "<img" not in home.read_text()


def test_about_page(conn, config):
    settings.save_texts(conn, site_title="T", home_text="", about_text="Eins <b>\n\nZwei")
    about = config.dist / "ueber-mich.html"
    assert builder.build(conn, config).failed == []  # the picture is optional
    assert "<img" not in about.read_text()
    assert "Eins &lt;b&gt;\n\nZwei" in about.read_text()

    data = jpeg((600, 900), camera="GeheimCam")
    library.import_bytes(conn, config, data, "draft.jpg")
    config.about_image.write_bytes(data)
    builder.build(conn, config)
    files = sorted(path.name for path in (config.dist / "img").iterdir())
    assert len(files) == 3 and all(name in about.read_text() for name in files)
    assert db.list_photos(conn)[0]["key"] not in dist_text(config)
    with Image.open(config.dist / "img" / files[0]) as image:
        assert not image.getexif()
    assert builder.build(conn, config).removed == 0

    config.about_image.write_bytes(b"broken")
    result = builder.build(conn, config)
    assert [name for name, _ in result.failed] == ["about_image.jpg"]
    assert "<img" not in about.read_text()


@pytest.mark.parametrize("size, ratio, position, expected", [
    ((300, 200), None, 0.5, None),
    ((300, 200), "3:2", 0.5, None),
    ((301, 200), "3:2", 0.5, (0, 0, 300, 200)),
    ((400, 200), "3:4", 0, (0, 0, 150, 200)),
    ((400, 200), "3:4", 1, (250, 0, 400, 200)),
    ((200, 400), "4:3", 0.5, (0, 125, 200, 275)),
    ((400, 200), "4:0.5", 0.5, (0, 75, 400, 125)),
    ((10, 10), "20:1", 1, (0, 9, 10, 10)),
])
def test_crop_box(size, ratio, position, expected):
    assert images.crop_box(*size, ratio, position) == expected


def test_crop_replaces_the_whole_photo_on_the_site(conn, config):
    picture = Image.new("RGB", (900, 600), "red")
    picture.paste("blue", (450, 0, 900, 600))
    buffer = io.BytesIO()
    # Stored on its side, so the crop must apply to the upright photo.
    exif = Image.Exif()
    exif[0x0112] = 6
    picture.rotate(90, expand=True).save(buffer, "JPEG", exif=exif)
    library.import_bytes(conn, config, buffer.getvalue(), "a.jpg", db.create_gallery(conn, "Alle"))
    photo = db.list_photos(conn)[0]
    assert (photo["width"], photo["height"]) == (900, 600)
    db.set_published(conn, [photo["id"]], True)

    def build(ratio, position):
        with conn:
            conn.execute("UPDATE photos SET crop_ratio = ?, crop_position = ?", (ratio, position))
        builder.build(conn, config)
        exported = json.loads((config.dist / "photos.json").read_text())["photos"][0]
        names = {entry["src"].removeprefix("img/") for entry in exported["images"]}
        assert {path.name for path in (config.dist / "img").iterdir()} == names  # no old ones
        with Image.open(config.dist / exported["images"][-1]["src"]) as image:
            assert image.size == (exported["width"], exported["height"])
            return image.size, image.convert("RGB").getpixel((image.width // 2, 300))

    assert build(None, 0.5)[0] == (900, 600)
    size, (red, _, blue) = build("3:4", 0)
    assert size == (450, 600) and red > 200 and blue < 50
    size, (red, _, blue) = build("3:4", 1)
    assert size == (450, 600) and blue > 200 and red < 50
    assert build(None, 0.5)[0] == (900, 600)


def test_chosen_cover_and_wallpaper(conn, config):
    chosen = add(conn, config, "a.jpg", size=(900, 600), color="red")
    add(conn, config, "b.jpg", color="blue")
    config.wallpaper.write_bytes(jpeg((500, 300)))
    with conn:
        conn.execute(
            "UPDATE photos SET cover = 1, wallpaper = 1, crop_ratio = '1:1' WHERE id = ?",
            (chosen["id"],),
        )

    def build():
        builder.build(conn, config)
        data = json.loads((config.dist / "photos.json").read_text())
        return data["galleries"][0]["cover"], (config.dist / "index.html").read_text()

    cover, home = build()
    assert cover == chosen["key"]
    assert f"img/{chosen['key']}" in home and "600w" in home  # cropped
    assert len(list((config.dist / "img").iterdir())) == 3  # wallpaper.jpg is not used

    # As a draft it must disappear everywhere, and the file is used again.
    db.set_published(conn, [chosen["id"]], False)
    cover, home = build()
    assert cover is None and "500w" in home
    assert chosen["key"] not in dist_text(config)
