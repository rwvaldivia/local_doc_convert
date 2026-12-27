import io
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
from xml.etree import ElementTree

import app
import i18n

RED_PIXEL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


class ConverterTests(unittest.TestCase):
    @staticmethod
    def make_text_pdf(path):
        stream = b"BT /F1 18 Tf 20 60 Td (PDF conversion test) Tj ET"
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
            + stream + b"\nendstream",
        ]
        data = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for index, body in enumerate(objects, start=1):
            offsets.append(len(data))
            data.extend(f"{index} 0 obj\n".encode() + body + b"\nendobj\n")
        xref_offset = len(data)
        data.extend(f"xref\n0 {len(offsets)}\n".encode())
        data.extend(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            data.extend(f"{offset:010d} 00000 n \n".encode())
        data.extend(
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode()
        )
        path.write_bytes(data)

    def test_epub_extraction_follows_reading_order(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / "book.epub"
            with zipfile.ZipFile(book, "w") as archive:
                archive.writestr(
                    "OEBPS/content.opf",
                    '<package><manifest><item id="first" href="first.xhtml"/>'
                    '<item id="second" href="second.xhtml"/></manifest>'
                    '<spine><itemref idref="second"/><itemref idref="first"/></spine></package>',
                )
                archive.writestr("OEBPS/first.xhtml", "<html><body><p>Primeiro.</p></body></html>")
                archive.writestr("OEBPS/second.xhtml", "<html><body><p>Segundo.</p></body></html>")
            self.assertEqual(app.epub_text(book), "Segundo.\n\nPrimeiro.")

    def test_generated_epub_has_required_mimetype_first(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "book.epub"
            app.write_epub("Olá, mundo.", output, "Livro")
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist()[0], "mimetype")
                self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
                self.assertIn("Olá, mundo.", archive.read("OEBPS/chapter.xhtml").decode())

    def test_pdf_converts_to_docx_without_office(self):
        if not app.shutil.which("pdftotext"):
            self.skipTest("Poppler is not installed")
        with tempfile.TemporaryDirectory() as temp:
            workdir = Path(temp)
            source = workdir / "source.pdf"
            self.make_text_pdf(source)
            result = app.convert_file(source, "pdf", "docx", workdir)
            self.assertEqual(app.docx_text(result), "PDF conversion test")

    def test_docx_converts_to_epub_and_back(self):
        with tempfile.TemporaryDirectory() as temp:
            workdir = Path(temp)
            source = workdir / "source.docx"
            app.write_docx("Documento DOCX de teste.", source)
            epub = app.convert_file(source, "docx", "epub", workdir)
            restored = app.convert_file(epub, "epub", "docx", workdir)
            self.assertEqual(app.docx_text(restored), "Documento DOCX de teste.")

    @patch("app.has_calibre", return_value=True)
    @patch("app.calibre_convert")
    def test_docx_to_mobi_keeps_the_original_file(self, calibre_convert, _calibre):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "book.docx"
            app.write_docx("x", source)
            app.convert_file(source, "docx", "mobi", Path(temp))
            self.assertEqual(calibre_convert.call_args.args[0], source)

    def test_docx_upload_returns_epub_download(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "book.docx"
            app.write_docx("Conteúdo enviado pela página.", source)
            response = app.app.test_client().post(
                "/api/convert",
                data={
                    "file": (io.BytesIO(source.read_bytes()), "book.docx"),
                    "target": "epub",
                },
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("book.epub", response.headers["Content-Disposition"])
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / "book.epub"
            book.write_bytes(response.data)
            self.assertIn("Conteúdo enviado pela página.", app.epub_text(book))

    def test_format_api_rejects_unknown_source(self):
        client = app.app.test_client()
        response = client.get("/api/formats?source=unknown")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    @patch("app.office_modules", return_value=frozenset())
    @patch("app.shutil.which", side_effect=lambda name: "/bin/x" if name == "pdftotext" else None)
    def test_format_api_only_offers_installed_capabilities(self, _which, _modules):
        client = app.app.test_client()
        response = client.get("/api/formats?source=pdf")
        self.assertEqual(response.status_code, 200)
        targets = {item["value"] for item in response.get_json()["targets"]}
        self.assertIn("epub", targets)
        self.assertIn("docx", targets)
        self.assertNotIn("mobi", targets)
        docx_targets = {
            item["value"]
            for item in client.get("/api/formats?source=docx").get_json()["targets"]
        }
        self.assertIn("epub", docx_targets)
        self.assertNotIn("pdf", docx_targets)

    @patch("app.office_modules", return_value=frozenset({"calc"}))
    @patch("app.shutil.which", side_effect=lambda name: "/bin/x" if name == "ebook-convert" else None)
    def test_formats_follow_each_installed_module(self, _which, _modules):
        self.assertEqual(
            set(app.source_formats()), {"epub", "docx", "xlsx", "csv", "mobi", "azw3"}
        )
        self.assertEqual(set(app.target_formats("csv")), {"xlsx", "pdf"})
        self.assertEqual(
            set(app.target_formats("mobi")), {"epub", "azw3", "txt", "html", "docx"}
        )
        self.assertEqual(app.target_formats("odt"), [])

    def test_control_characters_do_not_corrupt_output(self):
        with tempfile.TemporaryDirectory() as temp:
            docx, epub = Path(temp) / "a.docx", Path(temp) / "a.epub"
            app.write_docx("a\x01b", docx)
            app.write_epub("a\x01b", epub, "t\x02")
            self.assertEqual(app.docx_text(docx), "ab")
            with zipfile.ZipFile(epub) as archive:
                ElementTree.fromstring(archive.read("OEBPS/chapter.xhtml"))

    def test_epub_with_percent_encoded_href(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / "book.epub"
            with zipfile.ZipFile(book, "w") as archive:
                archive.writestr(
                    "c.opf",
                    '<package><manifest><item id="a" href="cap%201.xhtml"/></manifest>'
                    '<spine><itemref idref="a"/></spine></package>',
                )
                archive.writestr("cap 1.xhtml", "<p>Um</p>")
                archive.writestr("nav.xhtml", "<p>Sumário</p>")
            self.assertEqual(app.epub_text(book), "Um")

    def test_html_text_extraction(self):
        self.assertEqual(app.extracted_text("<head><title>x</title><body><p>oi\nvocê</p>"), "oi você")
        self.assertEqual(app.extracted_text("<tr><td>a</td><td>b</td></tr>"), "a b")
        self.assertEqual(app.extracted_text("<pre>a\nb</pre>"), "a\nb")

    def test_docx_text_box_is_not_duplicated(self):
        box = "<w:txbxContent><w:p><w:r><w:t>caixa</w:t></w:r></w:p></w:txbxContent>"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "a.docx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "word/document.xml",
                    f'<w:document xmlns:w="{app.WORD_NS}" xmlns:mc="{app.MC_NS}"><w:body><w:p>'
                    "<w:r><w:t>fora</w:t></w:r><w:r><mc:AlternateContent>"
                    f"<mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>"
                    "</mc:AlternateContent></w:r></w:p></w:body></w:document>",
                )
            self.assertEqual(app.docx_text(path), "fora\ncaixa")

    def test_legacy_encodings(self):
        samples = {
            "cp1252": "ação e coração", "cp1251": "Привет мир", "cp1250": "Zażółć gęślą jaźń",
            "cp932": "これは日本語の文章です。", "gb18030": "这是一个中文文件,用于测试。",
            "big5": "這是一個中文檔案,用於測試。", "cp949": "이것은 한국어 문서입니다.",
            "cp1253": "Καλημέρα κόσμε, αυτό είναι ένα κείμενο", "cp1255": "שלום עולם זה מסמך בעברית",
            "cp1256": "مرحبا بالعالم هذا نص عربي", "iso2022_jp": "これは日本語の文章です。",
            "utf-16": "ação", "utf-8-sig": "ação",
        }
        for encoding, text in samples.items():
            with self.subTest(encoding):
                self.assertEqual(app.decode_text(text.encode(encoding)), text)

    def test_declared_encoding_is_used_and_wrong_one_ignored(self):
        page = '<meta charset="{}"><p>Žluťoučký</p>'
        self.assertIn("Žluťoučký", app.decode_markup(page.format("iso-8859-2").encode("iso-8859-2")))
        self.assertIn("Žluťoučký", app.decode_markup(page.format("iso-8859-1").encode("utf-8")))

    def test_epub_to_html_keeps_images_and_links_and_drops_scripts(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / "book.epub"
            with zipfile.ZipFile(book, "w") as archive:
                archive.writestr(
                    "c.opf",
                    '<package><manifest><item id="a" href="a.xhtml"/><item id="b" href="t/b.xhtml"/>'
                    '</manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>',
                )
                archive.writestr(
                    "a.xhtml",
                    '<head><title/></head><body><h1>Um</h1><script>x()</script>'
                    '<a href="t/b.xhtml#n" onclick="x()">nota</a><img src="i.png"/>'
                    '<img src="http://example.com/x.png"/><p>1 &lt; 2</p></body>',
                )
                archive.writestr("t/b.xhtml", '<body><p id="n"><b>Dois</b></p></body>')
                archive.writestr("i.png", b"png")
            page = app.epub_html(book, "t")
        self.assertIn("<h1>Um</h1>", page)
        self.assertIn('<a href="#c1-n">nota</a>', page)
        self.assertIn('<p id="c1-n"><b>Dois</b></p>', page)
        self.assertIn('<img src="data:image/png;base64,cG5n">', page)
        self.assertIn("1 &lt; 2", page)
        self.assertNotIn("x()", page)
        self.assertNotIn("example.com", page)

    def test_epub_with_drm_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            book = Path(temp) / "book.epub"
            with zipfile.ZipFile(book, "w") as archive:
                archive.writestr("a.xhtml", "???")
                archive.writestr(
                    "META-INF/encryption.xml", '<e><CipherReference URI="a.xhtml"/></e>'
                )
            with self.assertRaises(app.ConversionError) as caught:
                app.epub_text(book)
            self.assertEqual(caught.exception.code, "drm")

    def test_lines_are_joined_according_to_the_script(self):
        self.assertEqual(app.join_lines("uma", "linha"), "uma linha")
        self.assertEqual(app.join_lines("日本", "語"), "日本語")
        self.assertEqual(app.join_lines("한국어", "문서"), "한국어 문서")

    def test_right_to_left_paragraphs_in_docx(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "a.docx"
            app.write_docx("مرحبا\nhello", path)
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read("word/document.xml").count(b"<w:bidi"), 1)

    def test_languages_have_the_same_messages(self):
        english = i18n.MESSAGES["en"]
        for language, messages in i18n.MESSAGES.items():
            self.assertEqual(messages.keys(), english.keys(), language)

    def test_language_follows_browser_and_choice(self):
        client = app.app.test_client()
        cases = {"pt-PT,pt;q=0.9": "pt-BR", "pt": "pt-BR", "es-MX": "es", "ja": "en", "en-GB": "en"}
        for accepted, language in cases.items():
            with self.subTest(accepted):
                page = client.get("/", headers={"Accept-Language": accepted})
                self.assertIn(f'<html lang="{language}"', page.get_data(as_text=True))
        client.get("/?lang=es")
        response = client.post("/api/convert", headers={"Accept-Language": "en"})
        self.assertEqual(response.get_json()["error"], "Selecciona un archivo para convertir.")

    def test_upload_keeps_unicode_name_and_reports_damaged_file(self):
        client = app.app.test_client()
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "a.docx"
            app.write_docx("x", source)
            data = source.read_bytes()
        response = client.post(
            "/api/convert", data={"file": (io.BytesIO(data), "日本語.docx"), "target": "txt"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(quote("日本語.txt"), response.headers["Content-Disposition"])
        response = client.post(
            "/api/convert", data={"file": (io.BytesIO(b"lixo"), "a.docx"), "target": "txt"}
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("damaged", response.get_json()["error"])

    def test_tools_ignore_python_packages_of_the_user(self):
        with patch.dict(os.environ, {"PYTHONPATH": "/x"}):
            output = app.run_command(["env"], timeout=10).stdout
        self.assertIn("PYTHONNOUSERSITE=1", output)
        self.assertNotIn("PYTHONPATH", output)

    def test_timeout_kills_child_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            pid_file = Path(temp) / "pid"
            with self.assertRaises(ValueError):
                app.run_tool(["sh", "-c", f"sleep 60 & echo $! > '{pid_file}'; wait"], timeout=1)
            pid = int(pid_file.read_text())
            for _ in range(50):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return
                time.sleep(0.05)
            self.fail("child process is still running")

    def test_office_pdf_and_rtf_keep_first_paragraph(self):
        if not app.has_office_writer() or not app.shutil.which("pdftotext"):
            self.skipTest("LibreOffice Writer or Poppler is not installed")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "a.docx"
            app.write_docx("Primeira\nSegunda", source)
            pdf = app.convert_file(source, "docx", "pdf", Path(temp))
            self.assertIn("Primeira", app.pdf_text(pdf))
            rtf = app.convert_file(source, "docx", "rtf", Path(temp))
            self.assertIn("Primeira", rtf.read_text())

    def test_docx_conversion_keeps_formatting(self):
        if not app.has_office_writer():
            self.skipTest("LibreOffice Writer is not installed")
        with tempfile.TemporaryDirectory() as temp:
            page = Path(temp) / "a.html"
            page.write_text(
                "<h1>Título</h1><p><b>negrito</b> 日本語</p><table><tr><td>c</td></tr></table>"
                f'<p><img src="{RED_PIXEL}"></p>', encoding="utf-8",
            )
            docx = app.convert_file(page, "html", "docx", Path(temp))
            page.unlink()
            result = app.convert_file(docx, "docx", "html", Path(temp)).read_text(encoding="utf-8")
            for expected in ("<h1", "Título", "<b>negrito", "日本語", "<table", "data:image/"):
                self.assertIn(expected, result)

    def test_pdf_paragraphs_lists_and_right_to_left(self):
        if not app.has_office_writer() or not app.find_tool("pdftotext"):
            self.skipTest("LibreOffice Writer or Poppler is not installed")
        long = " ".join(["Um parágrafo comprido que ocupa várias linhas."] * 6)
        cases = {
            f"<p>{long}</p><p>1. um</p><p>2. dois</p>": f"{long}\n1. um\n2. dois",
            "<p>مرحبا بالعالم</p>": "مرحبا بالعالم",
        }
        for body, expected in cases.items():
            with self.subTest(expected), tempfile.TemporaryDirectory() as temp:
                page = Path(temp) / "a.html"
                page.write_text(body, encoding="utf-8")
                pdf = app.convert_file(page, "html", "pdf", Path(temp))
                self.assertEqual(app.pdf_paragraphs(pdf), expected)

    def test_calibre_round_trip(self):
        if not app.has_calibre():
            self.skipTest("Calibre is not installed")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "a.epub"
            app.write_epub("ação 日本語", source, "t")
            mobi = app.convert_file(source, "epub", "mobi", Path(temp))
            result = app.convert_file(mobi, "mobi", "txt", Path(temp))
            self.assertIn("ação 日本語", result.read_text(encoding="utf-8"))

    def test_semicolon_csv_keeps_accents(self):
        if "calc" not in app.office_modules():
            self.skipTest("LibreOffice Calc is not installed")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "a.csv"
            source.write_bytes("nome;cidade\nJoão;São Paulo\n".encode("cp1252"))
            xlsx = app.convert_file(source, "csv", "xlsx", Path(temp))
            source.unlink()
            result = app.convert_file(xlsx, "xlsx", "csv", Path(temp))
            self.assertEqual(result.read_text(encoding="utf-8-sig"), "nome,cidade\nJoão,São Paulo\n")


if __name__ == "__main__":
    unittest.main()
