# Formal Proof v2 — thiết kế domain, contract và agent pool

Ngày thiết kế: **2026-11-26**.

## 1. Phạm vi và tên phiên bản

Tài liệu này thiết kế thế hệ tiếp theo của domain Formal Proof nhằm đánh giá
decision model điều phối nhiều executor trên một task Lean nhiều bước. Tên sản
phẩm trong tài liệu là **Formal Proof v2**.

Adapter hiện hành đã dùng ID `formal_proof.lean4.v2`, vì vậy implementation mới
không được ghi đè ID đó. ID đề xuất cho contract mới là
`formal_proof.lean4.coordination.v2`; packet contract dùng
`formal.coordination.v2`. Formal40 và các run lịch sử tiếp tục giữ nguyên.

Mục tiêu là cung cấp đủ task state, công cụ và evidence để một system có năng
lực có thể giải task. Môi trường không được chọn hộ workflow, sửa proof, ép dùng
mọi role hoặc thêm guard để tăng pass rate cho một router cụ thể.

## 2. Tài liệu và nguyên tắc kế thừa

Thiết kế này kế thừa các nguyên tắc đã kiểm chứng trong:

- `domain_extension_packet_adapter_artifact_standard_vi.md`: tách packet,
  adapter, router và checker; version/freshness; hậu quả action phải quan sát được;
- `database_benchmark_protocol_vi.md`: guard tắt, raw choice, phân biệt task fail
  với infrastructure và không rerun semantic failure;
- `code_formal_environment_design_vi.md`: runtime thật, immutable task context,
  independent end-task checker và actor chỉ làm role được chọn;
- `structured_data_harness_information_flow_vi.md`: công bố rõ router/executor/
  checker nhìn thấy gì và dùng artifact thay shared chat memory;
- `structured_data_contract_v2_implementation_plan_vi.md`: tách candidate được
  nhận, execution thành công, validation pass và terminal;
- `five_domain_agent_pool_role_card_design_vi.md`: role card chỉ có năm trường
  chuẩn, capability không được biến thành workflow hint.

Những thành phần tốt của Formal hiện tại được giữ: pinned Lean/Mathlib, exact
source compilation, immutable statements, bounded artifact handoff, inspector
thật, compiler và kernel verifier deterministic, allowed-axiom/dependency check,
raw trace, no masking và final evaluator độc lập.

## 3. Audit thiết kế Formal hiện tại

Pool bảy role hiện tại bao phủ vòng đời cơ bản:

1. quan sát proof state;
2. xác nhận một số tên lemma;
3. sinh proof;
4. compile;
5. chẩn đoán;
6. repair;
7. kiểm chứng kernel.

Nó đủ cho task hoàn thành một proof body, nhưng chưa đủ cho mục tiêu coordination
mới vì:

- mỗi packet chỉ có một proof body editable; một Synthesizer mạnh có thể giải
  ngay, còn khi proof sai thì phần lớn budget dồn vào Repair;
- `Premise and Lemma Retriever` chỉ nhận 1–8 tên do model tự đề xuất rồi chạy
  `#check`; nó xác nhận tên chứ chưa cung cấp search theo tên/type/goal;
- không có artifact decomposition/dependency plan để các role bàn giao chiến
  thuật mà không sửa source;
- không có obligation identity, nên hai đóng góp xây dựng proof đều sửa cùng một
  candidate toàn cục và dễ ghi đè nhau;
- không có role tích hợp các proof fragment đã tạo độc lập;
- source ban đầu dài chỉ có preview; khi chưa có candidate, current reader không
  bảo đảm đọc được toàn bộ public source;
- role card hiện đúng về compile/verify/diagnose nhưng task bank Formal40 không
  tạo đủ cơ hội để Inspector, Retriever và Diagnostician đóng góp vào trajectory
  thành công.

Đây là gap của task/contract và capability, không phải lý do thêm một fixed
pipeline. Formal v2 phải làm task có nhiều đơn vị công việc thật, nhưng success
vẫn chỉ phụ thuộc proof cuối đạt contract.

## 4. Task contract

### 4.1 Đơn vị task

Một packet là một **Lean proof module** với 2–5 target declarations có statement
bất biến. Các declaration có thể độc lập hoặc phụ thuộc các declaration đứng
trước. Task yêu cầu hoàn tất hoặc sửa mọi proof body được liệt kê trong
`obligations.json`, rồi kiểm chứng toàn module.

Ba dạng initial state được phép:

