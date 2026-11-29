from email.message import Message

import pytest

from knowledge_catalog import web_corpus as web
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.web_discovery import discover_pages

ROOT = "https://a.example.org/docs/"
SECOND = "https://b.example.org/project/"
ROBOTS = "https://a.example.org/robots.txt"
SECOND_ROBOTS = "https://b.example.org/robots.txt"


def responses(monkeypatch, pages):
    calls = []

    def read(url, deadline, limit=web.MAX_BYTES):
        calls.append(url)
        status, mime, body = pages[url]
        headers = Message()
        headers["Content-Type"] = mime
        if status in {301, 302}:
            headers["Location"] = body
        return status, headers, body.encode()

    monkeypatch.setattr(web, "_read", read)
    monkeypatch.setenv("KC_WEB_ALLOWED_PREFIXES", "")
    return calls


def test_multisite_ranking_follows_navigation_and_markdown_and_can_exceed_five_pages(monkeypatch):
    topics = ["cloud", "self-hosted"]
    pages = {
        ROBOTS: (302, "text/html", "/rules.txt"),
        "https://a.example.org/rules.txt": (200, "text/plain", "User-agent: *\nDisallow: /docs/private"),
        SECOND_ROBOTS: (404, "text/plain", ""),
        ROOT: (200, "text/html", "<main><h1>Index</h1></main><nav>"
              + "".join(f'<a href="{n}">Misc {n}</a>' for n in range(5))
              + '<a href="private">Cloud</a><a href="cloud">Cloud systems</a></nav>'),
        ROOT + "cloud": (200, "text/html", "<main><h1>Cloud setup</h1><p>Cloud jobs can run remotely.</p></main>"),
        SECOND + "llms.txt": (200, "text/plain", "# Project\n\n[Configuration](config.md)"),
        SECOND + "config.md": (200, "text/plain", "# Self-hosted cloud\n\nRun a self-hosted cloud instance."),
    }
    for n in range(5):
        pages[ROOT + str(n)] = (200, "text/html", f"<h1>Misc {n}</h1><p>No search term here.</p>")
    calls = responses(monkeypatch, pages)
    audit, captured = discover_pages([ROOT, SECOND + "llms.txt"], topics, 16, 2, 4,
                                     extra_prefixes=[ROOT, SECOND])
    assert audit["pages_examined"] == 10 and audit["pages_parsed"] == 9
    assert audit["scopes"] == [ROOT, SECOND]
    assert audit["stop_reason"] == "frontier_exhausted"
    assert [d["title"] for d in captured] == ["Self-hosted cloud", "Cloud setup"]
    assert audit["matches"][0]["matched_topics"] == topics
    assert any(p["text"] == "Run a self-hosted cloud instance." for p in captured[0]["passages"])
    for match, doc in zip(audit["matches"], captured):
        text_by_id = {p["locator"]: p["text"] for p in doc["passages"]}
        assert all(p["text"] in text_by_id[p["locator"]] for p in match["passages"])
    assert calls[:5] == [ROBOTS, "https://a.example.org/rules.txt", ROOT, SECOND_ROBOTS, SECOND + "llms.txt"]
    assert calls.index(ROOT + "cloud") < calls.index(ROOT + "0")
    assert ROOT + "private" not in calls
    assert any(s["url"].endswith("private") and "robots.txt" in s["reason"] for s in audit["skipped"])


