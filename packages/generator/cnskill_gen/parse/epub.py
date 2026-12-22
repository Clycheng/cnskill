from __future__ import annotations

import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

from ..models import Document, Section
from .html import parse_html

NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container", "opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}


def parse_epub(data: bytes, title: str) -> Document:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf_path = container.find(".//c:rootfile", NS).attrib["full-path"]
        opf = ET.fromstring(z.read(opf_path))
        base = posixpath.dirname(opf_path)
        doc_title = (opf.findtext(".//dc:title", default="", namespaces=NS) or "").strip() or title
        author = (opf.findtext(".//dc:creator", default="", namespaces=NS) or "").strip() or None
        manifest = {item.attrib["id"]: item.attrib["href"] for item in opf.findall(".//opf:manifest/opf:item", NS)}
        sections: list[Section] = []
        for ref in opf.findall(".//opf:spine/opf:itemref", NS):
            href = manifest.get(ref.attrib.get("idref", ""))
            if not href:
                continue
            path = posixpath.normpath(posixpath.join(base, href))
            try:
                html_text = z.read(path).decode("utf-8", errors="replace")
            except KeyError:
                continue
            chapter = parse_html(html_text, posixpath.basename(href))
            text = "\n".join(s.text for s in chapter.sections)
            if len(text) < 10:
                continue
            headings = [s.title for s in chapter.sections if s.title != "正文"]
            name = headings[0] if headings else chapter.title
            sections.append(Section(title=re.sub(r"\s+", " ", name)[:60], text=text))
    return Document(title=doc_title, author=author, sections=sections)