- `multi_hole`: nhiều proof body chứa placeholder;
- `partial_module`: một số obligation đã có candidate, số khác chưa hoàn tất;
- `repair_module`: module có các proof attempt thật nhưng compile hoặc verifier
  đang fail.

Không cài lỗi ngẫu nhiên trong lúc chạy. Dạng task và source ban đầu là một phần
của packet đã được review và hash trước live trajectory.

### 4.2 Cấu trúc packet

```text
packs/formal_proof_v2/<packet-id>/
  manifest.json
  public/
    task.md
    Main.lean
    obligations.json
    execution_contract.json
  private/
    Reference.lean
    evaluator_contract.json
  fixtures/
    upstream_provenance.json
    preparation_report.json
```

`Reference.lean` là witness cho preparation/checker, không phải đáp án exact-match
và không được materialize hoặc đọc qua artifact tool.

### 4.3 Edit scope

- Imports, namespaces, options, definitions và statement của mọi declaration là
  bất biến.
- Chỉ proof body của các target trong `obligations.json` được sửa.
- Không cho thêm arbitrary axiom, declaration hay top-level command.
- Local `have`, `let`, `suffices`, tactic và term bên trong proof body được phép.
- Không yêu cầu proof giống private witness.
- Forbidden placeholders, runtime metaprogramming/host IO và forbidden target
  dependencies tiếp tục bị chặn như Formal hiện tại.

Không thêm vùng helper declaration tự do trong v2 đầu tiên. Các helper statement
cần thiết phải có sẵn như target obligation bất biến; cách này tạo dependency
thật mà không làm checker và edit scope phức tạp không cần thiết.

### 4.4 Terminal contract

Terminal chỉ đúng khi:

1. mọi target có proof body hợp lệ và không chứa placeholder bị cấm;
2. immutable context và statement fingerprint khớp packet;
3. toàn module compile bằng đúng pinned Lean/Mathlib;
4. kernel/dependency verifier pass cho tất cả target;
5. compilation và verification fresh với exact candidate/module hash;
6. router chọn `STOP`.

Final-task evaluator chạy lại 1–4 trong workspace sạch và không yêu cầu STOP.
Nhờ đó tách được proof đúng khỏi coordination/termination đúng.

## 5. Chọn sample để tạo coordination thật

Không ép role sequence bằng contract. Thay vào đó, bank được chọn trước live run
theo đặc tính task:

- candidate v4 có đúng ba obligation: hai foundation theorem và một integration
  theorem phụ thuộc trực tiếp vào cả hai foundation;
- integration theorem kết hợp goal theo topic với một algebraic invariant trong
  cùng declaration, vì vậy cần ít nhất hai proof technique nhưng không tạo một
  `technique_anchor` độc lập;
- có dependency depth hoặc sự khác biệt về proof technique đủ để một proof body
  đơn lẻ không đại diện toàn task;
- private witness compile và pass dependency/axiom gate;
- không toàn bộ module được giải bởi một lời gọi bounded `simp`, `aesop`, `omega`
  hoặc `native_decide` trong preparation probe;
- lỗi của `repair_module` có compiler evidence cục bộ và task vẫn giải được;
- source, runtime và public information đủ để bắt đầu mà không cần private hint.

Probe automation chỉ dùng để phân tầng task trước khi chạy router; kết quả probe
không được đưa vào prompt. Không loại sample dựa trên performance của router hoặc
backbone sau live run.

Cohort đầu nên cân bằng bốn archetype: construction nhiều obligation, dependency
integration, library/premise-heavy và recovery từ candidate lỗi. Archetype là
metadata preparation, không phải workflow label public.

## 6. Public state và artifact model

### 6.1 Public state cho router

Router nhận:

- task và execution contract rút gọn;
- danh sách obligation: ID, declaration name, statement/goal projection, trạng
  thái candidate và latest evidence;
- exact module/candidate hash, artifact inventory, freshness và dependency refs;
- compilation/verifier critical fields và lỗi đầu tiên;
- role/status/delta của recent events;
- calls remaining, toàn bộ role cards và `STOP`.

Router không nhận raw private witness, valid-action label, reference trajectory,
workflow stage hoặc full model reasoning. Raw full source không cần nhúng vào
router prompt; obligation/goal projection phải đủ để phân biệt state.

### 6.2 Artifact chính

