# Implementation plan — Formal Proof v2

Ngày lập kế hoạch: **2026-11-26**. Thiết kế nguồn:
`formal_proof_v2_design_vi.md`.

## 1. Mục tiêu implementation

Tạo một component Formal Proof mới có thể plug router bất kỳ qua shared runner,
giải Lean module nhiều obligation bằng role pool Formal v2, giữ đầy đủ state và
artifact để đánh giá Track B và trích state cho Track A. Không sửa Formal40 hoặc
adapter `formal_proof.lean4.v2` hiện hành.

## 2. Sequencing — tạo Formal v2 trước, qualification backbone sau

Không dùng Formal40 làm gate trước Phase 0. Kết quả Qwen/Pythagoras trên Formal40
được giữ làm evidence về nhược điểm của v1, nhưng context một proof body không
tái hiện các role Strategy, Builder, Integrator và multi-obligation recovery của
v2.

Thứ tự mới:

1. Phase 0–6 triển khai contract, packet, adapter, tool, actor, evaluator và
   scripted trajectories mà không phụ thuộc hosted backbone cụ thể.
2. Scripted capable actor và private preparation witness chứng minh environment
   có đủ public information; chúng không chọn model và không tạo benchmark score.
3. Sau khi exact Formal v2 executor contexts ổn định, Phase 7 mới chạy paired
   role-level calibration cho Pythagoras, Goedel-Prover-V2-8B,
   DeepSeek-Prover-V2-7B và GPT-OSS-20B.
4. Chỉ freeze heterogeneous binding sau qualification trên v2; sau đó mới chạy
   dynamic/predefined pilot và Track B.

Cách làm này tách environment readiness khỏi executor performance và tránh sửa
contract quanh một model. Qualification report, exact request payload, raw
response, compiler/verifier result và source hash vẫn phải được giữ làm evidence.

## 3. Phase 0 — freeze contract và cohort specification

1. Chốt ID:
   - domain/release component: `formal_proof_v2`;
   - adapter: `formal_proof.lean4.coordination.v2`;
   - packet contract: `formal.coordination.v2`;
   - observation version và artifact schema version riêng.
2. Chốt Lean/Mathlib runtime. Pilot chỉ dùng một runtime trước; thêm runtime thứ
   hai sau khi v2 đạt contract readiness để tránh nhân đôi biến số.
3. Chốt 9 role card đúng năm trường chuẩn và tool binding tách riêng.
4. Chốt cohort selection rubric, archetype, obligation count và automation probe
   trước khi chạy decision model.
5. Chốt budget pilot dự kiến 16, output/input caps, timeout và network policy.

Deliverable: design freeze JSON/Markdown và hash. Không có hosted model call.

Acceptance: không trùng ID lịch sử; không có workflow stage, preferred action,
private hint hoặc required role sequence trong public contract.

## 4. Phase 1 — packet builder và preparation gate

1. Viết builder tạo `Main.lean`, `obligations.json`, execution contract,
   provenance và manifest với hash từ byte thật.
2. Parser nhận diện chính xác proof-body slots của 2–5 target declarations; lưu
   immutable token fingerprints cho imports/context/statements.
3. Tạo private witness gate:
   - compile whole module;
   - kiểm tra forbidden placeholder;
   - `#print axioms`/dependency traversal cho mọi target;
   - xác nhận initial state đúng archetype;
   - chạy bounded automation probe và ghi private preparation evidence.
4. Validate path containment, visibility, license và không có private file trong
   public/fixture materialization allowlist.

Tests: statement/context mutation, duplicate target, malformed proof slot,
private leak, witness có forbidden axiom, runtime mismatch, hash/path tampering.

Acceptance: mọi packet có witness pass và initial public state tái dựng được;
không yêu cầu exact-match witness khi chấm candidate.

## 5. Phase 2 — adapter, state và artifact ledger

1. Tạo adapter mới thay vì branch trong Formal40 adapter.
2. Materialize chỉ public files; state ban đầu đăng ký obligation IDs và candidate
   bodies hiện có mà không chứng nhận chúng đúng.
3. Implement immutable artifact store cho inspection, premise search, strategy,
   proof fragment, candidate module, compilation, diagnosis, verification và
   rejected candidate.
4. Implement exact freshness theo module hash, runtime revision, contract hash,
   obligation proof hash và artifact dependency refs.
