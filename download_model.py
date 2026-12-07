#!/usr/bin/env -S uv run

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

from lm_launcher.artifacts import artifact_present, artifacts_dir
from lm_launcher.policy import enabled_slugs, load_policy


ROOT = Path(__file__).resolve().parent
INDEX_DIR = ROOT / "models"


def load_index() -> list[dict]:
    records: list[dict] = []
    for path in sorted(INDEX_DIR.glob("*.json")):
        with path.open() as f:
            record = json.load(f)
        record["_index_path"] = path
        records.append(record)
    return records


def record_id(record: dict) -> str:
    return record["artifact"]["filename"]


def record_slug(record: dict) -> str | None:
    return record.get("model", {}).get("slug")


def resolve_record(records: list[dict], selector: str) -> dict:
    for record in records:
        if selector in {
            str(record_slug(record) or ""),
            record_id(record),
            str(record.get("artifact", {}).get("local_path", "")),
            str(record.get("model", {}).get("name", "")),
        }:
            return record
    available = ", ".join(
        record_slug(record) or record_id(record) for record in records
    )
    raise SystemExit(f"Unknown model selector: {selector}\nAvailable: {available}")


def list_models(records: list[dict]) -> None:
    enabled = set(enabled_slugs(load_policy()))
    for record in records:
        artifact = record["artifact"]
        model = record["model"]
        download = record.get("download", {})
        state = "downloaded" if artifact_present(record, ROOT) else "not downloaded"
        if record_slug(record) in enabled:
            state += ", enabled"
        print(f"{record_slug(record) or record_id(record)}  [{state}]")
        print(f"  model:      {model.get('name')}")
        print(f"  selector:   {record_slug(record) or 'n/a'}")
        print(f"  repo:       {download.get('repo_id', 'n/a')}")
        print(f"  file:       {download.get('filename', artifact.get('filename'))}")
        print(f"  local_path: {artifact.get('local_path')}")


def download_record(record: dict, output_dir: Path | None, token: str | None) -> list[Path]:
    download = record.get("download")
    if not download or download.get("provider") != "huggingface":
        raise SystemExit(f"No supported download metadata for {record_id(record)}")

    repo_id = download["repo_id"]
    repo_type = download.get("repo_type")
    filenames = download.get("filenames")
    if filenames:
        requested_files = filenames
    else:
        requested_files = [download["filename"]] if download.get("filename") else []
    revision = download.get("revision")
    artifact = record.get("artifact", {})
    # Some Hub paths are shared quantization folders; keep the public filename
    # separate from the model-specific destination on disk.
    local_files = download.get("local_files")
    if local_files:
        if set(local_files) != set(requested_files):
            raise SystemExit("local_files must map every requested file")
        destination_root = output_dir or artifacts_dir(ROOT)
        stage_root = destination_root / ".cache" / "model-download" / (record_slug(record) or "model")
        paths = []
        for filename in requested_files:
            relative = Path(local_files[filename])
            if relative.is_absolute() or ".." in relative.parts:
                raise SystemExit("local_files destinations must be relative and stay inside the destination")
            destination = destination_root / relative
            if destination.is_file():
                paths.append(destination)
                continue
            path = Path(hf_hub_download(
                repo_id=repo_id, filename=filename, repo_type=repo_type,
                revision=revision, local_dir=str(stage_root), token=token,
            ))
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists() or destination.is_symlink():
                raise SystemExit(f"destination already exists: {destination}")
            path.rename(destination)
            paths.append(destination)
        return paths

    explicit_local_dir = download.get("local_dir")
    local_path = Path(artifact["local_path"])
    is_snapshot = download.get("snapshot") or download.get("type") == "snapshot"
    if output_dir is not None:
        local_dir = output_dir
    elif explicit_local_dir:
        local_dir = Path(explicit_local_dir)
        if not local_dir.is_absolute():
            local_dir = artifacts_dir(ROOT) / local_dir
    elif local_path.is_absolute():
        local_dir = local_path.parent
    elif is_snapshot and artifact.get("format") != "gguf":
        # Snapshot anchors (config.json / weight index) live at the Hub repo
        # root, inside a dedicated local model directory. Never download their
        # README, tokenizer and config into the artifacts root.
        local_dir = (artifacts_dir(ROOT) / local_path).parent
    else:
        # local_path is relative to artifacts/. hf_hub_download/snapshot_download
        # recreate the repo-relative filename (including subfolders such as
        # Q6_K/ or MTP/) underneath local_dir, so the destination must be the
        # artifacts root for the artifact to land at local_path.
        local_dir = artifacts_dir(ROOT)

    if is_snapshot:
        allow_patterns = download.get("allow_patterns")
        path = snapshot_download(
            repo_id=repo_id,
            repo_type=repo_type,
            revision=revision,
            local_dir=str(local_dir),
            token=token,
            allow_patterns=allow_patterns,
        )
        return [Path(path)]

    if not requested_files:
        raise SystemExit(f"No filename configured for {record_id(record)}")

    paths: list[Path] = []
    for filename in requested_files:
        path = hf_hub_download(
            repo_id=repo_id,
            filename=filename,
            repo_type=repo_type,
            revision=revision,
            local_dir=str(local_dir),
            token=token,
        )
        paths.append(Path(path))
    return paths


def download_enabled(records: list[dict], token: str | None) -> None:
    slugs = enabled_slugs(load_policy())
    if not slugs:
        raise SystemExit("serve-policy enables no models; run ./up init first.")
    for slug in slugs:
        record = resolve_record(records, slug)
        if artifact_present(record, ROOT):
            print(f"{slug}: already downloaded")
            continue
        print(f"{slug}: downloading from {record.get('download', {}).get('repo_id', '?')}", flush=True)
        for path in download_record(record, None, token):
            print(f"  {path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download a model selectively from the local model index."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List indexed models and exit.",
    )
    parser.add_argument(
        "--model",
        help="Model selector. Accepts slug, indexed filename, local path, or model name.",
    )
    parser.add_argument(
        "--enabled",
        action="store_true",
        help="Download every model enabled in serve-policy that is not on disk yet.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Override the destination directory. Defaults to the indexed local directory.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    records = load_index()

    if args.list:
        list_models(records)
        return

    token = os.getenv("HF_TOKEN")
    if args.enabled:
        download_enabled(records, token)
        return

    selector = args.model or os.getenv("MODEL_SELECTOR")
    if not selector:
        raise SystemExit("Pass --model <selector>, --enabled, or --list to inspect available entries.")

    record = resolve_record(records, selector)
    paths = download_record(record, args.output_dir, token)
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