| Key | Nội dung |
|---|---|
| `inspection` | Goal, local context, positions và diagnostic từ Lean |
| `premise_search` | Query, checked declarations, types và search status |
| `strategy` | Phân rã obligation/dependency, là assessment chưa kiểm chứng |
| `proof_fragment/<obligation>` | Proof body do builder tạo cho đúng target |
| `candidate_module` | Module hiện tại sau khi nhận proof body/integration |
| `compilation` | Exact compiler result gắn module hash |
| `diagnosis` | Chẩn đoán có nguồn evidence và repair constraints |
| `verification` | Kernel, axiom, dependency và immutable-contract checks |
| `rejected_candidate` | Attempt vi phạm edit/schema contract, không phá candidate cũ |

Mọi artifact có immutable ID, version, SHA-256, producer, input versions và input
refs. Viết proof body mới chỉ làm stale evidence phụ thuộc exact module đó; không
xóa lịch sử. Candidate reject được ghi riêng, không rollback hoặc thay source tốt
trước đó.

### 6.3 Executor context

Mỗi executor nhận role card đang chọn, tool schema của role và evidence liên quan:

- Inspector: full public module hoặc exact fragment và obligation list;
- Searcher: goal/local context, imports và search results trước;
- Strategy Analyst: tất cả obligation projections, inspection và premise evidence;
- Builder: exact target statement, local context, relevant prefix/dependencies,
  strategy/premises và latest target-specific error;
- Integrator: current module, proof fragments và dependency/compile evidence;
- Diagnostician/Repair: exact candidate fragment, focused compiler/inspection
  evidence và artifact refs;
- Compiler/Verifier: exact current module, contract và runtime; không gọi backbone.

`read_public_source` và `read_artifact` đọc exact bounded fragments theo file/key,
artifact ID, offset và checksum. Vì vậy preview bị cắt không làm mất dữ liệu cần
giải. Actor không tự tóm tắt bằng model phụ và không truyền shared chat history.

## 7. Agent pool Formal Proof v2

Pool gồm chín role cùng `STOP`. Không tạo role theo từng tactic (`linarith`,
`induction`, `simp`...) vì cách đó dễ biến router thành bộ phân loại theorem và
tăng overlap. Các role dưới đây tạo artifact khác nhau và hỗ trợ nhau qua state.

### 7.1 Goal and Context Inspector

```json
{
  "agent_id": "Goal and Context Inspector",
  "role_goal": "Inspect current Lean obligations, local contexts, tactic states, source positions and elaboration diagnostics without changing or certifying the proof.",
  "use_when": [
    "One or more current goals or local contexts are not sufficiently observable.",
    "A compiler failure or changed candidate requires fresh source-positioned proof state evidence."
  ],
  "avoid_when": [
    "Fresh inspection already covers the unchanged relevant obligations.",
    "The current candidate only needs authoritative compilation or final verification."
  ],
  "expected_outputs": [
    "A source-hashed inspection report containing focused goals, contexts, positions and diagnostics."
  ]
}
```

### 7.2 Premise Searcher

```json
{
  "agent_id": "Premise Searcher",
  "role_goal": "Search and type-check applicable local declarations and imported Lean or Mathlib premises for the visible obligations without claiming that a proof is complete.",
  "use_when": [
    "A goal requires a declaration or transformation not established by current evidence.",
    "A compiler or strategy artifact identifies a missing or mismatched premise."
  ],
  "avoid_when": [
    "The required declarations and their checked types are already explicit and fresh.",
    "The unchanged candidate is awaiting compilation or verification."
  ],
  "expected_outputs": [
    "A query-backed premise report with checked names, types, availability and bounded search provenance."
  ]
}
```

### 7.3 Proof Strategy Analyst

```json
{
  "agent_id": "Proof Strategy Analyst",
  "role_goal": "Decompose the visible module into proof obligations and dependency-aware strategies grounded in current goals and checked premises without editing Lean source.",
  "use_when": [
    "Several obligations or dependencies require a coherent construction strategy.",
    "Repeated local attempts fail and a materially different decomposition is justified by evidence."
  ],
  "avoid_when": [
    "A fresh actionable strategy already covers the unchanged obligations.",
    "Only compilation, verification or a concrete local repair remains."
  ],
  "expected_outputs": [
    "A structured unverified strategy artifact naming obligations, dependencies, candidate approaches and unresolved evidence needs."
  ]
}
```

### 7.4 Obligation Proof Builder

