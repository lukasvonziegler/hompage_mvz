"""Local admin GUI. Only reachable from this computer and without a login."""

import threading
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from flask import (
    Flask, abort, g, jsonify, redirect, render_template, request,
    send_file, send_from_directory, url_for,
)

from .. import builder, db, images, library, settings
from ..config import Config

LOCAL_NAMES = {"127.0.0.1", "localhost"}
RATIOS = ("4:3", "3:2", "3:4")  # offered besides native and custom


class Job:
    """The one long-running task (import or build) that may run at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {
            "name": "", "running": False, "failed": False,
            "done": 0, "total": 0, "message": "",
        }

    def start(self, name: str, work) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self.state = {
                "name": name, "running": True, "failed": False,
                "done": 0, "total": 0, "message": "",
            }
        threading.Thread(target=self._run, args=(work,), daemon=True).start()
        return True

    def _run(self, work) -> None:
        try:
            message, failed = work(self._progress)
        except Exception as error:
            message, failed = f"Failed: {error}", True
        with self.lock:
            self.state.update(running=False, failed=failed, message=message)

    def _progress(self, done: int, total: int) -> None:
        with self.lock:
            self.state.update(done=done, total=total)

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)


def create_app(config: Config) -> Flask:
    app = Flask(__name__)
    job = Job()

    # --- Safety and database connection ---

    @app.before_request
    def only_local_requests():
        # Stops other websites open in the browser from using this server.
        if urlsplit(f"//{request.host}").hostname not in LOCAL_NAMES:
            abort(403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("Origin") != f"http://{request.host}":
                abort(403)

    def conn():
        if "conn" not in g:
            g.conn = db.connect(config.database)
        return g.conn

    @app.teardown_appcontext
    def close_connection(_error):
        if "conn" in g:
            g.pop("conn").close()

    def get_photo(key: str):
        return db.get_photo(conn(), key) or abort(404)

    # --- Library ---

    def current_filter() -> dict:
        """The filter from the address, without empty or invalid parts."""
        gallery = request.args.get("gallery", type=int)
        state = request.args.get("state")
        result = {}
        if gallery is not None:
            result["gallery"] = gallery
        if state in db.STATES:
            result["state"] = state
        return result

    def filtered_photos(selected: dict):
        return db.list_photos(
            conn(), gallery_id=selected.get("gallery"), state=selected.get("state")
        )

    def chosen_gallery(value) -> int | None:
        """Id of an existing gallery, or None for an empty choice."""
        if value in (None, ""):
            return None
        for gallery in db.list_galleries(conn()):
            if str(gallery["id"]) == str(value):
                return gallery["id"]
        abort(400, "This gallery does not exist any more. Reload the page.")

    @app.get("/")
    def show_library():
        selected = current_filter()
        return render_template(
            "library.html",
            photos=filtered_photos(selected),
            galleries=db.list_galleries(conn()),
            selected=selected,
            total=len(db.list_photos(conn())),
        )

    @app.post("/photos/bulk")
    def bulk():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400, "Invalid request")
        ids, action = body.get("ids"), body.get("action")
        if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
            abort(400, "No photos selected")
        if action in ("move", "remove"):
            gallery = chosen_gallery(body.get("gallery")) if action == "move" else None
            if action == "move" and gallery is None:
                abort(400, "Choose a gallery")
            db.set_gallery(conn(), ids, gallery)
            library.arrange_originals(conn(), config)
        elif action in ("publish", "unpublish"):
            try:
                db.set_published(conn(), ids, action == "publish")
            except db.NoGallery as error:
                abort(400, str(error))
        elif action == "delete":
            library.delete_photos(conn(), config, ids)
        else:
            abort(400, "Unknown action")
        return jsonify(ok=True)

    # --- Single photo ---

    def neighbours(photo, selected: dict):
        """Previous and next photo in the filter, even if this one left it."""
        keys = [p["key"] for p in db.list_photos(conn())]
        inside = {p["key"] for p in filtered_photos(selected)}
        position = keys.index(photo["key"])
        before = next((k for k in reversed(keys[:position]) if k in inside), None)
        after = next((k for k in keys[position + 1:] if k in inside), None)
        return before, after

    @app.get("/photo/<key>")
    def show_photo(key):
        photo = get_photo(key)
        selected = current_filter()
        before, after = neighbours(photo, selected)
        chosen = db.chosen_photos(conn())
        wallpaper = next((p for p in chosen if p["wallpaper"]), None)
        return render_template(
            "photo.html",
            photo=photo,
            galleries=db.list_galleries(conn()),
            selected=selected,
            before=before,
            after=after,
            ratios=RATIOS,
            covers={p["gallery_id"]: p for p in chosen if p["cover"]},
            wallpaper=wallpaper,
            wallpaper_file=(
                "The uploaded file"
                if settings.uploaded_picture(config, "wallpaper").exists()
                else "The file assets/wallpaper.jpg" if config.wallpaper.exists() else None
            ),
        )

    def entered_crop() -> tuple[str | None, float]:
        """Ratio, or None for native, and position of the crop."""
        ratio = request.form.get("ratio", "")
        try:
            position = float(request.form.get("crop_position", 0.5))
        except ValueError:
            position = -1
        if not 0 <= position <= 1:
            abort(400, "Invalid crop position")
        if ratio == "custom":
            try:
                ratio = images.parse_ratio(
                    request.form.get("ratio_width", ""),
                    request.form.get("ratio_height", ""),
                )
            except ValueError as error:
                abort(400, str(error))
        elif ratio and ratio not in RATIOS:
            abort(400, "Unknown ratio")
        return ratio or None, position

    @app.post("/photo/<key>")
    def save_photo(key):
        photo = get_photo(key)
        selected = current_filter()
        taken_at = request.form.get("date", "").strip() or None
        if taken_at:
            try:
                date.fromisoformat(taken_at)
            except ValueError:
                abort(400, "Invalid date")
            if photo["taken_at"] and photo["taken_at"][:10] == taken_at:
                taken_at = photo["taken_at"]  # unchanged: keep the time of day
        crop_ratio, crop_position = entered_crop()
        _, after = neighbours(photo, selected)
        try:
            db.update_photo(
                conn(), photo["id"],
                title=request.form.get("title", "").strip(),
                description=request.form.get("description", "").strip(),
                taken_at=taken_at,
                published="published" in request.form,
                gallery_id=chosen_gallery(request.form.get("gallery")),
                crop_ratio=crop_ratio,
                crop_position=crop_position,
                cover="cover" in request.form,
                wallpaper="wallpaper" in request.form,
            )
        except db.NoGallery as error:
            abort(400, str(error))
        library.arrange_originals(conn(), config)
        target = after if request.form.get("then") == "next" and after else key
        return redirect(url_for("show_photo", key=target, **selected))

    @app.get("/thumb/<key>")
    def thumbnail(key):
        return send_file(library.get_thumbnail(config, get_photo(key)), max_age=86400)

    @app.get("/original/<key>")
    def original(key):
        path = library.find_original(config, get_photo(key))
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="image/jpeg", max_age=86400)

    # --- Galleries ---

    def galleries_page(**notice):
        return render_template(
            "galleries.html", galleries=db.list_galleries(conn()), **notice
        )

    def entered_name() -> str:
        return db.clean_name(request.form.get("name", "")) or abort(400, "Enter a name")

    @app.get("/galleries")
    def show_galleries():
        return galleries_page()

    @app.post("/galleries")
    def create_gallery():
        try:
            db.create_gallery(conn(), entered_name())
        except db.GalleryExists as error:
            return galleries_page(existing=error.gallery)
        library.arrange_originals(conn(), config)
        return redirect(url_for("show_galleries"))

    @app.post("/galleries/order")
    def order_galleries():
        body = request.get_json(silent=True)
        ids = body.get("ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or not all(type(i) is int for i in ids):
            abort(400, "Invalid request")
        try:
            db.order_galleries(conn(), ids)
        except db.OutdatedOrder as error:
            abort(409, str(error))
        return jsonify(ok=True)

    @app.post("/galleries/<int:gallery_id>/rename")
    def rename_gallery(gallery_id):
        source = chosen_gallery(gallery_id)
        try:
            db.rename_gallery(conn(), source, entered_name())
        except db.GalleryExists as error:
            return galleries_page(conflict={
                "source": next(
                    g for g in db.list_galleries(conn()) if g["id"] == source
                ),
                "target": error.gallery,
            })
        library.arrange_originals(conn(), config)
        return redirect(url_for("show_galleries"))

    @app.post("/galleries/<int:gallery_id>/description")
    def describe_gallery(gallery_id):
        text = "\n".join(request.form.get("description", "").splitlines()).strip()
        db.describe_gallery(conn(), chosen_gallery(gallery_id), text)
        return redirect(url_for("show_galleries"))

    @app.post("/galleries/<int:gallery_id>/merge")
    def merge_gallery(gallery_id):
        target = chosen_gallery(request.form.get("target"))
        if target is None:
            abort(400, "Choose a gallery")
        db.merge_galleries(conn(), gallery_id, target)
        library.arrange_originals(conn(), config)
        return redirect(url_for("show_galleries"))

    @app.post("/galleries/<int:gallery_id>/delete")
    def delete_gallery(gallery_id):
        db.delete_gallery(conn(), gallery_id)
        library.arrange_originals(conn(), config)
        return redirect(url_for("show_galleries"))

    # --- Texts and pictures of the site itself ---

    def site_picture(name: str, label: str, photo=None) -> dict:
        """What the Site page shows. A chosen photo counts once it is published."""
        path = settings.picture(config, name)
        uploaded = path == settings.uploaded_picture(config, name)
        title = photo and (photo["title"] or photo["original_name"])
        result = {
            "name": name, "label": label, "photo": title,
            "changed": uploaded or photo is not None,
        }
        if photo and photo["published"]:
            return result | {
                "src": url_for("thumbnail", key=photo["key"]),
                "source": f"Now: the photo “{title}” from the library.",
            }
        if not path.exists():
            return result | {"draft": title, "source": "Now: no picture."}
        return result | {
            "draft": title,
            "src": url_for("show_site_picture", name=name, v=path.stat().st_mtime_ns),
            "source": "Now: the uploaded file." if uploaded else "Now: the default picture.",
        }

    @app.get("/site")
    def show_site():
        chosen = next((p for p in db.chosen_photos(conn()) if p["wallpaper"]), None)
        return render_template(
            "site.html",
            texts=settings.texts(conn()),
            pictures=[
                site_picture("wallpaper", "Wallpaper of the home page", chosen),
                site_picture("about_image", "Picture of the About page"),
            ],
        )

    @app.post("/site")
    def save_site():
        try:
            settings.save_texts(
                conn(), **{name: request.form[name] for name in settings.DEFAULT_TEXTS}
            )
        except ValueError as error:
            abort(400, str(error))
        return redirect(url_for("show_site"))

    def known_picture(name: str) -> str:
        return name if name in settings.PICTURES else abort(404)

    @app.get("/site/<name>")
    def show_site_picture(name):
        path = settings.picture(config, known_picture(name))
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="image/jpeg")

    @app.post("/site/<name>")
    def upload_site_picture(name):
        upload = request.files.get("file") or abort(400, "Choose a file")
        try:
            settings.save_picture(conn(), config, known_picture(name), upload.read())
        except ValueError as error:
            abort(400, str(error))
        return redirect(url_for("show_site", _anchor=name))

    @app.post("/site/<name>/reset")
    def reset_site_picture(name):
        settings.reset_picture(conn(), config, known_picture(name))
        return redirect(url_for("show_site", _anchor=name))

    # --- Import, build, preview ---

    def with_connection(work):
        """Background work needs its own database connection."""
        def run(progress):
            connection = db.connect(config.database)
            try:
                result = work(connection, progress)
            finally:
                connection.close()
            message = result.summary()
            if isinstance(result, library.ImportResult) and result.failed:
                message += ": " + "; ".join(f"{n} ({e})" for n, e in result.failed)
            return message, bool(result.failed)
        return run

    @app.get("/import")
    def show_import():
        return render_template("import.html", galleries=db.list_galleries(conn()))

    @app.post("/import/folder")
    def import_folder():
        text = request.form.get("folder", "").strip().strip("'\"")
        if not text:
            abort(400, "Enter a folder")
        folder = Path(text).expanduser()
        gallery = chosen_gallery(request.form.get("gallery"))
        started = job.start("Import", with_connection(
            lambda connection, progress:
                library.import_folder(connection, config, folder, progress, gallery)
        ))
        return (jsonify(ok=True), 202) if started else abort(409, "Another task is running")

    @app.post("/import/file")
    def import_file():
        upload = request.files.get("file") or abort(400, "No file")
        result = library.import_bytes(
            conn(), config, upload.read(), upload.filename or "",
            chosen_gallery(request.form.get("gallery")),
        )
        if result.failed:
            return jsonify(status="failed", error=result.failed[0][1])
        status = ("imported" if result.imported
                  else "duplicate" if result.duplicates else "skipped")
        return jsonify(status=status)

    @app.post("/build")
    def start_build():
        started = job.start("Build", with_connection(
            lambda connection, progress: builder.build(connection, config, progress)
        ))
        return (jsonify(ok=True), 202) if started else abort(409, "Another task is running")

    @app.get("/job")
    def job_state():
        return jsonify(job.snapshot())

    @app.get("/preview/")
    @app.get("/preview/<path:name>")
    def preview(name="index.html"):
        if not (config.dist / "index.html").exists():
            return render_template("no_preview.html"), 404
        return send_from_directory(config.dist, name)

    @app.errorhandler(400)
    @app.errorhandler(409)
    def plain_error(error):
        return error.description, error.code, {"Content-Type": "text/plain; charset=utf-8"}

    return app
