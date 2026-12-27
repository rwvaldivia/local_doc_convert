from __future__ import annotations

import base64
import codecs
import html
import io
import mimetypes
import os
import posixpath
import re
import shutil
import signal
import subprocess
import tempfile
import unicodedata
import uuid
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import chardet
from flask import Flask, g, jsonify, render_template, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge

from i18n import LANGUAGES, MESSAGES, translate


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
MAX_UNPACKED_SIZE = 100 * 1024 * 1024

# Order in which formats are listed; labels live in locales/*.json.
FORMATS = (
    "pdf", "epub", "mobi", "azw3", "docx", "odt", "rtf", "txt", "html", "xlsx", "pptx", "csv",
)
EBOOK_FORMATS = {"epub", "mobi", "azw3"}
DOCUMENT_FORMATS = {"docx", "odt", "rtf", "txt", "html"}
SPREADSHEET_FORMATS = {"xlsx", "csv"}
PRESENTATION_FORMATS = {"pptx"}
OFFICE_EXPORT_FILTERS = {
    "csv": "csv:Text - txt - csv (StarCalc):44,34,76",
    "txt": "txt:Text (encoded):UTF8",
    "html": "html:HTML (StarWriter):EmbedImages",
}
ZIP_FORMATS = {"docx", "odt", "xlsx", "pptx", "epub"}
# Installers on macOS and Windows do not add these programs to PATH.
TOOL_LOCATIONS = {
    "soffice": (
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ),
    "ebook-convert": (
        "/Applications/calibre.app/Contents/MacOS/ebook-convert",
        r"C:\Program Files\Calibre2\ebook-convert.exe",
        r"C:\Program Files (x86)\Calibre2\ebook-convert.exe",
    ),
    "pdftotext": (),
}
# What web browsers do: these labels are used for text in their wider supersets.
ENCODING_ALIASES = {
    "iso8859-1": "cp1252", "ascii": "cp1252", "iso8859-9": "cp1254", "gb2312": "gb18030",
    "gbk": "gb18030", "shift_jis": "cp932", "euc_kr": "cp949", "tis-620": "cp874",
}
OFFICE_PROBES = {
    "writer": ("probe.html", "<html><body><p>probe</p></body></html>"),
    "calc": ("probe.csv", "a,b\n1,2\n"),
    "impress": (
        "probe.fodp",
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" office:version="1.2" '
        'office:mimetype="application/vnd.oasis.opendocument.presentation">'
        '<office:body><office:presentation><draw:page draw:name="p1"/>'
        "</office:presentation></office:body></office:document>",
    ),
}
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
BIDI_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
LIST_MARKER = re.compile(r"[•◦▪■●‣⁃–—*-]\s|\(?\w{1,3}[.)]\s")
INVALID_XML_CHARS = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class ConversionError(ValueError):
    """A failure to show to the user; `code` is an `error.*` key in locales/*.json."""

    def __init__(self, code: str, **params: object) -> None:
        super().__init__(code)
        self.code = code
        self.params = params


def find_tool(name: str) -> str | None:
    return shutil.which(name) or next(
        (path for path in TOOL_LOCATIONS[name] if Path(path).is_file()), None
    )


def xml_safe(text: str) -> str:
    """Drop control characters, which would make DOCX/EPUB XML invalid."""
    return INVALID_XML_CHARS.sub("", text)


def decode_text(raw: bytes, declared: str | None = None) -> str:
    """Decode text of unknown origin: BOM, then UTF-8, then declared or detected encoding."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    # ISO-2022 is pure ASCII bytes, so it would pass as UTF-8.
    if b"\x1b" not in raw:
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    detected = chardet.detect(raw[:200_000])["encoding"]
    for name in (declared, detected):
        try:
            encoding = codecs.lookup(name or "").name
            text = raw.decode(ENCODING_ALIASES.get(encoding, encoding), errors="replace")
        except LookupError:
            continue
        # A wrong declaration shows up as undecodable bytes.
        if "\ufffd" not in text:
            return text
    return raw.decode("cp1252", errors="replace")


def read_text(path: Path) -> str:
    return decode_text(path.read_bytes())


def decode_markup(raw: bytes) -> str:
    declaration = re.search(rb"""(?:charset|encoding)\s*=\s*["']?\s*([\w.:-]+)""", raw[:4096], re.I)
    return decode_text(raw, declaration.group(1).decode("ascii", "replace") if declaration else None)


