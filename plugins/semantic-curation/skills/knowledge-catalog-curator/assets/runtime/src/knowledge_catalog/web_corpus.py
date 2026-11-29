"""Bounded HTTPS collection of public documentation with stable, evidence-addressable passages."""

from __future__ import annotations

import fnmatch
import hashlib
import http.client
import ipaddress
import os
import re
import socket
import ssl
import time
from collections import deque
from datetime import UTC, datetime
from urllib.parse import urldefrag, urljoin, urlsplit

from lxml import etree, html

USER_AGENT = "KnowledgeCatalogCurator"
DEFAULT_PREFIX = "https://www.w3.org/WAI/"
MAX_PAGES = 5
MAX_BYTES = 1_048_576
MAX_TEXT = 65_536
HTTP_TIMEOUT = 6
CRAWL_SECONDS = 40


def _url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 1600 or re.search(r"[\s\\\x00-\x1f]", value):
        raise ValueError("Invalid documentation URL.")
    parsed = urlsplit(urldefrag(value).url)
    host = parsed.hostname or ""
    path = parsed.path or "/"
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != host
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host)
        or not re.fullmatch(r"/[A-Za-z0-9/_.~-]*", path)
        or any(s in (".", "..") for s in path.split("/"))
        or "//" in path
        or parsed.query
    ):
        raise ValueError("Use an HTTPS documentation URL without a query string, port or credentials.")
    return f"https://{host}{path}"


def _inside(url: str, scope: str) -> bool:
    return url.rstrip("/") == scope.rstrip("/") or url.startswith(scope.rstrip("/") + "/")


def _pinned_connection(host: str, timeout: float) -> http.client.HTTPSConnection:
    """Use only an examined public IP while authenticating TLS to the original hostname."""
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(addr[0]) for *_, addr in infos]
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise ValueError("The site resolves to a non-public address.")
    conn = http.client.HTTPSConnection(host, timeout=timeout, context=ssl.create_default_context())
    # http.client applies its normal TLS/certificate verification after obtaining this socket.
    ip = infos[0][-1][0]
    conn._create_connection = lambda _address, timeout, source: socket.create_connection(
        (ip, 443), timeout, source
    )
    return conn


def _read(url: str, deadline: float, limit: int = MAX_BYTES):
    left = deadline - time.monotonic()
    if left <= 0:
        raise ValueError("The crawl timed out.")
    parsed = urlsplit(url)
    conn = _pinned_connection(parsed.hostname, min(left, HTTP_TIMEOUT))
    try:
        conn.request(
            "GET", parsed.path, headers={"User-Agent": USER_AGENT + "/1.0", "Accept-Encoding": "identity"}
        )
        response = conn.getresponse()
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("The site did not return uncompressed content.")
        raw = bytearray()
        while len(raw) <= limit:
            if time.monotonic() > deadline:
                raise ValueError("The crawl timed out.")
            block = response.read1(min(65_536, limit + 1 - len(raw)))
            if not block:
                break
            raw.extend(block)
        if len(raw) > limit:
            raise ValueError("The document exceeds the download size limit.")
        return response.status, response.headers, bytes(raw)
    finally:
        conn.close()


def _robots_groups(body: bytes):
    groups, agents, directives = [], [], []
    for line in body.decode("utf-8-sig", errors="replace").splitlines():
        name, sep, value = line.partition("#")[0].partition(":")
        if not sep:
            continue
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent":
            if directives:
                groups.append((agents, directives))
                agents, directives = [], []
            agents.append(value.lower())
        elif agents:
            directives.append((name, value))
    groups.append((agents, directives))
    exact = [rules for names, rules in groups if USER_AGENT.lower() in names]
    return [rule for rules in (exact or [r for n, r in groups if "*" in n]) for rule in rules]


def _allowed(path, rules):
    matches = []
    for name, pattern in rules:
        if name not in {"allow", "disallow"} or not pattern.startswith("/"):
            continue
        body = pattern.removesuffix("$").replace("[", "[[]").replace("?", "[?]")
        if fnmatch.fnmatchcase(path, body if pattern.endswith("$") else body + "*"):
            matches.append((len(pattern.rstrip("$").replace("*", "")), name == "allow"))
    return max(matches, default=(0, True))[1]


