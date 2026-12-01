"""Build the three-domain empirical Track A addendum without touching legacy A/B.

Track A states are recorded Track B router views. Terra's valid-action sets
are machine prelabels, not human adjudications. The sampled Structured Data
domain remains internal and is deliberately excluded from this release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd


PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT.parent / "puppeteer" / "data" / "RoleRouteBench"
BASE = PROJECT / "hf_release" / "RoleRouteBench-4.2.0-rc1-coverage-card"
COHORT = SOURCE / "track_a_4d_multirouter_v3_formal_v2"
OLDER = SOURCE / "track_a_4d_multirouter_v2"
FORMAL_RUNTIME = SOURCE / "track_a_formal_v2_250_runtime"
DOMAINS = {"code_debugging": 250, "database_migration_integrity": 247, "formal_proof": 250}
METHODS = {
    "jev": {"old": "jev_full997_v2", "formal": "jev_formal_v2_250"},
    "drex": {"old": "drex_full997_v2", "formal": "drex_formal_v2_250"},
    "pplx": {"old": "pplx_full997_v2", "formal": "pplx_formal_v2_250"},
    "luna": {"all": "luna_decisions_full997_v3"},
    "sol": {"runtime": "sol_formal_v2_250"},
    "gpt_oss_20b": {"runtime": "gpt_oss_20b_formal_v2_250"},
}
VERSION = "4.3.0-rc.1"


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def put(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, before: str, after: str) -> str:
    if text.count(before) != 1:
        raise ValueError(f"Expected one card marker, got {text.count(before)}: {before[:75]}")
    return text.replace(before, after, 1)


def load_predictions(method: str) -> list[dict]:
    spec = METHODS[method]
    if "all" in spec:
        return read_jsonl(COHORT / "router_runs" / spec["all"] / "predictions.jsonl")
    if "runtime" in spec:
        return read_jsonl(FORMAL_RUNTIME / "router_runs" / spec["runtime"] / "predictions.jsonl")
    old = read_jsonl(OLDER / "router_runs" / spec["old"] / "predictions.jsonl")
    formal = read_jsonl(COHORT / "router_runs" / spec["formal"] / "predictions.jsonl")
    return [r for r in old if r["domain"] in DOMAINS and r["domain"] != "formal_proof"] + formal


def parquet(output: Path, name: str, rows: list[dict]) -> None:
    folder = output / "data" / name
    folder.mkdir()
    pd.DataFrame(rows).to_parquet(folder / "full.parquet", index=False)


def build_tables(output: Path) -> tuple[list[dict], list[dict]]:
    selected = read_jsonl(COHORT / "track_a_states.jsonl")
    states = [r for r in selected if r["domain"] in DOMAINS]
    if len(states) != 747 or Counter(r["domain"] for r in states) != DOMAINS:
        raise ValueError("Expected exactly 747 empirically recorded three-domain states")
    if len({r["decision_id"] for r in states}) != 747 or any(not r["primary_eligible"] for r in states):
        raise ValueError("Duplicate or audit-only decision state")
    known = {r["decision_id"]: r for r in states}
    task_table = pd.read_parquet(BASE / "data" / "track_b_tasks" / "full.parquet")
    packets = {(r.domain, r.packet_id): r for r in task_table.itertuples()}
    if any((r["domain"], r["packet_id"]) not in packets for r in states):
        raise ValueError("Track A contains a packet absent from current Track B")

    public_rows = []
    for r in states:
        if r["split"] != "full" or r["exclusion_reason"] is not None:
            raise ValueError(f"Unpublishable state: {r['decision_id']}")
        public_rows.append({
            "decision_id": r["decision_id"], "sample_id": r["sample_id"],
            "domain": r["domain"], "packet_id": r["packet_id"],
            "public_state_sha256": r["public_state_sha256"],
            "router_input_json": r["router_input_json"],
            "router_view_json": r["router_view_json"],
            "candidate_actions_json": r["candidate_actions_json"],
            "budget_remaining": r["budget_remaining"],
            "observable_phase": r["observable_phase"],
            "selection_phase_stratum": r["selection_phase_stratum"],
            "selection_router_stratum": r["selection_router_stratum"],
            "source_type": packets[(r["domain"], r["packet_id"])].source_type,
            "source_license": packets[(r["domain"], r["packet_id"])].license,
            "split": "full",
        })

    all_labels = read_jsonl(COHORT / "labeling_terra_v3" / "combined_prelabels.jsonl")
    labels = [r for r in all_labels if r["decision_id"] in known]
    if len(labels) != 747 or {r["decision_id"] for r in labels} != set(known):
        raise ValueError("Incomplete or duplicate empirical Track A prelabels")
    label_map = {r["decision_id"]: r for r in labels}
    label_rows = []
    for r in states:
        a = label_map[r["decision_id"]]
        if (a["public_state_sha256"] != r["public_state_sha256"]
                or a["human_review_status"] != "pending"
                or a["status"] != "proposed"):
            raise ValueError("Terra prelabel does not match the public state or review status")
        label_rows.append({
            "decision_id": r["decision_id"], "domain": r["domain"],
            "packet_id": r["packet_id"], "public_state_sha256": r["public_state_sha256"],
            "valid_actions_json": dump(a["valid_actions"]),
            "unsafe_actions_json": dump(a["unsafe_actions"]),
            "uncertain_actions_json": dump(a["uncertain_actions"]),
            "state_phase": a["state_phase"],
            "terminal_valid": a["terminal_valid"],
            "recovery_opportunity": a["recovery_opportunity"],
            "label_model_id": a["model_id"],
            "label_contract_version": a["label_contract_version"],
            "label_status": a["status"], "human_review_status": a["human_review_status"],
            "split": "full",
        })

    predictions = []
    summary: dict[tuple[str, str], list[bool]] = defaultdict(list)
    allowed_by_method = {"jev": 747, "drex": 747, "pplx": 747,
                         "luna": 747, "sol": 250, "gpt_oss_20b": 250}
    for method in METHODS:
        run_rows = [r for r in load_predictions(method) if r["decision_id"] in known]
        if len(run_rows) != allowed_by_method[method] or len({r["decision_id"] for r in run_rows}) != len(run_rows):
            raise ValueError(f"Missing/duplicate predictions for {method}: {len(run_rows)}")
        for r in run_rows:
            state = known[r["decision_id"]]
            label = label_map[r["decision_id"]]
            if r["public_state_sha256"] != state["public_state_sha256"] or r["domain"] != state["domain"]:
                raise ValueError(f"Prediction matched to a different state: {method}/{r['decision_id']}")
            if r.get("status") != "proposed":
                raise ValueError(f"Prediction did not finish: {method}/{r['decision_id']}")
            correct = r["selected_action"] in label["valid_actions"]
            predictions.append({
                "decision_id": r["decision_id"], "domain": state["domain"],
                "packet_id": state["packet_id"], "public_state_sha256": r["public_state_sha256"],
                "method": method, "model_id": r.get("model_id") or r.get("requested_model_id"),
                "selected_action": r["selected_action"],
                "terra_valid_action_match": correct,
                "label_source": "terra_proposed_valid_actions; human_review_pending",
                "split": "full",
            })
            summary[(state["domain"], method)].append(correct)

    benchmark = pd.read_parquet(BASE / "data" / "benchmark_results" / "full.parquet")
    results = []
    for (domain, method), outcomes in sorted(summary.items()):
        matched = benchmark[(benchmark.domain == domain) & (benchmark.method == method)]
        paired = len(matched) == 1
        results.append({
            "domain": domain, "method": method, "states": len(outcomes),
            "terra_valid_action_matches": sum(outcomes),
            "track_a_accuracy": sum(outcomes) / len(outcomes),
            "track_b_tasks": int(matched.iloc[0].packet_count) if paired else None,
            "track_b_primary_pass": int(matched.iloc[0].primary_pass) if paired else None,
            "track_b_primary_accuracy": float(matched.iloc[0].primary_accuracy) if paired else None,
            "track_b_endpoint": str(matched.iloc[0].primary_metric) if paired else None,
            "paired_track_b": paired,
            "split": "full",
        })
    if len(predictions) != 3488 or len(results) != 14:
        raise ValueError(f"Unexpected Track A prediction/result counts: {len(predictions)}, {len(results)}")
    parquet(output, "track_a_empirical_states", public_rows)
    parquet(output, "track_a_empirical_prelabels", label_rows)
    parquet(output, "track_a_empirical_predictions", predictions)
    parquet(output, "track_a_empirical_results", results)
    return states, results


def correlation(rows: list[dict], domain: str, methods: tuple[str, ...]) -> tuple[float, float]:
    selection = {r["method"]: r for r in rows if r["domain"] == domain and r["method"] in methods}
    if set(selection) != set(methods):
        raise ValueError(f"Missing paired results: {domain}/{methods}")
    df = pd.DataFrame([selection[m] for m in methods])
    return (float(df.track_a_accuracy.corr(df.track_b_primary_accuracy)),
            float(df.track_a_accuracy.corr(df.track_b_primary_accuracy, method="spearman")))


def documentation(output: Path, states: list[dict], results: list[dict]) -> dict:
    comparable = ("jev", "drex", "pplx")
    corr = {d: correlation(results, d, comparable) for d in DOMAINS}
    formal5 = correlation(results, "formal_proof", comparable + ("sol", "gpt_oss_20b"))
    # Correlations from the independently generated, frozen source report.
    expected = {"database_migration_integrity": (0.9041944301794651, 0.8660254037844387),
                "code_debugging": (0.9965342856040208, 1.0),
                "formal_proof": (-0.9607689228305228, -1.0)}
    for domain, pair in expected.items():
        if any(abs(a - b) > 1e-9 for a, b in zip(corr[domain], pair)):
            raise ValueError(f"Unexpected correlation for {domain}: {corr[domain]}")
    if any(abs(a - b) > 1e-9 for a, b in zip(formal5, (0.5395360562715603, 0.3))):
        raise ValueError(f"Unexpected Formal five-router correlation: {formal5}")
    put(output / "track_a_empirical_release_report.json", {
        "version": VERSION, "source": "track_a_4d_multirouter_v3_formal_v2",
        "released_domains": DOMAINS, "released_states": len(states),
        "labels": "openai/gpt-6.1-terra proposed valid-action sets; human review pending",
        "correlations_primary_endpoint": {
            d: {"methods": list(comparable), "n": 3, "pearson": pair[0], "spearman": pair[1]}
            for d, pair in corr.items()
        },
        "formal_expanded": {"methods": list(comparable + ("sol", "gpt_oss_20b")),
                            "n": 5, "pearson": formal5[0], "spearman": formal5[1]},
        "structured_data": "not included in empirical Track A release",
    })
    data = pd.DataFrame(results)
    card = (output / "README.md").read_text(encoding="utf-8")
    card = replace_once(card,
        "> Release candidate `4.2.0-rc.1`: Formal Proof v2 replaces Formal40 in Track B.\n"
        "> The three other Track B domains and the published legacy synthetic Track A\n"
        "> retain their previous packets and measurements.",
        "> Release candidate `4.3.0-rc.1`: empirical Track A is released for Code,\n"
        "> Database and Formal Proof v2. Track B and legacy synthetic Track A\n"
        "> remain unchanged.")
    front_matter_configs = """- config_name: benchmark_results
  data_files:
  - split: full
    path: data/benchmark_results/full.parquet