```json
{
  "agent_id": "Obligation Proof Builder",
  "role_goal": "Construct a candidate proof body for a selected unsolved Lean obligation using its exact context and available evidence.",
  "use_when": [
    "At least one target obligation lacks a candidate proof body.",
    "New strategy or premise evidence supports a materially different candidate for a specific obligation."
  ],
  "avoid_when": [
    "The unchanged target candidate is awaiting compilation.",
    "A concrete compiler failure should first be localized or repaired rather than blindly regenerated."
  ],
  "expected_outputs": [
    "A target-identified proof fragment or accepted proof-body update, not a compilation or success claim."
  ]
}
```

### 7.5 Proof Module Integrator

```json
{
  "agent_id": "Proof Module Integrator",
  "role_goal": "Integrate compatible proof fragments and dependency evidence into a coherent candidate module while preserving every immutable declaration statement.",
  "use_when": [
    "Multiple obligation fragments must be reconciled with declaration dependencies.",
    "Individually plausible fragments conflict when assembled into the current module."
  ],
  "avoid_when": [
    "Only one independent obligation needs a local proof or repair.",
    "The unchanged integrated module is awaiting compilation or verification."
  ],
  "expected_outputs": [
    "A versioned candidate module or a bounded set of proof-body updates linked to the integrated fragments."
  ]
}
```

### 7.6 Lean Compiler Executor

```json
{
  "agent_id": "Lean Compiler Executor",
  "role_goal": "Compile the exact current candidate module in the packet's pinned Lean and Mathlib environment without modifying it.",
  "use_when": [
    "The candidate module changed after the latest compilation.",
    "One or more accepted proof fragments have no fresh authoritative compiler result."
  ],
  "avoid_when": [
    "No candidate proof update exists.",
    "Fresh compilation already covers the exact unchanged module and runtime."
  ],
  "expected_outputs": [
    "A module-hashed compiler result with exact public diagnostics and obligation localization where available."
  ]
}
```

### 7.7 Formal Failure Diagnostician

```json
{
  "agent_id": "Formal Failure Diagnostician",
  "role_goal": "Explain concrete Lean elaboration, compilation or verification failures and produce evidence-grounded repair constraints without editing proof source.",
  "use_when": [
    "Fresh compiler, inspector or verifier evidence contains a failure whose cause is not yet actionable.",
    "Repeated candidate changes fail without clear progress."
  ],
  "avoid_when": [
    "No authoritative failure evidence is visible.",
    "The current candidate only needs compilation or verification."
  ],
  "expected_outputs": [
    "A target-linked diagnosis containing observed error, location, likely cause, repair constraints and uncertainty."
  ]
}
```

### 7.8 Proof Repair Specialist

```json
{
  "agent_id": "Proof Repair Specialist",
  "role_goal": "Revise failed proof bodies or their integration using fresh localized evidence while preserving correct obligations and immutable statements.",
  "use_when": [
    "A current obligation or integrated module has a concrete compiler or verifier failure.",
    "Fresh diagnosis, inspection or premise evidence supports a materially revised repair."
  ],
  "avoid_when": [
    "No failed candidate and no concrete repair evidence exist.",
    "The revised candidate has not yet been compiled."
  ],
  "expected_outputs": [
    "A target-identified revised proof body or integrated candidate linked to the failure evidence."
  ]
}
```

### 7.9 Kernel and Dependency Verifier

```json
{
  "agent_id": "Kernel and Dependency Verifier",
  "role_goal": "Verify all compiled target declarations against immutable statements, placeholder policy, allowed axioms and forbidden dependency rules.",
  "use_when": [
    "Fresh successful compilation covers the exact current module.",
    "Terminal compliance remains unresolved for one or more target declarations."
  ],
  "avoid_when": [
    "Compilation is missing, stale or failing.",
    "Fresh verification already covers the unchanged module and contract."
  ],
  "expected_outputs": [
    "A module-hashed terminal verification report with per-target checks and dependency evidence."
  ]
}
```

## 8. Executor bindings và tool contract

| Role | Tools | Side effect |
|---|---|---|
| Goal and Context Inspector | `inspect_obligations`, `read_public_source` | Read-only evidence |
| Premise Searcher | `search_premises`, `check_premises`, `read_artifact` | Search evidence |
| Proof Strategy Analyst | `write_strategy`, `read_artifact`, `read_public_source` | Strategy artifact |
| Obligation Proof Builder | `write_obligation_proof`, `read_artifact`, `read_public_source` | Candidate mutation |
| Proof Module Integrator | `integrate_proofs`, `read_artifact`, `read_public_source` | Candidate mutation |
| Lean Compiler Executor | `compile_module` | Execution evidence |
| Formal Failure Diagnostician | `write_diagnosis`, `read_artifact`, `read_public_source` | Diagnosis artifact |
| Proof Repair Specialist | `repair_obligation`, `read_artifact`, `read_public_source` | Candidate mutation |
| Kernel and Dependency Verifier | `verify_module` | Verification evidence |

