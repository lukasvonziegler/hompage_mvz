# Design: photo gallery

Status: MVP implemented (build order steps 1 to 3), awaiting feedback.
Last updated 2026-12-23.

## 1. Goal

Organise a photo collection locally and show the published part of it as a
static website that visitors can filter by tag.

```
photos → import → library/ (originals + SQLite) → build → dist/ → [later] rsync → Hostpoint
                        ↑
                 local admin GUI
```

- Everything dynamic runs locally. The public site is plain files.
- Expected size: a few hundred photos. No design effort for tens of thousands.
- The MVP is local only. Deployment follows once the result is approved.

### Not in the MVP

Deployment, logins, comments, albums, map, manual sorting, RAW/HEIC files,
automatic tagging, multiple languages.

## 2. Decisions

| Topic | Decision | Reason |
|---|---|---|
| Local GUI | Flask with server-rendered HTML and plain JS | Bulk selection in a photo grid is the main job; Streamlit handles that poorly |
| Database | SQLite, one file | Single user, easy to back up |
| Originals | Copied into `library/` | Collection survives files being moved elsewhere |
| Public images | WebP, longest edge 400 / 800 / 1600 / 2400 px | Small files; 2400 px is the agreed maximum |
| Dependencies | Flask, Pillow; pytest for development | Little to maintain |
| Frontend | Plain HTML, CSS, JS; no npm, no CDN, no external fonts | Works for years, no third-party requests |
| Look | Dark, minimal | Photos are the focus |
| Public language | German, Swiss spelling (`ss`, never `ß`) | |
| Admin, code, docs language | English | |
| Shown to visitors | Title, description, date, tags | Camera and lens are stored but never exported |
| Several tags selected | Photo must have all of them | Each tag narrows the result |

## 3. Example data

`example_data/` holds 205 JPEGs, 1.7 GB, 3.5–26 megapixels.

- All landscape, nearly all 3:2. Portraits must still display properly.
- 14 photos have no capture date.
- No titles, descriptions or keywords.
- 162 use an sRGB profile, 34 have no profile, 8 Adobe RGB, 1 Nikon sRGB.
- 106 have a GPS block, but without coordinates. Future photos may have some.
- Some EXIF text is padded with NUL characters and needs cleaning.
- No exact duplicates.

## 4. Structure

```
pyproject.toml, uv.lock
design.md, CLAUDE.md
src/gallery/
  config.py      paths, image sizes, site title
  db.py          schema, migrations, queries
  files.py       safe file writing
  library.py     import, thumbnails, deletion
  images.py      metadata, orientation, colour conversion, resizing
  builder.py     generate dist/
  cli.py         commands
  admin/         Flask app, templates, static files
site/            public index.html, style.css, app.js
tests/
example_data/    not in git
library/         not in git, THE FOLDER TO BACK UP
  gallery.db
  originals/     <key>_<original name>
  thumbs/        admin thumbnails, can be regenerated
  trash/         originals of deleted photos
dist/            not in git, can always be rebuilt
```

## 5. Data model

```sql
CREATE TABLE photos (
  id            INTEGER PRIMARY KEY,
  sha256        TEXT NOT NULL UNIQUE,   -- of the original file
  key           TEXT NOT NULL UNIQUE,   -- first 12 characters of sha256
  original_name TEXT NOT NULL,
  title         TEXT NOT NULL DEFAULT '',
  description   TEXT NOT NULL DEFAULT '',
  taken_at      TEXT,                   -- ISO 8601 local time, or NULL
  width         INTEGER NOT NULL,       -- after applying EXIF orientation
  height        INTEGER NOT NULL,
  camera        TEXT,
  lens          TEXT,
  published     INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
  position      INTEGER,                -- reserved for manual sorting
  imported_at   TEXT NOT NULL
);

CREATE TABLE tags (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL,                   -- as displayed
  name_key TEXT NOT NULL UNIQUE,        -- normalised and casefolded
  slug TEXT NOT NULL UNIQUE             -- for URLs
);

CREATE TABLE photo_tags (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  tag_id   INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (photo_id, tag_id)
);
```

- `name_key` exists because SQLite's `NOCASE` ignores case only for ASCII, so
  `Österreich` and `österreich` would count as different tags.
- Slugs turn `ä ö ü` into `ae oe ue` and contain only `a-z 0-9 -`. On a
  collision, a number is appended.
- Foreign keys are switched on for every connection.
- The schema version is kept in `PRAGMA user_version`. The database file is
  copied before any migration.
- Default journal mode, not WAL: the folder may be shared between macOS and a
  Linux sandbox, where WAL is unreliable.

## 6. Import

1. Find `.jpg` and `.jpeg` files recursively, in any letter case. Report other
   image types as skipped.
2. Compute the SHA-256. Skip the file if it is already in the database.
3. Open the image fully, so damaged files are rejected before being stored.
4. Read dimensions, capture date, camera and lens. Invalid values become NULL.
5. Copy to `library/originals/` through a temporary file and rename.
6. Insert as **draft**. Create the admin thumbnail.

Source files are never changed. One bad file does not stop the import; a
summary lists imported, duplicate, skipped and failed files.

## 7. Admin GUI

Runs at `http://127.0.0.1:5050` (macOS uses port 5000 for AirPlay).

