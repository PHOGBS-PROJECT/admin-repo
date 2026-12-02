"""Clean HTML from the lesson editor ("Create Document").

The editor produces a small set of formatting tags. Everything else is
dropped: unknown tags are removed (their text is kept), scripts and styles
are removed with their content, and only a few safe attributes survive.
"""

from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

ALLOWED_TAGS = {
    "p", "br", "h2", "h3", "h4", "strong", "b", "em", "i", "u", "ul", "ol", "li",
    "a", "blockquote", "div", "span",
}
VOID_TAGS = {"br"}
# Tags removed together with everything inside them.
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "template", "noscript", "svg", "math"}
ALIGNMENTS = {"left", "center", "right", "justify"}
SAFE_SCHEMES = {"http", "https", "mailto"}
MAX_LENGTH = 200_000


def _safe_href(value):
    value = (value or "").strip()
    if not value:
        return None
    scheme = urlsplit(value).scheme.lower()
    if scheme and scheme not in SAFE_SCHEMES:
        return None
    if not scheme and not value.startswith(("/", "#")):
        return None
    return value


def _alignment(style):
    for part in (style or "").split(";"):
        name, _, value = part.partition(":")
        if name.strip().lower() == "text-align" and value.strip().lower() in ALIGNMENTS:
            return value.strip().lower()
    return None


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.open = []
        self.dropping = 0

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            self.dropping += 1
            return
        if self.dropping or tag not in ALLOWED_TAGS:
            return
        attrs = dict(attrs)
        kept = []
        if tag == "a":
            href = _safe_href(attrs.get("href"))
            if href:
                kept.append(f'href="{escape(href)}" rel="noopener noreferrer" target="_blank"')
        align = _alignment(attrs.get("style"))
        if align and tag in {"p", "h2", "h3", "h4", "div", "li", "blockquote"}:
            kept.append(f'style="text-align: {align}"')
        self.out.append(f"<{tag}{' ' if kept else ''}{' '.join(kept)}>")
        if tag not in VOID_TAGS:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in self.open and self.open[-1] == tag and tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            self.dropping = max(0, self.dropping - 1)
            return
        if self.dropping or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        if tag in self.open:
            # Close anything left open inside it, so the output nests correctly.
            while self.open:
                current = self.open.pop()
                self.out.append(f"</{current}>")
                if current == tag:
                    break

    def handle_data(self, data):
        if not self.dropping:
            self.out.append(escape(data, quote=False))

    def result(self):
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def clean_html(value):
    cleaner = _Cleaner()
    cleaner.feed((value or "")[:MAX_LENGTH])
    cleaner.close()
    return cleaner.result().strip()


def has_text(html):
    """Whether cleaned HTML contains any visible text."""

    class _Text(HTMLParser):
        found = False

        def handle_data(self, data):
            if data.strip():
                self.found = True

    parser = _Text()
    parser.feed(html or "")
    return parser.found