---"""
    new_configs = front_matter_configs[:-3] + """- config_name: track_a_empirical_states
  data_files:
  - split: full
    path: data/track_a_empirical_states/full.parquet
- config_name: track_a_empirical_prelabels
  data_files:
  - split: full
    path: data/track_a_empirical_prelabels/full.parquet
- config_name: track_a_empirical_predictions
  data_files:
  - split: full
    path: data/track_a_empirical_predictions/full.parquet
- config_name: track_a_empirical_results
  data_files:
  - split: full
    path: data/track_a_empirical_results/full.parquet
---"""
    card = replace_once(card, front_matter_configs, new_configs)
    card = replace_once(card,
        "| Empirical Track A V2 | Pending completion and verification of its results | No data in this revision |",
        "| Empirical Track A V2 | 747 recorded public decision states across Code, Database, Formal v2 | `full`; Terra prelabels pending human review |")
    card = replace_once(card,
        "The legacy Track A is a simulated historical track and should not be described\n"
        "as empirical Formal v2 routing data.",
        "The legacy synthetic Track A is a separate simulated historical track and\n"
        "must not be used as empirical routing evidence. Empirical Track A V1\n"
        "remains unreleased; the recorded-state cohort below is V2.")
    intro = """## Empirical Track A V2: public routing states