class TextExtractor(HTMLParser):
    BLOCK_TAGS = {
        "address", "article", "blockquote", "br", "dd", "div", "dt", "h1", "h2",
        "h3", "h4", "h5", "h6", "hr", "li", "p", "pre", "section", "table", "tr",
    }
    HIDDEN_TAGS = {"script", "style", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden_depth = 0
        self.pre_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN_TAGS:
            self.hidden_depth += 1
        if tag == "pre":
            self.pre_depth += 1
        if not self.hidden_depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN_TAGS and self.hidden_depth:
            self.hidden_depth -= 1
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1
        if not self.hidden_depth:
            if tag in self.BLOCK_TAGS:
                self.parts.append("\n")
            elif tag in {"td", "th"}:
                self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            # Outside <pre>, line breaks in the source are just spaces.
            self.parts.append(data if self.pre_depth else re.sub(r"\s+", " ", data))


def extracted_text(markup: str) -> str:
    parser = TextExtractor()
    parser.feed(markup)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line).strip()


def html_document(text: str, title: str) -> str:
    text = xml_safe(text)
    paragraphs = "".join(
        f'<p dir="auto">{html.escape(line)}</p>' for line in text.splitlines() if line.strip()
    )
    return html_page(paragraphs or "<p></p>", title)


def html_page(body: str, title: str, css: str = "") -> str:
    style = f"<style>{css}</style>" if css else ""
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(xml_safe(title))}</title>{style}</head><body>{body}</body></html>"
    )


def check_unpacked_size(archive: zipfile.ZipFile) -> None:
    if sum(member.file_size for member in archive.infolist()) > MAX_UNPACKED_SIZE:
        raise ConversionError("unpacked_too_large")


def epub_chapters(archive: zipfile.ZipFile) -> list[str]:
    """Names of the EPUB's content documents, in reading order."""
    check_unpacked_size(archive)
    names = set(archive.namelist())
    opf_path = None
    if "META-INF/container.xml" in names:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        opf_path = next(
            (node.get("full-path") for node in container.iter() if node.tag.endswith("rootfile")),
            None,
        )
    if opf_path not in names:
        opf_path = next((name for name in archive.namelist() if name.endswith(".opf")), None)

    chapters: list[str] = []
    if opf_path:
        root = ElementTree.fromstring(archive.read(opf_path))
        manifest = {
            item.get("id"): item.get("href", "")
            for item in root.iter()
            if item.tag.rsplit("}", 1)[-1] == "item"
        }
        for itemref in root.iter():
            href = manifest.get(itemref.get("idref"))
            if itemref.tag.rsplit("}", 1)[-1] == "itemref" and href:
                name = posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), unquote(href)))
                if name in names:
                    chapters.append(name)
    if not chapters:
        chapters = [
            name for name in archive.namelist()
            if name.lower().endswith((".html", ".xhtml", ".htm"))
        ]

    if "META-INF/encryption.xml" in names:
        # Embedded fonts may be obfuscated in books without DRM; chapters may not.
        encryption = ElementTree.fromstring(archive.read("META-INF/encryption.xml"))
        encrypted = {unquote(node.get("URI", "")) for node in encryption.iter()}
        if encrypted.intersection(chapters):
            raise ConversionError("drm")
    return chapters


def epub_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        chunks = [
            extracted_text(decode_markup(archive.read(name))) for name in epub_chapters(archive)
        ]
    result = "\n\n".join(chunk for chunk in chunks if chunk)
    if not result:
        raise ConversionError("no_text")
    return result


