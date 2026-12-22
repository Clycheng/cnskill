import io
import zipfile

import pytest

from cnskill_gen.parse import ParseError, detect_kind, parse_bytes


def test_markdown_sections(sample_md):
    doc = parse_bytes(sample_md.read_bytes(), filename="invoice.md")
    assert doc.title == "发票核对指南"
    assert [s.title for s in doc.sections] == ["核对流程", "判断标准", "常见错误"]


def test_html_skips_scripts_and_splits_headings():
    html = "<html><head><title>指南</title><script>var x=1</script></head><body><nav>菜单</nav><h2>第一部分</h2><p>这是第一部分的正文内容，足够长。</p><h2>第二部分</h2><p>这是第二部分的正文内容，也足够长。</p></body></html>"
    doc = parse_bytes(html.encode(), filename="a.html")
    assert doc.title == "指南"
    assert [s.title for s in doc.sections] == ["第一部分", "第二部分"]
    assert "var x" not in doc.sections[0].text and "菜单" not in doc.sections[0].text


def test_text_chinese_headings_and_gbk():
    text = "第一章 开始\n这里是第一章的内容。\n第二章 继续\n这里是第二章的内容。"
    doc = parse_bytes(text.encode("gb18030"), filename="a.txt")
    assert [s.title for s in doc.sections] == ["第一章 开始", "第二章 继续"]


def _docx_bytes():
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>流程</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>先登记，再核对。</w:t></w:r></w:p></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_docx():
    doc = parse_bytes(_docx_bytes(), filename="a.docx")
    assert doc.sections[0].title == "流程"
    assert "先登记" in doc.sections[0].text


def _epub_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        z.writestr(
            "OEBPS/content.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>示例书</dc:title><dc:creator>作者甲</dc:creator></metadata>'
            '<manifest><item id="c1" href="c1.xhtml"/></manifest><spine><itemref idref="c1"/></spine></package>',
        )
        z.writestr("OEBPS/c1.xhtml", "<html><body><h1>第一章</h1><p>这是第一章的正文，讲的是如何核对发票。</p></body></html>")
    return buf.getvalue()


def test_epub():
    doc = parse_bytes(_epub_bytes(), filename="book.epub")
    assert doc.title == "示例书" and doc.author == "作者甲"
    assert doc.sections[0].title == "第一章"


def test_unsupported():
    with pytest.raises(ParseError):
        detect_kind("a.exe", "application/octet-stream", b"MZ")