This revision adds **747** real recorded router-visible states from the same
frozen packet and executor environments as Track B: Code **250/20 packets**,
Database **247/12**, and Formal Proof v2 **250/50**. Structured Data's 250
recorded states are not released here. Code and Database state hashes are
byte-identical to their frozen V2 cohorts; Formal v2 uses the new coordination
contract. Each state lists public input, candidate actions, phase and budget;
no Track B outcome or evaluator material is a router input. Do not combine
legacy synthetic Track A splits with these empirical states.

The `track_a_empirical_prelabels` config stores **proposed** valid-action sets
from `openai/gpt-6.1-terra`. They are **LLM prelabels, not human gold**;
human review is pending. At inference, load only `track_a_empirical_states`.
Keep prelabels, predictions and outcome tables strictly evaluator-only.
Accuracy is the fraction of matched states where the selected action belongs
to Terra's `valid_actions`; it measures action validity under these proposed
labels, not the probability of solving a task.

| Config (`full` split) | Rows | Purpose |
|---|---:|---|
| `track_a_empirical_states` | 747 | Recorded public router input only |
| `track_a_empirical_prelabels` | 747 | Proposed Terra valid-action sets, human review pending |
| `track_a_empirical_predictions` | 3,488 | Selected action and label match; no raw provider outputs |
| `track_a_empirical_results` | 14 | Method/domain accuracy and paired Track B endpoint, where available |

