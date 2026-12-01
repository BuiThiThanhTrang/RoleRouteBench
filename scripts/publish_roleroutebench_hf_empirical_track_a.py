"""Publish the three-domain empirical Track A addendum with exact stale-file cleanup.

Requires an authenticated Hugging Face token with write permission. Existing
synthetic Track A, all Track B datasets and historic revisions are preserved.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
BASE = PROJECT / "hf_release" / "RoleRouteBench-4.2.0-rc1-coverage-card"
DEFAULT_CANDIDATE = PROJECT.parent / "rr43"
REPO = "TrangBui/RoleRouteBench"
REMOVE_OLD_BETA_DOCS = (
    "docs/EVALUATION.md", "docs/LIMITATIONS.md", "docs/REPRODUCIBILITY.md",
    "quota_report.json", "v3_audit_report.json", "validation_report.json",
)
EXPECTED_CHANGED = {
    "README.md", "VERSION", "metadata.json", "RELEASE_NOTES.md", "CHANGELOG.md",
    "CITATION.cff", "PUBLICATION_CHECKLIST.md", "release_manifest.json",
    "checksums.sha256", "track_a_empirical_release_report.json",
    "track_a_empirical_split_manifest.json",
    "data/track_a_empirical_states/full.parquet",
    "data/track_a_empirical_prelabels/full.parquet",
    "data/track_a_empirical_predictions/full.parquet",
    "data/track_a_empirical_results/full.parquet",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=DEFAULT_CANDIDATE)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    candidate = args.candidate.resolve()
    if not candidate.is_dir() or not BASE.is_dir():
        raise FileNotFoundError("Build candidate and base release first")
    old = {p.relative_to(BASE).as_posix(): p for p in BASE.rglob("*") if p.is_file()}
    new = {p.relative_to(candidate).as_posix(): p for p in candidate.rglob("*") if p.is_file()}
    if not set(old).issubset(new):
        raise ValueError("Candidate deletes an existing synthetic A or Track B file")
    changed = {name for name, path in new.items() if name not in old or digest(path) != digest(old[name])}
    if changed != EXPECTED_CHANGED:
        raise ValueError(f"Unexpected new/changed paths: {sorted(changed ^ EXPECTED_CHANGED)}")
    print(f"Verified {len(new)} candidate files; {len(changed)} exact new/changed paths")
    print(f"Old beta-only paths to remove on current main: {list(REMOVE_OLD_BETA_DOCS)}")
    if not args.publish:
        return

    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi, hf_hub_download

    api = HfApi()
    head = api.dataset_info(REPO).sha
    # A narrow lease: all published base files have checksums in this manifest.
    remote_manifest = Path(hf_hub_download(REPO, "release_manifest.json", repo_type="dataset", revision=head))
    remote_checksums = Path(hf_hub_download(REPO, "checksums.sha256", repo_type="dataset", revision=head))
    if digest(remote_manifest) != digest(BASE / "release_manifest.json") or (
        digest(remote_checksums) != digest(BASE / "checksums.sha256")
    ):
        raise RuntimeError("Published dataset changed since the base candidate was prepared")
    remote_paths = set(api.list_repo_files(REPO, repo_type="dataset", revision=head))
    if not set(REMOVE_OLD_BETA_DOCS).issubset(remote_paths):
        raise RuntimeError("The exact six historical files have changed on main")
    if any(name not in remote_paths for name in old):
        raise RuntimeError("Published base release is missing expected files")
    operations = [CommitOperationAdd(path_in_repo=name, path_or_fileobj=new[name])
                  for name in sorted(changed)]
    operations += [CommitOperationDelete(path_in_repo=name) for name in REMOVE_OLD_BETA_DOCS]
    result = api.create_commit(
        repo_id=REPO, repo_type="dataset", parent_commit=head,
        operations=operations,
        commit_message="Release empirical Track A for Code, Database and Formal Proof v2",
    )
    print(f"Published: {result.commit_url}")


if __name__ == "__main__":
    main()
