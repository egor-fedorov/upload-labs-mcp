"""Extract one dated changelog section for the matching release draft."""

import argparse
import re
from datetime import date
from pathlib import Path


def release_notes(changelog: str, tag: str) -> str:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a stable vX.Y.Z tag.")
    sections = re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]
    selected = [s for s in sections if s.split(maxsplit=1)[:1] == [tag[1:]]]
    if len(selected) != 1:
        raise ValueError(f"Expected exactly one section for {tag}.")
    heading, _, body = selected[0].partition("\n")
    match = re.fullmatch(re.escape(tag[1:]) + r" — (\d{4}-\d{2}-\d{2})", heading)
    if not match or not re.search(r"^- \S", body, re.MULTILINE):
        raise ValueError(f"Expected dated release entries for {tag}.")
    date.fromisoformat(match[1])
    return body.strip() + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    notes = release_notes(Path("CHANGELOG.md").read_text(encoding="utf-8"), args.tag)
    args.output.write_text(notes, encoding="utf-8", newline="\n")
