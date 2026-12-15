"""Match release files against a reviewed checksum record."""

from pathlib import Path


def check_checksum(text: str, name: str, digest: str, source: str) -> None:
    matches = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1].removeprefix("*") == name:
            matches.append(line)
    if matches != [f"{digest}  {name}"]:
        raise ValueError(f"{source} must contain exactly one matching SHA-256 checksum for {name}.")


def reviewed_artifacts(audit: Path) -> str:
    _, heading, remaining = audit.read_text(encoding="utf-8").partition("## Release artifacts\n")
    if not heading:
        raise ValueError("The audit document is missing the Release artifacts section.")
    return remaining.partition("\n## ")[0]
