# Formal Proof v2: frozen source for the published 50-packet cohort

The current [Hugging Face dataset card](https://huggingface.co/datasets/TrangBui/RoleRouteBench)
identifies this Formal Proof v2 source archive as `formal_v2_v4_20261129` with
SHA-256 `1032be4538ebdb52a0a734b24ed5e12c3c6bcb21ea032f2cb6bb944bc10f030c`.
The archive has 581 entries, including 100 private evaluator files. **The
archive itself and its private files must not be published.** This directory
extracts its 93 project source/config/document/test files, without the two
internal analysis reports, into `project/`. Of these, 27 were absent or
different in the working tree at GitHub commit
`764271f891513b16113b95856c95c1d79c9c3858`. All 93 archived files are
included so platform-specific Git line-ending conversions cannot alter the
archived source. `source_manifest.json` records SHA-256 for each file.

The released packet manifests identify adapter
`formal_proof.lean4.coordination.v2`, contract `formal.coordination.v2`,
50 packets, nine roles and a 16-call budget. The frozen configs identify
Lean 4.8.0-rc1 and Mathlib revision
`db651742f2c631e5b8525e9aabcf3d61ed094a4a`.

## Source layout

- `project/routing_benchmark/v4/execution/adapters/formal_coordination_v2.py`
  and `project/routing_benchmark/v4/execution/formal_coordination_actor.py`
  are the new coordinator and actor missing from the earlier root runtime.
- `project/config/shared_environment/formal_v2_candidate_v4_*_full50.yaml`
  provides the five router/workflow configurations from the Nov 29 archive; the role cards are
  `project/config/shared_environment/formal_v2_roles.json`.
- `supplement/config/shared_environment/formal_v2_candidate_v4_gpt_oss_20b_full50.yaml`
  is the sixth router config, from the Dec 1 full run. Its YAML values match
  that run's `resolved_config.json` except for generated packet selection;
  it is explicitly outside the Nov 29 archive.
- `project/docs/` holds the frozen design and implementation plan;
  `project/tests/test_formal_v2_coordination.py` provides the contract checks.
- Other `project/` paths are archived shared source dependencies.

To assemble and verify the exact **archived project files** in a separate
checkout (PowerShell):

```powershell
git clone https://github.com/BuiThiThanhTrang/RoleRouteBench.git formal-v2-source
cd formal-v2-source
git checkout 764271f891513b16113b95856c95c1d79c9c3858
Copy-Item -Path ..\RoleRouteBench\releases\formal_v2_20261129\project\* -Destination . -Recurse -Force
Copy-Item -Path ..\RoleRouteBench\releases\formal_v2_20261129\supplement\* -Destination . -Recurse -Force
python -c "import hashlib,json,pathlib; m=json.loads(pathlib.Path('../RoleRouteBench/releases/formal_v2_20261129/source_manifest.json').read_text())['source_files']; bad=[p for p,h in m.items() if not pathlib.Path(p).is_file() or hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()!=h]; print(len(m),'frozen files;',len(bad),'mismatches'); assert not bad"
```

If the source repository is cloned elsewhere, replace the relative paths to
this release directory in the copy and verification commands. Alternatively run
`python scripts/verify_formal_v2_github_snapshot.py` from the main checkout to
reconstruct the pinned base in a temporary directory, verify all 93 source
hashes and run an offline registration and role smoke check. This verifies the archived
source files; it does not claim that dependencies outside this freeze or
external model services are byte-identical to the original run.

## Packets and evaluation boundary

The 50 public packet trees, including their source notices and SHA-256 fields,
are available at
[Hugging Face](https://huggingface.co/datasets/TrangBui/RoleRouteBench/tree/main/track_b_packets/formal_proof).
The public packet manifests omit private reference proofs and the trusted
evaluator environment. The full independent reference audit and exact outcome
reproduction require the internal trusted resources and pinned Lean/Mathlib
toolchain; public files alone are insufficient. Router-visible public inputs
and evaluator-only data must remain separated.

The frozen archive is the source of `project/`, and
`scripts/prepare_formal_v2_github_snapshot.py` checks its SHA-256 and the exact
project-file count if the original research workspace is available.
