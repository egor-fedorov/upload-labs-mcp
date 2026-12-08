"""Check the verified GitHub Release wheel against PyPI before and after a trusted upload."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen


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


def check_release(pair: Path, tag: str, audit: Path) -> tuple[str, str]:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Select a stable vX.Y.Z tag.")
    name = f"upload_labs_mcp-{tag[1:]}-py3-none-any.whl"
    digest = hashlib.sha256((pair / name).read_bytes()).hexdigest()
    check_checksum((pair / "SHA256SUMS").read_text(encoding="utf-8"), name, digest, "Release SHA256SUMS")
    check_checksum(reviewed_artifacts(audit), name, digest, "Reviewed release artifacts")
    return name, digest


def published(version: str, name: str, digest: str) -> bool:
    url = f"https://pypi.org/pypi/upload-labs-mcp/{version}/json"
    try:
        with urlopen(url, timeout=15) as response:
            files = json.load(response)["urls"]
    except HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    if (
        len(files) != 1
        or files[0]["filename"] != name
        or files[0]["digests"]["sha256"] != digest
        or files[0]["yanked"]
    ):
        raise ValueError("The existing PyPI release differs from the reviewed wheel or has been yanked.")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("pair", type=Path)
    parser.add_argument("--wait", action="store_true", help="Wait for the uploaded wheel to appear.")
    args = parser.parse_args()
    name, digest = check_release(args.pair, args.tag, Path("docs/rc-plan.md"))
    for attempt in range(12 if args.wait else 1):
        if attempt:
            time.sleep(5)
        if published(args.tag[1:], name, digest):
            print("true")
            return
    if args.wait:
        sys.exit("The verified wheel has not appeared on PyPI yet.")
    print("false")


if __name__ == "__main__":
    main()
