"""Read the Steam Workshop manifest for release verification."""

import re
from pathlib import Path

_VDF_TOKEN = re.compile(r'\s+|//[^\n]*|"((?:\\.|[^"\\])*)"|[{}]')


def read_vdf(path: Path) -> dict:
    """Parse the quoted KeyValues subset used by appmanifest and libraryfolders."""
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Oversized VDF file")
    data = raw.decode("utf-8-sig")
    root: dict = {}
    stack = [root]
    key = None
    pos = 0
    while pos < len(data):
        match = _VDF_TOKEN.match(data, pos)
        if match is None:
            raise ValueError("unrecognized VDF token")
        token = match.group()
        pos = match.end()
        if token.isspace() or token.startswith("//"):
            continue
        if token == "{":
            if key is None or len(stack) >= 16:
                raise ValueError("invalid VDF section")
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif token == "}":
            if len(stack) == 1 or key is not None:
                raise ValueError("invalid VDF nesting")
            stack.pop()
        else:
            value = re.sub(r'\\(["\\])', r"\1", match[1])
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
    if key is not None or len(stack) != 1:
        raise ValueError("incomplete VDF file")
    return root
