# Chuẩn bị Structured50 cho GitHub và Hugging Face — 2026-12-06

Đích code là `BuiThiThanhTrang/RoleRouteBench`, checkout local ở
`D:/SideProject/RACO_MAS/RoleRouteBench`. Workspace nghiên cứu `puppeteer` có
remote RACO_MAS khác; không commit toàn bộ workspace đó để phát hành benchmark.
Đích dataset hiện hành là `TrangBui/RoleRouteBench`.

## Nội dung và phiên bản

Bank `structured_reasoning_official50_20261205`: 12 anchor + 18 retained + 20
candidate đã được chấp thuận. WTQ10, HiTab16, FinQA11, TATQA11, MultiHiertt2.
Đây là bank được chọn lại; không mô tả là thêm50 vào40 cũ hoặc các mẫu đều mới.
Giữ nguyên câu hỏi, bảng, văn bản, gold, metadata và SHA-256 lịch sử.

Online: `structured_single_action.v1`, adapter v2.4 và
`structured_public_review.v1.reason1000`. Offline: `structured50.semantic.v1`.
Qwen3.5-9B qua HF, một action mỗi role dispatch, budget12. Không sửa runtime để
đóng gói; giữ các source/config manifests gốc.

Tài liệu tiếng Anh cho Hub: [structured50_hf_release_notes.md](structured50_hf_release_notes.md).
Bảng máy đọc được: `report/structured50_release_20261206/results.json`, CSV và MD.
Report scoring chi tiết chứa evaluator material và local paths, không đưa thẳng
lên GitHub/Hub. Raw runs không bị thay đổi trong bước đóng gói.

## Đóng gói local

Từ workspace `puppeteer`, sau khi có báo cáo scoring350 episode:

```powershell
python scripts/prepare_structured50_release.py
python scripts/prepare_structured50_release.py --verify hf_release_staging/structured50_20261206
```

Builder từ chối ghi đè output và không gọi model/network/upload. Các nhánh:

- `local_only/runtime`: source closure, full trusted bank và profile scoring;
  chỉ dùng local/evaluator. Không upload thư mục này.
- `github/releases/structured50_20261206/runtime`: snapshot source/config dùng
  cho Structured50, giữ nguyên byte, không chứa data/gold/profile có answer.
- `public`: 50 packet public được sanitize, 7 role card và1 generalist baseline,
  nguồn/license, 50 compact JEV reference trajectory không chọn theo pass,
  kết quả không chứa đáp án, checksum và tài liệu Hub.
- `structured50_20261206_public.zip`: chỉ nén public subtree.
- `integration_manifest.json`, `validation_report.json`, `file_manifest.json`,
  `runtime_inputs.json` và test log: phạm vi, checksum và kiểm định.

Snapshot source độc lập bảo toàn code đã chạy mà không thay core harness đang
được các domain khác sử dụng trong repo standalone. Nó vẫn có dependency dùng
chung của các adapter; việc có các module đó không đồng nghĩa thay dữ liệu hay
protocol Formal/Code/Database. Run source/config hashes giữ nguyên, không cam
kết bit-identical model generation từ API.

Runtime nguồn có các guard yêu cầu bank/private scorer chính xác. Để chạy lại
đúng môi trường as-run, cấp full trusted bank và evaluator profile ở đúng đường
dẫn dưới snapshot root từ `local_only/runtime`, rồi chạy từ thư mục runtime.
Public export không có gold/reference; không tuyên bố người dùng chỉ tải public
packet là đã cài đầy đủ independent checker. Loader/download cho release kết
hợp cần được cập nhật và kiểm định trong bước tích hợp riêng.

## Kiểm định

Builder kiểm50 artifact packs, frozen hashes và scoring manifest, sao chép byte
chính xác, chạy `test_structured50*.py` trên trusted staged runtime bằng mock và
quét credential-like literals ở payload công khai. Các test kiểm protocol,
feedback/handoff, review bounds và grader; không phải một calibration SLM mới.
Không phát hành `.env`, token, raw provider logs, task family labels cho router,
source answers hoặc private reference actions. Giữ license theo từng nguồn;
không thay tất cả bằng license của phần mềm.

## Results và giới hạn

Sáu cấu hình chính có đủ50 episode không lỗi router. DeepSeek sau retry còn một
`ROUTER_SERVICE_ERROR` ở `structuredv2-25-sa-finqa`; giữ hàng provisional, không
gọi đây là sạch50/50. Nhãn lỗi không đủ để kết luận outage/HTTP; log request cuối
cho thấy hai completion4096 tokens nhưng không lưu raw response để xác nhận.
Không tăng reasoning budget riêng rồi trộn với run hiện tại.

Năm episode lỗi DeepSeek đã được thay một lần theo chỉ định, không chọn theo
pass; bốn hết lỗi, một vẫn lỗi. Các attempt cũ bị ghi đè không còn đủ raw data
để lưu archive đầy đủ; công bố giới hạn này. GLM chưa có kết quả.

Passed là public completion+STOP AND semantic end-task pass. End-task pass độc
lập STOP. STOP F1 tính cả budget0, recovery là metric của toàn system với mẫu số
phụ thuộc policy; không quy lỗi output của executor thành lỗi chọn role.
Human packet review/routing labels còn pending, bank full là development cohort.

## Chuẩn bị upload lên Hub

Chỉ chuẩn bị nội dung, chưa publish. Tài khoản connector hiện chỉ có read scopes;
để upload bằng CLI, dùng HF token có quyền write (không ghi token vào lệnh hay git).
Đề nghị tạo PR bổ sung component dưới một prefix mới:

```powershell
hf upload TrangBui/RoleRouteBench hf_release_staging/structured50_20261206/public updates/structured50_20261206 --repo-type dataset --create-pr --commit-message "Prepare Structured50 Track B update"
```

Đây là upload review component, chưa thay bank đang active trong bảng Parquet.
Không upload staging root hoặc local_only. Root README hiện có cấu hình và
results của nhiều domain; không ghi đè bằng fragment này. Release number chung
chưa được tự gán.

Khi tích hợp: thay riêng structured rows/packet tree từ40 sang50, cập nhật7 role
cards và protocol, tạo lại provenance/results/reference trajectory từ JEV theo
selection cố định, rồi kiểm tra tổng132 task nếu ba domain kia vẫn12/20/50.
Giữ các byte/row của domain khác và empirical/synthetic Track A, không phát hành
250 state Structured Data cũ hoặc kế thừa human labels theo packet ID. Kiểm định
loader/download, private/public separation và card/schema trước khi merge.

Các bản sau sẽ tăng sample/nguồn khi đủ kiểm định; giữ cohort/protocol/scoring
riêng và không hứa quota/date. Membership chính thức không tự hoàn tất review
license/human hay biến development thành held-out test.
