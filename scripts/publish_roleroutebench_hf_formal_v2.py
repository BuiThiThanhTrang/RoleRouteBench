"""Publish the verified Formal v2 candidate and remove only stale packet files.

Requires a configured Hugging Face token. Existing revisions remain accessible
in repository history; the cleanup only changes the latest dataset revision.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1] / "hf_release" / "RoleRouteBench-4.2.0-rc1-final"
REPO = "TrangBui/RoleRouteBench"
EXPECTED_HEAD = "0879d1e2b8a42e4578b2941476b0f527c260dc70"
EXPECTED_STALE_COUNTS = {
    "formal_proof": 583,
    "structured_data_processing": 278,
    "code_debugging": 76,
    "database_migration_integrity": 48,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Publish after all checks pass")
    args = parser.parse_args()
    api = HfApi()
    head = api.dataset_info(REPO).sha
    if head != EXPECTED_HEAD:
        raise RuntimeError(f"Dataset changed since review: {head} != {EXPECTED_HEAD}")
    if not ROOT.is_dir():
        raise FileNotFoundError(ROOT)
    remote = set(api.list_repo_files(REPO, repo_type="dataset", revision=head))
    local = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()}
    if any("/private/" in p for p in local):
        raise RuntimeError("Local candidate contains packet private files")
    stale = sorted(p for p in remote - local if p.startswith("track_b_packets/"))
    counts = Counter(p.split("/")[1] for p in stale)
    if dict(counts) != EXPECTED_STALE_COUNTS:
        raise RuntimeError(f"Unexpected stale packet file counts: {dict(counts)}")
    private = [p for p in stale if "/private/" in p]
    if len(private) != 345:
        raise RuntimeError(f"Unexpected old private file count: {len(private)}")
    report = {
        "head": head,
        "local_files": len(local),
        "stale_packet_files": len(stale),
        "stale_by_domain": dict(counts),
        "old_private_files": len(private),
        "deletion_scope": "exact packet paths from remote minus candidate",
    }
    print(json.dumps(report, indent=2))
    if not args.publish:
        return
    committed = api.upload_folder(
        repo_id=REPO,
        repo_type="dataset",
        folder_path=ROOT,
        path_in_repo=".",
        parent_commit=head,
        delete_patterns=stale,
        commit_message="Release Formal Proof v2: 50 packets and four-domain documentation",
    )
    print(json.dumps({"commit_oid": committed.oid, "commit_url": committed.commit_url}))


if __name__ == "__main__":
    main()
