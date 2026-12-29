"""Build the study app: one FastAPI application over one vault.

The app is a thin shell. Pages live in the three routers; this module wires
them together, serves the shell's own CSS and JS, and serves exhibit images
out of the vault's `raw/` directory. That last route is the only one where a
request names a file, so it is the only one that checks a path: images only,
and nothing that resolves outside `<vault>/raw`.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from textbook.study import routes_chat, routes_grill, routes_home, routes_library, routes_practice
from textbook.study.state import StudyState
from textbook.study.web import theme_path

STATIC_DIR = Path(__file__).parent / "static"

#: The file types an exhibit may be. Anything else under raw/ is source text
#: and stays unserved.
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}

#: An SVG can carry script; served on its own it must not be able to run any.
_IMAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    "X-Content-Type-Options": "nosniff",
}


def raw_image_path(root: Path, path: str) -> Path | None:
    """The file under `<root>/raw` that `path` names, or None if it is not a servable image.

    `path` comes from a URL. It is refused if any segment is `..` or empty-rooted,
    if it does not resolve inside `raw/`, if it is not an image by suffix, or
    if no such file exists.
    """
    return vault_image_path(root, "raw", path)


def vault_image_path(root: Path, area: str, path: str) -> Path | None:
    """The image under `<root>/<area>` that `path` names, or None. `area` is
    chosen by the route, never by the request."""
    raw = (root / area).resolve()
    parts = path.replace("\\", "/").split("/")
    if any(part in ("..", "") for part in parts) or ":" in path:
        return None
    target = raw.joinpath(*parts).resolve()
    if not target.is_relative_to(raw) or target == raw:
        return None
    if target.suffix.lower() not in IMAGE_SUFFIXES or not target.is_file():
        return None
    return target


class _StaticFiles(StaticFiles):
    """The shell's own files, where a name the file system cannot hold is
    simply not there. Windows refuses `<`, `?`, `*` and over-long names with
    an OSError that Starlette lets through as a 500; here each is a 404."""

    def lookup_path(self, path: str):
        try:
            return super().lookup_path(path)
        except PermissionError:
            raise
        except (OSError, ValueError):
            return "", None


def create_app(root: Path) -> FastAPI:
    app = FastAPI(title="Study", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.root = root.resolve()
    # Everything a page needs to know about the vault, read once. `common`
    # is the state's own dict, so a changed setting reaches the next page.
    app.state.study = StudyState(app.state.root)
    app.state.common = app.state.study.common

    app.mount("/static", _StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/vault/raw/{path:path}")
    def raw_image(path: str) -> FileResponse:
        target = raw_image_path(app.state.root, path)
        if target is None:
            raise HTTPException(status_code=404)
        return FileResponse(target, headers=_IMAGE_HEADERS)

    @app.get("/vault/figures/{path:path}")
    def figure_image(path: str) -> FileResponse:
        # Charts the owner has drawn under an exhibit live in `figures/`,
        # beside `raw/`; the same rules apply, one directory over.
        target = vault_image_path(app.state.root, "figures", path)
        if target is None:
            raise HTTPException(status_code=404)
        return FileResponse(target, headers=_IMAGE_HEADERS)

    @app.get("/theme.css")
    def theme() -> FileResponse:
        # The owner's own look, if the vault holds one (see `web.THEME_FILE`).
        # Never cached: an edit to the file shows on the next page.
        target = theme_path(app.state.root)
        if target is None:
            raise HTTPException(status_code=404)
        return FileResponse(target, media_type="text/css", headers={"Cache-Control": "no-cache"})

    app.include_router(routes_library.router)
    app.include_router(routes_practice.router)
    app.include_router(routes_home.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_grill.router)
    return app