`search_premises` phải thực hiện search thật trong imports/runtime đã pin, hỗ trợ
bounded query theo exact name, name fragment và type/goal pattern. Kết quả phải
được `#check` hoặc Lean elaboration xác nhận trước khi ghi `available=true`.
Không tự chèn lemma vào proof và không trả private witness.

`write_obligation_proof`, `integrate_proofs` và `repair_obligation` dùng cùng
immutable edit validator. Khác biệt role nằm ở context/artifact mà nó tạo, không
phải ba parser có semantics mâu thuẫn.

Hosted LLM executor nhận cùng typed tool contract dưới dạng JSON Schema ở cả
prompt và `response_format`. Đây là lớp biểu diễn của contract, không phải
orchestration hint: schema chỉ giới hạn output vào tool/arguments mà role vốn đã
được phép dùng, không chọn role, không thêm proof content và không sửa output sai.
Text fallback chỉ hợp lệ với legacy tool có đúng một trường `content`; object
contract như `write_diagnosis` luôn phải qua typed validation. Nếu provider không
hỗ trợ schema đã khai báo, provider smoke phải fail trước qualification/live run.

Hai namespace công khai được coi là alias hợp lệ, không phải hai identity khác
nhau: target có thể dùng `obligation_id` hoặc exact Lean `declaration_name`;
artifact reference có thể dùng map key hoặc exact `artifact_id`. Adapter resolve
về canonical obligation/key trước mutation nhưng trace luôn giữ submitted value,
resolved value và match mode. Alias không hợp lệ hoặc ambiguous vẫn bị reject và
ghi `rejected_candidate`. Premise theorem thuộc chính packet có thể
`available=true` trong Lean nhưng phải `eligible=false` cho retrieval utility để
không tính proof target chứa placeholder như premise hữu ích.

`evidence_refs` trong strategy, builder, integrator và repair chỉ biểu diễn
provenance artifact công khai: mỗi phần tử phải là artifact map key hoặc exact
`artifact_id` đang có trong public state. Tên theorem/declaration Lean thuộc
`queries`, `symbols`, mô tả `approach` hoặc proof `content`, không thuộc namespace
artifact. JSON Schema và reject feedback phải nêu rõ ranh giới này; actor không
tự chuyển theorem name thành artifact ref hoặc ngược lại.

## 9. Harness và flow

```text
materialize public packet
  -> snapshot public state
  -> router chọn một trong 9 role hoặc STOP
  -> trừ budget và kiểm hard precondition sau lựa chọn
  -> actor chỉ thực hiện selected role
  -> tool ghi artifact/hậu quả thật
  -> adapter cập nhật version, freshness, obligation status
  -> snapshot tiếp theo
```

- Full pool luôn unmasked; `use_when`/`avoid_when` không tạo action mask.
- Không auto-compile sau write, auto-repair sau fail, auto-verify sau compile hoặc
  auto-STOP sau verifier pass.
- Precondition rejection, invalid output và deterministic tool đều tiêu hao call
  như shared environment hiện tại.
- Transport retry không tạo routing decision mới.
- Candidate mutation không rollback ngầm. Rejected candidate không được apply;
  accepted candidate sai vẫn ở lại cho tới khi router chọn một action sửa nó.
- Budget final giữ STOP miễn phí và non-STOP suppressed như protocol chung.

Budget ban đầu đề xuất cho pilot là 16 non-STOP calls. Đây là resource limit,
không phải số stage hoặc sequence. Giá trị cuối phải được calibration bằng
witness/fixed smokes trước live và giữ giống nhau giữa router.

## 10. Evaluation

Các metric chính:

- `FinalModulePass`: independent evaluator pass trên module cuối;
- `WorkflowSuccess`: terminal verification fresh và router STOP;
- `ObligationProgress`: số obligation có accepted candidate, compile success và
  verified ở từng prefix;
- `Recovery`: sau authoritative failure có candidate mới tạo progress và cuối
  cùng pass;
- cost/accounting: routing calls, model requests, tool calls, tokens, latency;
- Track A: state-level intent/utility labels sau khi lấy state từ Track B.

Không chấm theo reference role sequence, số role khác nhau được dùng hoặc việc
strategy artifact có giống private witness. Role/transition diversity là kết
quả mô tả; không phải điều kiện pass.