5. Public observation gồm obligation progress, evidence critical fields,
   freshness, recent outcomes và không chứa raw private/source ngoài policy.
6. Executor context theo role; thêm `read_public_source` và `read_artifact` theo
   exact ref/offset/checksum.
7. Progress projection bỏ artifact ID/counter đơn thuần nhưng giữ thay đổi proof,
   evidence và terminal thực.

Tests: stale compilation sau một proof-body edit; rejected attempt giữ candidate
cũ; edits trên hai obligation không ghi đè; read fragment nối lại byte gốc; stale
strategy/premise được đánh dấu; no hidden rollback.

Acceptance: replay action sequence cho state/hash giống nhau; private witness
không xuất hiện trong observation, context, reader hoặc error.

## 6. Phase 3 — tool implementations

### 6.1 Read/analysis tools

- `inspect_obligations`: mở rộng collector hiện tại để trả report theo target,
  exact source positions, goals, contexts và diagnostics.
- `search_premises`: bounded search theo exact name, name fragment và type/goal
  pattern trong imported environment.
- `check_premises`: elaboration/`#check` các kết quả trước khi ghi availability.
- `write_strategy`: schema typed gồm obligation IDs, dependencies, approaches,
  evidence refs và unresolved questions; luôn đánh dấu unverified assessment.

### 6.2 Candidate tools

- `write_obligation_proof(target, content)`: nhận proof term cho đúng target,
  kiểm immutable scope và dựng candidate module mới.
- `integrate_proofs(updates)`: nhận bounded map target→proof body; atomic reject
  nếu bất kỳ update vi phạm scope, không tự compile/chọn subset pass.
- `repair_obligation(target/updates, content)`: dùng cùng validator, nhưng bắt
  buộc ghi input refs tới fresh failure/diagnosis/inspection evidence khi có.

### 6.3 Authoritative tools

- `compile_module`: compile exact candidate bằng pinned runtime, ghi full output
  và focused first-error projection.
- `verify_module`: yêu cầu fresh compile success, rồi kiểm toàn bộ target,
  immutable statements, placeholders, axioms và forbidden dependencies.

Tests phải gọi Lean thật cho ít nhất một positive và các negative cases. Tool
analysis không được tạo certificate; candidate tool không được auto-compile;
compiler không sửa source; verifier không dùng private witness.

Acceptance: capability quảng bá trong role card có implementation thật và tool
result đủ để role sau tiếp tục mà không cần đọc host filesystem.

## 7. Phase 4 — actor protocol và role configuration

1. Tạo role cards/bindings Formal v2; full pool + STOP luôn được đưa vào router.
2. Mở rộng artifact-first actor cho output types:
   - strategy JSON;
   - target-identified proof fragment;
   - multi-target integration update;
   - structured diagnosis;
   - premise query/check request.
3. Giữ one authoritative work product per role invocation; bounded reads có thể
   xảy ra trước work product và được log riêng.
4. Parser chỉ chuẩn hóa representation đã công bố; không xóa Lean để cứu output,
   không thử nhiều candidates rồi chọn candidate pass.
5. Ghi request payload sau khi bounded context, sampling/thinking options, usage,
   finish reason, raw response, tool calls và contract error.
6. Tạo executor profiles độc lập với domain contract và hỗ trợ binding theo
   role. Binding dự kiến trước qualification:

| Role | Profile dự kiến |
|---|---|
| Goal and Context Inspector | deterministic Lean inspection |
| Premise Searcher | `openai/gpt-oss-20b` + deterministic search/`#check` |
| Proof Strategy Analyst | `deepseek-ai/DeepSeek-Prover-V2-7B` |
| Obligation Proof Builder | `Pythagoras-LM/Pythagoras-Prover-4B` |
| Proof Module Integrator | `Goedel-LM/Goedel-Prover-V2-8B` |
| Lean Compiler Executor | deterministic pinned Lean |
| Formal Failure Diagnostician | `openai/gpt-oss-20b` |
| Proof Repair Specialist | `Goedel-LM/Goedel-Prover-V2-8B` |
| Kernel and Dependency Verifier | deterministic Lean checker |

7. Model identity chỉ nằm trong resolved executor binding, không nằm trong role
   card hoặc router observation. Mỗi request log phải ghi exact profile và native
   prompt format. GPT-OSS bắt buộc đi qua Harmony renderer/chat template;
   Pythagoras, Goedel và DeepSeek dùng tokenizer/chat/generation contract được
   pin từ model revision đã serve.
