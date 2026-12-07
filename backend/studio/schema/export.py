"""Print the JSON Schema of `Composition` (consumed by scripts/gen_types.sh)."""

import json
import sys

from studio.schema.project import Composition


def _strip_field_titles(node: object) -> None:
    """Pydantic titles every field; json2ts turns each into a named alias (AttackMs, Id1, …).
    Keep titles only on model definitions so the TS reads like the schema."""
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            for v in props.values():
                if isinstance(v, dict):
                    v.pop("title", None)
                    for key in ("anyOf", "oneOf", "allOf"):
                        for alt in v.get(key, []) or []:
                            if isinstance(alt, dict):
                                alt.pop("title", None)
                    if isinstance(v.get("items"), dict):
                        v["items"].pop("title", None)
        for v in node.values():
            _strip_field_titles(v)
    elif isinstance(node, list):
        for v in node:
            _strip_field_titles(v)


def schema() -> dict:
    s = Composition.model_json_schema(mode="serialization")
    _strip_field_titles(s)
    s["$id"] = "https://valorant-shorts-studio.local/schema/project.v1.json"
    s["title"] = "Composition"
    return s


if __name__ == "__main__":
    json.dump(schema(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
