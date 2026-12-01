"""Publish the documentation-only 4.2.0-rc.1 task coverage card update.

This script requires Hugging Face CLI authentication with dataset write
permission. It checks the immutable parent revision and limits the commit to
README plus the corresponding integrity manifest and checksum list.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "hf_release"
OLD = ROOT / "RoleRouteBench-4.2.0-rc1-final"
NEW = ROOT / "RoleRouteBench-4.2.0-rc1-coverage-card"
REPO = "TrangBui/RoleRouteBench"
PARENT = "2145ad7a694ffeaf7f73026beedddefdb6be6e17"
CHANGED = {"README.md", "release_manifest.json", "checksums.sha256"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Create the documentation commit")
    args = parser.parse_args()
    if not OLD.is_dir() or not NEW.is_dir():
        raise FileNotFoundError("Build the release and coverage card candidates first")
    old = {p.relative_to(OLD).as_posix(): p for p in OLD.rglob("*") if p.is_file()}
    new = {p.relative_to(NEW).as_posix(): p for p in NEW.rglob("*") if p.is_file()}
    if set(old) != set(new):
        raise ValueError("Unexpected release file additions or deletions")
    changed = {path for path in old if digest(old[path]) != digest(new[path])}
    if changed != CHANGED:
        raise ValueError(f"Expected only three document changes, found: {sorted(changed)}")
    print(f"Verified {len(new)} release files; changed: {', '.join(sorted(changed))}")
    if not args.publish:
        return

    from huggingface_hub import CommitOperationAdd, HfApi

    api = HfApi()
    head = api.dataset_info(REPO).sha
    if head != PARENT:
        raise RuntimeError(f"Remote head changed: {head}; expected {PARENT}")
    result = api.create_commit(
        repo_id=REPO,
        repo_type="dataset",
        parent_commit=head,
        operations=[CommitOperationAdd(path_in_repo=name, path_or_fileobj=new[name])
                    for name in sorted(CHANGED)],
        commit_message="Document domain results and task coverage for Formal v2 release",
    )
    print(f"Published: {result.commit_url}")


if __name__ == "__main__":
    main()
