"""Apply CSP to final Pages HTML after bundling and before upload."""

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
import sys


class Assets(HTMLParser):
    """Read actual script elements, excluding comments and JSON data."""

    def __init__(self):
        super().__init__()
        self.sources = set()
        self.inline = False
        self.base = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "base":
            self.base = True
        if tag != "script":
            return
        if "src" in attributes:
            if attributes["src"].startswith("https://cdnjs.cloudflare.com/"):
                self.sources.add(attributes["src"])
            else:
                self.sources.add("'self'")
        elif attributes.get("type", "").lower() in ("", "module", "application/javascript", "text/javascript"):
            self.inline = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False

    def handle_data(self, data):
        if self.inline and data.strip():
            digest = base64.b64encode(hashlib.sha256(data.encode("utf-8")).digest()).decode("ascii")
            self.sources.add(f"'sha256-{digest}'")


def protect(page):
    html = page.read_text(encoding="utf-8")
    header = re.split(r"</head\s*>|<body\b", html, maxsplit=1, flags=re.I)[0]
    if not html.strip() or re.search(r"""<meta\s+http-equiv=["']?content-security-policy\b""", header, re.I):
        return
    if "<head>" not in html.lower() and "<html>" in html.lower():
        html = html.replace("<html>", '<html><head><meta charset="utf-8"></head>', 1)
    head = re.search(r"<head(?:\s[^>]*)?>\s*(?:<meta\s+charset=[^>]+>)?", html, re.I)
    if not head:
        if "<html" not in html.lower():
            return  # Plain-text documentation fragments.
        raise ValueError(f"No head in {page}")
    if 'onclick="togglePrivate()"' in html:
        html = html.replace('onclick="togglePrivate()"', "data-toggle-private")
        binding = "<script>document.querySelectorAll('[data-toggle-private]').forEach(b => b.addEventListener('click', () => togglePrivate()));</script>"
        html = html.replace("</body>", binding + "</body>")
    assets = Assets()
    assets.feed(html)
    assets.close()
    scripts = " ".join(sorted(assets.sources)) or "'none'"
    base = "'self'" if assets.base else "'none'"
    policy = (
        f"default-src 'none'; base-uri {base}; form-action 'self'; script-src {scripts}; "
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://fonts.googleapis.com; img-src 'self' data:; font-src 'self' https://fonts.gstatic.com data:; connect-src 'self' https://api.github.com; worker-src 'self' blob:"
    )
    tags = f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
    if not re.search(r"""<meta\s+name=["']?referrer\b""", html, re.I):
        tags += '\n<meta name="referrer" content="no-referrer">'
    page.write_text(html[: head.end()] + "\n" + tags + "\n" + html[head.end() :], encoding="utf-8", newline="\n")


if __name__ == "__main__":
    pages = list(Path(sys.argv[1]).rglob("*.html"))
    if not pages:
        raise SystemExit("No HTML in Pages artifact")
    for page in pages:
        protect(page)