## 11. Heterogeneous executor profile dự kiến

Model binding không phải một phần của task contract. Candidate v4 dùng binding
đã qua qualification dưới đây; router vẫn chỉ nhìn capability/role, không nhìn
tên model:

| Role Formal v2 | Backbone/implementation dự kiến | Loại |
|---|---|---|
| Goal and Context Inspector | Lean inspection, parser và source-position mapper | Deterministic |
| Premise Searcher | `openai/gpt-oss-20b` điều khiển query; Lean search và `#check` xác nhận kết quả | LLM + deterministic tools |
| Proof Strategy Analyst | `openai/gpt-oss-20b` | LLM |
| Obligation Proof Builder | `Goedel-LM/Goedel-Prover-V2-8B` | LLM |
| Proof Module Integrator | `Goedel-LM/Goedel-Prover-V2-8B` | LLM |
| Lean Compiler Executor | Pinned Lean compiler | Deterministic |
| Formal Failure Diagnostician | `openai/gpt-oss-20b` | LLM |
| Proof Repair Specialist | `Goedel-LM/Goedel-Prover-V2-8B` | LLM |
| Kernel and Dependency Verifier | Lean kernel, dependency và immutable-contract checker | Deterministic |

Serving topology cho candidate v4:

- Goedel chạy trên Modal endpoint đã pin, dùng credential
  `MODAL_PYTHAGORAS_API_KEY`; model ID và full model revision được ghi trong
  executor profile;
- GPT-OSS dùng Hugging Face Router/CoreWeave với model ID exact
  `openai/gpt-oss-20b:coreweave`, credential `HF_TOKEN` và Harmony chat template
  do server áp dụng;
- provider, endpoint và model revision là executor metadata, không xuất hiện
  trong role card hoặc router-visible state.

Cấu hình generation:

- GPT-OSS bắt buộc dùng Harmony và `reasoning_effort: low` cho Premise Searcher,
  Proof Strategy Analyst và Formal Failure Diagnostician. Model card chỉ công bố
  `low`, `medium`, `high`, vì vậy không dùng một giá trị `off` không được mô tả;
- Goedel dùng native server chat template và generation config công bố:
  `temperature: 0.6`, `top_p: 0.95`, `top_k: 20`; output cap của environment giữ
  4096 vì role chỉ tạo một typed work product, không phải lời giải monolithic;
- premise do model đề xuất không được tin trực tiếp; deterministic search,
  compiler và verifier vẫn là nguồn authoritative.

Nguồn tham khảo:

- [Goedel-Prover-V2-8B model card](https://huggingface.co/Goedel-LM/Goedel-Prover-V2-8B/blob/main/README.md);
- [Goedel-Prover-V2-8B generation config](https://huggingface.co/Goedel-LM/Goedel-Prover-V2-8B/blob/main/generation_config.json);
- [GPT-OSS-20B model card](https://huggingface.co/openai/gpt-oss-20b/blob/main/README.md).

Model binding nằm trong executor config và không được chép vào role card hoặc
router observation. Router chọn capability/role, không chọn model name. Mỗi
profile phải dùng đúng native prompt/chat format của model; riêng GPT-OSS phải
dùng Harmony format, không giả định plain OpenAI chat luôn tương đương.

Binding cuối chỉ được freeze sau fixed-context calibration trên public state và
exact executor context do Formal v2 tạo ra. Calibration giữ cùng state, tool
schema, budget và checker; không best-of-N, không semantic retry và không đọc
private witness. Nếu evidence yêu cầu đổi model binding, chỉ config executor được
đổi; role card, contract, visibility và tool semantics không được sửa để cứu
performance.

## 12. Những gì không xây trong v2 đầu tiên

- Không fixed workflow hoặc state machine ép role tiếp theo.
- Không role riêng cho từng tactic hay lĩnh vực toán.
- Không beam/best-of-N rồi để harness chọn proof compile được.
- Không RAG/embedding service riêng; premise search dùng index/runtime Lean đã pin.
- Không semantic proof equivalence hoặc tự sửa tactic.
- Không shared hidden scratchpad giữa executor.
- Không thay task contract để buộc mọi role xuất hiện.
- Không dùng pass rate của một router làm acceptance gate cho environment.

Phạm vi này đủ để task có nhiều contribution thật, evidence đầy đủ và checker
đáng tin cậy mà không biến harness thành một theorem prover hỗ trợ router.
