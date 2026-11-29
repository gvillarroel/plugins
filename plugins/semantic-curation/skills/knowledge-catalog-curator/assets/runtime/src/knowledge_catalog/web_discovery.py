"""Topic-driven discovery in explicitly approved public documentation collections."""

from __future__ import annotations

import heapq
import http.client
import math
import re
import time
from collections import Counter
from html import escape
from urllib.parse import urljoin, urlsplit

from markdown_it import MarkdownIt

from . import web_corpus as web

MAX_SEEDS = 12
MAX_VISITS = 64
MAX_RESULTS = 32
MAX_DEPTH = 4
MAX_FRONTIER = 4096
DOCUMENT_BYTES = 4 * 1024 * 1024
DOCUMENT_CHARACTERS = 256 * 1024
SCAN_DOCUMENT_BYTES = 32 * 1024 * 1024
TIME_BUDGET = 50
REDIRECTS = {301, 302, 303, 307, 308}
GITHUB_NAVIGATION = frozenset({
    "actions", "activity", "branches", "commits", "compare", "contributors", "discussions",
    "forks", "graphs", "issues", "network", "projects", "pull", "pulls", "pulse", "security",
    "settings", "stargazers", "tags", "watchers",
})


def _terms(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _matches(text, patterns):
    normalized = " " + _terms(text) + " "
    return [topic for topic, pattern in patterns.items() if pattern in normalized]


def _rank(page, patterns):
    title_hits = _matches(page["title"], patterns)
    hits = Counter()
    best = []
    for p in page["passages"]:
        matched = _matches(p["text"], patterns)
        if matched:
            hits.update(matched)
            best.append((len(matched), p, matched))
    if not hits and not title_hits:
        return None
    matched = [topic for topic in patterns if hits[topic] or topic in title_hits]
    score = len(matched) * 8 + len(title_hits) * 4 + sum(min(n, 4) for n in hits.values())
    excerpts = []
    for _, p, topics in sorted(best, key=lambda row: -row[0])[:2]:
        # Return a contiguous piece of the stored text. read_domain_document can retrieve the rest.
        position = p["text"].casefold().find(topics[0].casefold())
        start = max(0, position - 70)
        excerpts.append({"locator": p["locator"], "text": p["text"][start : start + 250], "topics": topics})
    return {
        "url": page["url"], "title": page["title"], "score": score, "matched_topics": matched,
        "sha256": page["sha256"], "passages": excerpts,
    }


def _parse(url, headers, raw):
    mime = headers.get_content_type().lower()
    if mime in {"text/html", "application/xhtml+xml"}:
        return web._extract(url, raw, headers.get_content_charset(), navigation=True, max_text=DOCUMENT_CHARACTERS)
    path = urlsplit(url).path
    if mime not in {"text/markdown", "text/x-markdown"} and not (
        mime in {"text/plain", "application/octet-stream"}
        and (path.lower().endswith((".md", ".mdx", ".markdown")) or path.endswith("/llms.txt"))
    ):
        raise ValueError(f"Unsupported documentation format ({mime}).")
    text = raw.decode(headers.get_content_charset() or "utf-8-sig")
    if len(text) > 1024 * 1024:
        raise ValueError("Markdown exceeds the one-million-character parsing budget.")
    # Parse CommonMark and embedded HTML as inert input to the offline text extractor.
    # Scripts, badges and styles contribute no evidence text. No document HTML is served.
    body = MarkdownIt("commonmark").render(text)
    title = escape(path.rsplit("/", 1)[-1])
    return web._extract(url, f"<html><head><title>{title}</title></head><body><main>{body}</main></body></html>"
                        .encode(), "utf-8", navigation=True, max_text=DOCUMENT_CHARACTERS)


def _robots(host, deadline):
    url = f"https://{host}/robots.txt"
    seen = set()
    for _ in range(5):
        if url in seen:
            break
        seen.add(url)
        status, headers, body = web._read(url, deadline, limit=512_000)
        if status in REDIRECTS and headers.get("Location"):
            url = web._url(urljoin(url, headers["Location"]))
            if urlsplit(url).hostname != host:
                raise ValueError("robots.txt redirected to a different host.")
            continue
        if status not in {200, 404, 410}:
            raise ValueError(f"Could not verify robots.txt (HTTP {status}).")
        rules = web._robots_groups(body) if status == 200 else []
        try:
            delay = max([0.0, *(float(v) for name, v in rules if name == "crawl-delay")])
        except ValueError as exc:
            raise ValueError("Invalid robots.txt crawl delay.") from exc
        if not math.isfinite(delay) or delay > web.HTTP_TIMEOUT:
            raise ValueError("robots.txt crawl delay exceeds the scan window.")
        return rules, delay
    raise ValueError("Too many robots.txt redirects.")


def _in_scopes(url, scopes):
    return any(web._inside(url, scope) for scope in scopes)


class _Scan:
    def __init__(self, scopes, topics):
        self.scopes = scopes
        self.patterns = {topic: " " + _terms(topic) + " " for topic in topics}
        self.deadline = time.monotonic() + TIME_BUDGET
        self.robots = {}
        self.previous = {}
        self.visited = set()
        self.excluded = Counter()
        self.document_bytes = 0

    def read_document(self, url):
        limit = min(DOCUMENT_BYTES, SCAN_DOCUMENT_BYTES - self.document_bytes)
        if limit <= 0:
            raise ValueError("Document download budget reached.")
        try:
            status, headers, raw = web._read(url, self.deadline, limit=limit)
        except ValueError as exc:
            if "exceeds the download size limit" in str(exc):
                self.document_bytes += limit
            raise
        self.document_bytes += len(raw)
        return status, headers, raw

    def fetch(self, url):
        for _ in range(5):
            if url in self.visited:
                raise ValueError("Already visited this destination.")
            self.visited.add(url)
            host = urlsplit(url).hostname
            if host not in self.robots:
                try:
                    self.robots[host] = _robots(host, self.deadline)
                except (ValueError, OSError, http.client.HTTPException) as error:
                    self.robots[host] = str(error)
                self.previous[host] = time.monotonic()
            policy = self.robots[host]
            if isinstance(policy, str):
                raise ValueError(policy)
            rules, delay = policy
            if not web._allowed(urlsplit(url).path, rules):
                raise ValueError("Blocked by robots.txt.")
            wait = self.previous[host] + delay - time.monotonic()
            if wait > 0:
                if time.monotonic() + wait >= self.deadline:
                    raise ValueError("Insufficient scan time for the site's crawl delay.")
                time.sleep(wait)
            try:
                status, headers, raw = self.read_document(url)
            finally:
                self.previous[host] = time.monotonic()
            if status in REDIRECTS and headers.get("Location"):
                url = web._url(urljoin(url, headers["Location"]))
                if not _in_scopes(url, self.scopes):
                    raise ValueError("Redirect leaves the selected documentation collections.")
                continue
            if status != 200:
                raise ValueError(f"HTTP {status}.")
            return _parse(url, headers, raw)
        raise ValueError("Too many redirects.")

    def candidate_links(self, links):
        choices = {}
        for href, label in links:
            try:
                url = web._url(href)
            except ValueError:
                self.excluded["invalid_or_non_https"] += 1
                continue
            if not _in_scopes(url, self.scopes):
                self.excluded["outside_scope"] += 1
                continue
            location = urlsplit(url)
            parts = location.path.strip("/").split("/")
            if location.hostname == "github.com" and (
                parts[0] in {"login", "signup", "session", "notifications", "settings", "orgs", "sponsors"}
                or len(parts) > 2 and parts[2] in GITHUB_NAVIGATION
            ):
                self.excluded["community_or_repository_navigation"] += 1
                continue
            score = len(_matches(label + " " + location.path, self.patterns))
            choices[url] = max(score, choices.get(url, 0))
        return sorted(choices.items(), key=lambda pair: -pair[1])


def _bounded(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}.")


def _scopes(seeds, extra_prefixes):
    allowed = [*web.allowed_prefixes(), *extra_prefixes]
    scopes = set()
    for seed in seeds:
        roots = [root for root in allowed if web._inside(seed, root)]
        if not roots:
            raise ValueError(f"Seed outside the approved prefixes: {seed}. Configure this domain with "
                             "'kc domains allow-web-prefix DOMAIN HTTPS_PREFIX' or KC_WEB_ALLOWED_PREFIXES.")
        # Use only seed collections. A configured collection for a different site is not an invitation to visit it.
        scopes.add(max(roots, key=len))
    return sorted(scopes)


def capture_selected(candidates, *, extra_prefixes=()):
    """Re-read only the chosen URLs. Resolve all scopes before touching the network."""
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_RESULTS:
        raise ValueError(f"Select between 1 and {MAX_RESULTS} documents.")
    expected = {}
    for item in candidates:
        if (not isinstance(item, dict) or set(item) != {"url", "sha256"} or
            not isinstance(item["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", item["sha256"])):
            raise ValueError("Each document needs the exact URL and SHA-256 from the preview.")
        url = web._url(item["url"])
        if url in expected:
            raise ValueError("Select each document once.")
        expected[url] = item["sha256"]
    scan = _Scan(_scopes(expected, extra_prefixes), [])
    pages = []
    for url, digest in expected.items():
        page, _ = scan.fetch(url)
        if page["url"] != url or page["sha256"] != digest:
            raise ValueError(f"Document changed since preview: {url}. Run discovery again.")
        pages.append(page)
    return pages


def discover_pages(seeds, topics, max_pages=24, max_depth=2, max_results=10, *, extra_prefixes=()):
    """Return ranked public pages plus a compact audit; the caller decides whether to store any pages."""
    _bounded(max_pages, "max_pages", 1, MAX_VISITS)
    _bounded(max_depth, "max_depth", 0, MAX_DEPTH)
    _bounded(max_results, "max_results", 1, MAX_RESULTS)
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= min(MAX_SEEDS, max_pages):
        raise ValueError(f"Supply 1–{MAX_SEEDS} seed URLs, up to the page budget.")
    if not isinstance(topics, list) or not 1 <= len(topics) <= 24 or any(
        not isinstance(t, str) or not 2 <= len(t.strip()) <= 80 or not _terms(t) for t in topics
    ):
        raise ValueError("Supply 1–24 search terms or phrases, each 2–80 characters long.")
    seeds = list(dict.fromkeys(web._url(url) for url in seeds))
    topics = list(dict.fromkeys(t.strip() for t in topics))
    scopes = _scopes(seeds, extra_prefixes)
    scan = _Scan(scopes, topics)
    queue = [(-100, 0, i, seed) for i, seed in enumerate(seeds)]
    heapq.heapify(queue)
    queued = set(seeds)
    skipped, ranked = [], []
    examined = parsed = 0
    while queue and examined < max_pages and scan.document_bytes < SCAN_DOCUMENT_BYTES and time.monotonic() < scan.deadline:
        _, depth, _, url = heapq.heappop(queue)
        if url in scan.visited:
            continue
        examined += 1
        try:
            page, links = scan.fetch(url)
        except (ValueError, LookupError, OSError, http.client.HTTPException) as exc:
            skipped.append({"url": url, "reason": str(exc)})
            continue
        parsed += 1
        match = _rank(page, scan.patterns)
        if match:
            match["depth"] = depth
            ranked.append((match, page))
        else:
            skipped.append({"url": page["url"], "reason": "No topic matches in captured content."})
        if depth < max_depth:
            for target, priority in scan.candidate_links(links):
                if target in queued or target in scan.visited:
                    continue
                if len(queued) >= MAX_FRONTIER:
                    scan.excluded["frontier_limit"] += 1
                    continue
                heapq.heappush(queue, (-priority, depth + 1, len(queued), target))
                queued.add(target)
    ranked.sort(key=lambda pair: (-pair[0]["score"], pair[0]["depth"], pair[0]["url"]))
    # Some documentation serves the same paragraphs at slash, HTML and Markdown aliases.
    distinct = {}
    for match, doc in ranked:
        digest = doc["sha256"]
        if digest in distinct:
            skipped.append({"url": match["url"], "reason": "Duplicate captured text.",
                            "duplicate_of": distinct[digest][0]["url"]})
        else:
            distinct[digest] = (match, doc)
    selected = list(distinct.values())[:max_results]
    remaining = sum(url not in scan.visited for _, _, _, url in queue)
    reason = "frontier_exhausted"
    if remaining:
        if scan.document_bytes >= SCAN_DOCUMENT_BYTES:
            reason = "download_budget"
        else:
            reason = "page_budget" if examined == max_pages else "time_budget"
    return {
        "topics": topics, "seeds": seeds, "scopes": sorted(scopes),
        "max_pages": max_pages, "max_depth": max_depth, "max_results": max_results,
        "pages_examined": examined, "pages_parsed": parsed, "pages_matched": len(distinct),
        "duplicate_matches": len(ranked) - len(distinct),
        "document_bytes": scan.document_bytes, "document_byte_budget": SCAN_DOCUMENT_BYTES,
        "remaining_candidates": remaining, "stop_reason": reason,
        "excluded_link_counts": dict(scan.excluded), "skipped": skipped,
        "matches": [info for info, _ in selected],
    }, [doc for _, doc in selected]
