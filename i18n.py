"""Interface languages. Adding locales/<code>.json is enough to add a language."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_LANGUAGE = "en"
MESSAGES: dict[str, dict[str, str]] = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((Path(__file__).parent / "locales").glob("*.json"))
}
# English first: it is the fallback when no accepted language matches.
LANGUAGES = [DEFAULT_LANGUAGE, *(code for code in MESSAGES if code != DEFAULT_LANGUAGE)]


def translate(language: str, key: str, **params: object) -> str:
    text = MESSAGES[language].get(key) or MESSAGES[DEFAULT_LANGUAGE][key]
    return text.format(**params) if params else text