def test_limits_empty_results_and_external_redirects(monkeypatch):
    pages = {
        ROBOTS: (404, "text/plain", ""),
        ROOT: (200, "text/html", '<main><h1>Index</h1><a href="red">Cloud</a><a href="guide">FAQ</a>'
              '<a href="https://b.example.org/project/untrusted">Guide</a></main>'),
        ROOT + "red": (301, "text/html", SECOND),
        ROOT + "guide": (200, "text/html", "<main><h1>Hosting</h1><p>Further reading.</p></main>"),
    }
    calls = responses(monkeypatch, pages)
    for args in [([ROOT], [], 1, 2, 1), ([ROOT], ["hi"], 65, 1, 2), ([ROOT], ["hi"], 2, 5, 1),
                 ([ROOT], ["hi"], 1, 1, 33), ([ROOT, SECOND], ["hi"], 1, 2, 1)]:
        with pytest.raises(ValueError):
            discover_pages(*args, extra_prefixes=[ROOT, SECOND])
    with pytest.raises(ValueError, match="allow-web-prefix"):
        discover_pages([ROOT, SECOND], ["hi"], extra_prefixes=[ROOT])
    assert not calls
    result, docs = discover_pages([ROOT], ["cloud"], 2, 2, 2, extra_prefixes=[ROOT, SECOND])
    assert docs == [] and result["scopes"] == [ROOT]
    assert result["remaining_candidates"] == 1 and result["stop_reason"] == "page_budget"
    assert result["excluded_link_counts"]["outside_scope"] == 1
    assert [s["reason"] for s in result["skipped"]][-1].startswith("Redirect leaves")
    assert calls == [ROBOTS, ROOT, ROOT + "red"]
    assert discover_pages([ROOT], ["cloud"], 2, 0, 1, extra_prefixes=[ROOT])[0]["pages_examined"] == 1


