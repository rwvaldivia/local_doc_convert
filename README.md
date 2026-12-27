# Local Doc Convert

**English** · [Português](README.pt-BR.md)

> **You no longer need to hand your documents to an unknown server. Do it all locally.**

Local Doc Convert is a small, self-hosted web app that converts documents, ebooks and spreadsheets. Drop in a file, pick a format and download the result. Files are processed on the machine that runs the app and deleted as soon as the conversion ends.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-en-dark.png">
  <img src="docs/screenshot-en.png" alt="Local Doc Convert page with a Word document ready to be converted to PDF">
</picture>

- **Keeps your formatting.** Headings, tables, images and emphasis carry over between documents and ebooks.
- **Reads text from anywhere.** Detects UTF-8 and legacy encodings such as Windows-1252, Shift JIS, GB18030, Big5 and Windows-1251, and supports right-to-left scripts.
- **Speaks your language.** The interface follows the browser's language: English, Portuguese or Spanish.
- **Offers only what works.** The app checks which tools are installed and lists just the conversions they allow.

## Why convert locally?

Online converters are convenient, but they ask you to upload your file to someone else's computer. Once it is there, you depend on that company's word about who can read it, how long it is kept and what it is used for. That matters when the file is a contract, a medical report, a payslip, a client's spreadsheet or a manuscript you have not published yet.

With Local Doc Convert, the conversion happens on your own computer:

- **Your documents stay with you.** The app does not send your files to any conversion service. The temporary copies it creates are deleted when the conversion ends.
- **Nothing to sign up for.** There are no accounts, no tracking and no conversion history.
- **Works offline.** Once installed, it converts without an internet connection, whether you are traveling or on an isolated network.
- **No quotas.** There are no daily limits, watermarks or paid plans. Convert as many files as you like, up to 100 MB each.
- **Useful for a whole team.** One computer can serve a home, school or office network, so nobody needs to resort to random websites. See [Configuration](#configuration).
- **Open to inspection.** The code is open source: you can check what it does with your files and adapt it to your needs.

One detail worth knowing: an HTML file that links to images on the web may cause them to be downloaded during conversion.

## How it works

```mermaid
flowchart LR
    A([Your file]) --> B[Web page]
    B -->|upload| C{{Supported here?}}
    C -->|no| E[Clear error message]
    C -->|yes| D[Detect encoding]
    D --> F{Choose the best route}
    F --> G[LibreOffice]
    F --> H[Calibre]
    F --> I[Poppler]
    F --> J[Built-in converter]
    G & H & I & J --> K[Converted file]
    K --> L([Download])
    K -.-> M[Temporary files deleted]
```

The app itself is a Flask server with a plain HTML and JavaScript page. The heavy lifting is done by three well-established programs:

| Tool | Used for |
| --- | --- |
| [LibreOffice](https://www.libreoffice.org) | Documents, spreadsheets and presentations |
| [Calibre](https://calibre-ebook.com) | MOBI and AZW3, and the best ebook quality |
| [Poppler](https://poppler.freedesktop.org) | Reading text from PDF files |

None of them is mandatory. Without any, Local Doc Convert still converts DOCX and EPUB to each other, to HTML and to plain text, with reduced formatting.

## Conversions

```mermaid
flowchart LR
    PDF[PDF]
    subgraph Documents
        W[DOCX · ODT · RTF · TXT · HTML]
    end
    subgraph Ebooks
        B[EPUB · MOBI · AZW3]
    end
    subgraph Spreadsheets
        S[XLSX · CSV]
    end
    subgraph Presentations
        P[PPTX]
    end

    W <-->|keeps formatting| B
    W -->|keeps formatting| PDF
    B -->|keeps formatting| PDF
    S -->|keeps formatting| PDF
    P -->|keeps formatting| PDF
    PDF -.->|text only| W
    PDF -.->|text only| B
```

Formats in the same group also convert to one another.

| From | To |
| --- | --- |
| PDF | DOCX, ODT, RTF, TXT, HTML, EPUB, MOBI, AZW3 |
| DOCX, ODT, RTF, TXT, HTML | Each other, PDF, EPUB, MOBI, AZW3 |
| EPUB, MOBI, AZW3 | Each other, PDF, DOCX, ODT, RTF, TXT, HTML |
| XLSX, CSV | Each other, PDF |
| PPTX | PDF |

## Getting started

You need Python 3.10 or later. Download or clone this repository and open a terminal in the `local_doc_convert` folder.

### Ubuntu, Debian and macOS

```bash
make full-install
make start
```

`make full-install` installs the tools above with `apt` or [Homebrew](https://brew.sh), creates a virtual environment in `.venv` and copies `.env.example` to `.env`. On Linux it also installs the Noto fonts, so that PDFs can show most of the world's scripts.

### Windows

```powershell
winget install TheDocumentFoundation.LibreOffice
winget install calibre.calibre
winget install oschwartz10612.Poppler
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

### Other systems

Install LibreOffice (Writer, Calc and Impress), Calibre and Poppler with your package manager, then run `make start`.

Once it is running, open <http://127.0.0.1:5000>.

> Local Doc Convert is developed and tested on Ubuntu. If something does not work on macOS or Windows, please open an issue.

## Configuration

`make start` reads these settings from `.env`. When running `app.py` directly, set them as environment variables.

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Use `0.0.0.0` to allow access from your local network |
| `PORT` | `5000` | HTTP port |

Local Doc Convert has no user accounts and runs on Flask's development server. Use it that way on your own computer or on a network you trust. To put it online, see [Running on a VPS](#running-on-a-vps).

## Running on a VPS

You can, of course, put Local Doc Convert online on a VPS (a rented virtual server). It makes sense if you want to convert files from your phone, use it away from home or share it with a team that works in different places. It also takes the heavy work off a modest computer.

**What changes in terms of privacy.** Your files then travel over the internet and are processed on a machine that belongs to a hosting provider. It is still a server you chose and control, without a conversion company in the middle, but it is no longer the same as never leaving your computer. For your most sensitive documents, prefer the local version.

**What you need to take care of.** Local Doc Convert has no login, so anyone who finds the address could use your server. It also opens files sent by others in large programs such as LibreOffice, and an HTML file can make the server fetch addresses from the web or its own network. For these reasons, do not offer it as a public, open service. For private use:

1. **Keep it off the open internet.** Leave it listening on `127.0.0.1` and do not open its port in the firewall.
2. **Use a production server** instead of Flask's development one:

   ```bash
   .venv/bin/pip install gunicorn
   .venv/bin/gunicorn --workers 2 --timeout 600 --bind 127.0.0.1:5000 app:app
   ```

3. **Choose how to reach it.** For personal use, an SSH tunnel is the simplest option. Run this on your computer and open <http://127.0.0.1:5000>:

   ```bash
   ssh -L 5000:127.0.0.1:5000 user@your-server
   ```

   For a team, use a VPN, or a reverse proxy such as Caddy or Nginx with **HTTPS and a password**. Set the proxy to accept 100 MB uploads and to wait up to 10 minutes for a response.

4. **Limit the damage.** Run it as a user without administrator rights, on a server that does not hold other important data, and keep the system, LibreOffice and Calibre up to date.

Have at least 2 GB of memory available, more if several people convert large files at the same time.

## Limitations

- Files can be up to 100 MB, and each conversion step up to 2 minutes.
- Scanned PDFs need OCR first, since they contain images rather than text.
- PDF is a page description, not an editable document: converting **from** PDF keeps the text, but not images or layout.
- Ebooks protected by DRM and files with a password cannot be converted.
- Converting XLSX to CSV exports only the first sheet.
- Documents that use fonts missing from the server are rendered with similar ones.
- Encoding detection can fail on very short texts. Saving the file as UTF-8 always works.

## Contributing

Run the tests with `make test`. Those that depend on a missing tool are skipped.

To add a language, copy `locales/en.json` to `locales/<code>.json` and translate the values. It appears in the language menu automatically.

## License

Local Doc Convert is released under the [MIT License](LICENSE). LibreOffice, Calibre and Poppler are separate programs with their own licenses. The bundled DM Sans and Manrope fonts are under the [SIL Open Font License](static/fonts).
