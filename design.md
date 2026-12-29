# Design: photo gallery

Status: MVP implemented; tags replaced by galleries, awaiting feedback.
Last updated 2026-12-29.

## 1. Goal

Organise a photo collection locally and show the published part of it as a
static website with a home page and a list of galleries.

```
photos → import → library/ (originals + SQLite) → build → dist/ → [later] rsync → Hostpoint
                        ↑
                 local admin GUI
```

- Everything dynamic runs locally. The public site is plain files.
- Expected size: a few hundred photos. No design effort for tens of thousands.
- The MVP is local only. Deployment follows once the result is approved.

### Not in the MVP

Deployment, logins, comments, map, manual sorting of photos, RAW/HEIC files,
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
| Look | Like a photo book on black: black wall, soft white ink, pale heather as the only accent, Baskerville or a similar system serif, large and small plates with wide margins | Photos are the focus; a faint line inside each picture keeps an edge on dark ones |
| Photo format | Native unless a crop is chosen: 4:3, 3:2, 3:4 or a custom ratio; stored as numbers, applied by the build | Originals stay untouched, a crop can be changed at any time |
| Preview and wallpaper | Chosen on the photo page, one per gallery and one for the site, stored in the database | Replacing asks first. An uploaded wallpaper replaces the choice and the other way round: the last one counts |
| Texts and pictures of the site itself | Set on the Site page of the admin: texts in the database, uploads in `library/site/`. Defaults in `config.py` and `assets/` | Editing needs no code and leaves git clean; a test library has its own |
| About picture | Upload only, never a photo from the library | The page is independent of the galleries |
| Gallery layout | Fixed cycle if all photos are 4:3 (the usual format of new photos), otherwise a solver in the browser | Every photo is shown whole, and mixed shapes look like the fixed cycle |
| Public language | German, Swiss spelling (`ss`, never `ß`) | |
| Admin, code, docs language | English | |
| Shown to visitors | Title, description, date, camera, lens, exposure time, aperture, ISO, focal length, gallery and its description | File name and time of day are never exported |
| Grouping | Each photo is in one gallery or none; no tags | Simple to understand, and matches folders |
| Publishing | Needs a gallery *and* the status "published" | A gallery can be prepared before it goes online |
| Order of galleries | Chosen by the user with arrow buttons | Simple, and works by keyboard and touch |
| Folders in `originals/` | Follow the galleries; the database decides | Collection stays readable without this program |

## 3. Example data

`example_data/` holds 205 JPEGs, 1.7 GB, 3.5–26 megapixels.

- All landscape, nearly all 3:2. New photos will mostly be 4:3, with some
  portraits and panoramas.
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
  config.py      paths, image sizes, default title and texts
  settings.py    texts and pictures of the site
  db.py          schema, migrations, queries
  files.py       safe file writing
  library.py     import, gallery folders, thumbnails, deletion
  images.py      metadata, orientation, colour conversion, resizing
  builder.py     generate dist/
  cli.py         commands
  admin/         Flask app, templates, static files
site/            public index.html, galerien.html, ueber-mich.html, style.css, app.js, layout.js
assets/          wallpaper.jpg (home page while no photo is chosen), about_image.jpg;
                 at most 2400 px, without metadata
tests/
example_data/    not in git
library/         not in git, THE FOLDER TO BACK UP
  gallery.db
  originals/     <key>_<original name>, for photos without a gallery
    <slug>/      the same, one folder per gallery
  thumbs/        admin thumbnails, can be regenerated
  site/          uploaded wallpaper.jpg and about_image.jpg
  trash/         originals of deleted photos, replaced site pictures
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
  gallery_id    INTEGER REFERENCES galleries(id),  -- or NULL
  published     INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
  position      INTEGER,                -- reserved for manual sorting
  imported_at   TEXT NOT NULL,
  exposure_time TEXT,                   -- as displayed: 1/250 s
  aperture      TEXT,                   -- f/6.3
  iso           TEXT,                   -- 200
  focal_length  TEXT,                   -- 100 mm
  crop_ratio    TEXT,                   -- width:height as in 4:3, NULL for native
  crop_position REAL NOT NULL DEFAULT 0.5,  -- 0 left or top, 1 right or bottom
  cover         INTEGER NOT NULL DEFAULT 0 CHECK (cover IN (0, 1)),
  wallpaper     INTEGER NOT NULL DEFAULT 0 CHECK (wallpaper IN (0, 1)),
  CHECK (published = 0 OR gallery_id IS NOT NULL)
);
-- Unique indexes allow one cover per gallery and one wallpaper.

