"""The study app's shell: the frame, static files, raw images and `textbook serve`.

Pages come later; these tests pin what every page stands on. The raw-image
route is the one place a request names a file, so it gets the hostile paths.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from textbook.cli import build_parser, main
from textbook.study import web
from textbook.study.app import create_app

FIXTURE = Path(__file__).parent / "fixtures" / "vault"

#: The smallest valid PNG: one transparent pixel.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d4944415478da63f8ffff3f0005fe02fea7d6a4f800"
    "00000049454e44ae426082"
)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


@pytest.fixture
def client(vault):
    return TestClient(create_app(vault))


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_static_css_is_served(client):
    response = client.get("/static/app.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert "--accent" in response.text


def test_phone_layout_docks_the_card_buttons_above_a_bottom_tab_bar(client):
    """A phone gets the same pages in one column: the rail along the bottom,
    and a card's reveal and grade buttons fixed just above it. An essay's
    buttons are children of its form, not of #card, so they stay in the page
    where the keyboard cannot cover them."""
    css = client.get("/static/app.css").text
    phone = css[css.index("---- phone"):]
    assert "@media (max-width: 40rem)" in phone
    assert re.search(r"body \.rail\s*\{[^}]*flex-direction:\s*row", phone)
    assert re.search(r"body \.hintbar[^{]*\{\s*display:\s*none", phone)
    docked = re.search(r"body #card > \.reveal-row,\s*body #card > \.grade-row\s*\{([^}]*)\}", phone)
    assert docked and "position: fixed" in docked.group(1) and "--nav-h" in docked.group(1)
    # a field under 16px makes a phone zoom the page on focus
    assert re.search(r"body textarea[^{]*\{\s*font-size:\s*16px", phone)

    home = client.get("/").text
    assert "viewport-fit=cover" in home
    assert 'name="apple-mobile-web-app-capable"' in home


def test_base_frame_has_rail_stage_panel_and_hintbar(vault):
    app = create_app(vault)
    tiny = web.templates.env.from_string(
        '{% extends "base.html" %}'
        "{% block sheet %}<p>a sheet</p>{% endblock %}"
        "{% block panel %}<p>a panel</p>{% endblock %}"
        "{% block hint %}Space to reveal{% endblock %}"
    )

    @app.get("/tiny")
    def tiny_page(request: Request):
        from fastapi.responses import HTMLResponse

        return HTMLResponse(tiny.render(request=request, nav="home", **request.app.state.common))

    html = TestClient(app).get("/tiny").text
    for fragment in ('class="rail"', 'id="drawer"', 'class="panel"', 'class="hintbar"',
                     'class="stage"', 'class="topbar"', "a sheet", "a panel", "Space to reveal"):
        assert fragment in html
    assert 'data-view="single"' in html
    assert 'data-theme="auto"' in html


def test_page_helper_adds_request_nav_and_common(vault):
    app = create_app(vault)
    app.state.common["theme"] = "dark"

    @app.get("/via-page")
    def via_page(request: Request):
        return web.page(request, "base.html", nav="library", view="split")

    html = TestClient(app).get("/via-page").text
    assert 'data-theme="dark"' in html
    assert 'data-view="split"' in html
    current = re.findall(r'<a [^>]*aria-current="page"[^>]*>', html)
    assert len(current) == 1 and 'href="/library"' in current[0]


def test_css_carries_the_classes_round_two_needs(client):
    css = client.get("/static/app.css").text
    for selector in (".square.again", ".square.hard", ".square.good", ".square.easy",
                     ".timing", ".timing-bar", ".timing.over", ".timing-scale",
                     "--target", ".interval", ".divider"):
        assert selector in css, selector
    # display formulas are centred and scroll inside themselves
    block = css[css.index(".math.block {"):]
    block = block[:block.index("}")]
    assert "text-align: center" in block and "overflow-x: auto" in block


def test_js_drives_dividers_and_tabs(client):
    js = client.get("/static/app.js").text
    for hook in (".divider", "localStorage", "dblclick", "pointerdown",
                 "data-tab-panel", "aria-selected", "ArrowLeft"):
        assert hook in js, hook


def test_a_tap_of_alt_tags_everything_that_can_be_pressed(client):
    js = client.get("/static/app.js").text
    for hook in ("AltLeft", "keytip", "elementFromPoint", "Escape"):
        assert hook in js, hook
    assert ".keytip {" in client.get("/static/app.css").text
    assert '<span class="kbd">Alt</span> keys for everything' in client.get("/").text


def _render_base(vault, view):
    app = create_app(vault)

    @app.get("/via-page")
    def via_page(request: Request):
        return web.page(request, "base.html", nav="library", view=view)

    return TestClient(app).get("/via-page").text


def test_split_frame_has_two_dividers_and_single_has_none(vault):
    split = _render_base(vault, "split")
    dividers = re.findall(r'<div [^>]*class="divider"[^>]*>', split)
    assert len(dividers) == 2
    for tag in dividers:
        assert 'role="separator"' in tag and 'tabindex="0"' in tag
        assert 'aria-orientation="vertical"' in tag
    assert {re.search(r'data-divider="(\w+)"', t).group(1) for t in dividers} == {"left", "panel"}
    # the landmarks are all still there
    for fragment in ('class="rail"', 'class="stage"', 'class="left-pane"', 'class="sheet"',
                     'class="panel"', 'class="hintbar"'):
        assert fragment in split
    assert 'class="divider"' not in _render_base(vault, "single")


def test_a_vault_without_a_theme_keeps_the_neutral_look(client):
    assert '/theme.css' not in client.get("/").text
    assert client.get("/theme.css").status_code == 404


def test_a_vault_theme_is_linked_after_the_shell_styles_and_served(vault):
    client = TestClient(create_app(vault))          # the file arrives after the app has started
    (vault / "_meta").mkdir(exist_ok=True)
    (vault / "_meta" / "theme.css").write_text(":root { --accent: #000; }", encoding="utf-8")

    page = client.get("/").text
    assert page.index('href="/static/app.css"') < page.index('href="/theme.css"')
    served = client.get("/theme.css")
    assert served.status_code == 200 and served.text == ":root { --accent: #000; }"
    assert served.headers["content-type"].startswith("text/css")
    assert served.headers["cache-control"] == "no-cache"


def test_raw_image_is_served_and_other_files_are_not(vault):
    (vault / "raw" / "x").mkdir(parents=True, exist_ok=True)
    (vault / "raw" / "x" / "pic.png").write_bytes(PNG)
    (vault / "raw" / "x" / "text.txt").write_text("not an image", encoding="utf-8")
    client = TestClient(create_app(vault))

    image = client.get("/vault/raw/x/pic.png")
    assert image.status_code == 200
    assert image.content == PNG
    assert image.headers["content-type"] == "image/png"
    assert client.get("/vault/raw/x/text.txt").status_code == 404
    assert client.get("/vault/raw/x/absent.png").status_code == 404


def test_raw_path_cannot_escape(vault):
    (vault / "secret.png").write_bytes(PNG)
    client = TestClient(create_app(vault))
    for url in (
        "/vault/raw/../_meta/taxonomy.json",
        "/vault/raw/%2e%2e/_meta/taxonomy.json",
        "/vault/raw/%2e%2e%2f_meta%2ftaxonomy.json",
        "/vault/raw/%2e%2e/secret.png",
        "/vault/raw/..%5Csecret.png",
    ):
        assert client.get(url).status_code == 404, url


def test_serve_refuses_a_directory_without_a_taxonomy(tmp_path):
    assert main(["serve", str(tmp_path), "--no-open"]) == 2


def test_serve_parser_defaults():
    args = build_parser().parse_args(["serve"])
    assert args.port == 8765
    assert args.no_open is False
    assert args.vault == Path(".")


@pytest.mark.parametrize("path", ["/static/%3Cscript%3E", "/static/a%3F", "/static/" + "x" * 300,
                                  "/static/a%3Ab", "/static/a%2A"])
def test_a_static_name_the_file_system_cannot_hold_is_404_not_500(vault, path):
    client = TestClient(create_app(vault), raise_server_exceptions=False)
    assert client.get(path).status_code == 404


def test_theme_stays_in_the_vault(vault, tmp_path):
    elsewhere = tmp_path / "other.css"
    elsewhere.write_text("body { color: navy }", encoding="utf8")
    theme = vault / "_meta" / "theme.css"
    theme.parent.mkdir(exist_ok=True)
    try:
        theme.symlink_to(elsewhere)
    except OSError:
        pytest.skip("Symlinks unavailable on this system")
    client = TestClient(create_app(vault))
    assert client.get("/theme.css").status_code == 404
    assert '/theme.css' not in client.get("/").text
