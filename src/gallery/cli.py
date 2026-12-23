"""Command line interface."""

import argparse
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import builder, db, library
from .config import ADMIN_PORT, PREVIEW_PORT, Config


def show_progress(done: int, total: int) -> None:
    if sys.stderr.isatty():
        print(f"\r{done} / {total}", end="\n" if done == total else "", file=sys.stderr)


def run_import(config: Config, args) -> int:
    conn = db.connect(config.database)
    result = library.import_folder(
        conn, config, args.folder.expanduser(), show_progress
    )
    print(result.summary())
    for name, error in result.failed:
        print(f"  failed: {name}: {error}")
    for name in result.skipped:
        print(f"  skipped: {name}")
    return 1 if result.failed else 0


def run_build(config: Config, args) -> int:
    result = builder.build(db.connect(config.database), config, show_progress)
    print(result.summary())
    return 1 if result.failed else 0


def run_admin(config: Config, args) -> int:
    from .admin import create_app

    # Stops early if a migration is needed, and finishes interrupted moves.
    conn = db.connect(config.database)
    library.arrange_originals(conn, config)
    conn.close()
    print(f"Admin: http://127.0.0.1:{args.port}   (stop with Ctrl+C)")
    create_app(config).run(host="127.0.0.1", port=args.port, threaded=True)
    return 0


def run_migrate(config: Config, args) -> int:
    backup = db.migrate(config.database)
    print(f"Backup: {backup}" if backup else "The database is already up to date.")
    conn = db.connect(config.database)
    moved = library.arrange_originals(conn, config)
    for gallery in db.list_galleries(conn):
        print(f"  {gallery['name']}: {gallery['photos']} photos, "
              f"{gallery['published']} published")
    print(f"  No gallery: {len(db.list_photos(conn, state='unassigned'))} photos")
    print(f"{moved} originals moved into gallery folders")
    return 0


def run_preview(config: Config, args) -> int:
    if not (config.dist / "index.html").exists():
        print("Nothing to preview yet. Run: uv run gallery build")
        return 1
    handler = partial(SimpleHTTPRequestHandler, directory=config.dist)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"Preview: http://127.0.0.1:{args.port}   (stop with Ctrl+C)")
        server.serve_forever()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="gallery", description=__doc__)
    commands = parser.add_subparsers(required=True, metavar="command")

    command = commands.add_parser("import", help="import all JPEGs of a folder")
    command.add_argument("folder", type=Path)
    command.set_defaults(run=run_import)

    command = commands.add_parser("admin", help="start the local admin GUI")
    command.add_argument("--port", type=int, default=ADMIN_PORT)
    command.set_defaults(run=run_admin)

    command = commands.add_parser("build", help="generate the website in dist/")
    command.set_defaults(run=run_build)

    command = commands.add_parser("migrate", help="turn tags into galleries, once")
    command.set_defaults(run=run_migrate)

    command = commands.add_parser("preview", help="show the generated website")
    command.add_argument("--port", type=int, default=PREVIEW_PORT)
    command.set_defaults(run=run_preview)

    args = parser.parse_args()
    try:
        return args.run(Config.from_env(), args)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