**Library**
- Thumbnail grid; click selects, shift-click selects a range, "select all" uses
  the current filter.
- Filters: tag, untagged, draft, published, no date.
- For the selection: add tag, remove tag, publish, unpublish, delete.

**Photo**
- Large view; edit title, description, date, tags (autocomplete) and status.
- Previous/next within the current filter, also by keyboard.

**Tags**
- List with photo counts; rename, merge, delete.
- Renaming to an existing name offers to merge.

**Import, build, preview**
- Import by folder path or by dropping files. Files upload one at a time, so
  one large request is never needed.
- Build with a result summary. The preview is served by the admin GUI itself at
  `/preview/`.

**Safety**
- Listens on `127.0.0.1` only, no login.
- Checks `Host` and `Origin` on changing requests, so other websites open in
  the browser cannot trigger actions.
- Deleting asks for confirmation, moves the original to `library/trash/` and
  removes the database row. There is no restore button in the MVP; importing
  the file again works, but its title and tags are lost.

## 8. Build

**Images**
- Apply orientation, convert to sRGB (no profile is treated as sRGB), resize,
  save as WebP at quality 80 without any metadata.
- Never enlarge. A photo smaller than a target size gets one final version at
  its own size.
- Name: `img/<key>-r<recipe>-<size>.webp`. The recipe number goes up whenever
  size or quality settings change, so browsers never show outdated files.
- Only missing files are rendered, several at a time.
- Measured on 11 example photos: 19 / 65 / 224 / 430 KB on average, so about
  150 MB for all 205. The real total for all 205 is 125 MB.

**Data**: `photos.json` contains published photos only:

```json
{
  "tags": [{ "slug": "voegel", "name": "Vögel" }],
  "photos": [{
    "key": "3fa91c0b77de",
    "title": "",
    "description": "",
    "date": "2017-07-14",
    "tags": ["voegel"],
    "width": 5472,
    "height": 3648,
    "images": [{ "src": "img/3fa91c0b77de-r1-400.webp", "width": 400 }]
  }]
}
```

- Fields are listed explicitly in code, so new database columns are never
  published by accident. File name, time of day, camera and lens stay local.
- Tags without a published photo are left out.
- Order: newest first, undated last, then by key so the order is stable.

**Writing `dist/`**
- Images first, then JSON and HTML, each through a temporary file and rename.
- Afterwards, image files that are no longer referenced are removed. Only files
  matching the generated name pattern inside `dist/img/` may be deleted.

## 9. Public site

One German page, using relative paths so that it works at the domain root or in
a subfolder.

- **Header:** site title and tag buttons.
- **Tag filter:** each button shows how many photos would remain. Buttons that
  would give no result are disabled. "Alle anzeigen" resets the filter.
- **Grid:** responsive, 3:2 tiles, lazy loading with `srcset`. Portraits are
  cropped in the grid and complete in the full view.
- **Full view:** `<dialog>` with title, description, date (`14. Juli 2017`) and
  tags. Arrow keys, Escape, buttons and swiping. Moves within the filtered set.
- **Links:** `?tags=voegel,winter` and `&foto=<key>`. The browser's back button
  works. Unknown values are ignored.
- **Accessibility:** keyboard use, visible focus, sufficient contrast, reduced
  motion respected, alt text from title, otherwise from tags.
- **Text safety:** titles, descriptions and tags are inserted as text, never as
  HTML.
- Messages for an empty gallery, a loading error and disabled JavaScript.

Site title: placeholder `Fotografie`, set in `config.py`.

## 10. Commands

```
uv run gallery import <folder>
uv run gallery admin
uv run gallery build
uv run gallery preview          # serves dist/ on 127.0.0.1:8000
```

`GALLERY_LIBRARY` and `GALLERY_DIST` point the commands at other folders, for
example to try something on a copy.

## 11. Tests

Automated tests use small generated images and a temporary library, never
`library/` or `example_data/`. They cover:

- Import: duplicates, damaged files, missing dates, source files unchanged
- Tags: umlauts and case, rename, merge without double entries, delete
- Build: drafts and private fields never in `dist/`, no metadata in images,
  Adobe RGB converted, no enlarging, second build renders nothing, unpublished
  photos disappear, unrelated files are not deleted
- Admin: foreign `Host` and `Origin` rejected

The public site and GUI are also checked in a browser at desktop and phone size.

## 12. Build order

Each step ends with a check by the user and a commit.

1. **Foundation:** project, database, import.
   Check: 205 photos imported; a second import adds none.
2. **Admin GUI:** library, photo, tags, import.
   Check: tagging real photos is comfortable.
3. **Public site:** build, grid, filter, full view.
   Check: desktop and phone size.
4. **Polish** from feedback.

## 13. Later: deployment to Hostpoint

Known: Standard plan, 100 GB, SFTP/SSH after activation in the Control Panel.
Not confirmed: whether `rsync` is available on the server; SFTP is the fallback.

- Removed photos must also disappear online, so publishing deletes remote files.
  It must only ever target a folder used by nothing but the gallery.
- Back up the small existing website first.
- Show a dry run and ask before each publish.
- Upload images first, then JSON and HTML, and delete old files last.
- Login details stay out of git.

Open: address (own subfolder, subdomain or domain root), final site title,
whether an Impressum or privacy page is wanted.
