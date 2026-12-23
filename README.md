# Photo gallery

Organise photos locally, tag them, and build a static website that visitors can
filter by tag. The local part uses Python, Flask and SQLite; the website is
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
uv run gallery preview           # view the website: http://127.0.0.1:8000
```

Importing, building and previewing also work from the admin GUI. Typical steps:

1. Import photos.
2. Select them in the library, add tags, choose **Publish**.
3. **Build site**, then **Preview**.

Only published photos reach the website, as resized WebP images without
metadata. File names, camera and lens are never published.

## Folders

| Folder | Content | In git |
|---|---|---|
| `library/` | Originals, database, trash. **Back this up.** | no |
| `dist/` | Generated website, can be rebuilt at any time | no |
| `src/gallery/` | Import, admin GUI, build | yes |
| `site/` | Source of the public page | yes |

The site title and image sizes are set in `src/gallery/config.py`.

## Development

```
uv run pytest
```

See [design.md](design.md) for decisions and details. Deployment to Hostpoint is
not implemented yet.