CREATE TABLE galleries (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL,                   -- as displayed
  name_key TEXT NOT NULL UNIQUE,        -- normalised and casefolded
  slug TEXT NOT NULL UNIQUE,            -- for URLs and folders
  description TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0   -- order on the website and in menus
);

CREATE TABLE settings (                 -- texts of the site
  name  TEXT PRIMARY KEY,               -- site_title, home_text, about_text
  value TEXT NOT NULL                   -- no row: the default in config.py
);
```

- `name_key` exists because SQLite's `NOCASE` ignores case only for ASCII, so
  `Österreich` and `österreich` would count as different galleries.
- Slugs turn `ä ö ü` into `ae oe ue` and contain only `a-z 0-9 -`. On a
  collision, a number is appended. At most 80 characters before that.
- Foreign keys are switched on for every connection.
- The schema version is kept in `PRAGMA user_version`. The database file is
  copied before any migration.
- Version 1 had tags. `gallery migrate` turns them into galleries once; until
  then the other commands stop with a hint. A photo with several tags goes to
  the tag with the most photos. Published photos without a tag become drafts.
- Version 3 added the gallery description. This happens by itself at the next
  start, after a backup to `gallery.db.v2.bak`.
- Version 4 added exposure time, aperture, ISO and focal length in the same way
  (`gallery.db.v3.bak`), and reads them from the originals of existing photos.
- Version 5 added the crop in the same way (`gallery.db.v4.bak`). Existing photos
  stay native.
- Version 6 added cover and wallpaper in the same way (`gallery.db.v5.bak`).
- Version 7 added the order of the galleries in the same way (`gallery.db.v6.bak`).
  It starts in the order of the names, as before.
- Version 8 added the settings in the same way (`gallery.db.v7.bak`). The table starts
  empty, so the site stays as it was.
- A cover that moves to another gallery is no longer a cover.
- Default journal mode, not WAL: the folder may be shared between macOS and a
  Linux sandbox, where WAL is unreliable.

### Gallery folders

Every change is written to the database first. `arrange_originals` then moves
files until the folders match, creates missing folders and removes empty ones.
It can be repeated at any time, also runs when the admin starts, and originals
are found by their key while a move is unfinished. Folders are therefore
changed through the admin only: moves made in Finder are undone. Unknown files
are left alone.

## 6. Import

1. Find `.jpg` and `.jpeg` files recursively, in any letter case. Report other
   image types as skipped.
2. Compute the SHA-256. Skip the file if it is already in the database.
3. Open the image fully, so damaged files are rejected before being stored.
4. Read dimensions, capture date, camera, lens and exposure. Invalid values become NULL.
5. Copy to `library/originals/` through a temporary file and rename.
6. Insert as **draft**, in the chosen gallery if any. Create the admin thumbnail.

Source files are never changed. One bad file does not stop the import; a
summary lists imported, duplicate, skipped and failed files.

## 7. Admin GUI

Runs at `http://127.0.0.1:5050` (macOS uses port 5000 for AirPlay).

**Library**
- Thumbnail grid; click selects, shift-click selects a range, "select all" uses
  the current filter.
- Filters: gallery, no gallery, draft, published, no date.
- For the selection: move to gallery, remove from gallery, publish, unpublish, delete.

**Photo**
- Large view; edit title, description, date, gallery and status.
- Previous/next within the current filter, also by keyboard.
- Format: native, 4:3, 3:2, 3:4 or custom (two numbers, at most 20:1). A white box
  shows the published part and the rest is darkened. The crop is as large as
  possible; dragging the box or a slider moves it.
