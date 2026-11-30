"""Run the normal app over stdio with deterministic public-document responses for browser QA."""

from email.message import Message

from knowledge_catalog import domain_server, web_corpus

GUIDES = "https://docs.example.org/guides/"
PAGES = {
    "https://docs.example.org/robots.txt": "",
    GUIDES: '<h1>Guides</h1><nav><a href="cloud">Cloud</a><a href="local">Local</a></nav>',
    GUIDES + "cloud": "<h1>Cloud runner guide</h1><p>The cloud runner can use a managed sandbox.</p>",
    GUIDES + "long-cloud": (
        "<h1>Cloud runner guide</h1><p>The cloud runner can use a managed sandbox.</p><p>"
        + "🌐" * 4100 + " within the first window " + "🌐" * 12000 + " milestone beyond the first window</p>"
    ),
    GUIDES + "local": "<h1>Local runner guide</h1><p>You can self-host the runner on your workstation.</p>",
}


def read(url, deadline, limit=web_corpus.MAX_BYTES):
    headers = Message()
    headers["Content-Type"] = "text/plain" if url.endswith("robots.txt") else "text/html"
    return 200 if url in PAGES else 404, headers, PAGES.get(url, "").encode()


if __name__ == "__main__":
    web_corpus._read = read
    domain_server.main()
