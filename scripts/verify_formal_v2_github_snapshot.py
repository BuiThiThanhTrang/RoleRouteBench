"""Reconstruct and check the Formal Proof v2 source overlay offline."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "releases" / "formal_v2_20261129"


def main() -> None:
    manifest = json.loads((RELEASE / "source_manifest.json").read_text(encoding="utf-8"))
    source_paths = set(manifest["source_files"])
    if len(source_paths) != 93 or len(manifest["different_from_main"]) != 27:
        raise ValueError("Formal v2 source manifest count changed")
    scratch = ROOT.parent / "tmp"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="f2_", dir=scratch) as directory:
        target = Path(directory)
        source_zip = subprocess.check_output(
            ["git", "archive", "--format=zip", manifest["base_commit"]], cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(source_zip)) as archive:
            archive.extractall(target)
        for relative in sorted(source_paths):
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Invalid source path: {relative}")
            source = RELEASE / "project" / relative
            dest = target / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
        extra = manifest["later_run_supplement"]
        extra_source = RELEASE / "supplement" / extra["path"]
        if hashlib.sha256(extra_source.read_bytes()).hexdigest() != extra["sha256"]:
            raise ValueError("Later GPT-OSS-20B config hash mismatch")
        extra_dest = target / extra["path"]
        extra_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(extra_source, extra_dest)
        failures = [name for name, expected in manifest["source_files"].items()
                    if not (target / name).is_file() or
                    hashlib.sha256((target / name).read_bytes()).hexdigest() != expected]
        if failures:
            raise ValueError(f"Frozen source differs: {failures[:5]}")
        print(f"Verified {len(manifest['source_files'])} archived source files")
        # The full archived tests need the trusted pilot bank. Check imports,
        # registration and the exact role/config contract without that bank.
        smoke = """import json
from pathlib import Path
from routing_benchmark.v4.domain_packets.roles import role_cards_for
from routing_benchmark.v4.execution.adapters.formal_coordination_v2 import ADAPTER_ID, ROLE_TOOLS, FormalCoordinationV2Adapter
from routing_benchmark.v4.execution.registry import ADAPTERS
roles = json.loads(Path('config/shared_environment/formal_v2_roles.json').read_text(encoding='utf-8'))
assert ADAPTER_ID == 'formal_proof.lean4.coordination.v2'
assert ADAPTERS[ADAPTER_ID] is FormalCoordinationV2Adapter
assert roles == role_cards_for('formal_proof_v2')
assert len(roles) == len(ROLE_TOOLS) == 9
assert len(list(Path('config/shared_environment').glob('formal_v2_candidate_v4_*_full50.yaml'))) == 6
print('Formal v2 registration, nine roles and six run configs: OK')
"""
        result = subprocess.run(
            [sys.executable, "-c", smoke], cwd=target, check=False)
        if result.returncode:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
