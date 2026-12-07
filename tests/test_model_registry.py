"""Cross-reference guards for the model registry.

A sidecar is only half the story: its slug must appear in the model-card
index and in whatever serve-policy lists reference it, and the whole tree
must keep passing the route-config validator. These tests make the
model-addition checklist (AGENTS.md) enforceable.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def sidecar_records() -> dict[str, dict]:
    records: dict[str, dict] = {}
    for path in sorted((ROOT / "models").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        records[data["model"]["slug"]] = data
    return records


def load_route_config():
    spec = importlib.util.spec_from_file_location("route_config_registry", ROOT / "route-config.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look up their module
    spec.loader.exec_module(module)
    return module


class ModelRegistryTests(unittest.TestCase):
    def test_every_sidecar_slug_is_listed_in_the_model_card_index(self) -> None:
        # Checklist step 3: every new sidecar gets a row in the index. A slug
        # missing from the index is invisible to anyone browsing models.
        index = (ROOT / "docs" / "model-card-index.md").read_text(encoding="utf-8")
        missing = sorted(slug for slug in sidecar_records() if slug not in index)
        self.assertEqual(missing, [], "sidecars missing from docs/model-card-index.md")

    def test_policy_slugs_all_have_sidecars(self) -> None:
        # Checklist step 4: serve-policy.yaml references slugs; a typo or a
        # deleted sidecar silently drops the model from llama-swap's list.
        policy = yaml.safe_load((ROOT / "serve-policy.yaml").read_text(encoding="utf-8"))
        slugs = set(sidecar_records())
        unknown: list[str] = []
        models = policy.get("models", {})
        for field in ("enabled", "disabled", "warm", "operator_only"):
            for slug in models.get(field, []):
                if slug not in slugs:
                    unknown.append(f"models.{field}: {slug}")
        groups = (
            policy.get("swap", {}).get("routing", {}).get("router", {}).get("settings", {}).get("groups", {})
        )
        for name, group in groups.items():
            for slug in group.get("members", []):
                if slug not in slugs:
                    unknown.append(f"routing group {name!r}: {slug}")
        self.assertEqual(unknown, [], "serve-policy.yaml references unknown model slugs")

    def test_every_sidecar_passes_route_config_validation(self) -> None:
        # The real tree must stay clean under the sidecar guardrails. Warnings
        # are host-dependent (e.g. "artifact not present locally" on a fresh
        # clone) and deliberately allowed; errors are not.
        route_config = load_route_config()
        records = []
        for path in sorted((ROOT / "models").glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            record["_index_path"] = str(path)
            records.append(record)
        errors = [i.message for i in route_config.validate_records(records) if i.severity == "error"]
        self.assertEqual(errors, [], "sidecar guardrail errors in models/")


if __name__ == "__main__":
    unittest.main()
