# Photo gallery

Local photo manager (Flask + SQLite) that builds a static website of
galleries. Read `design.md` before making changes. If a decision changes, update
`design.md` in the same commit.

## Commands

```
uv sync
uv run pytest
uv run gallery import <folder>
uv run gallery admin       # 127.0.0.1:5050
uv run gallery build       # writes dist/
uv run gallery migrate     # once: tags to galleries, asks nothing, so ask first
uv run gallery preview     # 127.0.0.1:8000
```

`GALLERY_LIBRARY` and `GALLERY_DIST` point the commands at other folders. Use
them for manual testing instead of the real library.

## Rules

- Python only through `uv`. Runtime dependencies are Flask and Pillow; ask
  before adding another.
- No npm, no JS build step, no CDN, no external fonts. Plain HTML, CSS and JS.
- Public site text in German with Swiss spelling (`ss`, never `ß`). Admin GUI,
  code, comments and docs in English.
- Do not deploy or contact the web host until the user asks for it.

## Protect the user's data

- `library/` is the user's real collection. Never delete, reset or migrate it
  without a backup and the user's agreement.
- Never change files in `example_data/` or any import source.
- Tests use temporary folders and generated images only.
- `library/`, `dist/` and `example_data/` stay out of git.

## Never publish by accident

- Drafts must not reach `dist/`, neither as data nor as images.
- Exported fields are listed explicitly. Camera, lens, original file name and
  time of day stay local.
- Public images carry no metadata.
- Insert user text with `textContent`, never `innerHTML`.

## Working in the Linux sandbox

The project folder is shared with the user's Mac, and virtual environments do
not work on both. In the sandbox, keep the environment outside the project:

```
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/gallery"
```

Do not create `.venv` in the project from the sandbox. Do not run the admin GUI
or an import in the sandbox while the user has the GUI open on the Mac.

## Workflow

- After changing image sizes, quality or processing, increase `IMAGE_RECIPE` in
  `src/gallery/config.py`.
- Run the tests before each commit. Keep commits small.
- Check visual changes in a browser at desktop and phone size.
