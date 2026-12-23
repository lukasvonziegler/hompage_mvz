"""Local admin GUI. Only reachable from this computer and without a login."""

import threading
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from flask import (
    Flask, abort, g, jsonify, redirect, render_template, request,
    send_file, send_from_directory, url_for,
)

from .. import builder, db, library
from ..config import Config

LOCAL_NAMES = {"127.0.0.1", "localhost"}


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
        tag = request.args.get("tag", type=int)
        state = request.args.get("state")
        result = {}
        if tag is not None:
            result["tag"] = tag
        if state in db.STATES:
            result["state"] = state
        return result

    def filtered_photos(selected: dict):
        return db.list_photos(
            conn(), tag_id=selected.get("tag"), state=selected.get("state")
        )

    @app.get("/")
    def show_library():
        selected = current_filter()
        return render_template(
            "library.html",
            photos=filtered_photos(selected),
            photo_tags=db.tags_by_photo(conn()),
            tags=db.list_tags(conn()),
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
        if action in ("add", "remove"):
            names = db.split_names(str(body.get("tags", "")))
            if not names:
                abort(400, "Enter at least one tag")
            (db.add_tags if action == "add" else db.remove_tags)(conn(), ids, names)
        elif action in ("publish", "unpublish"):
            db.set_published(conn(), ids, action == "publish")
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
        return render_template(
            "photo.html",
            photo=photo,
            names=[t["name"] for t in db.tags_by_photo(conn()).get(photo["id"], [])],
            tags=db.list_tags(conn()),
            selected=selected,
            before=before,
            after=after,
        )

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
        _, after = neighbours(photo, selected)
        db.update_photo(
            conn(), photo["id"],
            title=request.form.get("title", "").strip(),
            description=request.form.get("description", "").strip(),
            taken_at=taken_at,
            published="published" in request.form,
            tags=db.split_names(request.form.get("tags", "")),
        )
        target = after if request.form.get("then") == "next" and after else key
        return redirect(url_for("show_photo", key=target, **selected))

    @app.get("/thumb/<key>")
    def thumbnail(key):
        return send_file(library.get_thumbnail(config, get_photo(key)), max_age=86400)

    @app.get("/original/<key>")
    def original(key):
        path = library.original_path(config, get_photo(key))
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="image/jpeg", max_age=86400)

    # --- Tags ---

    @app.get("/tags")
    def show_tags():
        return render_template("tags.html", tags=db.list_tags(conn()), conflict=None)

    @app.post("/tags/<int:tag_id>/rename")
    def rename_tag(tag_id):
        name = db.clean_name(request.form.get("name", ""))
        if not name or "," in name:
            abort(400, "A tag needs a name without commas")
        try:
            db.rename_tag(conn(), tag_id, name)
        except db.TagExists as error:
            tags = db.list_tags(conn())
            source = next((t for t in tags if t["id"] == tag_id), None) or abort(404)
            return render_template(
                "tags.html", tags=tags, conflict={"source": source, "target": error.tag}
            )
        return redirect(url_for("show_tags"))

    @app.post("/tags/<int:tag_id>/merge")
    def merge_tag(tag_id):
        target = request.form.get("target", type=int)
        if target not in {tag["id"] for tag in db.list_tags(conn())}:
            abort(400, "Unknown target tag")
        db.merge_tags(conn(), tag_id, target)
        return redirect(url_for("show_tags"))

    @app.post("/tags/<int:tag_id>/delete")
    def delete_tag(tag_id):
        db.delete_tag(conn(), tag_id)
        return redirect(url_for("show_tags"))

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
        return render_template("import.html")

    @app.post("/import/folder")
    def import_folder():
        text = request.form.get("folder", "").strip().strip("'\"")
        if not text:
            abort(400, "Enter a folder")
        folder = Path(text).expanduser()
        started = job.start("Import", with_connection(
            lambda connection, progress:
                library.import_folder(connection, config, folder, progress)
        ))
        return (jsonify(ok=True), 202) if started else abort(409, "Another task is running")

    @app.post("/import/file")
    def import_file():
        upload = request.files.get("file") or abort(400, "No file")
        result = library.import_bytes(
            conn(), config, upload.read(), upload.filename or ""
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
