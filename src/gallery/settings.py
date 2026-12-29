"""Texts and pictures of the site itself, as set in the admin GUI.

What was never set comes from config.py and assets/.
"""

import hashlib
from pathlib import Path

from . import db, images
from .config import ABOUT_TEXT, HOME_TEXT, SITE_TITLE, Config
from .files import write_atomic

DEFAULT_TEXTS = {
    "site_title": SITE_TITLE,
    "home_text": HOME_TEXT,
    "about_text": ABOUT_TEXT,
}
PICTURES = ("wallpaper", "about_image")


def texts(conn) -> dict[str, str]:
    stored = db.get_settings(conn)
    return {name: stored.get(name, text) for name, text in DEFAULT_TEXTS.items()}


def save_texts(conn, *, site_title: str, home_text: str, about_text: str) -> None:
    """Home and About text may be empty. A default is not stored, so it can still change."""
    title = " ".join(site_title.split())
    if not title:
        raise ValueError("Enter a title")
    values = {
        "site_title": title,
        "home_text": "\n".join(home_text.splitlines()).strip(),
        "about_text": "\n".join(about_text.splitlines()).strip(),
    }
    db.save_settings(conn, {
        name: None if text == DEFAULT_TEXTS[name] else text
        for name, text in values.items()
    })


def uploaded_picture(config: Config, name: str) -> Path:
    return config.site_pictures / f"{name}.jpg"


def picture(config: Config, name: str) -> Path:
    """The uploaded picture, otherwise the default. Neither has to exist."""
    path = uploaded_picture(config, name)
    return path if path.exists() else getattr(config, name)


def save_picture(conn, config: Config, name: str, data: bytes) -> None:
    """Use an uploaded JPEG. As wallpaper it also replaces a chosen photo."""
    try:
        images.open_jpeg(data)
    except Exception:  # Pillow raises many kinds for damaged files
        raise ValueError("This file is not a readable JPEG") from None
    path = uploaded_picture(config, name)
    if path.exists() and path.read_bytes() != data:
        _copy_to_trash(config, path)
    write_atomic(path, data)
    if name == "wallpaper":
        db.clear_wallpaper(conn)


def reset_picture(conn, config: Config, name: str) -> None:
    """Back to the file in assets/."""
    path = uploaded_picture(config, name)
    if path.exists():
        _copy_to_trash(config, path)
        path.unlink()
    if name == "wallpaper":
        db.clear_wallpaper(conn)


def _copy_to_trash(config: Config, path: Path) -> None:
    data = path.read_bytes()
    key = hashlib.sha256(data).hexdigest()[:12]
    write_atomic(config.trash / f"{path.stem}_{key}.jpg", data)