def _extract(url, raw, charset, *, navigation=False, max_text=MAX_TEXT):
    try:
        root = html.document_fromstring(raw, parser=html.HTMLParser(encoding=charset or "UTF-8", no_network=True))
    except (ValueError, LookupError, etree.ParserError) as exc:
        raise ValueError("The HTML does not contain a readable document.") from exc
    # On GitHub the document is inside a repository shell with file tables, keyboard help
    # and user links. Keep its rendered Markdown as the source and discovery collection.
    articles = root.xpath("//article[contains(concat(' ',normalize-space(@class),' '),' markdown-body ')]"
                          ) if urlsplit(url).hostname == "github.com" and navigation else []
    content = articles or root.xpath("//main") or root.xpath("//article") or root.xpath("//body")
    if not content:
        raise ValueError("The document contains no HTML text.")
    main = content[0]
    # Documentation indexes often put their only topic links in a sidebar. Keep their
    # destinations for discovery, but omit navigation text from evidence passages.
    nav_links = []
    if navigation:
        for a in (main if articles else root).xpath(".//a[@href and not(starts-with(@href, '#'))]"):
            try:
                href = urljoin(url, a.get("href"))
            except ValueError:
                continue
            nav_links.append((href, " ".join(a.text_content().split())[:180]))
    ignored = ".//script|.//style|.//nav|.//aside|.//footer|.//noscript|.//template|.//*[@hidden or @aria-hidden='true']"
    for element in main.xpath(ignored):
        if element.getparent() is not None:
            element.drop_tree()

    def normalize(s):
        return " ".join(s.split())

    title = normalize(main.xpath("string(.//h1)") or root.xpath("string(//title)"))
    blocks, links = [], []
    section = "main"
    ordinal = 0
    for node in main.iter():
        if not isinstance(node.tag, str):
            continue
        if not navigation and node.tag == "a" and node.get("href") and not node.get("href").startswith("#"):
            try:
                links.append(urljoin(url, node.get("href")))
            except ValueError:
                continue
        if node.tag not in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "dt", "dd", "pre", "td", "th"}:
            continue
        if node.tag.startswith("h") and node.get("id"):
            section = node.get("id")[:120]
        if node.tag in {"li", "dd", "td", "th"} and node.xpath(".//p|.//li|.//pre"):
            continue
        text = normalize(node.text_content())
        if text:
            ordinal += 1
            blocks.append({"locator": f"#{section} · {ordinal}", "text": text})
    text = "\n\n".join(block["text"] for block in blocks)
    if not blocks or not title or len(text) > max_text:
        raise ValueError(f"The page needs a title and text within the {max_text:,}-character limit.")
    return {
        "id": "web-" + hashlib.sha256(url.encode()).hexdigest()[:20],
        "url": url,
        "title": title,
        "language": root.get("lang", ""),
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "passages": blocks,
    }, nav_links if navigation else links


def allowed_prefixes():
    return [
        _url(x.strip()) for x in os.getenv("KC_WEB_ALLOWED_PREFIXES", DEFAULT_PREFIX).split(",") if x.strip()
    ]


def _crawl(seed_url, max_pages, follow_prefix, extra_prefixes):
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PAGES:
        raise ValueError(f"Choose between 1 and {MAX_PAGES} pages.")
    seed = _url(seed_url)
    scope = _url(follow_prefix) if follow_prefix else seed
    approved = [*allowed_prefixes(), *extra_prefixes]
    if not _inside(seed, scope) or not any(_inside(scope, p) for p in approved):
        raise ValueError("The origin or path prefix is not enabled in KC_WEB_ALLOWED_PREFIXES.")
    deadline = time.monotonic() + CRAWL_SECONDS
    host = urlsplit(seed).hostname
    status, _, robots = _read(f"https://{host}/robots.txt", deadline, limit=512_000)
    if status != 200 and status not in (404, 410):
        raise ValueError(f"Could not verify robots.txt (HTTP {status}).")
    rules = _robots_groups(robots) if status == 200 else []
    try:
        delay = max([0.0, *(float(v) for k, v in rules if k == "crawl-delay")])
    except ValueError as exc:
        raise ValueError("The site specifies an invalid crawl delay.") from exc
    if not delay <= HTTP_TIMEOUT:
        raise ValueError("The site's crawl delay exceeds the available crawl time.")
    queue, visited, documents = deque([seed]), set(), []
    previous = time.monotonic()
    while queue and len(documents) < max_pages:
        url = queue.popleft()
        for _ in range(5):
            if url in visited:
                break
            visited.add(url)
            if not _allowed(urlsplit(url).path, rules):
                if url == seed:
                    raise ValueError("The site's robots.txt restricts access to the starting page.")
                break
            wait = previous + delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            status, headers, raw = _read(url, deadline)
            previous = time.monotonic()
            if status in {301, 302, 303, 307, 308}:
                location = headers.get("Location")
                if not location:
                    raise ValueError("The site returned a redirect without a destination.")
                url = _url(urljoin(url, location))
                if not _inside(url, scope):
                    raise ValueError("The redirect leaves the permitted path prefix.")
                continue
            if status != 200 or headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
                if url == seed or not documents:
                    raise ValueError(f"Expected a public HTML document (HTTP {status}).")
                break
            page, references = _extract(url, raw, headers.get_content_charset())
            discovered = []
            for link in references:
                try:
                    target = _url(link)
                except ValueError:
                    continue
                if _inside(target, scope) and target != url and target not in discovered:
                    discovered.append(target)
                if len(discovered) == 80:
                    break
            page["discovered_links"] = discovered
            documents.append(page)
            queue.extend(s for s in discovered if s not in visited and s not in queue)
            break
        else:
            raise ValueError("The documentation URL returned too many redirects.")
        if len(visited) >= 40:
            break
    if not documents:
        raise ValueError("The crawl returned no documents within the requested scope.")
    return documents


def crawl_pages(
    seed_url: str, max_pages: int = 3, *, follow_prefix: str | None = None, extra_prefixes=()
) -> list[dict]:
    """Read public HTML under an administrator-approved path. No credentials or storage are used."""
    try:
        return _crawl(seed_url, max_pages, follow_prefix, extra_prefixes)
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f"Could not read the documentation site ({type(exc).__name__}).") from exc


crawl_documents = crawl_pages