class ChapterMerger(HTMLParser):
    """Rewrites EPUB chapters as parts of one HTML page, with images embedded."""

    SKIPPED = {"script", "style", "title", "iframe", "object", "audio", "video"}
    DROPPED = {"html", "head", "body", "meta", "link", "base", "svg", "embed"}
    VOID = {"area", "br", "col", "hr", "img", "wbr"}

    def __init__(self, archive: zipfile.ZipFile, chapters: list[str]) -> None:
        super().__init__(convert_charrefs=True)
        self.archive = archive
        self.names = set(archive.namelist())
        self.chapters = {name: index for index, name in enumerate(chapters)}
        self.chapter = ""
        self.skip_depth = 0
        self.parts: list[str] = []
        self.stylesheets: dict[str, str] = {}

    def add_stylesheet(self, name: str) -> None:
        if name in self.names and name not in self.stylesheets:
            css = decode_markup(self.archive.read(name))
            # Fonts, backgrounds and imports point to files that are not in the page.
            css = re.sub(r"@import[^;]*;|@font-face\s*{[^}]*}|url\([^)]*\)", "", css)
            self.stylesheets[name] = css.replace("<", "")

    def add_chapter(self, name: str) -> None:
        self.chapter = name
        self.skip_depth = 0
        index = self.chapters[name]
        style = ' style="page-break-before: always"' if index else ""
        self.parts.append(f'<div id="c{index}"{style}>')
        self.feed(decode_markup(self.archive.read(name)))
        self.close()
        self.reset()
        self.parts.append("</div>")

    def resolve(self, url: str) -> str:
        path = unquote(urlsplit(url).path)
        return posixpath.normpath(posixpath.join(posixpath.dirname(self.chapter), path))

    def link(self, url: str) -> str | None:
        parts = urlsplit(url)
        if parts.scheme or parts.netloc:
            return url if parts.scheme in {"http", "https", "mailto"} else None
        target = self.chapters.get(self.resolve(url) if parts.path else self.chapter)
        if target is None:
            return None
        return f"#c{target}-{parts.fragment}" if parts.fragment else f"#c{target}"

    def image(self, url: str) -> str | None:
        if url.startswith("data:image/"):
            return url
        name = self.resolve(url)
        media_type = mimetypes.guess_type(name)[0] or ""
        if name not in self.names or not media_type.startswith("image/"):
            return None
        return f"data:{media_type};base64,{base64.b64encode(self.archive.read(name)).decode()}"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIPPED:
            self.skip_depth += 1
        values = {name: value or "" for name, value in attrs}
        if tag == "link" and values.get("rel", "").lower() == "stylesheet":
            self.add_stylesheet(self.resolve(values.get("href", "")))
        if self.skip_depth or tag in self.DROPPED:
            return
        kept = {
            name: values[name]
            for name in (
                "alt", "class", "colspan", "rowspan", "dir", "lang", "start", "width", "height",
            )
            if name in values
        }
        if tag in {"img", "image"}:  # <image> is how SVG covers reference the picture
            source = self.image(
                values.get("src") or values.get("xlink:href") or values.get("href") or ""
            )
            if not source:
                self.parts.append(html.escape(kept.get("alt", "")))
                return
            tag, kept["src"] = "img", source
        elif tag == "a" and "href" in values and (target := self.link(values["href"])):
            kept["href"] = target
        if "id" in values:
            kept["id"] = f"c{self.chapters[self.chapter]}-{values['id']}"
        attributes = "".join(f' {name}="{html.escape(value)}"' for name, value in kept.items())
        self.parts.append(f"<{tag}{attributes}>")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIPPED:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif not self.skip_depth and tag not in self.DROPPED | self.VOID | {"image"}:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.parts.append(html.escape(data, quote=False))


def epub_html(path: Path, title: str) -> str:
    with zipfile.ZipFile(path) as archive:
        chapters = list(dict.fromkeys(epub_chapters(archive)))
        merger = ChapterMerger(archive, chapters)
        for name in chapters:
            merger.add_chapter(name)
    return html_page("".join(merger.parts), title, "\n".join(merger.stylesheets.values()))


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        check_unpacked_size(archive)
        document = ElementTree.fromstring(archive.read("word/document.xml"))

    paragraphs: list[str] = []

    def add_paragraph(paragraph: ElementTree.Element) -> None:
        position = len(paragraphs)
        paragraphs.append("")
        parts: list[str] = []
        collect(paragraph, parts)
        paragraphs[position] = "".join(parts).strip()

    def collect(node: ElementTree.Element, parts: list[str]) -> None:
        for child in node:
            # Fallback repeats the content of Choice; pPr only holds formatting.
            if child.tag in {f"{{{MC_NS}}}Fallback", f"{{{WORD_NS}}}pPr"}:
                continue
            if child.tag == f"{{{WORD_NS}}}p":
                add_paragraph(child)
            elif child.tag == f"{{{WORD_NS}}}t":
                parts.append(child.text or "")
            elif child.tag == f"{{{WORD_NS}}}tab":
                parts.append("\t")
            elif child.tag in {f"{{{WORD_NS}}}br", f"{{{WORD_NS}}}cr"}:
                parts.append("\n")
            elif child.tag == f"{{{WORD_NS}}}noBreakHyphen":
                parts.append("-")
            else:
                collect(child, parts)

    collect(document, [])
    paragraphs = [value for value in paragraphs if value]
    if not paragraphs:
        raise ConversionError("no_text")
    return "\n".join(paragraphs)


