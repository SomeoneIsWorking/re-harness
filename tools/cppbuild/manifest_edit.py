"""Editing the [dependencies] of a build.toml in place, comments and order kept."""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from cppbuild import Refused
from cppbuild.description import FILE

NAME = re.compile(r"[A-Za-z0-9_-]+")
SECTION = re.compile(r"^\[dependencies\]\s*$", re.MULTILINE)


def _save(file: Path, text: str) -> None:
    tomllib.loads(text)
    file.write_text(text)


def add(root: Path, name: str, **source: str) -> None:
    file = root / FILE
    text = file.read_text() if file.is_file() else ""
    if not NAME.fullmatch(name):
        raise Refused(f"{name!r} is not a dependency name")
    if name in tomllib.loads(text).get("dependencies", {}):
        raise Refused(f"{file} already has {name}; edit it there, then run update")
    values = ", ".join(f"{key} = {json.dumps(value)}" for key, value in source.items() if value)
    line = f"{name} = {{ {values} }}\n"
    if found := SECTION.search(text):
        end = found.end() + 1
        _save(file, text[:end] + line + text[end:])
    else:
        _save(file, f"[dependencies]\n{line}" + (f"\n{text}" if text else ""))


def remove(root: Path, name: str) -> None:
    file = root / FILE
    text = file.read_text() if file.is_file() else ""
    if name not in tomllib.loads(text).get("dependencies", {}):
        raise Refused(f"{file} has no dependency {name}")
    edited = re.sub(rf"^{re.escape(name)}\s*=\s*\{{[^\n]*\}}[^\n]*\n", "", text, count=1, flags=re.MULTILINE)
    if name in tomllib.loads(edited).get("dependencies", {}):
        raise Refused(f"{name} in {file} is not on one line; remove it by hand")
    _save(file, edited)
