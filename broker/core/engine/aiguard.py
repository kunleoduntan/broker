"""Guard rails around AI: keep identifiers away from the model, and treat what comes back as untrusted data.

Pure standard-library code. Nothing here calls a model.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Dict, Mapping, Tuple

_PATTERNS = (
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("NUM", re.compile(r"\+?\d[\d\s-]{7,}\d")),          # phone, account, ID numbers: eight or more digits, spaces and dashes allowed
)


class Masker:
    """Swap identifiers for placeholders before text leaves the system, and swap them back afterwards.

    The model never sees the real e-mail address, phone, account or ID number, yet an extracted value such as "[NUM1]" is restored to the real one here.
    """

    def __init__(self):
        self.tokens: Dict[str, str] = {}

    def mask(self, text: str) -> str:
        for label, pattern in _PATTERNS:
            def swap(m, label=label):
                real = m.group(0)
                for token, value in self.tokens.items():
                    if value == real:
                        return token
                token = f"[{label}{sum(1 for t in self.tokens if t.startswith('[' + label)) + 1}]"
                self.tokens[token] = real
                return token
            text = pattern.sub(swap, text)
        return text

    def unmask(self, value):
        if not isinstance(value, str):
            return value
        for token, real in self.tokens.items():
            value = value.replace(token, real)
        return value


def parse_json_object(text: str) -> dict:
    """Take the first JSON object out of a model reply (it may arrive in a code fence or with a sentence around it)."""
    if not isinstance(text, str):
        raise ValueError("The reply was empty.")
    start = text.find("{")
    if start < 0:
        raise ValueError("The reply contained no structured result.")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            esc = (c == "\\") and not esc
            if c == '"' and not esc:
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    out = json.loads(text[start:i + 1])
                except ValueError as exc:
                    raise ValueError("The reply was not valid structured data.") from exc
                if not isinstance(out, dict):
                    raise ValueError("The reply was not an object.")
                return out
    raise ValueError("The reply was cut off.")


def clean_fields(data: Mapping, allowed: Mapping[str, str]) -> Tuple[Dict[str, object], list]:
    """Keep only the fields we asked for, with the type we expect. Anything else the model said is dropped, and listed as ignored.

    ``allowed`` maps field name to one of: text, date, number, flag.
    """
    out, ignored = {}, []
    for key, value in data.items():
        kind = allowed.get(key)
        if kind is None:
            ignored.append(key)
            continue
        if value in (None, "", "null", "unknown", "N/A"):
            continue
        try:
            if kind == "text":
                out[key] = str(value).strip()[:500]
            elif kind == "date":
                out[key] = date.fromisoformat(str(value)[:10])
            elif kind == "number":
                out[key] = float(str(value).replace(",", ""))
            elif kind == "flag":
                out[key] = 1 if str(value).strip().lower() in ("1", "true", "yes") else 0
        except ValueError:
            ignored.append(key)
    return out, ignored