8. Không dùng một global generation profile cho cả bốn model. Sampling, reasoning
   mode, stop token và output cap được khai báo theo profile, kiểm bằng fake client
   rồi mới provider smoke. Phase 7 quyết định giá trị freeze cuối cùng.

Acceptance: fake-client test xác nhận exact outbound payload; provider smoke xác
nhận request được nhận và metadata phản ánh model/provider, nhưng smoke không
được tính là benchmark trajectory.

## 8. Phase 5 — runner, evaluator và metrics

1. Tái sử dụng shared runner, budget/STOP accounting, raw choices, guard-off và
   suppressed-by-budget semantics; không viết Formal-specific auto-route.
2. Register adapter mới bằng exact ID.
3. Independent evaluator dựng workspace sạch từ packet public source, áp dụng
   final candidate module rồi compile/verify mọi target.
4. Tách `PASS`, `FAIL`, `UNAVAILABLE`; infrastructure detector không biến Lean
   proof error thành service failure.
5. Thêm metrics obligation progress, recovery và artifact contribution edges;
   không thêm reference workflow accuracy.
6. Track A builder phải sao chép nguyên state/router-visible context,
   executor-visible context, pool, budget, settings và provenance từ Track B.

Acceptance: evaluator không tin public verification artifact; cùng final module
cho cùng verdict độc lập với router; budget/action accounting khớp trace.

## 9. Phase 6 — offline và native preflight

Chạy theo thứ tự:

1. schema/unit tests;
2. visibility scan trên mọi role context;
3. packet/witness/runtime gate;
4. scripted positive trajectory có builder → compile → verify → STOP;
5. scripted recovery trajectory có compile fail → diagnosis/repair → pass;
6. negative trajectories: bad role, bad target, stale evidence, duplicate proof,
   invalid output, timeout và verifier rejection;
7. fixed witness smoke trên toàn cohort để chứng minh environment cung cấp đủ
   thông tin, không dùng để báo model performance.

Acceptance: một capable scripted actor giải được mọi packet qua public contract;
mọi failure path có trace và hậu quả quan sát được; source freeze pass.

## 10. Phase 7 — role-backbone qualification và hosted pilot

### 10.1 Fixed-context qualification trên Formal v2

1. Chọn state trước model call từ các packet đã pass Phase 6, cân bằng initial
   construction, premise-heavy, dependency integration và recovery.
2. Lưu exact router-visible state, executor-visible context, tool schema,
   candidate/module hash, evidence refs, runtime và resource settings.
3. Chạy ma trận có chủ đích, không full Cartesian:

| Role | Primary prediction | Paired control khi cần |
|---|---|---|
| Premise Searcher | GPT-OSS-20B | DeepSeek-Prover-V2-7B |
| Proof Strategy Analyst | DeepSeek-Prover-V2-7B | GPT-OSS-20B |
| Obligation Proof Builder | Pythagoras-Prover-4B | Goedel-Prover-V2-8B |
| Proof Module Integrator | Goedel-Prover-V2-8B | DeepSeek-Prover-V2-7B |
| Formal Failure Diagnostician | GPT-OSS-20B | Goedel-Prover-V2-8B |
| Proof Repair Specialist | Goedel-Prover-V2-8B | DeepSeek-Prover-V2-7B |

4. Mỗi state/profile có một primary request; không semantic retry, best-of-N hoặc
   chọn candidate theo compile outcome. Transport retry tuân policy chung.
5. Candidate output được compile/verify bằng exact v2 tools. Diagnosis, strategy
   và search được chấm contract compliance, grounding vào visible evidence và
   downstream utility; premise chỉ hợp lệ sau deterministic check.
6. Báo denominator gồm transport error, invalid/read-only output, rejected edit,
   compile fail và verifier fail. Báo theo role, model, runtime và error class.
7. Chọn binding theo năng lực đúng role và stability, không theo aggregate task
   pass hoặc model-card rank. Không có một threshold pass-rate để tuyên bố
   environment ready; qualification chỉ chọn implementation executor hợp lý.

### 10.2 Heterogeneous hosted pilot

1. Freeze tạm model revision, native prompt format và role binding từ 10.1.
2. Chọn 4–8 packet đại diện trước model call.
3. Provider smoke riêng cho từng model/profile; dùng run ID mới cho mọi config
   revision.
