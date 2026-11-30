"""The same catalog read backs the inline card and the model's structured response."""

from pathlib import Path


RESOURCE = "ui://knowledge-catalog-reader/consumption-v3.html"
PREVIOUS_RESOURCE = "ui://knowledge-catalog-reader/consumption-v2.html"
SAVED_RESOURCE = "ui://knowledge-catalog-reader/consumption-v1.html"
CARD_META = {"ui": {"resourceUri": RESOURCE}, "openai/outputTemplate": RESOURCE}


def render_card():
    root = Path(__file__).resolve().parent
    html = (root / "card.html").read_text(encoding="utf-8")
    script = (root / "card.bundle.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
    return html.replace("<!-- reader script -->", "<script>" + script + "</script>")


def register_card(server):
    for uri, name in ((RESOURCE, "catalog_consumption_card"), (PREVIOUS_RESOURCE, "catalog_consumption_v2"),
                      (SAVED_RESOURCE, "saved_catalog_consumption_card")):
        server.resource(
            uri, name=name, title="Knowledge Catalog sources",
            mime_type="text/html;profile=mcp-app",
            meta={"ui": {"csp": {"connectDomains": [], "resourceDomains": []}},
                  "openai/ui": {"availableDisplayModes": ["inline", "fullscreen"], "preferredDisplayMode": "inline"}},
        )(render_card)
