"""Export only the published Formal v2 source changes from its frozen archive.

The archive contains private evaluator files. Never unpack it wholesale into a
public Git checkout. This script reads only project source, configs and docs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile
import yaml


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = (ROOT.parent / "puppeteer" / "benchmarks" / "formal_v2_v4_20261129"
           / "formal_v2_v4_20261129.zip")
OUT = ROOT / "releases" / "formal_v2_20261129"
ARCHIVE_SHA256 = "1032be4538ebdb52a0a734b24ed5e12c3c6bcb21ea032f2cb6bb944bc10f030c"
BASE_COMMIT = "764271f891513b16113b95856c95c1d79c9c3858"
OMIT = {"report/formal_v2_candidate_v4_audit_20261129.json",
        "report/formal_v2_candidate_v4_shortcuts_20261129.json"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    if sha256(ARCHIVE.read_bytes()) != ARCHIVE_SHA256:
        raise ValueError("Formal v2 source freeze archive hash mismatch")
    if ((OUT / "project").exists() or (OUT / "supplement").exists()
            or (OUT / "source_manifest.json").exists()):
        raise FileExistsError(f"Snapshot already exists: {OUT}")
    manifest: dict[str, str] = {}
    source: dict[str, bytes] = {}
    changed_from_main: list[str] = []
    with zipfile.ZipFile(ARCHIVE) as frozen:
        for name in frozen.namelist():
            if not name.startswith("project/") or name.endswith("/"):
                continue
            relative = name.removeprefix("project/")
            if relative in OMIT:
                continue
            if (relative.startswith("report/") or "/private/" in relative
                    or ".env" in Path(relative).name):
                raise ValueError(f"Unexpected private project path: {relative}")
            data = frozen.read(name)
            manifest[relative] = sha256(data)
            source[relative] = data
            current = ROOT / relative
            if not current.is_file() or sha256(current.read_bytes()) != manifest[relative]:
                changed_from_main.append(relative)

    if len(manifest) != 93 or len(changed_from_main) != 27:
        raise ValueError(f"Unexpected frozen source set: {len(manifest)} / {len(changed_from_main)}")
    for relative, data in source.items():
        dest = OUT / "project" / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    # The sixth router ran on Dec 1, after the Nov 29 source archive was frozen.
    # Its resolved run config must match the exact YAML we publish here.
    extra_name = "config/shared_environment/formal_v2_candidate_v4_gpt_oss_20b_full50.yaml"
    extra_source = ROOT.parent / "puppeteer" / extra_name
    extra_run = "formal_v2_candidate_v4_gpt_oss_20b_full50_20261201"
    resolved = json.loads((ROOT.parent / "puppeteer" / "runs" / extra_run
                           / "resolved_config.json").read_text(encoding="utf-8"))
    if yaml.safe_load(extra_source.read_text(encoding="utf-8")) != {
            key: value for key, value in resolved.items() if key != "selected_packets"}:
        raise ValueError("GPT-OSS-20B full run config differs from recorded run")
    extra_bytes = extra_source.read_bytes()
    extra_dest = OUT / "supplement" / extra_name
    extra_dest.parent.mkdir(parents=True, exist_ok=True)
    extra_dest.write_bytes(extra_bytes)
    (OUT / "source_manifest.json").write_text(json.dumps({
        "archive_sha256": ARCHIVE_SHA256,
        "base_commit": BASE_COMMIT,
        "source_files": dict(sorted(manifest.items())),
        "different_from_main": sorted(changed_from_main),
        "later_run_supplement": {"run_id": extra_run, "path": extra_name,
                                 "sha256": sha256(extra_bytes)},
    }, indent=2) + "\n", encoding="utf-8")
    print(f"Frozen Formal v2: {len(manifest)} source files; "
          f"{len(changed_from_main)} different/missing on previous main")


if __name__ == "__main__":
    main()