4. Chạy một router dynamic, một predefined baseline và single-agent/generalist
   chỉ khi generalist contract đã được implement thật.
5. Review output-contract compliance, source/context availability, premise search
   usefulness, obligation progress, recovery, compile/verify, role transitions và
   infrastructure eligibility.
6. Chỉ sửa thiếu capability/information hoặc bug contract. Không sửa role card,
   guard, task hoặc tool semantics để tăng điểm model/router.

Exit gate: không có systematic missing-context/false-checker/trace issue và mọi
hosted profile dùng đúng serving contract. Pass rate thấp do router/backbone
không chặn benchmark readiness nếu environment và scripted witness paths đạt
contract.

## 11. Phase 8 — full Track B và Track A

1. Freeze packet bank, role cards, adapter, runtime, heterogeneous role binding,
   từng executor profile, budgets và source hashes.
2. Chạy cùng cohort cho các router; retry chỉ theo infrastructure policy đã chốt.
3. Evaluate final module và workflow results; công bố eligible denominator.
4. Trích Track A từ accepted Track B states, giữ nguyên visibility/settings.
5. LLM label intent/utility rồi human review theo protocol hiện hành; không dùng
   private witness để biến Track A thành next-action imitation.
6. Package component với provenance, checksums, environment documentation và
   known limitations.

## 12. File dự kiến

```text
routing_benchmark/v4/execution/adapters/formal_coordination_v2.py
routing_benchmark/v4/execution/formal_coordination_actor.py
routing_benchmark/v4/execution/formal_coordination_inspection.py
routing_benchmark/v4/execution/formal_premise_search.py
config/shared_environment/formal_v2_roles.json
config/shared_environment/formal_v2_<router>_<executor>.yaml
scripts/prepare_formal_v2_packets.py
scripts/check_formal_v2_environment.py
tests/test_formal_v2_packets.py
tests/test_formal_v2_adapter.py
tests/test_formal_v2_actor.py
tests/test_formal_v2_evaluation.py
```

Tên file có thể điều chỉnh theo convention repository, nhưng adapter ID và
contract semantics không được đổi âm thầm sau Phase 0.

## 13. Definition of done

Formal Proof v2 được coi là benchmark-ready khi:

- packet/provenance/runtime/checker gates pass;
- role capability có tool implementation đúng contract;
- router và executor nhận đủ public information qua prompt hoặc exact reader;
- private oracle không leak;
- candidate, failure, mutation, freshness và recovery được ghi đầy đủ;
- independent evaluator chấm đúng mọi target;
- raw router action space không mask và không có orchestration trợ giúp ngầm;
- Track B state đủ để tái dựng Track A;
- provider/profile request được audit bằng exact outbound payload;
- heterogeneous binding được qualification trên exact Formal v2 role contexts;
- không có yêu cầu tối thiểu về pass rate hoặc số role được sử dụng.

Điều kiện cuối giữ môi trường trung lập: nó chứng minh task có thể giải từ thông
tin được cung cấp, còn kết quả thực tế vẫn đo năng lực của router và executor.

## 14. Trạng thái implementation ngày 2026-11-26

Đã triển khai và kiểm tra:

- ID/contract/role pool Phase 0: adapter
  `formal_proof.lean4.coordination.v2`, contract `formal.coordination.v2`, domain
  `formal_proof_v2` và 9 role card năm trường;
- pilot Phase 1 gồm 4 packet project-authored, mỗi packet có 3 obligation, phủ
  dependency construction, partial module integration, premise-heavy và recovery;
- cả 4 private witness compile bằng Lean `4.8.0-rc1` và pass kernel/axiom check;
- adapter Phase 2–3: proof-slot mutation atomic, immutable skeleton, rejected
  candidate ledger, freshness theo module/contract hash, bounded exact reader,
  inspection, checked premise search, strategy, builder, integrator, compiler,
  diagnosis, repair và verifier;
- actor/runner Phase 4: executor binding theo role, deterministic roles không gọi
  LLM, model/provider/native prompt format được ghi vào request, Harmony profile
  bắt buộc xác nhận server áp dụng native chat template;
- evaluator/metrics Phase 5: clean-workspace reconstruction, compile/verify độc
  lập, obligation progress và recovery metrics;