def is_right_to_left(text: str) -> bool:
    directions = (unicodedata.bidirectional(char) for char in text)
    return next((d for d in directions if d in {"L", "R", "AL"}), "L") != "L"


def write_docx(text: str, destination: Path) -> None:
    ElementTree.register_namespace("w", WORD_NS)
    document = ElementTree.Element(f"{{{WORD_NS}}}document")
    body = ElementTree.SubElement(document, f"{{{WORD_NS}}}body")
    for line in xml_safe(text).splitlines() or [""]:
        paragraph = ElementTree.SubElement(body, f"{{{WORD_NS}}}p")
        right_to_left = is_right_to_left(line)
        if right_to_left:
            properties = ElementTree.SubElement(paragraph, f"{{{WORD_NS}}}pPr")
            ElementTree.SubElement(properties, f"{{{WORD_NS}}}bidi")
        run = ElementTree.SubElement(paragraph, f"{{{WORD_NS}}}r")
        if right_to_left:
            properties = ElementTree.SubElement(run, f"{{{WORD_NS}}}rPr")
            ElementTree.SubElement(properties, f"{{{WORD_NS}}}rtl")
        node = ElementTree.SubElement(run, f"{{{WORD_NS}}}t")
        node.set(f"{{{XML_NS}}}space", "preserve")
        node.text = line
    ElementTree.SubElement(body, f"{{{WORD_NS}}}sectPr")
    document_xml = ElementTree.tostring(document, encoding="utf-8", xml_declaration=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("word/document.xml", document_xml)


def write_epub(text: str, destination: Path, title: str) -> None:
    text, title = xml_safe(text), html.escape(xml_safe(title))

    def page(body: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE html>'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            f'<head><meta charset="UTF-8"/><title>{title}</title></head><body>{body}</body></html>'
        )

    paragraphs = "".join(
        f'<p dir="auto">{html.escape(line)}</p>' for line in text.splitlines() if line.strip()
    )
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    package = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">urn:uuid:{uuid.uuid4()}</dc:identifier>'
        # "und": the language of the text is unknown.
        f"<dc:title>{title}</dc:title><dc:language>und</dc:language>"
        f'<meta property="dcterms:modified">{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</meta>'
        '</metadata><manifest><item id="chapter" href="chapter.xhtml" '
        'media-type="application/xhtml+xml"/><item id="nav" href="nav.xhtml" properties="nav" '
        'media-type="application/xhtml+xml"/></manifest>'
        '<spine><itemref idref="chapter"/></spine></package>'
    )
    navigation = (
        f'<nav epub:type="toc"><ol><li><a href="chapter.xhtml">{title}</a></li></ol></nav>'
    )
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", package)
        archive.writestr("OEBPS/nav.xhtml", page(navigation))
        archive.writestr("OEBPS/chapter.xhtml", page(paragraphs or "<p></p>"))