def test_domain_operator_scope_preview_save_idempotence_and_stale_scan(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.db")
    for name in ["harnesses", "other"]:
        store.request_domain(name, name)
    pages = {ROBOTS: (404, "text/plain", ""), ROOT: (200, "text/html", "<h1>Cloud</h1><p>Use a VM.</p>")}
    calls = responses(monkeypatch, pages)
    store.semantic.allow_web_prefixes("harnesses", [ROOT])
    assert store.semantic.allow_web_prefixes("harnesses", [ROOT])["allowed_prefixes"] == [ROOT]
    tools = domain_tools(store)
    assert "allow_web_prefixes" not in tools
    scan = tools["discover_domain_documents"]
    with pytest.raises(ValueError, match="allow-web-prefix"):
        scan(domain_id="other", expected_revision=1, seeds=[ROOT], topics=["cloud"])
    assert not calls
    args = {"domain_id": "harnesses", "expected_revision": 1, "seeds": [ROOT], "topics": ["cloud"]}
    preview = scan(**args)
    assert len(preview["matches"]) == 1 and preview["changed"] == [] and preview["domain"]["revision"] == 1
    saved = scan(**args, save=True)
    source = saved["matches"][0]["source_id"]
    assert saved["changed"] == [source]
    assert saved["domain"]["revision"] == 2 and store.open_domain("other")["items"] == []
    repeated = scan(**{**args, "expected_revision": 2}, save=True)
    assert repeated["changed"] == [] and repeated["domain"]["revision"] == 2
    with pytest.raises(ValueError, match="revision"):
        scan(**args, save=True)
    assert calls == [ROBOTS, ROOT] * 3
    original = web._read

    def mutate_during_fetch(url, deadline, limit=web.MAX_BYTES):
        if url == ROOT:
            store.domain_action("harnesses", "update", 2, {"description": "Concurrent edit"})
        return original(url, deadline, limit)

    monkeypatch.setattr(web, "_read", mutate_during_fetch)
    pages[ROOT] = (200, "text/html", "<h1>Cloud setup</h1><p>Updated.</p>")
    with pytest.raises(ValueError, match="revision"):
        scan(**{**args, "expected_revision": 2}, save=True)
    assert store.open_domain("harnesses")["items"][0]["title"] == "Cloud"


def test_selected_capture_checks_every_hash_and_revision_before_writing(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.db")
    for name in ("harnesses", "other"):
        store.request_domain(name, name)
    pages = {
        ROBOTS: (404, "text/plain", ""), ROOT: (200, "text/html", '<h1>Cloud</h1><a href="b">More</a>'),
        ROOT + "b": (200, "text/html", "<h1>Cloud hosting</h1><p>Provision a runner.</p>"),
    }
    calls = responses(monkeypatch, pages)
    store.semantic.allow_web_prefixes("harnesses", [ROOT])
    api = domain_tools(store)
    matches = api["discover_domain_documents"]("harnesses", 1, [ROOT], ["cloud"])["matches"]
    selected = [{k: m[k] for k in ("url", "sha256")} for m in matches]
    capture = api["capture_discovered_documents"]
    calls.clear()
    with pytest.raises(ValueError, match="allow-web-prefix"):
        capture("other", 1, selected)
    with pytest.raises(ValueError, match="once"):
        capture("harnesses", 1, selected * 2)
    assert not calls
    pages[selected[1]["url"]] = (200, "text/html", "<h1>New instructions</h1>")
    with pytest.raises(ValueError, match="changed since preview"):
        capture("harnesses", 1, selected)
    assert store.open_domain("harnesses")["items"] == []
    calls.clear()
    saved = capture("harnesses", 1, selected[:1])
    assert calls == [ROBOTS, selected[0]["url"]]
    assert len(saved["documents"]) == 1 and saved["domain"]["revision"] == 2
    assert saved["documents"][0]["sha256"] == selected[0]["sha256"]
    assert store.open_domain("other")["items"] == []
    with pytest.raises(ValueError, match="revision"):
        capture("harnesses", 1, selected[:1])


def test_skips_github_community_links_and_duplicate_content_but_follows_explicit_seeds(monkeypatch):
    github = "https://github.com/org/repo/"
    discussion = github + "discussions/123"
    pages = {
        "https://github.com/robots.txt": (404, "text/plain", ""),
        github: (200, "text/html", '<h1>Cloud</h1><nav><a href="discussions/123">Cloud</a>'
                 '<a href="guide">Guide</a><a href="guide/">Guide</a></nav>'),
        discussion: (200, "text/html", "<h1>Cloud discussion</h1>"),
    }
    for path in ["guide", "guide/"]:
        pages[github + path] = (200, "text/html", "<h1>Guide</h1><p>Cloud hosting.</p>")
    calls = responses(monkeypatch, pages)
    report, docs = discover_pages([github], ["cloud"], extra_prefixes=[github])
    assert len(docs) == 2 and report["duplicate_matches"] == 1
    assert report["excluded_link_counts"]["community_or_repository_navigation"] == 1
    assert report["skipped"][0]["duplicate_of"] == github + "guide"
    assert discussion not in calls
    assert discover_pages([discussion], ["cloud"], extra_prefixes=[github])[1][0]["url"] == discussion


def test_github_markdown_body_and_raw_inline_html_are_used_as_documents(monkeypatch):
    github = "https://github.com/org/repo"
    raw_url = SECOND + "README.md"
    pages = {
        "https://github.com/robots.txt": (404, "text/plain", ""), SECOND_ROBOTS: (404, "text/plain", ""),
        github: (200, "text/html", '<main><h1>Repo home</h1><p>Navigation: cloud</p>'
                 '<a href="/org/repo/discussions/1">Community</a><article class="markdown-body entry-content">'
                 '<h1>Runner</h1><p>Local execution</p></article></main>'),
        raw_url: (200, "text/plain", '# Runner\n\n<p>Local execution.</p>\n\n<script>cloud</script>'),
    }
    calls = responses(monkeypatch, pages)
    report, docs = discover_pages([github, raw_url], ["local", "cloud"], extra_prefixes=[github, SECOND])
    assert len(docs) == 2
    assert all(x["matched_topics"] == ["local"] and x["title"] == "Runner" for x in report["matches"])
    assert all("script>" not in doc["text"] for doc in docs)
    assert all(not url.endswith("/discussions/1") for url in calls)


def test_long_docs_and_scan_download_budget(monkeypatch):
    from knowledge_catalog import web_discovery

    body = '<h1>Cloud</h1><p>' + "x" * 115000 + '</p><nav><a href="next">Next</a></nav>'
    pages = {ROBOTS: (404, "text/plain", ""), ROOT: (200, "text/html", body),
             ROOT + "next": (200, "text/html", "<h1>Next</h1>")}
    calls = responses(monkeypatch, pages)
    monkeypatch.setattr(web_discovery, "SCAN_DOCUMENT_BYTES", len(body.encode()))
    report, docs = discover_pages([ROOT], ["cloud"], extra_prefixes=[ROOT])
    assert len(docs) == 1 and len(docs[0]["text"]) > 100000
    assert report["stop_reason"] == "download_budget" and report["remaining_candidates"] == 1
    assert calls == [ROBOTS, ROOT]