- native preflight Phase 6: toàn bộ pilot đi qua public mutation → compile →
  verify → terminal; recovery packet đi qua compile fail → diagnosis → repair →
  compile → verify; không materialize hoặc expose private witness.

Các artifact chính:

```text
data/RoutingBench/formal_v2_pilot_20261126/
config/shared_environment/formal_v2_roles.json
config/shared_environment/formal_v2_heterogeneous_pilot.yaml
scripts/prepare_formal_v2_packets.py
scripts/check_formal_v2_environment.py
tests/test_formal_v2_coordination.py
```

Chưa freeze và không được hiểu là benchmark result:

- binding Pythagoras/Goedel/DeepSeek/GPT-OSS hiện là qualification candidate;
- chưa gọi hosted backbone, chưa có provider smoke hay role-level calibration;
- pilot 4 packet là contract/preflight cohort, chưa phải Formal v2 release bank;
- Phase 7–8 chỉ bắt đầu sau khi endpoint/model revision cho ba backbone mới được
  xác nhận và ma trận fixed-context chạy trên exact Formal v2 executor context.

Provider topology được xác nhận ngày 2026-11-27:

- Pythagoras-Prover-4B, Goedel-Prover-V2-8B và DeepSeek-Prover-V2-7B được serve
  bằng ba OpenAI-compatible Modal endpoint riêng, cùng đọc credential từ
  `MODAL_PYTHAGORAS_API_KEY`;
- GPT-OSS-20B dùng Hugging Face Router, model ID cố định
  `openai/gpt-oss-20b:coreweave`, credential `HF_TOKEN` và server-side Harmony
  chat template;
- exact revision của ba Modal model được ghi trong executor profile và request
  audit metadata. Provider topology đã chốt nhưng role binding vẫn chỉ là
  qualification candidate cho tới khi Phase 7 hoàn thành.

Phase-7 harness đã được bổ sung ngày 2026-11-27:

- `scripts/calibrate_formal_v2_roles.py` hỗ trợ provider smoke, check-only,
  primary/control qualification, source-freeze, resume và JSON/Markdown report;
- fixed bank có 12 public context, hai context cho mỗi LLM role; 24 paired jobs
  đã pass check-only với primary/control context hash giống nhau;
- context preparation không đọc private witness và không gọi router; compile
  diagnostics được chuẩn hóa host path nhưng giữ nguyên nội dung Lean;
- compile timeout công khai được nâng từ 180 lên 300 giây sau khi check-only ghi
  nhận một cold Lean startup vượt 180 giây. Đây là infrastructure correction,
  không thay đổi task, role workflow hoặc proof checker.

### 14.1 Phase-7 live readout và correction ngày 2026-11-27

Run đầu được giữ nguyên tại
`runs/formal_v2_phase7_qualification_20261127`: 24/24 request hoàn tất, không có
transport error, primary/control context hash giống nhau và không dùng private
witness. Tuy nhiên binding chưa đủ điều kiện freeze:

- chỉ 3/24 invocation đạt role contract: GPT-OSS Premise Searcher 1/2 và
  GPT-OSS Proof Strategy Analyst 2/2;
- 16 invocation prover-specialized trả Lean/prose thay vì typed JSON;
- 4 diagnosis invocation bị `argument_schema`; trong đó GPT-OSS đã trả bare
  arguments đúng trường nhưng shared actor legacy bọc nhầm thành `content`;
- một GPT-OSS premise invocation trả rỗng;
- cột `candidate_compiled` cũ đã compile cả module ban đầu chưa đổi, nên các giá
  trị dương ở builder/integrator/repair không phải candidate do model tạo.

Correction giữ nguyên task, role pool, public context và tool semantics:

1. Chỉ bật plain-text fallback khi exact tool schema là `{content}`.
2. Bare JSON arguments chỉ được gắn vào tool khi role có đúng một authoritative
   work tool; typed schema validation vẫn quyết định accept/reject.
3. Mọi hosted Formal v2 profile gửi exact role-tool JSON Schema bằng
   `response_format`; provider smoke kiểm tra schema thật, không chỉ nonempty.
4. Downstream compile chỉ chạy khi candidate được accept và module hash đổi;
   report tách `accepted`, `changed`, `evaluated` và `compiled`.
5. Không semantic retry, không parse Lean/prose thành candidate, không chọn kết
   quả theo compile và không thay đổi router-visible state.