def run_command(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    # Calibre from Linux packages runs on the system Python, where packages the user
    # installed with pip can be incompatible and make it crash.
    environment = {
        key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    environment["PYTHONNOUSERSITE"] = "1"
    # soffice is a script that spawns other processes: on timeout, kill the whole group.
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
        env=environment,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            if hasattr(os, "killpg"):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:  # Windows
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True
                )
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def run_tool(command: list[str], timeout: int = 120) -> None:
    try:
        result = run_command(command, timeout)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("timeout") from exc
    if result.returncode:
        details = (result.stderr or result.stdout).strip()
        raise ConversionError("tool_failed", details=details[-1000:])


def office_input_filter(source: Path) -> list[str]:
    """Normalize text files to UTF-8 and tell LibreOffice how to open them."""
    if source.suffix == ".html":
        markup = decode_markup(source.read_bytes())
        markup = re.sub(r"<\?xml[^>]*\?>|<meta[^>]*charset[^>]*>", "", markup, flags=re.I)
        source.write_text('<meta charset="utf-8">' + markup, encoding="utf-8", newline="")
        # Otherwise HTML opens in Writer/Web, which cannot export RTF and drops text in PDFs.
        return ["--infilter=HTML (StarWriter)"]
    if source.suffix == ".csv":
        text = read_text(source)
        source.write_text(text, encoding="utf-8", newline="")
        header = text.partition("\n")[0]
        delimiter = max(",;\t|", key=header.count)
        # Parameters: separator, quote, UTF-8 (76), first line.
        return [f"--infilter=Text - txt - csv (StarCalc):{ord(delimiter)},34,76,1"]
    if source.suffix == ".txt":
        source.write_text(read_text(source), encoding="utf-8-sig", newline="")
    return []


def office_convert(source: Path, target: str, workdir: Path) -> Path:
    executable = find_tool("soffice")
    if not executable:
        raise ConversionError("needs_libreoffice")
    run_tool(
        [
            executable,
            "--headless",
            f"-env:UserInstallation={(workdir / 'lo-profile').as_uri()}",
            *office_input_filter(source),
            "--convert-to",
            OFFICE_EXPORT_FILTERS.get(target, target),
            "--outdir",
            str(workdir),
            str(source),
        ]
    )
    result = workdir / f"{source.stem}.{target}"
    if not result.is_file():
        raise ConversionError("no_output", tool="LibreOffice", format=target.upper())
    if target in {"txt", "csv"}:
        # Excel only recognizes UTF-8 in CSV files that start with a BOM.
        encoding = "utf-8-sig" if target == "csv" else "utf-8"
        text = result.read_bytes().decode("utf-8-sig", errors="replace")
        result.write_text(text, encoding=encoding, newline="")
    return result


def probe_office_module(module: str) -> bool:
    name, content = OFFICE_PROBES[module]
    with tempfile.TemporaryDirectory(prefix="local-doc-convert-probe-") as temp:
        workdir = Path(temp)
        sample = workdir / name
        sample.write_text(content, encoding="utf-8")
        try:
            office_convert(sample, "pdf", workdir)
        except ConversionError:
            return False
        return True


@lru_cache(maxsize=1)
def office_modules() -> frozenset[str]:
    """LibreOffice modules that work; on Linux each one is a separate package."""
    if not find_tool("soffice"):
        return frozenset()
    with ThreadPoolExecutor(len(OFFICE_PROBES)) as pool:
        available = pool.map(probe_office_module, OFFICE_PROBES)
        return frozenset(name for name, ok in zip(OFFICE_PROBES, available) if ok)


def has_office_writer() -> bool:
    return "writer" in office_modules()


def has_calibre() -> bool:
    return find_tool("ebook-convert") is not None


def calibre_convert(source: Path, target: str, workdir: Path) -> Path:
    executable = find_tool("ebook-convert")
    if not executable:
        raise ConversionError("needs_calibre")
    # A new name each time: Calibre may read and write the same format.
    output = workdir / f"{source.stem}-{uuid.uuid4().hex[:8]}.{target}"
    options = []
    if source.suffix == ".html":
        source.write_text(decode_markup(source.read_bytes()), encoding="utf-8", newline="")
        # Do not pull in other files linked from the page.
        options = ["--input-encoding=utf-8", "--max-levels=0"]
    elif source.suffix == ".txt":
        source.write_text(read_text(source), encoding="utf-8", newline="")
        options = ["--input-encoding=utf-8"]
    run_tool([executable, str(source), str(output), *options])
    if not output.is_file():
        raise ConversionError("no_output", tool="Calibre", format=target.upper())
    return output


def run_pdftotext(source: Path, *options: str) -> str:
    executable = find_tool("pdftotext")
    if not executable:
        raise ConversionError("needs_poppler")
    try:
        result = run_command(
            [executable, *options, "-enc", "UTF-8", str(source), "-"], timeout=120
        )
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("timeout") from exc
    if result.returncode:
        if "password" in result.stderr.lower():
            raise ConversionError("damaged")
        raise ConversionError("tool_failed", details=result.stderr.strip()[-1000:])
    return result.stdout


def pdf_text(source: Path) -> str:
    """Text with the page's visual arrangement, for plain text output."""
    text = BIDI_MARKS.sub("", run_pdftotext(source, "-layout")).strip()
    if not text:
        raise ConversionError("scanned_pdf")
    return text


def join_lines(first: str, second: str) -> str:
    if not first or first.endswith("-"):
        return first + second
    # Chinese and Japanese do not put spaces between words.
    if all(unicodedata.east_asian_width(c) in "WF" and not "\uac00" <= c <= "\ud7a3"
           for c in (first[-1], second[0])):
        return first + second
    return f"{first} {second}"


def pdf_paragraphs(source: Path) -> str:
    """Text with one paragraph per line, for formats that reflow."""
    page = ElementTree.fromstring(xml_safe(run_pdftotext(source, "-bbox-layout")))
    if any(unicodedata.bidirectional(char) in {"R", "AL"} for char in "".join(page.itertext())):
        # With coordinates, Poppler gives right-to-left letters in reverse order.
        result = BIDI_MARKS.sub("", run_pdftotext(source)).strip()
    else:
        blocks = page.iter("{http://www.w3.org/1999/xhtml}block")
        result = "\n".join(text for block in blocks for text in block_paragraphs(block))
    if not result:
        raise ConversionError("scanned_pdf")
    return result


def block_paragraphs(block: ElementTree.Element) -> list[str]:
    right = float(block.get("xMax", 0))
    paragraphs: list[str] = []
    previous_end: float | None = None
    for line in block.iter("{http://www.w3.org/1999/xhtml}line"):
        words = [word for word in line if word.text]
        if not words:
            continue
        text = " ".join(word.text or "" for word in words)
        first_width = float(words[0].get("xMax", 0)) - float(words[0].get("xMin", 0))
        # If the first word would have fit in the previous line, the break was deliberate.
        if (
            previous_end is None
            or previous_end + 1.3 * first_width < right
            or LIST_MARKER.match(text)
        ):
            paragraphs.append(text)
        else:
            paragraphs[-1] = join_lines(paragraphs[-1], text)
        previous_end = float(words[-1].get("xMax", 0))
    return paragraphs


def convert_text(text: str, source: Path, target: str, workdir: Path) -> Path:
    """Build a document from plain text, when the original formatting is unavailable."""
    if target in {"odt", "rtf", "pdf"}:
        return office_convert(convert_text(text, source, "html", workdir), target, workdir)
    if target in {"mobi", "azw3"}:
        return calibre_convert(convert_text(text, source, "epub", workdir), target, workdir)
    output = workdir / f"{source.stem}-text.{target}"
    if target == "txt":
        output.write_text(text, encoding="utf-8")
    elif target == "html":
        output.write_text(html_document(text, source.stem), encoding="utf-8")
    elif target == "epub":
        write_epub(text, output, source.stem)
    elif target == "docx":
        write_docx(text, output)
    else:
        raise ConversionError("unavailable")
    return output


def convert_epub(source: Path, target: str, workdir: Path) -> Path:
    if target == "txt":
        return convert_text(epub_text(source), source, target, workdir)
    if target in EBOOK_FORMATS or (target == "docx" and has_calibre()):
        return calibre_convert(source, target, workdir)
    if target != "html" and has_calibre():
        return office_convert(calibre_convert(source, "docx", workdir), target, workdir)
    if target != "html" and not has_office_writer():
        return convert_text(epub_text(source), source, target, workdir)
    page = workdir / f"{source.stem}-merged.html"
    page.write_text(epub_html(source, source.stem), encoding="utf-8")
    return page if target == "html" else office_convert(page, target, workdir)


def convert_file(source: Path, source_format: str, target: str, workdir: Path) -> Path:
    if source_format in ZIP_FORMATS and not zipfile.is_zipfile(source):
        raise ConversionError("damaged")
    if source_format == "pdf":
        text = pdf_text(source) if target == "txt" else pdf_paragraphs(source)
        return convert_text(text, source, target, workdir)
    if source_format in {"mobi", "azw3"}:
        if target in EBOOK_FORMATS:
            return calibre_convert(source, target, workdir)
        return convert_epub(calibre_convert(source, "epub", workdir), target, workdir)
    if source_format == "epub":
        return convert_epub(source, target, workdir)
    if source_format in DOCUMENT_FORMATS and target in EBOOK_FORMATS and has_calibre():
        return calibre_convert(source, target, workdir)
    if source_format == "docx" and not has_office_writer():
        return convert_text(docx_text(source), source, target, workdir)
    return office_convert(source, target, workdir)


def source_formats() -> list[str]:
    modules = office_modules()
    available = {"epub", "docx"}
    if find_tool("pdftotext"):
        available.add("pdf")
    if "writer" in modules:
        available |= DOCUMENT_FORMATS
    if "calc" in modules:
        available |= SPREADSHEET_FORMATS
    if "impress" in modules:
        available |= PRESENTATION_FORMATS
    if has_calibre():
        available |= EBOOK_FORMATS
    return [value for value in FORMATS if value in available]


def target_formats(source: str) -> list[str]:
    if source not in source_formats():
        return []
    if source in SPREADSHEET_FORMATS:
        targets = SPREADSHEET_FORMATS | {"pdf"}
    elif source in PRESENTATION_FORMATS:
        targets = {"pdf"}
    else:
        targets = {"txt", "html", "docx", "epub"}
        if has_office_writer():
            targets |= {"odt", "rtf", "pdf"}
        if has_calibre():
            targets |= EBOOK_FORMATS
    return [value for value in FORMATS if value in targets - {source}]


@app.before_request
def choose_language() -> None:
    requested = request.args.get("lang") or request.cookies.get("lang")
    g.language = (
        requested if requested in LANGUAGES
        else request.accept_languages.best_match(LANGUAGES, default=LANGUAGES[0])
    )


def text(key: str, **params: object) -> str:
    return translate(g.language, key, **params)


def format_options(values: list[str]) -> list[dict[str, str]]:
    return [{"value": value, "label": text(f"format.{value}")} for value in values]


def error(code: str, status: int, **params: object):
    return jsonify(error=text(f"error.{code}", **params)), status


@app.get("/")
def index():
    script_messages = {
        key: text(key) for key in MESSAGES[LANGUAGES[0]] if key.startswith("script.")
    }
    page = app.make_response(render_template(
        "index.html",
        t=text,
        language=g.language,
        languages=[(code, translate(code, "language.name")) for code in LANGUAGES],
        script_messages=script_messages,
    ))
    page.vary.update(["Accept-Language", "Cookie"])
    if request.args.get("lang") == g.language:
        page.set_cookie("lang", g.language, max_age=31_536_000, samesite="Lax")
    return page


@app.get("/api/formats")
def formats():
    source = request.args.get("source", "").lower()
    if source and source not in FORMATS:
        return error("unknown_format", 400)
    response = {"sources": format_options(source_formats())}
    if source:
        response["targets"] = format_options(target_formats(source))
    return jsonify(response)


@app.errorhandler(RequestEntityTooLarge)
def too_large(_error):
    return error("too_large", 413)


@app.post("/api/convert")
def convert():
    upload = request.files.get("file")
    target = request.form.get("target", "").lower()
    if upload is None or not upload.filename:
        return error("no_file", 400)

    # Only names the download; on disk the file is always "upload.<ext>".
    # NFC: macOS sends accents as separate characters.
    filename = "".join(
        char
        for char in unicodedata.normalize("NFC", upload.filename.replace("\\", "/"))
        if char.isprintable() or unicodedata.category(char) == "Cf"
    )
    source_format = Path(filename).suffix.lower().lstrip(".")
    if source_format not in FORMATS:
        return error("unknown_format", 400)
    if target not in target_formats(source_format):
        return error("unavailable", 400)

    with tempfile.TemporaryDirectory(
        prefix="local-doc-convert-", ignore_cleanup_errors=True
    ) as temp:
        workdir = Path(temp)
        source = workdir / f"upload.{source_format}"
        upload.save(source)
        try:
            output = convert_file(source, source_format, target, workdir)
        except ConversionError as exc:
            return error(exc.code, 422, **exc.params)
        except (
            zipfile.BadZipFile, zlib.error, ElementTree.ParseError, KeyError, RuntimeError
        ):
            app.logger.warning("Could not read the uploaded file", exc_info=True)
            return error("damaged", 422)
        return send_file(
            io.BytesIO(output.read_bytes()),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=f"{Path(filename).stem}.{target}",
        )


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")))
