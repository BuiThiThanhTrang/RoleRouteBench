"""Create or verify the write-once Formal Proof v2 candidate-v4 freeze."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = PROJECT / "benchmarks/formal_v2_v4_20261129"
PACKET_ROOT = PROJECT / "data/RoutingBench/formal_v2_release_candidates_50_v4_20261129"
AUDIT_REPORT = PROJECT / "report/formal_v2_candidate_v4_audit_20261129.json"
SHORTCUT_REPORT = PROJECT / "report/formal_v2_candidate_v4_shortcuts_20261129.json"

CONFIGS = (
    "config/shared_environment/formal_v2_roles.json",
    "config/shared_environment/formal_v2_candidate_v4_jev_full50.yaml",
    "config/shared_environment/formal_v2_candidate_v4_drex_full50.yaml",
    "config/shared_environment/formal_v2_candidate_v4_pplx_full50.yaml",
    "config/shared_environment/formal_v2_candidate_v4_sol_full50.yaml",
    "config/shared_environment/formal_v2_candidate_v4_predefined_full50.yaml",
)

SOURCE_FILES = (
    "routing_benchmark/routers.py",
    "inference/policy/decision_model_client.py",
    "scripts/run_shared_environment.py",
    "scripts/run_shared_environment_sol.py",
    "scripts/validate_shared_environment.py",
    "scripts/evaluate_shared_environment.py",
    "scripts/export_shared_review.py",
    "scripts/audit_formal_v2_candidate_bank.py",
    "scripts/freeze_formal_v2_candidate.py",
    "tests/test_formal_v2_coordination.py",
)

DOCS_AND_REPORTS = (
    "docs/formal_proof_v2_design_vi.md",
    "docs/formal_proof_v2_implementation_plan_vi.md",
    "report/formal_v2_candidate_v4_audit_20261129.json",
    "report/formal_v2_candidate_v4_shortcuts_20261129.json",
)

PILOT_RUNS = (
    "formal_v2_candidate_v4_jev_pilot15_20261129",
    "formal_v2_candidate_v4_drex_pilot15_20261129",
    "formal_v2_candidate_v4_pplx_pilot15_20261129",
    "formal_v2_candidate_v4_sol_pilot15_20261129",
    "formal_v2_candidate_v4_predefined_pilot15_20261129",
)

PILOT_FILES = (
    "resolved_config.json",
    "source_hashes.json",
    "role_cards.json",
    "freeze_verification.json",
    "summary.json",
    "execution_validation_report.json",
    "evaluation_report.json",
)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def add_file(files: dict[str, Path], path: Path, archive_path: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    files[archive_path] = path


def add_tree(files: dict[str, Path], root: Path, archive_root: str) -> None:
    if not root.is_dir():
        raise FileNotFoundError(root)
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            files[f"{archive_root}/{path.relative_to(root).as_posix()}"] = path


def validate_gates() -> dict:
    audit = read_json(AUDIT_REPORT)
    shortcut = read_json(SHORTCUT_REPORT)
    if not audit.get("valid") or audit.get("packet_count") != 50:
        raise ValueError("Formal v2 structural audit has not passed for 50 packets")
    if audit.get("reference_compile_pass") != 50 or audit.get("manifest_valid") != 50:
        raise ValueError("Formal v2 packet/reference gates are incomplete")
    if shortcut.get("status") != "PASS" or shortcut.get("uniform_shortcut_solved_packet_count") != 0:
        raise ValueError("Formal v2 shortcut audit has not passed")

    evidence = {}
    for run_id in PILOT_RUNS:
        run = PROJECT / "runs" / run_id
        validation = read_json(run / "execution_validation_report.json")
        evaluation = read_json(run / "evaluation_report.json")
        freeze = read_json(run / "freeze_verification.json")
        if not validation.get("valid"):
            raise ValueError(f"Invalid pilot evidence: {run_id}")
        if evaluation.get("completed") != 15 or evaluation.get("end_task_evaluated") != 15:
            raise ValueError(f"Incomplete pilot evaluation: {run_id}")
        if not freeze.get("unchanged"):
            raise ValueError(f"Pilot source changed during execution: {run_id}")
        evidence[run_id] = {
            "completed": evaluation["completed"],
            "passed": evaluation["passed"],
            "end_task_passed": evaluation["end_task_passed"],
            "infrastructure_affected_episodes": evaluation["infrastructure_affected_episodes"],
            "validation_valid": True,
            "historical_revision_note": (
                "Pilot evidence predates the premise universe-suffix parser correction; "
                "it qualifies the packet bank and common environment but is not relabeled "
                "as a rerun on the frozen source."
            ),
        }
    return evidence


def collect_files() -> dict[str, Path]:
    files: dict[str, Path] = {}
    add_tree(files, PACKET_ROOT, f"packet_bank/{PACKET_ROOT.name}")
    add_tree(files, PROJECT / "routing_benchmark/v4", "project/routing_benchmark/v4")
    for relative in CONFIGS:
        add_file(files, PROJECT / relative, f"project/{relative}")
    for relative in SOURCE_FILES:
        add_file(files, PROJECT / relative, f"project/{relative}")
    for relative in DOCS_AND_REPORTS:
        add_file(files, PROJECT / relative, f"project/{relative}")
    for run_id in PILOT_RUNS:
        for name in PILOT_FILES:
            add_file(
                files,
                PROJECT / "runs" / run_id / name,
                f"evidence/pilots/{run_id}/{name}",
            )
    return files


def verify(folder: Path) -> dict:
    manifest = read_json(folder / "manifest.json")
    archive = folder / manifest["archive"]
    errors = []
    if not archive.is_file():
        errors.append("missing_archive")
    elif sha256(archive) != manifest["archive_sha256"]:
        errors.append("archive_checksum_mismatch")
    if not errors:
        with zipfile.ZipFile(archive) as handle:
            actual = set(handle.namelist())
            expected = {row["path"] for row in manifest["files"]}
            if actual != expected:
                errors.append("archive_entry_set_mismatch")
            for row in manifest["files"]:
                if row["path"] in actual and sha256_bytes(handle.read(row["path"])) != row["sha256"]:
                    errors.append(f"archive_entry_checksum:{row['path']}")
    report = {
        "valid": not errors,
        "freeze_id": manifest["freeze_id"],
        "release_status": manifest["release_status"],
        "packet_count": manifest["packet_count"],
        "archive_files": len(manifest["files"]),
        "archive_sha256": manifest["archive_sha256"],
        "errors": errors,
    }
    write_json(folder / "verification_report.json", report)
    if errors:
        raise ValueError(json.dumps(report, indent=2))
    return report


def build(output: Path) -> Path:
    if output.exists():
        raise FileExistsError(f"Formal v2 freeze already exists: {output}")
    evidence = validate_gates()
    files = collect_files()
    output.mkdir(parents=True)
    archive = output / "formal_v2_v4_20261129.zip"
    entries = []
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
        for name, path in sorted(files.items()):
            raw = path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 29, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            handle.writestr(info, raw)
            entries.append({"path": name, "bytes": len(raw), "sha256": sha256_bytes(raw)})
    manifest = {
        "freeze_id": output.name,
        "release_status": "frozen_for_full50",
        "domain": "formal_proof_v2",
        "packet_release": PACKET_ROOT.name,
        "packet_count": 50,
        "contract": "two_foundations_plus_one_integration",
        "premise_parser_correction": "accept Lean universe suffixes such as .{u} and .{u, v}",
        "router_transport_policy": "Per-router timeout and retry settings remain unchanged from the qualified v4 configs.",
        "human_review_decision": "Approved for full-50 freeze by user request on 2026-11-29.",
        "scope": (
            "Write-once Formal v2 packet/source/config/pilot-evidence freeze. "
            "External Lean caches, provider services and credentials are not bundled."
        ),
        "pilot_evidence": evidence,
        "archive": archive.name,
        "archive_sha256": sha256(archive),
        "files": entries,
    }
    write_json(output / "manifest.json", manifest)
    (output / "README.md").write_text(
        "# Formal Proof v2 full-50 freeze — 2026-11-29\n\n"
        "Fifty candidate-v4 packets with the corrected premise universe-suffix parser, "
        "frozen heterogeneous executor pool, nine role cards, 16-call budget and the "
        "qualified JEV/DREX/PPLX/SOL/predefined pilot evidence.\n\n"
        "This archive freezes inputs and implementation for new full-50 runs. Historical "
        "pilot trajectories retain their original source hashes and are not relabeled.\n",
        encoding="utf-8",
        newline="\n",
    )
    verify(output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.verify:
        report = verify(args.verify.resolve())
    else:
        output = args.output.resolve() if args.output.is_absolute() else (PROJECT / args.output).resolve()
        report = verify(build(output))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