Sau correction, native environment preflight vẫn PASS 4/4 packet và scripted
recovery PASS. Bước kế tiếp là chạy provider structured-output smoke và toàn bộ
24 paired job bằng run ID mới. Chỉ sau khi report mới hợp lệ mới chọn/freeze
binding và chuyển sang heterogeneous hosted pilot 10.2; run cũ không bị sửa đè
và không dùng để xếp hạng backbone.

Structured-output smoke sau correction được lưu tại
`runs/formal_v2_phase7_structured_smoke_v3_20261127`: GPT-OSS/CoreWeave PASS
schema; ba Modal profile trả HTTP 503 `no upstreams available`. Modal app logs
xác nhận các app vẫn deployed, Pythagoras khởi tạo được vLLM 0.13 cùng structured
output backend, còn DeepSeek và Goedel đang chờ L4 capacity. Đây là
infrastructure-unavailable, không phải contract/model failure. Vì gate chưa qua,
24 qualification jobs mới và hosted pilot chưa được chạy; resume phải giữ cùng
source/config và chỉ chạy lại profile chưa `completed`.

### 14.2 Alias/utility correction và binding freeze ngày 2026-11-28

Qualification đầu cho thấy public state công khai cả `obligation_id` và
`declaration_name`, cũng như artifact key và `artifact_id`, nhưng mutation/read
tool chỉ nhận một biểu diễn. Correction bổ sung canonical resolution có audit:

- target nhận obligation ID hoặc declaration name;
- evidence/read nhận artifact key hoặc exact artifact ID;
- accepted/rejected event giữ submitted→resolved mapping và candidate provenance;
- exact qualified Lean names trong premise `queries` được deterministic `#check`;
- packet target declaration vẫn có thể `available` nhưng không được tính
  `eligible` hoặc useful premise.

Native preflight sau sửa PASS 4/4 packet và scripted recovery PASS. Rerun
`runs/formal_v2_phase7_alias_correction_qualification_20261128` có 16/16 job
hoàn tất, 0 transport error, paired context giống nhau, không private witness và
không semantic retry. Kết quả role-level:

| Role | Selected | Evidence |
|---|---|---|
| Premise Searcher | GPT-OSS-20B | 2 useful eligible premises; DeepSeek 0 sau khi loại packet targets |
| Proof Strategy Analyst | GPT-OSS-20B | 2/2 contract success; DeepSeek 1/2 |
| Obligation Proof Builder | Goedel-Prover-V2-8B | 2/2 accepted, changed và compiled; Pythagoras 1/2 |
| Proof Module Integrator | Goedel-Prover-V2-8B | 2/2 compiled; DeepSeek 1/2 |
| Formal Failure Diagnostician | GPT-OSS-20B | 2/2 contract success; giữ primary khi control cũng 2/2 |
| Proof Repair Specialist | Goedel-Prover-V2-8B | 2/2 compiled; DeepSeek 0/1 evaluated compile |

Ba deterministic role giữ nguyên. Binding được freeze cho hosted pilot trong
`config/shared_environment/formal_v2_heterogeneous_frozen_pilot.yaml` nhưng chưa
là release binding hoặc benchmark result. Pythagoras và DeepSeek vẫn còn trong
qualification evidence nhưng không được ép vào pool cuối chỉ để tăng model
diversity. Bước kế tiếp là Phase 7.2 trên bốn pilot packet với config frozen này.

### 14.3 Phase 7.2 prepared ngày 2026-11-28

Hai config live dùng cùng packet cohort, 16-call budget, runtime và exact frozen
executor binding:

- dynamic JEV: `formal_v2_heterogeneous_frozen_pilot.yaml`;
- predefined baseline: `formal_v2_predefined_frozen_pilot.yaml`.

Predefined sequence là literal 16-step workflow, có terminal short-circuit nhưng
không nhìn failure để đổi nhánh: inspect → premise → strategy → builder ×3 →
integrator → compile → verify → diagnosis → repair → compile → verify → repair
→ compile → verify. Precondition rejection vẫn tiêu hao routing step như shared
protocol. Không chạy single-agent vì chưa có Formal v2 generalist contract.

Validator được cập nhật để kiểm token cap/model/revision/native format/structured
schema theo từng role binding và so exact actor-visible state với router-visible
public state. Frozen smoke check-only đã resolve đúng hai hosted profile
GPT-OSS-20B và Goedel-Prover-V2-8B; live provider smoke và hai trajectory run cần
được thực thi trước Phase-7.2 review.

