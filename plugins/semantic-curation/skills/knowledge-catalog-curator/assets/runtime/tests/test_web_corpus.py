import hashlib
import socket
from email.message import Message

import pytest

from knowledge_catalog import web_corpus as web

ROOT = "https://www.w3.org/WAI/learn/"
ROBOTS = "https://www.w3.org/robots.txt"


def serve(monkeypatch, responses):
    calls = []

    def read(url, deadline, limit=web.MAX_BYTES):
        calls.append(url)
        status, content_type, location, body = responses[url]
        headers = Message()
        headers["Content-Type"] = content_type
        if location:
            headers["Location"] = location
        return status, headers, body.encode()

    monkeypatch.delenv("KC_WEB_ALLOWED_PREFIXES", raising=False)
    monkeypatch.setattr(web, "_read", read)
    return calls


def test_bounded_crawl_and_addressable_document(monkeypatch):
    body = """<html lang="es"><head><title>Portal</title></head><body><nav>Privado</nav>
              <main><h1>Formularios</h1><h2 id="controls">Controles</h2>
              <p>Una <b>etiqueta</b> identifica el control.</p><aside>No incluir</aside>
              <p hidden>Oculto</p><script>No ejecutar</script>
              <p><a href="blocked/">X</a> <a href="detail/">Detalle</a>
                 <a href="https://otras.example/otro">Ajeno</a></p></main></body></html>"""
    docs = {
        ROBOTS: (200, "text/plain", "", "User-agent: *\nDisallow: /WAI/*/blocked/"),
        ROOT: (200, "text/html", "", body),
        ROOT + "detail/": (200, "text/html", "", "<main><h1>Detalle</h1><p>Segundo documento.</p></main>"),
    }
    calls = serve(monkeypatch, docs)
    docs = web.crawl_pages(ROOT, 2)
    assert calls == [ROBOTS, ROOT, ROOT + "detail/"]
    assert [d["title"] for d in docs] == ["Formularios", "Detalle"]
    page = docs[0]
    assert page["language"] == "es"
    assert page["sha256"] == hashlib.sha256(page["text"].encode()).hexdigest()
    assert page["id"] == "web-" + hashlib.sha256(ROOT.encode()).hexdigest()[:20]
    assert page["text"] == "\n\n".join(p["text"] for p in page["passages"])
    assert any(
        p["locator"].startswith("#controls") and p["text"] == "Una etiqueta identifica el control."
        for p in page["passages"]
    )
    assert not any(t in page["text"] for t in ("No incluir", "Oculto", "Privado", "No ejecutar"))


@pytest.mark.parametrize(
    "address",
    [
        "http://www.w3.org/WAI/",
        "https://www.w3.org/WAI/../private",
        "https://www.w3.org/WAI/%2e%2e/private",
        "https://www.w3.org:8443/WAI/",
        "https://www.w3.org@other.example/WAI/",
        "https://www.w3.org/WAI-extra/test",
        "https://www.w3.org/WAI/?access_token=abc",
        "https://127.0.0.1/",
    ],
)
def test_invalid_scope_never_connects(monkeypatch, address):
    calls = serve(monkeypatch, {})
    with pytest.raises(ValueError):
        web.crawl_pages(address)
    assert not calls


@pytest.mark.parametrize(
    "rules, target, expected",
    [
        ("User-agent: *\nDisallow: /WAI/*\n", "", "robots"),
        ("", "https://www.w3.org/other", "prefix"),
        ("", "https://disallowed.example/other", "prefix"),
    ],
)
def test_robots_and_redirects_checked_before_following(monkeypatch, rules, target, expected):
    calls = serve(
        monkeypatch,
        {
            ROBOTS: (200, "text/plain", "", rules),
            ROOT: (302, "text/html", target, ""),
        },
    )
    with pytest.raises(ValueError, match=expected):
        web.crawl_pages(ROOT)
    assert calls == ([ROBOTS] if rules else [ROBOTS, ROOT])


def test_mixed_dns_answer_refused(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError, match="non-public"):
        web._pinned_connection("www.w3.org", 1)


def test_robots_specific_user_agent_and_longest_match():
    groups = web._robots_groups(
        b"User-agent: *\nDisallow: /\nUser-agent: KnowledgeCatalogCurator\nDisallow: /a/*\nAllow: /a/public$"
    )
    assert web._allowed("/a/public", groups)
    assert not web._allowed("/a/public/nested", groups)


def test_operator_can_enable_a_document_collection_without_granting_other_paths(monkeypatch):
    new = "https://docs.example.org/guide/"
    calls = serve(
        monkeypatch,
        {
            "https://docs.example.org/robots.txt": (404, "text/plain", "", ""),
            new: (200, "text/html", "", "<main><h1>Example</h1><p>Text.</p></main>"),
        },
    )
    monkeypatch.setenv("KC_WEB_ALLOWED_PREFIXES", new)
    assert web.crawl_pages(new, 1)[0]["title"] == "Example"
    with pytest.raises(ValueError, match="enabled"):
        web.crawl_pages(new, 1, follow_prefix="https://docs.example.org/")
    assert len(calls) == 2
