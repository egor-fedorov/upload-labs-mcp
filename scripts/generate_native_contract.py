"""Compile the public MCP contract and Markdown skills into standalone Godot documents."""

import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "mods-unpacked/EgorFedorov-UploadLabsMCP/native"


def standalone(schema: dict, definitions: dict) -> None:
    """Resolve the transitive definition set for one advertised schema."""
    selected = {}

    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            if "$ref" in value:
                ref = value["$ref"]
                key = ref.removeprefix("#/$defs/")
                if ref == key or key not in definitions:
                    raise ValueError(f"Unresolved local schema reference: {ref}")
                if key not in selected:
                    selected[key] = definitions[key]
                    visit(selected[key])
            for item in value.values():
                visit(item)

    visit(schema)
    if selected:
        schema["$defs"] = selected
    Draft202012Validator.check_schema(schema)


def add_skills(catalog: dict) -> None:
    catalog.update(skills=[], instructions={})
    resources = []
    for path in sorted((ROOT / "skills").glob("*/SKILL.md")):
        name = path.parent.name
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        match = re.fullmatch(r"---\r?\n(.+?)^---\r?\n(.*)", text, re.MULTILINE | re.DOTALL)
        if not match:
            raise ValueError(f"{path} is missing YAML frontmatter")
        meta = yaml.safe_load(match[1])
        if not isinstance(meta, dict) or meta.get("name") != name:
            raise ValueError(f"The name in {path} must match its directory")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip() or not match[2].strip():
            raise ValueError(f"Missing skill description or instructions in {path}")
        uri = f"skill://{name}/SKILL.md"
        resources.append(dict(uri=uri, name=name, description=description, mimeType="text/markdown"))
        manifest = {"uri": uri, "digest": "sha256:" + hashlib.sha256(raw).hexdigest(), "size": len(raw)}
        catalog["skills"].append(dict(uri=uri, frontmatter=meta, resources=[manifest]))
        catalog["text"][uri] = text
        catalog["instructions"][name] = match[2].strip()
    catalog["resources"] = resources + catalog["resources"]


def documents() -> dict:
    def read(name):
        return json.loads((ROOT / "contracts" / name).read_bytes())

    definitions = read("definitions.json")
    catalog = read("catalog.json")
    snapshot = read("snapshot.json")
    add_skills(catalog)
    for group, key in (
        ("tools", "name"),
        ("prompts", "name"),
        ("resources", "uri"),
        ("resourceTemplates", "uriTemplate"),
    ):
        values = [entry[key] for entry in catalog[group]]
        if len(values) != len(set(values)) or not all(values):
            raise ValueError(f"Missing or duplicate {group} identifier")
    if set(catalog["text"]) != {item["uri"] for item in catalog["resources"]}:
        raise ValueError("Resource content and catalog entries must match")
    for tool in catalog["tools"]:
        for key in ("inputSchema", "outputSchema"):
            standalone(tool[key], definitions)
    standalone(catalog["resourceSchema"], definitions)
    standalone(snapshot, definitions)
    return {"catalog.json": catalog, "snapshot.schema.json": snapshot}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, value in documents().items():
        target = NATIVE / name
        payload = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        if args.check:
            if target.read_bytes() != payload:
                raise SystemExit(f"Regenerate {target} with {Path(__file__).name}")
        else:
            target.write_bytes(payload)


if __name__ == "__main__":
    main()
