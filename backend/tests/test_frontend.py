"""Static frontend: every file is served with the right type, nothing external is loaded."""
import re
from pathlib import Path

import pytest

from app.config import settings

FRONTEND = Path(settings.frontend_dir)
FILES = sorted(str(p.relative_to(FRONTEND)).replace("\\", "/") for p in FRONTEND.rglob("*") if p.is_file())


def test_frontend_folder_has_the_expected_files():
    expected = {"index.html", "css/style.css", "js/app.js", "js/api.js", "js/ui.js",
                *{f"js/pages/{p}.js" for p in ("dashboard", "transfer", "demo", "statements", "add-customer")}}
    assert expected <= set(FILES)


@pytest.mark.parametrize("path", FILES)
def test_every_static_file_is_served(client, path):
    r = client.get("/" + path)
    assert r.status_code == 200
    kind = r.headers["content-type"]
    if path.endswith(".js"):
        assert "javascript" in kind  # browsers refuse ES modules served as text/plain
    elif path.endswith(".css"):
        assert kind.startswith("text/css")
    elif path.endswith(".html"):
        assert kind.startswith("text/html")


def test_root_serves_the_shell_and_api_still_wins(client):
    html = client.get("/").text
    assert '<main id="app"' in html and 'type="module"' in html
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/docs").status_code == 200
    assert client.get("/js/pages/missing.js").status_code == 404


def test_relative_module_imports_all_resolve(client):
    pattern = re.compile(r"""(?:from\s+|import\s*\()\s*["'](\.{1,2}/[^"']+)["']""")
    for path in (f for f in FILES if f.endswith(".js")):
        base = Path(path).parent
        for target in pattern.findall((FRONTEND / path).read_text(encoding="utf-8")):
            resolved = (Path(base) / target).as_posix()
            parts = []
            for piece in resolved.split("/"):
                if piece == "..":
                    parts.pop()
                elif piece != ".":
                    parts.append(piece)
            assert client.get("/" + "/".join(parts)).status_code == 200, f"{path} imports {target}"


def test_no_external_resources_and_no_unsafe_html_sinks():
    external = re.compile(r"""(?:src|href)\s*=\s*["']https?://|url\(\s*["']?https?://|@import\s+["']?https?://|from\s+["']https?://""")
    for path in FILES:
        text = (FRONTEND / path).read_text(encoding="utf-8")
        assert not external.search(text), f"{path} loads something from the network"
        if path.startswith("js/"):
            assert "innerHTML" not in text and "insertAdjacentHTML" not in text and "document.write" not in text, path


def test_nav_links_match_router_routes():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    app_js = (FRONTEND / "js/app.js").read_text(encoding="utf-8")
    nav = set(re.findall(r'href="#/([a-z]+)"', html))
    routes = set(re.findall(r"^\s{2}([a-z]+): \{ title:", app_js, re.M))
    assert routes == {"dashboard", "transfer", "demo", "statements", "addcustomer"}
    assert routes <= nav