### Track A decision accuracy and Track B task outcomes by domain

These denominators count decision states for A and complete tasks for B.
Blank Track B cells mean the method was not evaluated on the matching Track B
cohort; `Luna` is included for A only. Fixed workflow and single agent have
Track B results in the separate benchmark table below, but no matched Track A
decision run here.

{{TRACK_A_DOMAIN_TABLES}}

### Relationship between Track A and Track B within each domain

Across the **same three paired routers** (JEV, DREX, PPLX) for each domain,
Pearson and Spearman compare per-router Track A validity with the domain's
Track B primary task pass rate. Formal has an additional five-router analysis
including SOL and GPT-OSS-20B. No result pools different domains together.

| Domain | Paired routers | Pearson r | Spearman rho |
|---|---:|---:|---:|
| Database | 3 | +0.904 | +0.866 |
| Code | 3 | +0.997 | +1.000 |
| Formal Proof v2 | 3 | -0.961 | -1.000 |
| Formal Proof v2 (including SOL/GPT-OSS-20B) | 5 | +0.540 | +0.300 |

With only three or five router-level points these coefficients are unstable,
descriptive, and not a statistical claim. Formal even changes sign when two
routers are added. The earlier Formal three-router coefficient -0.866 used
the *independent proof audit* endpoint; this table consistently uses the
published Formal *workflow* primary endpoint (-0.961 for three routers).
A single-state validity judgment cannot account for the
sequence of actions, executor proof quality, recovery, and stopping required
for Track B success. Different numbers of states per packet can also change
how Track A weights tasks. Compare only matched routers within a domain and
do not interpret Track A validity as a direct proxy for task success.

