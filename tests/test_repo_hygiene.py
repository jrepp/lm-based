"""Repo-wide guards for failures that have recurred in this repo's history.

Each check names the regression it prevents so a failure explains itself.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Absolute home-directory paths. Sidecar launcher paths pointing at an old
# checkout (/Users/.../d/qwen) were fixed twice and came back; docs linked to
# files that only existed on one machine. Machine-specific locations belong in
# .env or the environment, never in tracked files.
HOME_PATH = re.compile(r"(?:/Users|/home)/(?!example/)[^/\s\"'`)<]+/")  # <name> placeholders are fine

# bash 4+ features. macOS runs scripts under /bin/bash 3.2; `mapfile` crashed
# support/model-service on startup (c8a7a0c).
BASH4_FEATURES = {
    "mapfile": re.compile(r"\bmapfile\b"),
    "readarray": re.compile(r"\breadarray\b"),
    "associative array": re.compile(r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*A"),
    "case modification": re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*(?:,,?|\^\^?)\}"),
    "coproc": re.compile(r"\bcoproc\b"),
    "&>> redirect": re.compile(r"&>>"),
}


def tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout.decode()
    return [ROOT / name for name in out.split("\0") if name]


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return None


def first_line(path: Path) -> str:
    text = read_text(path)
    return text.splitlines()[0] if text else ""


class RepoHygieneTests(unittest.TestCase):
    def test_no_absolute_home_paths(self) -> None:
        problems = []
        for path in tracked_files():
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith("tests/"):
                continue  # fixtures use literal paths as inputs
            text = read_text(path)
            if text is None:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                for match in HOME_PATH.finditer(line):
                    problems.append(f"{rel}:{number}: {line[match.start():][:80]}")
        self.assertEqual(
            problems,
            [],
            "absolute home paths break on other machines and checkouts; use "
            "repo-relative paths (sidecars: launcher.script = \"run-server.py\")",
        )

    def test_sidecars_hold_no_local_paths(self) -> None:
        # Sidecars describe a model, not a machine: artifact paths are relative to
        # artifacts/, and binaries or checkouts come from .env (LLAMA_SERVER_BIN).
        problems = []

        def walk(value: object, where: str, rel: str) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    walk(item, f"{where}.{key}", rel)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, f"{where}[{index}]", rel)
            elif isinstance(value, str) and re.match(r"(?:/|~)", value):
                problems.append(f"{rel}: {where.lstrip('.')} = {value!r}")

        for path in sorted((ROOT / "models").glob("*.json")):
            walk(json.loads(path.read_text()), "", path.relative_to(ROOT).as_posix())
        self.assertEqual(problems, [])

    def test_uv_scripts_target_the_project_python(self) -> None:
        # Entry scripts drifted back to `--python 3.11` pins three times
        # (f13dbc9, f7c8e85, e9f0e8d; download_model.py again in #1/#5).
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"]
        problems = []
        for path in tracked_files():
            shebang = first_line(path)
            if not shebang.startswith("#!/usr/bin/env -S uv run"):
                continue
            rel = path.relative_to(ROOT).as_posix()
            text = read_text(path) or ""
            pinned = re.search(r"--python\s+(\S+)", shebang)
            if pinned and pinned.group(1) != project:
                problems.append(f"{rel}: shebang pins --python {pinned.group(1)}, project is {project}")
            inline = re.search(r'^# requires-python = "([^"]+)"', text, re.MULTILINE)
            if "--script" in shebang:
                if not inline or inline.group(1) != project:
                    found = inline.group(1) if inline else "none"
                    problems.append(f"{rel}: inline requires-python {found}, project is {project}")
            elif "# /// script" in text:
                problems.append(f"{rel}: has a PEP 723 block but runs in the project env (no --script)")
        self.assertEqual(problems, [])

    def test_shell_scripts_run_on_macos_bash_3_2(self) -> None:
        problems = []
        for path in tracked_files():
            rel = path.relative_to(ROOT).as_posix()
            shebang = first_line(path)
            if not (rel.endswith(".sh") or re.match(r"#!.*\b(ba)?sh\b", shebang)):
                continue
            for number, line in enumerate((read_text(path) or "").splitlines(), 1):
                code = line.split(" #", 1)[0]
                if code.lstrip().startswith("#"):
                    continue
                for name, pattern in BASH4_FEATURES.items():
                    if pattern.search(code):
                        problems.append(f"{rel}:{number}: {name} needs bash 4+: {line.strip()}")
        self.assertEqual(problems, [], "macOS /bin/bash is 3.2")

    def test_generated_and_local_state_is_gitignored(self) -> None:
        # llama-swap.yaml (e6bd059) and a model snapshot dir (cd63e45) were
        # added to .gitignore only after showing up as untracked files.
        paths = [
            "clawrouter.json",
            "llama-swap.yaml",
            ".env",
            ".runtime/pi/agent/settings.json",
            "runs/20260101T000000Z-example/llama-server.log",
            "artifacts/Example-Q4_K_M.gguf",
            "support/pi/node_modules",  # a dir after npm ci, or a symlink in worktrees
        ]
        def ignored(path: str) -> bool:
            # One path per call: a single unusual path (say, behind a symlink) makes
            # git abort the whole batch.
            check = ["git", "check-ignore", "-q", "--no-index", path]
            return subprocess.run(check, cwd=ROOT, capture_output=True).returncode == 0

        self.assertEqual([path for path in paths if not ignored(path)], [])


    def test_pi_extensions_match_extension_dirs(self) -> None:
        # An extension directory that pi-local does not load (or a loaded path
        # that no longer exists) only shows up as a missing tool in a session.
        from lm_launcher.pi_bootstrap import PI_DIR, PI_EXTENSIONS

        on_disk = {path.resolve() for path in (PI_DIR / "extensions").glob("*/index.ts")}
        loaded = [path.resolve() for path in PI_EXTENSIONS]
        self.assertEqual(len(loaded), len(set(loaded)), "duplicate extension registrations")
        self.assertEqual(set(loaded), on_disk)

class SidecarValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        spec = importlib.util.spec_from_file_location("route_config", ROOT / "route-config.py")
        self.route_config = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.route_config  # dataclasses look up their module
        spec.loader.exec_module(self.route_config)

    def record(self, script: str | None) -> dict:
        # A complete, valid sidecar: every field the validator requires, so
        # mutation tests below can remove one thing and see exactly one error.
        return {
            "_index_path": "models/Example.gguf.json",
            "schema_version": 1,
            "recorded_at": "2026-01-01",
            "artifact": {
                "filename": "Example.gguf",
                "local_path": "Example.gguf",
                "format": "gguf",
                "size_bytes": None,
                "sha256": None,
            },
            "model": {
                "slug": "example",
                "family": "Example",
                "name": "Example",
                "canonical_model_card": "https://huggingface.co/example/Example",
                "kind": "chat",
                "context_length": 32768,
            },
            "source": {
                "publisher": "example",
                "provenance_status": "planned_download",
            },
            "download": {
                "provider": "huggingface",
                "repo_id": "example/Example",
                "filename": "Example.gguf",
            },
            "launcher": {"profile": "generic", "script": script},
        }

    def test_launcher_script_must_be_repo_relative(self) -> None:
        issues = self.route_config.validate_records([self.record("/Users/someone/d/qwen/run-server.py")])
        self.assertIn("error", [issue.severity for issue in issues])
        issues = self.route_config.validate_records([self.record("run-server.py")])
        self.assertNotIn("error", [issue.severity for issue in issues])

    def test_launcher_script_is_required(self) -> None:
        for value in (None, "", False):
            with self.subTest(script=value):
                issues = self.route_config.validate_records([self.record(value)])
                self.assertTrue(any(i.severity == "error" and "launcher.script" in i.message for i in issues))
        record = self.record(None)
        del record["launcher"]["script"]
        issues = self.route_config.validate_records([record])
        self.assertTrue(any(i.severity == "error" and "launcher.script" in i.message for i in issues))


    def test_model_kind_and_native_context_are_required(self) -> None:
        record = self.record("run-server.py")
        del record["model"]["kind"]
        record["model"]["context_length"] = None
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("model.kind" in m for m in messages))
        self.assertTrue(any("model.context_length" in m for m in messages))

    def test_profile_may_not_request_more_than_native_context(self) -> None:
        record = self.record("run-server.py")
        record["launcher"]["profile"] = "qwen3.5"  # requests 262144
        record["model"]["context_length"] = 32768
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("above the native 32768" in m for m in messages))
        # The generic profile is capped by the launcher instead.
        record["launcher"]["profile"] = "generic"
        self.assertEqual([i for i in self.route_config.validate_records([record]) if i.severity == "error"], [])

    def test_verified_provenance_requires_checked_sha256(self) -> None:
        # A sidecar shipped "verified" with sha256 null and the artifact was
        # never checksummed (fixed in PR #24). The label must not outrun the check.
        record = self.record("run-server.py")
        record["source"]["provenance_status"] = "verified"
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("requires artifact.sha256" in m for m in messages))
        record["artifact"]["sha256"] = "0" * 64
        record["artifact"]["size_bytes"] = 1
        self.assertEqual([i for i in self.route_config.validate_records([record]) if i.severity == "error"], [])

    def test_provenance_status_must_be_known(self) -> None:
        record = self.record("run-server.py")
        record["source"]["provenance_status"] = "probably"
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("source.provenance_status" in m for m in messages))

    def test_checksum_fields_are_set_together(self) -> None:
        record = self.record("run-server.py")
        record["artifact"]["sha256"] = "0" * 64  # size_bytes stays null
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("sha256 and artifact.size_bytes must be set together" in m for m in messages))

    def test_artifact_format_and_mlx_anchor_are_enforced(self) -> None:
        record = self.record("run-server.py")
        record["artifact"]["format"] = "ggufs"  # typo silently defaulted to gguf
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("artifact.format" in m for m in messages))

        record = self.record("run-server.py")
        record["artifact"]["format"] = "mlx"
        record["artifact"]["local_path"] = "Example/weights.safetensors"
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("config.json" in m for m in messages))

    def test_required_registry_data_is_required(self) -> None:
        cases = {
            "recorded_at": lambda r: r.update(recorded_at="2026-1-1"),
            "model.name": lambda r: r["model"].update(name=""),
            "model.family": lambda r: r["model"].update(family=None),
            "model.canonical_model_card": lambda r: r["model"].update(canonical_model_card="huggingface.co/x/y"),
            "source.publisher": lambda r: r["source"].update(publisher=""),
            "download.provider": lambda r: r.update(download={}),
            "artifact.local_path": lambda r: r["artifact"].update(local_path=None),
            "launcher.profile": lambda r: r["launcher"].update(profile=None),
        }
        for field, mutate in cases.items():
            with self.subTest(field=field):
                record = self.record("run-server.py")
                mutate(record)
                errors = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
                self.assertTrue(any(field in m for m in errors), f"no error mentioning {field}: {errors}")

    def test_launcher_profile_must_be_known(self) -> None:
        record = self.record("run-server.py")
        record["launcher"]["profile"] = "qwn4"  # typo: falls back to generic defaults
        messages = [i.message for i in self.route_config.validate_records([record]) if i.severity == "error"]
        self.assertTrue(any("not a known profile" in m for m in messages))

if __name__ == "__main__":
    unittest.main()
