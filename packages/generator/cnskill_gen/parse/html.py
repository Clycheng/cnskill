from __future__ import annotations

from html.parser import HTMLParser

from ..models import Document, Section

_SKIP = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "template"}
_BLOCK = {"p", "div", "li", "br", "tr", "section", "article", "blockquote", "pre", "dd", "dt", "td"}
_HEADINGS = {"h1", "h2", "h3"}


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_title = False
        self.in_heading: str | None = None
        self.page_title = ""
        self.heading_buf: list[str] = []
        self.sections: list[tuple[str, list[str]]] = [("正文", [])]

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True
        elif tag in _HEADINGS and not self.skip_depth:
            self.in_heading, self.heading_buf = tag, []
        elif tag in _BLOCK and not self.skip_depth:
            self.sections[-1][1].append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False
        elif tag == self.in_heading:
            heading = " ".join("".join(self.heading_buf).split())
            self.in_heading = None
            if heading:
                self.sections.append((heading, []))

    def handle_data(self, data):
        if self.in_title:
            self.page_title += data
        elif self.skip_depth:
            return
        elif self.in_heading:
            self.heading_buf.append(data)
        else:
            self.sections[-1][1].append(data)


def _clean(parts: list[str]) -> str:
    lines = [" ".join(line.split()) for line in "".join(parts).splitlines()]
    return "\n".join(line for line in lines if line)


def parse_html(text: str, title: str) -> Document:
    ex = _Extractor()
    ex.feed(text)
    ex.close()
    sections = [Section(title=t, text=_clean(parts)) for t, parts in ex.sections]
    page_title = " ".join(ex.page_title.split()) or title
    return Document(title=page_title, sections=[s for s in sections if len(s.text) >= 10])
