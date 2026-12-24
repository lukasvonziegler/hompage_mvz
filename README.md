# Photo gallery

Organise photos locally in galleries and build a static website from them. The local part uses Python, Flask and SQLite; the website is
plain HTML, CSS and JavaScript.

## Setup

Requires [uv](https://docs.astral.sh/uv/) (`brew install uv`).

```
uv sync
```

## Use

```
uv run gallery import <folder>   # copy JPEGs into the library, as drafts
uv run gallery admin             # organise photos: http://127.0.0.1:5050
uv run gallery build             # generate the website in dist/
uv run gallery migrate           # once, for a library that still uses tags
uv run gallery preview           # view the website: http://127.0.0.1:8000
```

Importing, building and previewing also work from the admin GUI. Typical steps:

1. Import photos.
2. Select them in the library, move them to a gallery, choose **Publish**.
3. Open a photo to edit its text or choose a format (native, 4:3, 3:2, 3:4, custom).
4. **Build site**, then **Preview**.

Only published photos in a gallery reach the website, as resized WebP images without
metadata. The website shows title, description,
date, camera, lens and exposure; file names and the time of day are never published.

## Folders

| Folder | Content | In git |
|---|---|---|
| `library/` | Originals in gallery folders, database, trash. **Back this up.** | no |
| `dist/` | Generated website, can be rebuilt at any time | no |
| `src/gallery/` | Import, admin GUI, build | yes |
| `site/` | Source of the public pages | yes |
| `assets/` | Default wallpaper and the picture of the About page | yes |

The site title, home page text, About text (`ABOUT_TEXT`), the paths of the two
pictures in `assets/` and the image sizes are set in `src/gallery/config.py`.
To change the home page background or the preview picture of a gallery, open a
photo in the admin GUI, tick the box and build. Without a chosen photo the home page
shows `assets/wallpaper.jpg`. To change the picture of the About page, replace
`assets/about_image.jpg` and build. Files in `assets/` are in git, so remove private
metadata first.
Change galleries in the admin GUI, not by moving files in `library/originals/`.

## Development

```
uv run pytest
```

See [design.md](design.md) for decisions and details. Deployment to Hostpoint is
not implemented yet.