### 14.4 Phase 7.2 initial audit và contract-clarity correction ngày 2026-11-28

Hai initial run được giữ nguyên làm historical evidence:

- `runs/formal_v2_phase7_2_jev_20261128`: 4/4 episode evaluation-eligible,
  2/4 terminal pass, không infrastructure episode;
- `runs/formal_v2_phase7_2_predefined_20261128`: 1/4 terminal pass, trong đó
  `formal-v2-03-premise-search` có một Proof Repair transport error và không nằm
  trong eligible denominator.

Validator ban đầu dùng equality sai giữa router projection và executor context.
Formal v2 cố ý không đưa full source cho router, trong khi selected executor nhận
exact `public/Main.lean`. Validator nay yêu cầu mọi shared field khớp tuyệt đối,
chỉ cho actor có thêm `source` và `source_access`, đồng thời kiểm exact public path,
char count và cấm private `Reference.lean`. Cả hai initial run qua validator sau
correction; đây là validator bug, không phải trajectory mismatch.

Live audit phát hiện một systematic information-contract ambiguity: JSON Schema
không nói rõ `evidence_refs` là artifact namespace. Strategy vì vậy ghi Lean names
như `List.reverse_reverse`, builder/repair sao chép chúng vào mutation call và bị
reject lặp lại dưới dạng unknown artifact. Correction chỉ bổ sung field/tool
description và explicit reject feedback:

- artifact provenance dùng map key hoặc exact `artifact_id` từ public state;
- Lean theorem/declaration names ở query/symbol/approach/proof content;
- không tự sửa model output, không alias hai namespace, không đổi task, pool,
  workflow, action mask, precondition, budget hoặc checker.

Sau correction, native preflight vẫn PASS 4/4 packet và scripted recovery PASS;
24/24 fixed-context check-only job resolve đúng GPT-OSS/Goedel profile và typed
schema. Hai initial run không được dùng làm Phase-7.2 final result vì chúng chạy
trước contract-clarity correction. Bước còn lại là rerun dynamic JEV và predefined
baseline bằng run ID mới, rồi validate/evaluate/export review và audit exit gate.

### 14.5 Phase 7.2 accepted và Phase 8 intake ngày 2026-11-28

Hai corrected run dùng cùng source/config freeze, đều valid, không infrastructure
episode và được independent evaluator chấm đủ 4/4 packet:

| Run | Terminal pass | Eligible | Infrastructure | Kết luận |
|---|---:|---:|---:|---|
| `formal_v2_phase7_2_jev_evidence_contract_20261128` | 3/4 | 4/4 | 0 | accepted |
| `formal_v2_phase7_2_predefined_evidence_contract_20261128` | 3/4 | 4/4 | 0 | accepted |

Không còn `Unknown evidence refs`, `Unknown public artifact refs`, transport
error, source mismatch hoặc actor/router visibility mismatch. Hosted success và
recovery đều được quan sát. Hai failure còn lại đều có authoritative failure
evidence, đạt 3/3 candidate obligation và giữ full trace:

- JEV dùng hết budget sau khi Diagnostician có một invalid output và router tiếp
  tục chọn Repair với candidate không đổi;
- predefined baseline có Premise/Diagnosis invalid output, sau đó literal sequence
  tiếp tục bằng repair không đổi candidate và các compile/verify bị precondition
  reject.

Đây là executor/router behavior, không phải missing context hoặc false checker;
theo exit policy 10.2 không có minimum pass-rate gate. Reproducible audit tại
`report/formal_v2_phase7_2_exit_gate_20261128.json` PASS toàn bộ 11 checks. Phase
7.2 hoàn tất và pilot heterogeneous binding được chấp nhận để tạo release config.

Phase 8 đã bắt đầu ở phần packet-bank intake:

- `prepare_formal_v2_packets.py` nhận thêm versioned `--spec-file`, kiểm 2–5
  obligation, unique ID/declaration, dependency chỉ tới obligation đứng trước,
  immutable source revision, record IDs, license và adaptations;
- template `formal_v2_release_bank_spec.template.json` mô tả exact input contract;
- spec smoke tạo packet thật, private reference compile PASS và manifest validation
  PASS trên pinned Lean runtime.

