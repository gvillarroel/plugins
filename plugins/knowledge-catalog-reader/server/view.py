"""The same catalog read backs the inline card and the model's structured response."""

from pathlib import Path


RESOURCE = "ui://knowledge-catalog-reader/consumption-v1.html"
CARD_META = {"ui": {"resourceUri": RESOURCE}, "openai/outputTemplate": RESOURCE}


def render_card():
    root = Path(__file__).resolve().parent
    html = (root / "card.html").read_text(encoding="utf-8")
    script = (root / "card.bundle.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
    return html.replace("<!-- reader script -->", "<script>" + script + "</script>")


def register_card(server):
    server.resource(
        RESOURCE, name="catalog_consumption_card", title="Knowledge Catalog sources",
        mime_type="text/html;profile=mcp-app",
        meta={"ui": {"csp": {"connectDomains": [], "resourceDomains": []}}},
    )(render_card)
