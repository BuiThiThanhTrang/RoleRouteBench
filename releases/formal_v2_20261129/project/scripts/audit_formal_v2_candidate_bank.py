#!/usr/bin/env python3
"""Audit a generated Formal Proof v2 candidate bank without executing Lean."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec-file", type=Path, required=True)
    parser.add_argument("--bank-root", type=Path, required=True)
    parser.add_argument("--shortcut-report", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    spec = load_json(args.spec_file.resolve())
    bank_root = args.bank_root.resolve()
    summary = load_json(bank_root / "preparation_summary.json")
    shortcut = load_json(args.shortcut_report.resolve()) if args.shortcut_report else None
    packets = spec.get("packets", [])
    errors: list[str] = []

    ids = [packet.get("packet_id") for packet in packets]
    if len(ids) != len(set(ids)):
        errors.append("duplicate packet_id")
    if len(packets) != spec.get("declared_packet_count"):
        errors.append("declared_packet_count does not match spec")
    if summary.get("packet_count") != len(packets):
        errors.append("preparation_summary packet_count does not match spec")
    if not summary.get("all_references_passed"):
        errors.append("one or more private references did not compile")
    if shortcut is not None:
        if shortcut.get("status") != "PASS":
            errors.append("uniform shortcut audit failed")
        if shortcut.get("packet_count") != len(packets):
            errors.append("shortcut audit packet_count does not match spec")

    module_signatures: Counter[str] = Counter()
    declaration_names: list[str] = []
    artifact_hashes_checked = 0
    for packet in packets:
        packet_id = packet["packet_id"]
        obligations = packet.get("obligations", [])
        if len(obligations) != 3:
            errors.append(f"{packet_id}: expected exactly three obligations")
        obligation_ids = [row.get("obligation_id") for row in obligations]
        if len(obligation_ids) != len(set(obligation_ids)):
            errors.append(f"{packet_id}: duplicate obligation_id")
        seen: set[str] = set()
        for row in obligations:
            declaration_names.append(row.get("declaration_name", ""))
            for dependency in row.get("depends_on", []):
                if dependency not in seen:
                    errors.append(
                        f"{packet_id}/{row.get('obligation_id')}: dependency is missing or forward"
                    )
            seen.add(row.get("obligation_id"))
        if len(obligations) == 3:
            foundation_ids = [row.get("obligation_id") for row in obligations[:2]]
            integration = obligations[2]
            if integration.get("depends_on") != foundation_ids:
                errors.append(
                    f"{packet_id}/{integration.get('obligation_id')}: final obligation must depend on both foundations in order"
                )
            reference = integration.get("reference_proof", "")
            missing_references = [
                row.get("declaration_name") for row in obligations[:2]
                if row.get("declaration_name") not in reference
            ]
            if missing_references:
                errors.append(
                    f"{packet_id}/{integration.get('obligation_id')}: reference proof does not consume {missing_references}"
                )
            if any(row.get("obligation_id") == "technique_anchor" for row in obligations):
                errors.append(f"{packet_id}: legacy technique_anchor remains")

        signature_payload = [
            [row.get("statement"), row.get("depends_on", [])] for row in obligations
        ]
        signature = hashlib.sha256(
            json.dumps(signature_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()
        module_signatures[signature] += 1

        packet_root = bank_root / "packs" / "formal_proof_v2" / packet_id
        manifest_path = packet_root / "manifest.json"
        if not manifest_path.exists():
            errors.append(f"{packet_id}: manifest missing")
            continue
        manifest = load_json(manifest_path)
        metadata = manifest.get("metadata", {})
        for key in ("archetype", "initial_state", "topic"):
            if metadata.get(key) != packet.get(key):
                errors.append(f"{packet_id}: manifest/spec {key} mismatch")
        if metadata.get("obligation_count") != len(obligations):
            errors.append(f"{packet_id}: manifest obligation_count mismatch")
        for group in ("public_files", "private_files", "fixture_files"):
            for artifact in manifest.get(group, []):
                artifact_path = packet_root / artifact["path"]
                if not artifact_path.exists():
                    errors.append(f"{packet_id}: missing {artifact['path']}")
                elif sha256(artifact_path) != artifact.get("sha256"):
                    errors.append(f"{packet_id}: hash mismatch {artifact['path']}")
                else:
                    artifact_hashes_checked += 1

    duplicate_modules = sum(count - 1 for count in module_signatures.values() if count > 1)
    if duplicate_modules:
        errors.append(f"duplicate module signatures: {duplicate_modules}")
    duplicate_declarations = len(declaration_names) - len(set(declaration_names))
    if duplicate_declarations:
        errors.append(f"duplicate declaration names: {duplicate_declarations}")

    summary_rows = summary.get("packets", [])
    failed_references = [
        row.get("packet_id")
        for row in summary_rows
        if row.get("reference_compile", {}).get("status") != "PASS"
        or not row.get("manifest_valid")
    ]
    if failed_references:
        errors.append(f"failed preparation records: {failed_references}")

    result = {
        "valid": not errors,
        "release_status": "candidate_not_frozen",
        "packet_count": len(packets),
        "reference_compile_pass": len(summary_rows) - len(failed_references),
        "manifest_valid": sum(bool(row.get("manifest_valid")) for row in summary_rows),
        "artifact_hashes_checked": artifact_hashes_checked,
        "duplicate_module_signatures": duplicate_modules,
        "duplicate_declaration_names": duplicate_declarations,
        "uniform_shortcut_audit": None if shortcut is None else {
            "status": shortcut.get("status"),
            "probe_count": shortcut.get("probe_count"),
            "solved_packet_count": shortcut.get("uniform_shortcut_solved_packet_count"),
        },
        "distribution": {
            "archetype": dict(sorted(Counter(p["archetype"] for p in packets).items())),
            "initial_state": dict(sorted(Counter(p["initial_state"] for p in packets).items())),
            "topic": dict(sorted(Counter(p["topic"] for p in packets).items())),
            "obligation_count": dict(
                sorted(Counter(str(len(p.get("obligations", []))) for p in packets).items())
            ),
        },
        "pending_release_gates": (["uniform shortcut audit"] if shortcut is None else []) + [
            "live pilot with at least two routing policies",
            "human review and final selection",
            "release freeze",
        ],
        "errors": errors,
    }
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