- Checkboxes make the photo the preview picture (cover) of its gallery or the
  wallpaper of the home page. If there is one already, a question comes first.
  Drafts can be chosen, but show on the site only once published. The library
  marks the chosen photos.

**Galleries**
- Create, rename, describe, merge, delete; shows photo counts and the folder.
- Arrow buttons move a gallery up or down. This is saved at once, without
  reloading the page. If galleries were added or deleted meanwhile, nothing is
  saved and a message asks to reload. New galleries go to the end.
- When merging, the target keeps its place, description and cover; if missing, it gets
  those of the other one.
- Renaming to an existing name offers to merge.
- Deleting keeps the photos, as drafts without a gallery.

**Site**
- Title (required), home page text and About text. A text equal to its default is
  not stored. Leaving with unsaved text asks first.
- Wallpaper and About picture: shows which one is in use, replaces it with a JPEG or
  goes back to the default. Files are checked before they are stored; a replaced
  upload moves to `library/trash/`.
- Uploading a wallpaper asks first if a photo is chosen, and then unticks it. Choosing
  a photo later wins again; the upload stays as fallback, also while the photo is a draft.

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
  the file again works, but its title and description are lost.

## 8. Build

**Images**
- Apply orientation, convert to sRGB (no profile is treated as sRGB), crop, resize,
  save as WebP at quality 80 without any metadata.
- Never enlarge. A photo smaller than a target size gets one final version at
  its own size.
- Name: `img/<key>-r<recipe>-<size>.webp`, with `-c<left>x<top>x<right>x<bottom>`
  before the size if cropped. The recipe number goes up whenever
  size or quality settings change, so browsers never show outdated files.
- Only missing files are rendered, several at a time.
- Measured on 11 example photos: 19 / 65 / 224 / 430 KB on average, so about
  150 MB for all 205. The real total for all 205 is 125 MB.

**Wallpaper**: the chosen photo if it is published, with its own images and crop.
Otherwise the uploaded wallpaper or, without one,
`assets/wallpaper.jpg` is rendered like a photo, without
metadata, and written into the home page. Its name is derived separately, so it
does not reveal a draft that is the same photo. Without the file the home page
has a plain background.

**About picture**: the upload or `assets/about_image.jpg` is rendered in the same way and written into
the About page. Without the file the page shows only the text.

**Data**: `photos.json` contains published photos only:

```json
{
  "galleries": [{ "slug": "voegel", "name": "Vögel", "description": "", "cover": null }],
  "photos": [{
    "key": "3fa91c0b77de",
    "title": "",
    "description": "",
    "date": "2017-07-14",
    "camera": "Canon EOS 60D",
    "lens": null,
    "exposure_time": "1/250 s",
    "aperture": "f/6.3",
    "iso": "200",
    "focal_length": "100 mm",
    "gallery": "voegel",
    "width": 5472,
    "height": 3648,
    "images": [{ "src": "img/3fa91c0b77de-r2-400.webp", "width": 400 }]
  }]
}
```

- `width` and `height` are those of the cropped photo.
- Fields are listed explicitly in code, so new database columns are never
  published by accident. File name and time of day stay local.
- `cover` is the key of the chosen published photo, or null for the newest one.
- Galleries without a published photo are left out. The others are in the order
  chosen in the admin GUI; the position itself is not exported.
- Order of photos: newest first, undated last, then by key so the order is stable.

**Writing `dist/`**
- Images first, then JSON and HTML, each through a temporary file and rename.
- Afterwards, image files that are no longer referenced are removed. Only files
  matching the generated name pattern inside `dist/img/` may be deleted.

## 9. Public site

Three German pages, using relative paths so that they work at the domain root or in
a subfolder. The header has the tabs **Home**, **Galerien** and
**Über mich**.

- **Home** (`index.html`): wallpaper as a framed plate, below it title, short text, link to the galleries.
  Needs no JavaScript.
- **About** (`ueber-mich.html`): one picture with heading and text beside it, on phones
  below each other. Not connected to the database. Needs no JavaScript.