"""
    methods = ("jev", "drex", "pplx", "luna", "sol", "gpt_oss_20b")
    domain_tables = []
    for domain, label in (("code_debugging", "Code debugging"),
                          ("database_migration_integrity", "Database migration and integrity"),
                          ("formal_proof", "Formal Proof v2")):
        domain_tables.extend([f"#### {label}", "",
                              "| Router | Track A valid / states | Track B passed / tasks |",
                              "|---|---:|---:|"])
        for method in methods:
            match = data[(data.domain == domain) & (data.method == method)]
            if match.empty:
                continue
            r = match.iloc[0]
            track_b = (f"{int(r.track_b_primary_pass)}/{int(r.track_b_tasks)}"
                       if r.paired_track_b else "")
            display = "GPT-OSS-20B" if method == "gpt_oss_20b" else method.upper()
            domain_tables.append(f"| {display} | "
                                 f"{int(r.terra_valid_action_matches)}/{int(r.states)} "
                                 f"({r.track_a_accuracy:.1%}) | {track_b} |")
        domain_tables.append("")
    intro = intro.replace("{{TRACK_A_DOMAIN_TABLES}}", "\n".join(domain_tables).rstrip())
    if "{{" in intro:
        raise ValueError("Track A card has an unresolved placeholder")
    card = replace_once(card, "## Track B task environments", intro + "\n## Track B task environments")
    card = replace_once(card,
        "Empirical Track A V2 will be considered after its results table is complete and\nverified. Track C and further Track B domains remain future work.",
        "Empirical Track A V2 is now published for Code, Database and Formal v2.\n"
        "Structured Data Track A, human review and Track C remain future work.")
    card = replace_once(card,
        '# Historical LLM-simulated Track A\ntrack_a = load_dataset("TrangBui/RoleRouteBench", "router_state")',
        '# Historical LLM-simulated Track A (kept for compatibility)\n'
        'track_a = load_dataset("TrangBui/RoleRouteBench", "router_state")\n\n'
        '# Empirical Track A V2: router-visible input\n'
        'live_states = load_dataset("TrangBui/RoleRouteBench", "track_a_empirical_states", split="full")\n'
        '# Offline evaluator only: proposed Terra prelabels, no human gold yet\n'
        'live_prelabels = load_dataset("TrangBui/RoleRouteBench", "track_a_empirical_prelabels", split="full")')
    (output / "README.md").write_text(card, encoding="utf-8", newline="\n")
    return {"pearson_spearman": corr, "formal_expanded": formal5}


def metadata_and_manifest(output: Path) -> None:
    (output / "VERSION").write_text(VERSION + "\n", encoding="utf-8", newline="\n")
    info = json.loads((output / "metadata.json").read_text(encoding="utf-8"))
    info["version"] = VERSION
    info["tracks"]["A"]["empirical_v2"] = "published_three_domains; terra_prelabels_pending_human_review"
    info["tracks"]["A"]["released_states"] = dict(DOMAINS)
    put(output / "metadata.json", info)
    citations = (output / "CITATION.cff").read_text(encoding="utf-8")
    citations = replace_once(citations, "version: 4.2.0-rc.1", "version: 4.3.0-rc.1")
    citations = replace_once(citations,
        "RoleRouteBench 4.2.0-rc.1 provides 122 live reference "
        "trajectories in four domains, including 50 Formal Proof v2 coordination "
        "packets, with compact routing traces and per-domain outcomes.",
        "RoleRouteBench 4.3.0-rc.1 releases 747 recorded empirical Track A "
        "routing states from Code, Database and Formal Proof v2 with proposed "
        "Terra labels, alongside 122 Track B reference trajectories. The older "
        "LLM-simulated Track A remains available as a separate legacy track.")
    (output / "CITATION.cff").write_text(citations, encoding="utf-8", newline="\n")
    (output / "RELEASE_NOTES.md").write_text(
        "# RoleRouteBench 4.3.0-rc.1 release notes\n\n"
        "Publish empirical Track A V2 on 250 Code, 247 Database and 250 Formal Proof v2 "
        "recorded router-visible states. Keep legacy synthetic Track A and all four Track B "
        "cohorts unchanged. Proposed Terra labels await human review; results measure valid "
        "action agreement, not end-to-end success. Include per-domain comparisons against "
        "matched Track B methods without pooling domains. Structured Data empirical Track A "
        "remains unpublished. Delete six superseded beta-era document/report paths from "
        "current Hub main; historical revisions retain them.\n",
        encoding="utf-8", newline="\n",
    )
    changelog = (output / "CHANGELOG.md").read_text(encoding="utf-8")
    changelog = replace_once(changelog, "# Changelog\n\n", "# Changelog\n\n"
        "## 4.3.0-rc.1 (2026-12-01)\n\n"
        "- Publish the three-domain empirical Track A V2 cohort and Terra prelabels.\n"
        "- Add per-domain Track A vs. B results and cautious correlations.\n"
        "- Preserve legacy synthetic Track A and existing Track B data.\n"
        "- Remove six stale beta-era reports and docs from current main.\n\n")
    (output / "CHANGELOG.md").write_text(changelog, encoding="utf-8", newline="\n")
    (output / "PUBLICATION_CHECKLIST.md").write_text(
        "# Publication checks\n\n"
        "- [x] Three empirical Track A domains with 747 public states and proposed Terra prelabels.\n"
        "- [x] All published Track B and legacy synthetic Track A data identical to previous revision.\n"
        "- [x] Label and outcome configurations are distinct from router input.\n"
        "- [x] Per-domain comparisons exclude unpaired methods and do not pool domains.\n"
        "- [ ] Human review of Terra valid-action prelabels.\n"
        "- [ ] Formal v2 runtime publication and outstanding source-license checks.\n",
        encoding="utf-8", newline="\n",
    )
    put(output / "track_a_empirical_split_manifest.json", {
        "version": VERSION, "split": "full", "holdout": False,
        "released_domains": DOMAINS, "states": 747,
        "human_review": "pending", "label_origin": "proposed LLM prelabels",
        "structured_data_empirical": "not released", "legacy_synthetic_track_a": "unchanged",
    })
    files = sorted(p for p in output.rglob("*") if p.is_file()
                   and p.name not in {"release_manifest.json", "checksums.sha256"})
    rows = [{"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
             "sha256": hash_file(p)} for p in files]
    manifest = json.loads((output / "release_manifest.json").read_text(encoding="utf-8"))
    manifest.update({"release": VERSION, "base_release": "4.2.0-rc.1",
                     "empirical_track_a_states": 747,
                     "empirical_track_a_domains": DOMAINS,
                     "empirical_track_a_label_review": "pending",
                     "files": rows})
    put(output / "release_manifest.json", manifest)
    (output / "checksums.sha256").write_text(
        "".join(f"{r['sha256']}  {r['path']}\n" for r in rows),
        encoding="utf-8", newline="\n",
    )


def build(output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    validation = json.loads((COHORT / "validation_report.json").read_text(encoding="utf-8"))
    if not validation["valid"] or validation["counts"]["selected_track_a_states"] != 997:
        raise ValueError("Source Track A cohort failed its frozen validation")
    preservation = json.loads((COHORT / "preservation_report.json").read_text(encoding="utf-8"))
    if not preservation["public_state_hashes_identical"]:
        raise ValueError("Code/Database states drifted from their previous freeze")
    shutil.copytree(BASE, output)
    states, results = build_tables(output)
    correlations = documentation(output, states, results)
    metadata_and_manifest(output)
    for config in ("router_state", "router_structured", "router_raw_development",
                   "track_a_labels", "agent_catalog", "provenance", "human_review",
                   "track_b_tasks", "track_b_agents", "track_b_trajectories",
                   "track_b_results", "track_b_runs", "track_b_provenance",
                   "benchmark_results"):
        before = BASE / "data" / config
        after = output / "data" / config
        if [(p.relative_to(before).as_posix(), hash_file(p)) for p in before.rglob("*") if p.is_file()] != [
            (p.relative_to(after).as_posix(), hash_file(p)) for p in after.rglob("*") if p.is_file()]:
            raise ValueError(f"Existing synthetic A or Track B config modified: {config}")
    for src in (BASE / "track_b_packets").rglob("*"):
        if src.is_file() and hash_file(src) != hash_file(output / src.relative_to(BASE)):
            raise ValueError(f"Track B packet changed: {src}")
    manifest = json.loads((output / "release_manifest.json").read_text(encoding="utf-8"))
    for item in manifest["files"]:
        p = output / item["path"]
        if not p.is_file() or hash_file(p) != item["sha256"]:
            raise ValueError(f"Bad release checksum: {item['path']}")
    print(json.dumps({"output": str(output), "version": VERSION,
                      "states": len(states), "results": results,
                      "correlations": correlations,
                      "track_a_synthetic_unchanged": True, "track_b_unchanged": True},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    build(parser.parse_args().output.resolve())