Chưa chạy full Track B/Track A. Bốn pilot packet chỉ là contract qualification
cohort và không được đổi tên thành release bank. Phase 8 còn thiếu release-bank
spec đã chốt source, packet count và danh sách record; sau khi spec được duyệt,
builder → native cohort preflight → source freeze phải pass trước model/router call.

### 14.6 Candidate bank 50 packet ngày 2026-11-28

Đã chọn và materialize 50 packet dự phòng cho cohort đích khoảng 40 packet:

- source spec: `data/RoutingBench/formal_v2_release_candidates_20261128.json`;
- candidate bank chính: `data/RoutingBench/formal_v2_release_candidates_50_v3_20261128`;
- selection/generator: `scripts/select_formal_v2_release_candidates.py`;
- structural audit: `report/formal_v2_release_candidates_50_v3_audit_20261128.json`;
- shortcut probe: `report/formal_v2_release_candidates_50_v3_shortcut_probe_20261128.json`.

Phân bố hiện tại là 10 packet cho mỗi topic arithmetic, containers, sets,
functions và logic; initial state gồm 18 `multi_hole`, 17 `partial_module`, 15
`repair_module`. Tám archetype có 6–7 packet mỗi loại. Mỗi packet có bốn
obligation và tối thiểu hai proof technique; archetype và private witness không
được đưa vào router/executor prompt.

Builder trên pinned Lean/Mathlib xác nhận 50/50 private witness compile PASS và
50/50 manifest hợp lệ. Audit xác nhận 400 artifact hash, không có declaration
hoặc module signature trùng. Probe chạy 200 tổ hợp packet–tactic; không packet
nào được giải toàn module chỉ bằng một bounded `simp`, `aesop`, `omega` hoặc
`native_decide`.

Một candidate build trước đó có 34/50 packet vi phạm shortcut gate. Build đó
không được dùng cho pilot. Correction chỉ bổ sung obligation cùng topic cần proof
technique khác; không thêm workflow hint, role requirement, action mask hoặc
private evidence vào public state.

Bank v3 hiện là **candidate bank, chưa freeze**. Phase 8 tiếp theo phải chạy
native cohort preflight, live pilot với ít nhất hai routing policy, human review
và chọn cohort cuối; chênh lệch 1–2 packet so với phân bố mục tiêu được phép nếu
candidate thực tế bị loại ở các gate này.

### 14.7 Candidate v4: ba obligation và model-card config ngày 2026-11-29

Sau pilot v3, obligation `technique_anchor` độc lập được thay bằng contract đúng
ba obligation: hai foundation theorem và một integration theorem phụ thuộc vào
cả hai foundation. Integration theorem chứa luôn mixed-technique algebraic
invariant; vì vậy nó tạo dependency/handoff thật và không tạo thêm một bước
construction độc lập.

Artifact hiện tại:

- spec: `data/RoutingBench/formal_v2_release_candidates_v4_20261129.json`;
- bank: `data/RoutingBench/formal_v2_release_candidates_50_v4_20261129`;
- JEV config: `config/shared_environment/formal_v2_candidate_v4_jev_full50.yaml`;
- predefined control: `config/shared_environment/formal_v2_candidate_v4_predefined_full50.yaml`;
- structural audit: `report/formal_v2_candidate_v4_audit_20261129.json`;
- shortcut audit: `report/formal_v2_candidate_v4_shortcuts_20261129.json`.

Offline gates PASS: 50/50 reference compile, 50/50 manifest, 400 artifact hash,
không duplicate declaration/module signature, cả 50 packet có đúng ba
obligation, và 0/50 packet bị một bounded `simp`, `aesop`, `omega` hoặc
`native_decide` giải toàn module.

Executor binding mới dùng GPT-OSS-20B cho Premise Searcher, Proof Strategy
Analyst và Formal Failure Diagnostician với Harmony + `reasoning_effort: low`.
Builder, Integrator và Repair dùng Goedel-Prover-V2-8B với native chat template,
`temperature: 0.6`, `top_p: 0.95`, `top_k: 20`. Inspector, Compiler và Verifier
giữ deterministic. Max call budget giữ 16; predefined workflow dùng ba lượt
Builder thay cho bốn lượt của v3.

Candidate v4 vẫn **chưa freeze**. Gate còn lại là live pilot với JEV và
predefined control, human review, final selection rồi release freeze.