- **Galleries** (`galerien.html`): in the chosen order, each with cover (the chosen
  photo or the newest), name and photo count. Large and small covers alternate sides.
- **Gallery** (`?galerie=voegel`): name, description, photo count, then the photos
  with lazy loading and `srcset`, each in its own shape and in order.
- **Layout of a gallery** (`layout.js`): the page is a pile of blocks whose outer
  edges line up. If all photos are 4:3, a fixed cycle repeats every twelve
  photos: a large plate with two small ones, three, the reverse, three. On
  phones: one across, then two. Otherwise a solver chooses among rows of up to
  five photos and large plates with one to three rows beside them. It compares
  the areas with those of the fixed cycle, gives panoramas more and portraits
  less height, avoids repeating a block, and lets large plates change sides.
  With 4:3 photos it arrives at the fixed cycle by itself. Calculated in the
  browser, again whenever the width changes; about 30 ms for 300 photos.
- **Covers** in the list of galleries keep their own shape too. They stand in
  pairs on a common base line, a large and a small one (about 4:1 in area),
  filling the width. No cover is higher than half the page width, so two
  portraits leave some space between them. On phones: one below the other.
- **Full view** (`&foto=<key>`): `<dialog>` with title, description, date
  (`14. Juli 2017`), camera, lens and exposure. Arrow keys, Escape, buttons and swiping, within the gallery.
  In wide windows text and buttons stand in a column beside the photo, otherwise
  above and below; nothing covers it. Photos cross-fade.
- **Info button:** an "i" at the top right of a thumbnail, visible while the
  mouse is over the picture. Hovering over it opens a panel: for a gallery its
  description, for a photo title, description, date, camera, lens and exposure (on one
  line: `1/250 s · f/6.3 · ISO 200 · 100 mm`). Empty
  entries are left out; with none there is no button. Enter toggles the panel,
  Escape closes it.
- **Without a mouse** (`hover: none`): galleries always show the button and a tap
  toggles the panel. Photos have no button, as a tap opens the full view.
- The browser's back button works. Unknown values in the address are ignored.
- **Accessibility:** keyboard use, visible focus, sufficient contrast, reduced
  motion respected, alt text from title, otherwise from the gallery.
- **Text safety:** titles, descriptions and gallery names are inserted as text, never as
  HTML.
- Messages for an empty gallery, a loading error and disabled JavaScript.

Title (`Martin von Ziegler`), home page text and About text are set on the Site page of the admin GUI, with defaults in
`config.py`. They are inserted as text, never as HTML. The default home page text is English by the owner's choice.

## 10. Commands

```
uv run gallery import <folder>
uv run gallery admin
uv run gallery build
uv run gallery migrate          # turns tags into galleries, once
uv run gallery preview          # serves dist/ on 127.0.0.1:8000
```

`GALLERY_LIBRARY` and `GALLERY_DIST` point the commands at other folders, for
example to try something on a copy.

## 11. Tests

Automated tests use small generated images and a temporary library, never
`library/` or `example_data/`. They cover:

- Import: duplicates, damaged files, missing dates, source files unchanged
- Galleries: umlauts and case, order, rename, merge, delete, folders follow, interrupted
  moves are finished
- Migration: nothing lost, backup made, failure changes nothing
- Build: drafts and private fields never in `dist/`, no metadata in images,
  Adobe RGB converted, no enlarging, second build renders nothing, unpublished
  photos disappear, unrelated files are not deleted, crops replace the whole photo
- Site settings: defaults, escaping, damaged uploads, last chosen wallpaper wins
- Admin: foreign `Host` and `Origin` rejected

The public site and GUI are also checked in a browser at desktop and phone size.

## 12. Build order

Each step ends with a check by the user and a commit.

1. **Foundation:** project, database, import.
   Check: 205 photos imported; a second import adds none.
2. **Admin GUI:** library, photo, galleries, import.
   Check: sorting real photos into galleries is comfortable.
3. **Public site:** build, home, galleries, full view.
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

Open: address (own subfolder, subdomain or domain root), whether an Impressum or privacy page is wanted.
