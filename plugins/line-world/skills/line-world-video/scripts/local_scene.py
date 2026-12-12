"""Open project-owned scene HTML and its relative assets in Playwright without a server."""
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


def open_local_scene(page, document, errors=None, *, query="", **options):
    """Use a virtual origin so ES modules, fonts and fetch work from local projects."""
    document = Path(document).resolve(strict=True)
    root = document.parent
    origin = "http://127.0.0.1"

    def serve(route):
        path = unquote(urlsplit(route.request.url).path).lstrip("/")
        try:
            if "\\" in path or ":" in path or ".." in path.split("/"):
                raise ValueError("Invalid local path")
            asset = (root / path).resolve(strict=True)
            if asset.is_dir():
                asset = (asset / "index.html").resolve(strict=True)
            if not asset.is_relative_to(root) or not asset.is_file():
                raise ValueError("Missing project file")
        except (ValueError, RuntimeError, OSError):
            if errors is not None:
                errors.append(f"Missing local scene asset: {path}")
            route.fulfill(status=404, body="")
            return
        # Windows MIME registrations can otherwise make browsers reject modules.
        if asset.suffix.lower() in {".js", ".mjs"}:
            route.fulfill(path=asset, content_type="text/javascript")
        else:
            route.fulfill(path=asset)

    page.route(origin + "/**", serve)
    return page.goto(origin + "/" + quote(document.name) + ("?" + query if query else ""), **options)
