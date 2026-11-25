"""The Jinja environment every page renders through, and the one helper that uses it.

Kept apart from the routers so each router renders the same way: the frame in
`templates/base.html` expects `request`, the active rail item `nav`, and the
shared context the app keeps in `app.state.common` (settings, labels, levels,
theme), and `page` is the only place that assembles them.
"""

from __future__ import annotations

from pathlib import Path

import jinja2
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).parent / "templates"

_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(TEMPLATES_DIR),
    autoescape=True,
    trim_blocks=True,
    lstrip_blocks=True,
)

templates = Jinja2Templates(env=_env)


def page(request: Request, template: str, **context) -> HTMLResponse:
    """Render `template` with the shared context, the request, and the caller's own keys.

    The caller's keys win over the shared ones, so a page can override, say,
    the theme for itself; `nav` names the active rail item and defaults to none.
    """
    common = getattr(request.app.state, "common", None) or {}
    merged = {"nav": None, **common, **context, "request": request}
    return templates.TemplateResponse(request, template, merged)
