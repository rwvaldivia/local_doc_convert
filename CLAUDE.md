# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Local Doc Convert (repository name: `local_doc_convert`) is a local Flask web app that converts documents, ebooks and spreadsheets. The project targets an international audience: code, comments and Makefile output are in English, user-facing text is in `locales/*.json`, and `README.md` has a Portuguese counterpart, `README.pt-BR.md`; keep both in sync.

## Commands

```bash
make full-install   # LibreOffice, Poppler, Calibre and fonts (apt or Homebrew) + .env + .venv
make start          # creates .env/.venv if needed, installs deps, serves on HOST:PORT from .env (default 127.0.0.1:5000)
make test           # installs deps into .venv, runs the whole suite

# Single test, from the repo root (tests do `import app`)
.venv/bin/python -m unittest tests.test_app.ConverterTests.test_docx_converts_to_epub_and_back
```

There is no linter or build step. `.env` is read by the Makefile, not by `app.py`: running `python app.py` directly only sees `HOST`/`PORT` if they are exported.

## Architecture

The whole backend is `app.py`; the frontend is plain `templates/index.html` + `static/app.js`. `i18n.py` loads the translations. Python dependencies are Flask and `chardet`: DOCX and EPUB are read and written by hand with `zipfile`/`ElementTree`, and everything else shells out to `soffice`, `ebook-convert` (Calibre) or `pdftotext` (Poppler).

**What is offered and how it is converted are defined separately.** `source_formats()` / `target_formats()` decide what is available given the installed tools, and feed both `GET /api/formats` (which fills the UI's selects) and the validation in `POST /api/convert`. `convert_file()` is the independent dispatcher that does the work. Adding a format means updating `FORMATS`, its `format.*` label in every locale, those two functions and `convert_file()`. A branch in `convert_file()` alone is unreachable over HTTP.

**Conversion routes.** Prefer routes that keep formatting; plain text (`convert_text()`) is the fallback.
- Documents (DOCX/ODT/RTF/TXT/HTML) go directly through LibreOffice, or through Calibre when the target is an ebook and Calibre is installed.
- EPUB (and MOBI/AZW3, first turned into EPUB) go to DOCX with Calibre, then to the target with LibreOffice. Without Calibre, `epub_html()` merges the chapters into one HTML page with embedded images and styles. That page is also the EPUB → HTML output.
- PDF is always text only: `pdf_text()` keeps the visual arrangement for TXT, while `pdf_paragraphs()` rebuilds paragraphs for every other target.
- DOCX and EPUB also work with no external tool, through the text fallback.

**Tool detection.** Writer, Calc and Impress are separate packages, so `office_modules()` probes each with a real conversion to PDF. The result is cached for the process lifetime, so restart the server after installing LibreOffice modules.

**LibreOffice filters.** `office_input_filter()` forces HTML to open in Writer: the default Writer/Web mode cannot export RTF and drops the first paragraph in PDFs. It also passes the delimiter and UTF-8 encoding for CSV, which LibreOffice otherwise guesses wrong. CSV output gets a UTF-8 BOM because Excel needs it; TXT output does not.

**Encodings.** Never decode user files directly: use `read_text()` or `decode_markup()` (HTML/XHTML, honours the declared charset). Both fall back to `chardet` detection.

**Languages.** `choose_language()` picks `?lang=`, then the cookie, then `Accept-Language`. A new `locales/<code>.json` is enough to add a language, and a test requires all locales to have the same keys. `script.*` keys are the ones sent to `static/app.js`.

**External processes** go through `run_command()`, which kills the whole process group on timeout, because `soffice` is a wrapper that spawns children. It also hides the user's pip packages, which can crash the Calibre packaged by Linux distributions.

**Theme.** All colors are variables at the top of `static/style.css`, one block per theme. The page starts in light mode regardless of the system setting; the last choice is kept in `localStorage` and applied by an inline script in `<head>` to avoid a flash.

**Request handling.** Each conversion works in its own temporary directory, with the upload saved as `upload.<ext>`; the result is read into memory before the directory is deleted. The source format always comes from the filename extension: the UI's source select is display-only. For expected failures raise `ConversionError(code, **params)`, where `error.<code>` exists in the locales; `/api/convert` returns it translated as a 422 `{"error": ...}`. Damaged or password-protected ZIP/XML input gets a generic 422; other exceptions become a 500.

Limits: 100 MB uploads, 100 MB uncompressed for EPUB/DOCX, and 120 s per external tool call.

## Tests

Tests that need real Poppler, Writer, Calc or Calibre are skipped when the tool is missing, so check the skip count before trusting changes to LibreOffice conversions.
