# Smart Hospital — US2: dự báo thời gian chờ, cân bằng bác sĩ và tối ưu lộ trình khám thời gian thực

> - Ngày cập nhật: **2026-07-18**
> - Phiên bản: **2.0 — bổ sung audit hành vi, patient readiness, độ phức tạp hành trình và bộ điểm US2**
> - Nguồn tách: `SMART_HOSPITAL_BUSINESS_AND_AI_ARCHITECTURE_V2.md`
> - Phạm vi: audit từng action và trạng thái sẵn sàng; sinh dữ liệu hành vi; xây dựng feature/label; huấn luyện model; tối ưu lộ trình; inference thời gian thực; xử lý sự cố; tự đánh giá và cải tiến có kiểm soát
> - Hồ sơ triển khai nhanh: có **MVP 4 giờ** tạo được dữ liệu, model, optimizer và báo cáo đánh giá tái lập; các thành phần production nâng cao được giữ ở backlog rõ ràng
> - Quy mô thiết kế: **tối đa 100 người bệnh đang hoạt động đồng thời** tại một cơ sở
> - Trạng thái: **kiến trúc mục tiêu**; không đồng nghĩa model đã được huấn luyện, thẩm định hoặc tích hợp production
> - Ranh giới an toàn: US2 là AI vận hành. Hệ thống không chẩn đoán, không chỉ định xét nghiệm, không tự triage và không thay đổi quyết định chuyên môn của bác sĩ.

---

## Trạng thái triển khai trong repository

- `backend/ai_us2` đã có pipeline offline synthetic: simulator → feature/label → CatBoost MultiQuantile hoặc statistical fallback → calibration → optimizer → report/notebook.
- Web runtime đã nối US2 cho **next-room recommendation**: khi `US2_AI_RUN_DIR` trỏ tới run có `manifest.final_status=ACCEPTED/PASSED`, backend trả `recommendation_source=model`, `model_family`, `ai_wait_p50_min`, `ai_wait_p90_min`, `ready_probability` và dùng score model để chọn `recommended_room_id`.
- Nếu artifact không sẵn sàng hoặc bị tắt bằng `US2_AI_ENABLED=0`, backend giữ fallback `queue_wait_min + travel_min`; audit event vẫn ghi `recommendation_source=heuristic_fallback`.
- Gate subgroup hiện đo p90 completion proxy của policy model so với current heuristic theo scenario/mobility/appointment source, để bắt nhóm bị model làm xấu đi thay vì reject vì raw synthetic label phân tán khác nhau giữa scenario.
- Tất cả kết quả hiện vẫn là `synthetic_demo_only=true`. UI triển khai để demo AI vận hành, không phải model clinical hay bằng chứng real-world.

## 0. Quyết định kiến trúc

### 0.1. Stack được khuyến nghị

| Thành phần | Lựa chọn production ưu tiên | Challenger / fallback | Vai trò |
| --- | --- | --- | --- |
| Dự báo thời gian chờ, thời lượng phục vụ, thời gian trả kết quả | **CatBoost MultiQuantile** trên CPU, dự báo `p10/p50/p90` | CatBoost SurvivalAFT; TabPFN-3; TFT khi đủ lịch sử; workload-ahead baseline | Dự báo phân phối thời gian cho từng người bệnh–điểm phục vụ tại đúng thời điểm quyết định. |
| Dự báo tải 15–240 phút | **Chronos-2**, chạy nền theo micro-batch và cache kết quả | Chronos-2-small; Moirai 2.0; CatBoost lag features; seasonal/EWMA baseline | Ước lượng lượng người đến và tải tương lai để tránh dồn tất cả người bệnh vào một phòng đang tạm thời ít hàng. |
| Dự báo thời gian di chuyển | **Shortest path trên graph bệnh viện + hệ số congestion/mobility** | Robust quantile regression cho residual; bảng thời gian tĩnh | Luôn bảo đảm đường đi hợp lệ, hỗ trợ thang máy/xe lăn/khu vực đóng. |
| Xếp hạng bác sĩ/phòng | **Utility có ràng buộc từ các dự báo đã calibration** | CatBoostRanker khi đã có đầy đủ exposure log; weighted heuristic | Không học mù từ lựa chọn lịch sử; mọi candidate phải hợp lệ trước khi được chấm điểm. |
| Phân bổ điểm đến kế tiếp cho tối đa 100 người bệnh | **Min-cost flow** trên candidate hợp lệ | CP-SAT cho ràng buộc phức tạp; heuristic khi timeout | Giải quyết đồng thời xung đột tải giữa nhiều người bệnh với độ trễ thấp. |
| Tối ưu chuỗi các phòng còn lại | **Dynamic programming / resource-constrained shortest path** cho từng người bệnh | CP-SAT rolling horizon | Chọn thứ tự phòng, dependency và thời điểm quay lại bác sĩ. |
| Sinh dữ liệu vận hành | **Discrete-event simulation bằng SimPy** | Generator rule hiện tại | Simulator là nguồn tạo event và nhãn vận hành có state machine đúng. |
| Sinh hồ sơ/tabular phụ trợ | **TabDiff** cho bảng; **REaLTabFormer** cho quan hệ cha–con khi đủ real seed | CTGAN/TVAE/SDV; template có kiểm soát | Chỉ sinh covariate; không được tự tạo ground-truth thời gian chờ. |
| Calibration | **Conformalized quantile regression + rolling bias correction** | Isotonic/empirical quantile correction | Biến dự báo thành khoảng tin cậy có thể giám sát. |
| Registry và audit | **MLflow Model Registry + immutable dataset/model manifest** | Registry nội bộ tương đương | Quản lý champion/challenger, lineage, rollback. |

### 0.2. Kết luận quan trọng

US2 **không nên là một model end-to-end duy nhất**. Kiến trúc đúng là bốn lớp:

1. **Eligibility và hard rule** xác định bác sĩ/phòng nào hợp lệ.
2. **Model xác suất** dự báo thời gian chờ, phục vụ, trả kết quả, di chuyển và tải.
3. **Solver xác định** tối ưu dưới constraint, có giới hạn thời gian chạy.
4. **Con người lựa chọn/override**, mọi quyết định được audit và luôn có heuristic fallback.

Cách tách này cho phép:

- Độ trễ thấp và dễ chạy on-prem.
- Không để model phá room–service compatibility, dependency, ca trực hoặc priority.
- Xử lý thiết bị hỏng, bác sĩ vắng, cấp cứu và bùng dịch bằng thay đổi trạng thái/resource constraint ngay lập tức.
- Đánh giá riêng lỗi dự báo và lỗi tối ưu thay vì chỉ nhìn một chỉ số end-to-end mơ hồ.
- Cải tiến model theo lịch sử mà không cho phép continuous online learning tự thay đổi hành vi production.

### 0.3. Candidate model không phải champion mặc định

- **CatBoost MultiQuantile** là lựa chọn production ban đầu vì inference CPU nhanh, xử lý tốt category/missing value, triển khai đơn giản và trả nhiều quantile trong một model.
- **TabPFN-3** phải được benchmark vì có thể mạnh trên dữ liệu bảng nhỏ–trung bình, nhưng checkpoint công khai hiện có ràng buộc non-commercial/non-production; chỉ dùng production khi giấy phép phù hợp.
- **Chronos-2** phù hợp dự báo tải đa biến có covariate, nhưng không đặt trên đường request bắt buộc. Forecast được tính trước và cache; request US2 chỉ đọc kết quả mới nhất.
- Nếu baseline queueing hoặc CatBoost thắng foundation model trên temporal holdout, dùng model thắng. Không giữ model mới hơn chỉ vì tên tuổi.


### 0.4. Thay đổi trọng yếu của phiên bản 2.0

Phiên bản trước mô hình hóa tốt trạng thái queue và resource nhưng chưa tách đủ hành vi thực tế của người bệnh. Bản 2.0 bổ sung sáu quyết định:

1. **Tách nguồn thời gian** thành `hospital_caused_wait`, `active_travel`, `patient_self_delay` và `unknown_gap`. Model không được học một tổng duration lẫn lộn.
2. Bổ sung `US2-E — patient readiness`: dự báo người bệnh có sẵn sàng khi được gọi hay không và còn bao lâu mới sẵn sàng.
3. Ghi **append-only action audit** cho từng lần rời/đến khu vực, xem/acknowledge hướng dẫn, tạm nghỉ, quay lại, bị gọi, lỡ lượt, override và correction.
4. Mô hình hóa độ phức tạp hành trình từ **các chỉ định đã được bác sĩ quyết định**: số service group, modality mix, dependency depth, preparation conflict, expected work units và result critical path. US2 không dự báo bệnh hay tự sinh chỉ định.
5. Đánh giá bằng bộ metric chuyên biệt `US2-OVS` cùng hard gate; một model có MAE tốt nhưng gọi sai lúc, gây churn hoặc dồn tải vẫn bị loại.
6. Tạo **execution profile 4 giờ**: SimPy + CatBoost + OR-Tools + report. Chronos-2, TabPFN-3, RTLS/HMM, MLflow server và tích hợp production không nằm trên critical path của sprint 4 giờ.

### 0.5. Nguyên tắc “capture wide, model narrow”

Thu thập audit rộng không đồng nghĩa đưa mọi trường vào model. Mỗi input phải có một trong bốn mục đích đã khai báo: tái dựng hành trình, tạo label, dự báo vận hành hoặc audit fairness/safety. Feature production dùng allowlist/version; feature mới chỉ được giữ khi ablation trên temporal validation cho thấy giá trị và không làm xấu calibration, latency, privacy hoặc subgroup.

Các trường raw như tên, số điện thoại, địa chỉ chi tiết, nội dung chẩn đoán tự do, kết quả xét nghiệm chi tiết, audio/video và quỹ đạo cảm biến độ phân giải cao không thuộc feature mặc định của US2.

---

## 1. Mục tiêu và phạm vi US2

### 1.1. Mục tiêu chính

Giảm thời gian và gánh nặng của toàn hành trình ngoại trú đồng thời không tạo quá tải, bất công hoặc thao tác hỗn loạn cho bác sĩ/nhân viên:

- Dự báo **còn bao lâu người bệnh được vào phòng** nếu vào hàng tại thời điểm hiện tại.
- Xếp hạng bác sĩ hợp lệ trước khám ban đầu.
- Sau khi có chỉ định, gợi ý **điểm phục vụ tiếp theo** và chuỗi các điểm còn lại.
- Dự báo thời điểm đủ kết quả và thời điểm có thể quay lại bác sĩ.
- Cân bằng tải theo **phút công việc dự kiến**, không chỉ theo số người bệnh.
- Tính lại lộ trình khi trạng thái bệnh viện thay đổi.

### 1.2. Năm bài toán con

| ID | Bài toán | Prediction time | Output |
| --- | --- | --- | --- |
| `US2-A` | Dự báo queue wait, service duration và result TAT | Khi candidate được tạo; khi người bệnh chọn/đến; sau mỗi event ảnh hưởng queue | `p10/p50/p90`, confidence/OOD/fallback flag. |
| `US2-B` | Xếp hạng bác sĩ | Sau check-in/thanh toán, trước khi tạo consultation queue | Danh sách bác sĩ/phòng hợp lệ, completion ETA, continuity và workload impact. |
| `US2-C` | Tối ưu điểm đến và thứ tự phòng | Sau chỉ định và sau mỗi phòng hoàn tất | Top route, next room, ETA, thời điểm đủ kết quả, lý do. |
| `US2-D` | Replan và resilience | Khi có sự cố, cấp cứu, thay đổi staff/equipment/queue hoặc prediction stale | Route mới hoặc giữ route cũ, fallback/incident reason. |
| `US2-E` | Dự báo trạng thái sẵn sàng và self-delay của người bệnh | Khi bắt đầu di chuyển, tạm rời hành trình, gần đến lượt, acknowledgement thay đổi hoặc location stale | `readiness_state`, `ready_delay_p50/p90`, `P(ready_when_called)`, thời điểm nên nhắc/quay lại. |

### 1.3. Ngoài phạm vi

US2 không được:

- Tự chẩn đoán, quyết định chuyên khoa, chỉ định dịch vụ, đọc kết quả hoặc kê đơn.
- Tự thay đổi triage/priority do nhân viên y tế xác nhận.
- Dùng model để đánh giá “chất lượng bác sĩ” hoặc xếp hạng bác sĩ theo outcome lâm sàng.
- Ẩn lựa chọn hợp lệ khỏi người bệnh chỉ vì model cho rằng lựa chọn khác tốt hơn.
- Bỏ qua điều kiện chuẩn bị, accessibility hoặc dependency để giảm vài phút ETA.
- Tự promote model mới chỉ vì monitoring phát hiện drift.

### 1.4. SLO mục tiêu cho quy mô 100 người bệnh

Các giá trị dưới đây là **mục tiêu kỹ thuật ban đầu**, phải được xác nhận bằng load test trên hạ tầng thực:

| Chỉ tiêu | Mục tiêu |
| --- | ---: |
| Người bệnh hoạt động đồng thời | `≤100` |
| Candidate phòng/bác sĩ trung bình mỗi người | `≤8` |
| Candidate rows cho một lần global replan | `≤800` |
| Online state staleness bình thường | `p95 ≤2 giây` |
| Feature snapshot từ online cache | `p95 ≤100 ms` |
| Batch predictor cho toàn candidate set | `p95 ≤100 ms` |
| Solver global allocation | `p95 ≤300 ms`, hard timeout `500 ms` |
| Recommendation API end-to-end | `p95 ≤800 ms`, `p99 ≤1,5 giây` |
| Event quan trọng → recommendation mới | `p95 ≤2 giây` |
| Availability decision service | `≥99,9%` |
| Hard-constraint violation | `0` |

Độ trễ thấp không đến từ việc bỏ solver mà đến từ:

- batch inference;
- cache forecast tải;
- chỉ tối ưu cohort bị ảnh hưởng;
- warm-start từ nghiệm trước;
- dùng min-cost flow cho bài toán phân bổ đơn giản;
- đặt hard timeout và fallback đã kiểm thử.

---

## 2. Mô hình hóa bài toán cân bằng người bệnh và bác sĩ

### 2.1. Thực thể

- `Patient/Encounter`: một hành trình đang hoạt động.
- `ServiceGroup`: nhóm dịch vụ có thể làm cùng một lượt tại một resource pool.
- `ResourcePool`: phòng/quầy/máy/nhóm nhân viên có thể phục vụ một loại service.
- `DoctorPool`: bác sĩ cùng chuyên khoa và phạm vi hành nghề hợp lệ.
- `QueueEpisode`: một lần người bệnh vào một hàng; requeue tạo episode mới.
- `Decision`: một lần hệ thống sinh candidate, dự báo và khuyến nghị.
- `ProjectedAssignment`: tải dự kiến do recommendation chưa hoàn thành, dùng để chống herd effect.
- `Incident`: thay đổi đột ngột về staff, equipment, capacity, area hoặc demand regime.

### 2.2. Hard constraint

Solver chỉ nhận candidate đã qua toàn bộ điều kiện:

1. Bác sĩ đúng chuyên khoa, phạm vi hành nghề, ca trực và phòng.
2. Phòng/resource pool hỗ trợ đúng service code và catalog version.
3. Dependency đã thỏa hoặc có thể thỏa trước khi đến điểm phục vụ.
4. Điều kiện chuẩn bị đã hoàn thành; không xếp dịch vụ nhịn ăn sau một dịch vụ làm mất điều kiện.
5. Thiết bị, staff, phòng và đường đi đang available.
6. Đường đi đáp ứng mobility/accessibility.
7. Không bỏ task; không hợp nhất các dịch vụ không tương thích.
8. Priority/cấp cứu do policy xác định luôn thắng score model.
9. Queue discipline và quyền chọn/override theo SOP bệnh viện.
10. Recommendation/prediction không được dùng nếu snapshot quá cũ hoặc feature version không tương thích.

Mọi hard constraint nằm ngoài model. Output vi phạm phải bị reject trước khi trả API.

### 2.3. Objective phân cấp

Không nên chỉ dùng một tổng trọng số ngay từ đầu. Nên tối ưu theo thứ tự ưu tiên:

#### Tầng 0 — an toàn và tính hợp lệ

- `hard_violation = 0`.
- Không trì hoãn người bệnh khẩn vượt SLA/SOP.
- Không đưa người bệnh đến room/resource không hợp lệ.

#### Tầng 1 — rủi ro chậm trễ

Giảm thời gian hoàn tất ở tail, không chỉ trung bình:

```text
minimize max_urgent_lateness
then minimize sum_i CVaR_90(visit_completion_time_i)
```

CVaR giúp tránh một phương án có trung bình đẹp nhưng một nhóm người bệnh phải chờ rất lâu.

#### Tầng 2 — hiệu quả tổng thể và trải nghiệm

```text
J_patient =
    w_completion × Σ E[completion_time_i]
  + w_wait       × Σ E[queue_wait_i]
  + w_travel     × Σ travel_time_i
  + w_replan     × Σ number_of_route_changes_i
  + w_under      × Σ underestimation_risk_i
```

`w_under` cần đủ lớn vì báo 10 phút nhưng thực tế 30 phút gây mất niềm tin lớn hơn báo 20 phút nhưng thực tế 15 phút.

#### Tầng 3 — cân bằng nhân lực và hệ thống

```text
J_resource =
    w_overtime      × expected_overtime
  + w_workload_gap  × workload_dispersion
  + w_idle          × avoidable_idle_time
  + w_concentration × queue_concentration
  + w_context       × unnecessary_context_switches
```

Trong đó:

```text
resource_workload_min =
    remaining_active_service_minutes
  + predicted_minutes_of_waiting_queue
  + projected_assignments_within_horizon
```

Không dùng số bệnh nhân đơn thuần vì một ca 5 phút và một ca 30 phút không tương đương.

### 2.4. Cân bằng bác sĩ

Cân bằng bác sĩ phải thỏa đồng thời:

- Không vượt capacity/giờ làm/giờ nghỉ đã cấu hình.
- Giảm chênh lệch `expected workload minutes` giữa các bác sĩ **trong cùng pool có thể thay thế nhau**.
- Giới hạn overtime risk.
- Giữ continuity of care khi lợi ích cho người bệnh đủ lớn và không tạo overload đáng kể.
- Không buộc bác sĩ “nhanh” nhận nhiều ca vĩnh viễn vì model đã học từ lịch sử; duration cần shrink về pool và được kiểm soát bias.
- Không dùng chẩn đoán/outcome để chấm điểm cá nhân.

Một guardrail đề xuất:

```text
max_workload(pool) - min_workload(pool) <= Δ_workload_approved
```

hoặc dùng mean absolute deviation/Jain index làm soft penalty. `Δ_workload_approved` do vận hành phê duyệt theo chuyên khoa và ca.

### 2.5. Công bằng cho người bệnh

Audit tối thiểu theo:

- appointment/walk-in;
- nhóm tuổi và giới khi hợp pháp/phù hợp;
- mobility/accessibility;
- ngôn ngữ/mức tiếp cận số;
- khoảng cách/khu vực;
- priority;
- khoa, ca, ngày và site.

Không chỉ so sánh error. Phải so sánh **benefit so với cùng heuristic baseline**:

```text
benefit_group = outcome_baseline_group - outcome_US2_group
require benefit_group >= -Δ_fair
```

Nhóm ít dữ liệu được gắn `insufficient_evidence`, dùng khoảng tin cậy hoặc hierarchical shrinkage; không che bằng average toàn hệ thống.

### 2.6. Phân rã thời gian hành trình

Một khoảng từ lúc rời phòng A đến lúc bắt đầu ở phòng B phải được phân loại, không gom thành một nhãn duy nhất:

```text
elapsed_to_next_service
  = active_travel_min
  + hospital_caused_wait_min
  + patient_self_delay_min
  + unknown_unobserved_gap_min
```

- `active_travel_min`: thời gian người bệnh thực sự di chuyển trên một đường hợp lệ.
- `hospital_caused_wait_min`: đã sẵn sàng tại đúng điểm nhưng chưa được phục vụ do queue/resource.
- `patient_self_delay_min`: người bệnh chủ động tạm dừng hoặc chưa sẵn sàng, ví dụ ăn sáng, đi vệ sinh, cầu nguyện, gọi điện, ra ngoài, chờ người thân.
- `unknown_unobserved_gap_min`: thiếu tín hiệu hoặc event không đủ để phân loại; không được âm thầm gán cho bệnh viện hay người bệnh.

Mục tiêu của US2 không phải ép `patient_self_delay` về 0. Hệ thống cần tôn trọng quyền tạm nghỉ, dự báo đúng readiness và tránh gọi vào thời điểm không phù hợp. Báo cáo vận hành phải hiển thị riêng từng thành phần.

### 2.7. State machine về mức sẵn sàng

```text
READY_TO_MOVE
  → IN_TRANSIT
  → AT_DESTINATION
  → READY_IN_QUEUE
  → IN_SERVICE

READY_TO_MOVE / IN_TRANSIT / AT_DESTINATION
  → TEMPORARILY_UNAVAILABLE
  → RETURNING
  → AT_DESTINATION hoặc READY_TO_MOVE

bất kỳ trạng thái quan sát không đủ
  → UNKNOWN
```

Các trạng thái bổ sung:

- `NOT_RESPONDING`: đã nhắc/gọi nhưng chưa acknowledge trong cửa sổ SOP.
- `WAITING_RESULT`: không có điểm phục vụ cần vào ngay; được tự do rời khu vực theo policy.
- `ASSISTANCE_REQUIRED`: trạng thái/flag cần người hỗ trợ, xe lăn hoặc thang máy.

Nguồn ưu tiên: xác nhận trực tiếp của người bệnh/nhân viên > QR/kiosk > RTLS đã làm mượt > suy luận từ timeout. Một tín hiệu mất kết nối không được tự động biến thành “người bệnh bỏ đi”.

---

## 3. Kiến trúc thời gian thực

### 3.1. Sơ đồ tổng thể

```mermaid
flowchart LR
    A[Operational events] --> B[Event normalizer + state reducer]
    B --> C[(PostgreSQL source of truth)]
    B --> D[(Redis online state/cache)]
    D --> E[Eligibility and policy engine]
    D --> F[Point-in-time feature builder]
    G[Chronos-2 background forecast] --> D
    H[Model registry] --> I[CatBoost predictors]
    F --> I
    E --> J[Candidate set]
    I --> K[Calibrated distributions]
    J --> L[Min-cost flow / DP / CP-SAT]
    K --> L
    L --> M[Stability + reservation policy]
    M --> N[Recommendation API]
    N --> O[Patient / doctor / ops UI]
    O --> P[Choice, override, action]
    P --> Q[(Decision and exposure audit)]
    A --> Q
    Q --> R[Outcome join + monitoring]
    R --> S[Champion/challenger retraining]
    S --> H
    T[Heuristic fallback] --> N
    E --> T
```

### 3.2. Source of truth và online state

- PostgreSQL giữ transaction nghiệp vụ, event, queue episode, decision/exposure log và audit.
- Redis giữ snapshot nóng: queue, current service, staff/equipment availability, projected assignment, cached forecast và graph closure.
- Mỗi snapshot có `event_time`, `available_time`, `watermark`, schema version và source event ID.
- Redis không phải nguồn sự thật. Khi mismatch hoặc restart, state được rebuild từ event + bảng operational.
- Mọi mutation queue và event phải atomic/idempotent.

### 3.3. Event kích hoạt tính lại

#### Event luôn replan ngay

- `resource_down`, `resource_capacity_changed`, `staff_unavailable`.
- `urgent_patient_arrived`, `priority_changed_by_authorized_actor`.
- `area_closed`, `elevator_down`, `route_edge_closed`.
- Candidate hiện tại trở thành không hợp lệ.
- Model/feature service lỗi hoặc snapshot corruption.

#### Event chỉ replan cohort bị ảnh hưởng

- `queue_joined`, `patient_called`, `service_started`, `service_completed`.
- `patient_missed_call`, `patient_left_queue`, `route_selected`.
- `result_ready`, `dependency_ready`.
- `shift_started`, `break_started`, `break_ended`.

#### Event được debounce/micro-batch

- Nhiều heartbeat/snapshot nhỏ trong 200–500 ms.
- Forecast load refresh mỗi 1–5 phút.
- Full global reconciliation mỗi 10–30 giây để sửa sai tích lũy.

### 3.4. Vì sao quy mô 100 người bệnh phù hợp

Với tối đa 100 người bệnh và tối đa 8 candidate mỗi người, global allocation có khoảng 800 cạnh candidate. Đây là quy mô nhỏ đối với min-cost flow và batch inference. Nút khó hơn không phải CPU mà là:

- snapshot đúng thời điểm;
- queue episode không bị trùng;
- projected assignment để tránh herd effect;
- hard constraint không bị stale;
- route không thay đổi liên tục;
- fallback không làm gián đoạn transaction hàng chờ.

### 3.5. Hai tầng tối ưu để đạt độ trễ thấp

#### Tầng A — định giá route của từng người bệnh

- Sinh các sequence hợp lệ cho service group còn lại.
- Nếu số group `≤8`, dùng dynamic programming/label-setting để loại route bị dominated.
- Tính distribution completion time bằng các predictor và forecast tải.
- Giữ top `K` route khả thi, thường `K=3–5`.

#### Tầng B — phân bổ toàn cục điểm đến kế tiếp

- Mỗi cạnh `patient → candidate resource/time bucket` mang chi phí robust.
- Capacity dùng server count, workload, shift, equipment và projected assignment.
- Giải min-cost flow để tránh 100 người cùng chọn một phòng có score tĩnh thấp nhất.
- Khi có ràng buộc phức tạp như nhiều resource đồng thời, time window hoặc paired equipment, chuyển cohort liên quan sang CP-SAT.

### 3.6. Route stability và chống herd effect

Recommendation không nên đổi chỉ vì lợi ích dự báo 30–60 giây. Chỉ replan khi:

```text
new_robust_completion + replan_cost
    < current_robust_completion - replan_margin
```

Khởi tạo đề xuất:

```text
replan_margin = max(3 phút, 10% thời gian còn lại)
```

Ngoại lệ không dùng margin: candidate không còn hợp lệ, cấp cứu, area/resource down, hard policy change.

Mỗi recommendation có `projected_assignment` TTL ngắn để forecast sau đó thấy tải đã được gợi ý. Đây là **soft reservation**, không tự động cho người bệnh quyền chen hàng; queue discipline thật vẫn theo SOP.

---

## 4. Dự báo thời gian chờ, phục vụ và kết quả

### 4.1. Baseline bắt buộc

Trước model mạnh phải có các baseline:

1. **Ticket count**: số nhóm phía trước × duration trung bình.
2. **Workload ahead**:

```text
wait =
  (remaining time của lượt đang phục vụ
   + Σ predicted service time của nhóm phía trước)
  / active_parallel_servers
```

3. **Queueing approximation**: Erlang-C/M/G/c hoặc empirical service-rate theo room/shift khi phù hợp.
4. **Historical quantile** theo `service × room × day-of-week × time bucket`.
5. **Current heuristic**: `queue_wait + travel`.

Nếu model không thắng best baseline trên temporal holdout, không promote.

### 4.2. `M-US2-WAIT` — CatBoost MultiQuantile

#### Dạng dữ liệu

Một row cho mỗi:

```text
(decision_id, encounter_id, service_group_id,
 candidate_resource_id, prediction_time)
```

#### Output

Huấn luyện ba quantile chính:

- `p10`: kịch bản thuận lợi.
- `p50`: ETA trung vị.
- `p90`: ETA bảo thủ dùng trong route/UX.

Các target tách riêng:

- `queue_wait_min`.
- `service_duration_min`.
- `result_tat_min`.
- `remaining_current_service_min`.

Không train trực tiếp một target tổng duy nhất vì cần biết lỗi đến từ queue, service hay result pipeline.

#### Lý do chọn CatBoost đầu tiên

- Category như room/service/staff pool/time bucket có thể dùng trực tiếp.
- Xử lý missing value và interaction tốt.
- Batch inference CPU nhanh, phù hợp 800 candidate rows.
- MultiQuantile cung cấp nhiều quantile trong một artifact.
- Dễ triển khai và rollback hơn deep sequence model.

### 4.3. Censoring và SurvivalAFT

Tại cutoff, nhiều queue episode hoặc service chưa kết thúc. Không được:

- điền median tương lai;
- bỏ toàn bộ record dài đang mở;
- dùng `completed_at` tương lai làm feature.

Hai chiến lược:

1. Model quantile chính chỉ dùng label đã mature theo rule version hóa, báo rõ selection bias.
2. Benchmark CatBoost SurvivalAFT hoặc survival model tương đương với `lower_bound/upper_bound` để tận dụng right-censored sample.

Champion được chọn theo temporal test, calibration và latency; không giả định survival luôn tốt hơn.

### 4.4. `M-US2-LOAD` — Chronos-2 chạy nền

Forecast theo bucket 5 phút cho horizon:

- `15 phút`;
- `30 phút`;
- `60 phút`;
- `120 phút`;
- `240 phút`.

Series/covariate:

- queue joins, arrivals, starts, completions theo room/service pool;
- appointment sắp đến;
- walk-in rate;
- staff/equipment capacity;
- ca trực, ngày trong tuần, giờ, ngày nghỉ;
- planned downtime;
- surge/outbreak mode đã được policy xác nhận.

Chronos-2 không chạy đồng bộ trong mỗi request. Một worker cập nhật forecast mỗi 1–5 phút và lưu quantile vào Redis. Khi forecast stale:

- dùng EWMA/seasonal profile;
- tăng uncertainty;
- có thể chuyển route objective sang p90/p95 bảo thủ.

### 4.5. `M-US2-TRAVEL`

Phần cốt lõi là graph xác định:

```text
building → floor → zone → corridor/elevator/stair → room
```

Mỗi edge có:

- thời gian đi cơ sở;
- accessibility;
- giờ mở;
- closure;
- capacity/congestion;
- elevator/stair restriction.

Travel prediction:

```text
travel_p50 = shortest_accessible_path(base_weight)
travel_p90 = travel_p50 + calibrated_residual(
    time_bucket, congestion, mobility, elevator_state)
```

Không dùng một neural model để tự chọn đường đi trái graph.

### 4.6. Kết hợp distribution

Không cộng `p90_wait + p90_service + p90_travel + p90_TAT`, vì kết quả sẽ quá bảo thủ và không phản ánh dependency/correlation.

Phương án production:

1. Lấy 64–256 sample từ distribution đã calibration cho từng thành phần.
2. Giữ correlation đơn giản theo `room × time bucket` nếu đủ dữ liệu; nếu chưa đủ, dùng residual block bootstrap.
3. Chạy composition/mini-simulation theo route.
4. Lấy `p50`, `p90`, CVaR90 của completion time.

Với 800 candidate rows, phép sampling vectorized này nhỏ hơn đáng kể so với chi phí I/O và vẫn phù hợp SLO.

### 4.7. Calibration và abstention

Mỗi quantile model có calibration slice riêng theo thời gian. Dùng conformalized quantile regression hoặc empirical correction để đạt coverage mục tiêu.

Fallback khi:

- feature bắt buộc thiếu;
- snapshot stale;
- OOD score cao;
- `p90-p10` vượt ngưỡng;
- model/feature/calibrator version không tương thích;
- inference timeout;
- drift/safety alarm đỏ.

UI hiển thị:

- ETA p50/p90;
- last updated;
- confidence `normal/low/fallback`;
- reason code cấu trúc, không dùng lời giải thích tự do từ LLM.

### 4.8. `M-US2-READY` — readiness delay và xác suất có mặt khi được gọi

US2 cần hai output khác nhau:

1. **Regression quantile** `ready_delay_min`: còn bao lâu người bệnh có thể sẵn sàng tại candidate room.
2. **Calibrated classification** `ready_when_called`: xác suất người bệnh có mặt trong grace window nếu gọi tại thời điểm dự kiến.

Thứ tự xử lý:

```text
explicit expected_return_at hợp lệ
  → dùng rule + uncertainty nhỏ đã cấu hình
không có explicit return nhưng có audit/location đủ mới
  → CatBoost MultiQuantile + CatBoostClassifier
thiếu dữ liệu hoặc OOD
  → conservative empirical prior + reminder/fallback
```

Feature P0:

- readiness state và thời gian ở trạng thái hiện tại;
- lần cuối acknowledge hướng dẫn/nhắc quay lại;
- khoảng cách graph còn lại và mobility band;
- source/confidence/freshness của location;
- `temporary_leave_reason`, `expected_return_at`, số lần gia hạn;
- lịch sử missed-call/late-return trong **chính encounter hiện tại**;
- số service group còn lại và độ dài result-wait window;
- thời điểm trong ngày, thời gian từ check-in, meal-window flag;
- thiết bị/app offline và quality flags.

Lịch sử nhiều encounter chỉ là P1 và phải qua fairness/privacy review. Không dùng readiness score để hạ priority, từ chối dịch vụ hoặc trừng phạt người bệnh. Score chỉ giúp chọn thời điểm nhắc/gọi và route ít rủi ro lỡ lượt hơn.

### 4.9. ETA hiển thị phải có điều kiện rõ

API trả tối thiểu:

```json
{
  "queue_wait_if_ready_now_p50_min": 12,
  "queue_wait_if_ready_now_p90_min": 21,
  "ready_delay_p50_min": 8,
  "ready_delay_p90_min": 15,
  "travel_p50_min": 4,
  "expected_service_start_at_p50": "2026-07-18T09:42:00+07:00",
  "expected_service_start_at_p90": "2026-07-18T09:55:00+07:00",
  "probability_ready_when_called": 0.84,
  "readiness_state": "RETURNING",
  "last_observation_age_sec": 18
}
```

`queue_wait_if_ready_now` trả lời đúng câu hỏi vận hành “nếu tôi đến xếp hàng ngay thì còn bao lâu”. `expected_service_start_at` kết hợp readiness + travel + queue nhưng không che nguồn delay.

---

## 5. Xếp hạng bác sĩ và tối ưu route

### 5.1. Eligibility bác sĩ

Candidate doctor chỉ tồn tại khi:

- đúng specialty và scope;
- đang trong shift, không absent/break/down;
- room phù hợp;
- còn capacity trong horizon;
- policy continuity/language/gender preference hợp lệ nếu bệnh viện cho phép;
- không bị khóa bởi emergency duty hoặc nhiệm vụ khác.

### 5.2. Cost bác sĩ

Ví dụ cost cho candidate `patient i → doctor d`:

```text
cost(i,d) =
    a × p90_time_to_enter_room
  + b × p90_consultation_completion
  + c × projected_overtime_d
  + d × workload_imbalance_after_assignment
  + e × continuity_penalty
  + f × patient_preference_penalty
```

`continuity_penalty` bằng 0 cho bác sĩ đang theo dõi ca nếu giữ continuity được policy ưu tiên; nhưng hard cap workload vẫn thắng.

### 5.3. Ranker học máy chỉ mở sau exposure log

Không dùng lựa chọn lịch sử làm ground truth “bác sĩ/phòng tốt nhất” nếu không biết:

- người bệnh đã được thấy candidate nào;
- candidate ở vị trí nào;
- heuristic cũ đã bias display ra sao;
- capacity lúc đó;
- override reason.

Giai đoạn đầu xếp hạng bằng utility đã định nghĩa. Chỉ benchmark CatBoostRanker/YetiRank khi decision log có full candidate exposure. Offline policy evaluation phải xử lý position/logging bias; nếu policy cũ xác định hoàn toàn thì không được bịa propensity.

### 5.4. Min-cost flow cho next destination

Mạng flow khái niệm:

```text
source
  → patient nodes (mỗi patient cần 1 assignment)
  → candidate resource/time-bucket nodes
  → capacity nodes
  → sink
```

Edge cost bao gồm:

- robust completion time;
- travel;
- result dependency;
- projected congestion;
- route change;
- workload/overtime;
- fairness soft penalty.

Hard capacity nằm ở node/edge capacity. Với bài toán assignment đơn giản, min-cost flow thường nhanh hơn CP-SAT.

### 5.5. CP-SAT chỉ cho phần cần thiết

Dùng CP-SAT khi có:

- một dịch vụ cần đồng thời máy + technician + room;
- time window/chuẩn bị phức tạp;
- paired/multi-resource;
- batch service;
- constraint logic không biểu diễn gọn bằng flow;
- cần tối ưu nhiều bước đồng thời trong rolling horizon.

Solver nhận time limit. Nếu không tìm được nghiệm tốt trong `500 ms`:

1. dùng incumbent hợp lệ nếu có;
2. nếu không có, dùng min-cost flow/heuristic;
3. không bao giờ trả candidate vi phạm rule.

### 5.6. Không dùng reinforcement learning trong pilot

RL có thể được nghiên cứu **chỉ trong simulator**, nhưng không phải lựa chọn production ban đầu vì:

- cần exploration và dễ tác động trực tiếp người bệnh;
- reward khó biểu diễn đầy đủ safety/fairness;
- môi trường thay đổi khi chính policy điều hướng tải;
- khó off-policy evaluation nếu logging policy không có propensity;
- hard constraint và rollback khó chứng minh hơn solver xác định.

Nếu sau này nghiên cứu safe RL, output vẫn phải đi qua eligibility/constraint shield và phải thắng solver trên simulator + shadow + prospective validation.

---

## 6. Vòng quyết định online

### 6.1. Trình tự xử lý

```text
1. Nhận event và cập nhật state bằng transaction/idempotency key.
2. Tính impact set: người bệnh, queue, resource và route nào bị ảnh hưởng.
3. Kiểm tra watermark/freshness; nếu không đạt thì fallback.
4. Sinh candidate bằng eligibility/policy engine.
5. Build point-in-time feature cho toàn candidate theo batch.
6. Chạy wait/service/TAT/travel predictor và lấy cached load forecast.
7. Calibrate, kiểm tra OOD và uncertainty.
8. Tạo top route từng người bệnh bằng DP/RCSP.
9. Giải global next-destination allocation bằng min-cost flow;
   chuyển subproblem phức tạp sang CP-SAT có time limit.
10. Áp dụng stability/replan margin và projected assignment.
11. Ghi decision/exposure log trước khi trả response.
12. UI cho phép xác nhận, chọn candidate khác hoặc override.
13. Khi outcome chín, join lại decision để monitoring/train.
```

### 6.2. Pseudocode tham khảo

```python
async def recommend_us2(event_or_request):
    state = online_state.read_consistent_snapshot()

    if state.is_stale() or not state.contract_compatible():
        return heuristic_fallback(reason="STALE_OR_INCOMPATIBLE_STATE")

    affected = impact_graph.resolve(event_or_request, state)
    candidates = eligibility.build_candidates(affected, state)

    if candidates.has_empty_required_set():
        return exception_workflow(reason="NO_ELIGIBLE_RESOURCE")

    features = feature_builder.batch_build(candidates, state)
    distributions = predictors.predict(features)
    distributions = calibrator.apply(distributions)

    if risk_guard.requires_fallback(features, distributions):
        return heuristic_fallback(reason=risk_guard.reason())

    patient_routes = route_dp.top_k(distributions, candidates, state)
    allocation = min_cost_flow.solve(patient_routes, state, timeout_ms=300)

    if allocation.requires_complex_solver:
        allocation = cp_sat.refine(
            allocation,
            patient_routes,
            state,
            timeout_ms=500,
        )

    safe_allocation = policy.apply_stability_and_reservations(allocation, state)
    audit.write_decision_before_response(safe_allocation, features, distributions)
    return safe_allocation
```

Đoạn trên chỉ mô tả boundary; implementation thật phải tách module và không đặt toàn bộ logic trong một handler.

### 6.3. Heuristic fallback production

Fallback phải đủ tốt để vận hành độc lập:

```text
predicted_work_ahead =
    remaining_active_work
  + Σ robust_duration(group phía trước)
  + projected_assignment_work

queue_wait = predicted_work_ahead / max(active_servers, 1)

fallback_score =
    queue_wait
  + accessible_travel_time
  + result_dependency_penalty
  + overload_penalty
  + replan_penalty
```

- `robust_duration` lấy historical p70/p80 theo service/resource/shift nếu model không dùng được.
- Nếu resource down, candidate bị loại; không cộng một penalty hữu hạn rồi vẫn có thể được chọn.
- Nếu toàn bộ resource cùng loại down, hệ thống chuyển workflow ngoại lệ cho nhân viên, không bịa ETA.

### 6.4. Reason code

Reason code nên là enum version hóa:

- `LOWER_P90_WAIT`.
- `EARLIER_ALL_RESULTS_READY`.
- `SHORTER_ACCESSIBLE_TRAVEL`.
- `CONTINUITY_OF_CARE`.
- `LOWER_PROJECTED_OVERLOAD`.
- `CURRENT_ROUTE_STILL_STABLE`.
- `RESOURCE_BECAME_UNAVAILABLE`.
- `SURGE_MODE_CONSERVATIVE_ROUTE`.
- `HEURISTIC_FALLBACK`.
- `LOW_CONFIDENCE_REVIEW_REQUIRED`.

Không dùng SHAP hoặc LLM để tạo giải thích nhân quả cho người bệnh. SHAP có thể dùng nội bộ để debug model, không phải bằng chứng “vì sao” ở cấp chính sách.

---

## 7. Xử lý ngoại lệ và resilience

### 7.1. Nguyên tắc chung

Sự cố là **thay đổi state/constraint**, không phải feature mềm để model tự đoán. Khi sự cố được xác nhận:

1. Cập nhật availability/capacity ngay.
2. Invalidate projected assignment và recommendation liên quan.
3. Replan cohort bị ảnh hưởng.
4. Bảo toàn queue priority/arrival time theo SOP.
5. Thông báo nhân viên và người bệnh bằng reason code rõ.
6. Ghi incident ID để đánh giá hậu quả và train scenario sau này.

### 7.2. Ma trận ngoại lệ

| Tình huống | Phát hiện/nguồn sự thật | Thay đổi hard state | Hành động online | Fallback/guardrail |
| --- | --- | --- | --- | --- |
| Thiết bị hỏng | Kỹ thuật viên/CMMS/health signal xác nhận | `equipment.available=false`, capacity giảm hoặc bằng 0 | Loại resource; replan người chưa vào; ca đang làm dở theo SOP transfer/retry | Không dự đoán “vẫn dùng được”; nếu không có backup, mở exception workflow và ETA unavailable. |
| Bác sĩ vắng mặt | Shift/attendance/ops event | Doctor không còn eligible; capacity pool giảm | Reassign queue chưa bắt đầu; giữ ca đang khám nếu an toàn; ưu tiên continuity có giới hạn | Bảo toàn thứ tự/priority; theo dõi overload và overtime. |
| Cấp cứu đến | Triage event do người có quyền xác nhận | Priority band/capacity reserve thay đổi | Preempt/reserve theo SOP; replan cohort bị ảnh hưởng nhưng áp dụng stability cho cohort còn lại | AI không tự triage; 0 urgent SLA violation. |
| Bùng dịch/tăng đột biến | Ops bật surge mode hoặc detector cảnh báo và người có quyền xác nhận | Arrival regime, reserve capacity, overflow resource, pathway separation | Dùng forecast/p90-p95 bảo thủ; tăng buffer; kích hoạt overflow route | OOD/uncertainty cao → fallback/surge heuristic; không tự mở phòng không hợp lệ. |
| Phòng/khu vực đóng | Facilities/ops event | Room/graph edge unavailable | Recompute accessible path và resource candidate | Nếu mất đường tiếp cận, yêu cầu hỗ trợ trực tiếp. |
| Thang máy hỏng | Facilities event | Accessible edges thay đổi | Route người cần xe lăn qua thang máy khác; tăng travel p90 | Không gợi ý cầu thang cho profile không phù hợp. |
| Nhân viên nghỉ giữa ca | Shift state | Temporary capacity giảm | Forecast queue cập nhật; tránh gợi ý dồn hàng | Dùng lịch nghỉ known-future covariate. |
| Service kéo dài bất thường | `service_started` lâu hơn p90 | Remaining-work distribution cập nhật | Recompute queue wait; có thể chuyển người chưa đến sang resource khác | Không đổi route người đã gần tới nếu lợi ích không vượt margin. |
| Lỡ lượt/vắng mặt | Queue event | Episode/requeue thay đổi | Cấp episode mới theo SOP; ETA tính lại | Không xóa chỉ định; lưu missed-call reason. |
| Người bệnh đi ăn sáng/đi vệ sinh/tạm rời hành trình | Người bệnh tự khai báo, nhân viên xác nhận hoặc availability event | `readiness_state=TEMPORARILY_UNAVAILABLE`; có thể có `expected_return_at` | Không coi là ready trong queue; tính reminder/return window; optimizer có thể phục vụ candidate khác | Không hạ priority hay quy thành hospital wait; luôn cho phép quay lại theo SOP. |
| Người bệnh quay lại sớm/muộn hơn dự kiến | `patient_returned`/location/manual confirmation | Readiness và candidate arrival được cập nhật | Recompute `ready_delay` và call order trong policy hợp lệ | Tránh ping-pong; route chỉ đổi khi lợi ích vượt margin. |
| App/điện thoại mất kết nối | App heartbeat/notification audit | Observation trở nên stale; readiness chuyển `UNKNOWN`, không tự thành absent | Dùng QR/kiosk/staff/manual source nếu có; tăng uncertainty hoặc fallback | Không kết luận người bệnh bỏ đi chỉ vì offline. |
| Người bệnh đi sai đường | Movement graph/zone event hoặc nhân viên xác nhận | Travel episode có detour; current node cập nhật | Chỉ đường lại từ node hiện tại, cập nhật ETA | Không gán toàn bộ detour thành slow mobility; không đổi priority. |
| Người bệnh đi chậm/cần hỗ trợ | Profile hoặc nhân viên cập nhật | Accessible path/mobility multiplier | Recompute travel và route | Mobility là constraint/benefit, không là lý do giảm access. |
| Event/clock lỗi | Contract monitor | Snapshot invalid | Dừng model path, dùng fallback từ state hợp lệ gần nhất hoặc ops manual | Không suy duration từ timestamp đảo. |
| Model service lỗi | Health/timeout | Model unavailable | Dùng heuristic ngay, queue transaction vẫn hoạt động | Circuit breaker; không retry đồng bộ kéo dài request. |
| Redis/cache lỗi | Health/mismatch | Online state unavailable | Rebuild hoặc query source-of-truth cho scope nhỏ; fallback | Không phục vụ recommendation từ snapshot không xác định watermark. |
| Forecast load stale | Freshness monitor | Load uncertainty tăng | Dùng current queue + EWMA/seasonal baseline | Gắn `STALE_LOAD_FORECAST`; objective bảo thủ hơn. |
| Nhiều người nhận cùng gợi ý | Projected assignment monitor | Projected load tăng | Min-cost flow lần sau phân tán; soft reservation TTL | Không dùng score độc lập từng người. |

### 7.3. Surge mode cho bùng dịch

`SURGE_MODE` là policy version hóa, có các mức như `NORMAL`, `ELEVATED`, `SEVERE`. Khi bật:

- tăng capacity buffer cho urgent/unplanned demand;
- chuyển optimizer từ expected completion sang trọng số CVaR/p90-p95 cao hơn;
- giảm replan margin nếu resource trở nên quá tải;
- bật overflow room/resource đã được phê duyệt;
- thay đổi cohort/luồng cách ly nếu SOP quy định;
- forecast sử dụng regime flag nhưng model không tự tạo SOP;
- dashboard hiển thị uncertainty/fallback tăng;
- mọi thay đổi mode có actor, reason và thời điểm hiệu lực.

### 7.4. Stop rule

Rollback toàn US2 về heuristic nếu có một trong các điều kiện:

- bất kỳ hard-constraint violation;
- candidate sai room/service/staff/shift;
- snapshot point-in-time không tái tạo được;
- model/feature version mismatch;
- p95 latency vượt release limit liên tiếp;
- coverage/calibration hoặc subgroup harm vượt stop margin;
- fallback không hoạt động trong diễn tập;
- data contamination hoặc direct identifier lọt feature/audit ngoài policy.

Rollback phải không làm gián đoạn thao tác join/call/start/complete của queue.

---

## 8. Data contract cho US2

### 8.1. Nguyên tắc point-in-time

Mỗi feature có tối thiểu:

- `event_time`: thời điểm sự kiện xảy ra.
- `available_time`: thời điểm hệ thống thực sự biết dữ liệu.
- `source_system`.
- `schema_version`.
- `quality_flag`.

Feature tại `prediction_time = t` chỉ được lấy khi:

```text
event_time <= t AND available_time <= t
```

Không dùng dữ liệu cập nhật muộn nhưng mang timestamp quá khứ nếu tại lúc quyết định nó chưa tồn tại.

### 8.2. Event tối thiểu

#### Người bệnh và hành trình

- `encounter_checked_in`.
- `priority_confirmed`.
- `route_recommended`.
- `route_selected`.
- `location_departed`.
- `location_arrived`.
- `encounter_completed`.

#### Queue episode

- `queue_joined`.
- `patient_called`.
- `patient_missed_call`.
- `service_entered`.
- `queue_left`.
- `queue_rejoined`.

#### Service và result

- `service_started`.
- `service_performed`.
- `specimen_collected` khi áp dụng.
- `result_received`.
- `result_validated`.
- `result_released`.
- `dependency_ready`.

#### Resource

- `staff_shift_started/ended`.
- `staff_break_started/ended`.
- `staff_unavailable/available`.
- `equipment_down/up`.
- `room_opened/closed`.
- `capacity_changed`.
- `graph_edge_closed/opened`.
- `surge_mode_changed`.

### 8.2.1. Event envelope cho audit từng action

Mọi event hành trình dùng một envelope append-only thống nhất:

| Nhóm | Trường bắt buộc |
| --- | --- |
| Identity | `event_id`, `encounter_id`, `journey_step_id`, `service_group_id`, `queue_episode_id`, `decision_id`, `action_id` khi áp dụng |
| Time | `event_time`, `observed_at`, `available_time`, `ingested_at`, timezone, `clock_source` |
| Actor/source | `actor_type`, `actor_id_pseudo`, `source_type`, `source_device_id_pseudo`, `source_system` |
| State | `event_type`, `status_before`, `status_after`, `reason_code`, `expected_return_at` |
| Location | `node_id`, `zone_id`, `room_id`, `location_source`, `location_confidence`, `observation_age_sec` |
| Quality | `schema_version`, `quality_flags`, `correlation_id`, `causation_id`, `idempotency_key`, `is_synthetic` |

Event tối thiểu bổ sung:

- `route_instruction_shown`, `route_instruction_acknowledged`;
- `departed_location`, `zone_entered`, `zone_exited`, `arrived_location`;
- `temporary_leave_started`, `temporary_leave_extended`, `temporary_leave_ended`;
- `return_reminder_sent`, `return_reminder_acknowledged`;
- `queue_call_acknowledged`, `patient_not_ready`, `patient_returned`;
- `location_observation_received`, `location_became_stale`;
- `patient_action_corrected`, `staff_manual_presence_confirmed`;
- `app_went_offline`, `app_reconnected`.

Không dùng một event `movement` chung cho tất cả tình huống. `departed_location → arrived_location` tạo một movement episode; `temporary_leave_started → ended` tạo self-delay episode; `queue_joined → service_started` tạo queue episode. Mỗi episode có ID riêng để requeue/replan không trộn nhãn.

### 8.2.2. Audit correction và bất biến

Sensor hoặc thao tác con người có thể sai. Correction không update/xóa event cũ mà ghi event mới chứa `corrects_event_id`, actor, lý do và giá trị thay thế. State reducer chọn phiên bản hiệu lực; raw log vẫn giữ nguyên để audit. Duplicate event được xử lý bằng `idempotency_key`, còn event đến muộn được sắp theo `event_time` nhưng chỉ trở thành feature online từ `available_time`.

### 8.3. Bảng/stream mới cần có

| Contract | Mục đích | Trường chính |
| --- | --- | --- |
| `queue_episodes` | Tách từng lần vào/requeue | episode ID, queue/resource, joined/called/entered/left, number, priority, reason. |
| `resource_state_events` | Availability/capacity theo thời gian | resource, type, old/new state, effective time, actor, incident. |
| `staff_presence_events` | Ca trực thực tế | staff, pool, room, present/break/absent, effective time. |
| `equipment_state_events` | Hỏng/bảo trì/khôi phục | equipment, service pool, state, capacity impact, repair estimate. |
| `movement_events` | Travel label | from/to node, departed/arrived, mode, assistance, interruption. |
| `decision_exposures` | Candidate và recommendation | decision, candidate set, eligibility, scores, quantiles, position, model/policy version. |
| `decision_actions` | Lựa chọn/override | selected candidate, actor, timestamp, override/opt-out/fallback reason. |
| `decision_outcomes` | Nhãn khi chín | actual wait/service/TAT/travel/completion, censoring, label version. |
| `projected_assignments` | Chống herd effect | resource, patient, expected arrival, workload distribution, TTL/status. |
| `incidents` | Sự cố có cấu trúc | type, severity, scope, start/end, actor/source, policy response. |

### 8.3.1. Ba bảng hành vi bắt buộc

| Bảng | Granularity | Nội dung |
| --- | --- | --- |
| `patient_action_events` | một action/event | Envelope ở §8.2.1; nguồn sự thật cho process mining và audit. |
| `patient_location_observations` | một observation | Node/zone, source, confidence, freshness, raw reference; không dùng trực tiếp nếu chưa qua reducer. |
| `patient_availability_episodes` | một episode đã suy ra | `state`, `start_at`, `end_at`, reason, expected return, confidence, source precedence, censoring. |

Bảng `patient_location_observations` có thể nhận nguồn app/QR/kiosk/staff/RTLS. Với RTLS nhiễu, production có thể dùng HMM/state smoothing trước khi tạo episode; MVP 4 giờ dùng simulator và state reducer xác định, không cài hạ tầng định vị.

### 8.4. Feature cho người bệnh và task

| Nhóm | Feature đề xuất |
| --- | --- |
| Định danh kỹ thuật | Pseudonymous encounter/task/service-group key; site; source; synthetic flag. |
| Trạng thái | Current task/status; current location; selected/locked resource; time in current state; total time in hospital. |
| Dịch vụ còn lại | Service codes đã được bác sĩ chỉ định; group count; compatible resource pools; dependency DAG; readiness; preparation profile. |
| Priority | Priority class và policy version do người có quyền xác nhận; urgent SLA remaining. |
| Mobility | Wheelchair/cane/assistance; accessible-route requirement; walking-speed band; companion flag nếu cần vận hành. |
| Lịch sử hành trình hiện tại | Số phòng đã hoàn tất; số lần replan; missed call/requeue count; actual travel/wait đã trải qua. |
| Preference hợp lệ | Continuity, ngôn ngữ, preferred doctor/location khi có policy; opt-out. |
| Freshness | Event watermark; missing flags; data age; source latency. |

Không dùng diagnosis, result text, prescription, tên, điện thoại hoặc địa chỉ chi tiết cho US2 mặc định.

### 8.4.1. Catalog input theo mức ưu tiên

**P0 — phải có trong MVP 4 giờ và model đầu tiên**

- time/calendar: phút trong ngày, ngày trong tuần, peak/meal window, thời gian từ check-in;
- current journey: task/status hiện tại, số group còn lại, current node, previous node;
- readiness: state, state age, explicit expected return, reason, acknowledgement age;
- mobility: `FAST/NORMAL/SLOW/ASSISTED`, elevator-only, companion flag;
- service complexity: group count, service count, modality mix, expected work units, dependency depth, preparation profile/conflict, long-TAT count;
- queue snapshot: workload phía trước, active server, remaining current service, priority mix;
- resource: shift/capacity, equipment state, planned/unplanned downtime, incident regime;
- location quality: source, confidence, freshness, missing/stale flags;
- projected load: projected assignment count/minutes trong horizon ngắn.

**P1 — thu thập ngay, chỉ bật sau ablation**

- prior encounter punctuality/missed-call aggregates có minimum support;
- corridor/elevator congestion thật;
- result pipeline backlog theo stage;
- staff break likelihood theo lịch đã công bố;
- historical room/service residual theo shift/regime;
- repeated/recollect/rework propensity ở mức service/resource, không ở mức đánh giá cá nhân.

**P2 — research, không nằm trong sprint 4 giờ**

- quỹ đạo RTLS raw và HMM embedding;
- NLP embedding từ ghi chú/triệu chứng;
- camera/audio, Wi-Fi fingerprint raw;
- external weather/event signals;
- deep sequence representation toàn hành trình.

Feature P2 chỉ được mở khi mục đích, privacy, leakage và giá trị tăng thêm được chứng minh. “Càng nhiều input càng tốt” được hiểu là **audit đầy đủ và candidate feature rộng**, không phải nhồi mọi trường vào champion.

### 8.4.2. Độ phức tạp bệnh/dịch vụ nhưng không làm AI lâm sàng

Trước chỉ định, US2 chỉ dùng specialty, visit type và operational flags đã được xác nhận. Sau khi bác sĩ đã chỉ định, hệ thống được phép tính feature dẫn xuất:

```text
service_count
service_group_count
modality_count
expected_work_units
max_dependency_depth
critical_path_expected_min
parallelizable_group_count
preparation_profile_count
preparation_conflict_count
long_result_tat_count
shared_equipment_contention
repeat_or_recollect_flag_when_known
```

Raw diagnosis hoặc dự đoán “bệnh này thường làm nhiều xét nghiệm” không được dùng để tự thay đổi route trước quyết định bác sĩ. Simulator có thể có latent `clinical_pathway_profile` để sinh bundle nhất quán; model chỉ thấy các input hợp lệ tại prediction time.

### 8.5. Feature queue tại prediction time

Đây là nhóm feature quan trọng nhất:

- `groups_ahead_count` theo priority/queue discipline.
- `patients_waiting_total`.
- `oldest_wait_min`.
- `median/p90_current_wait` ở cửa sổ 15/60 phút.
- `active_service_count`.
- `remaining_active_service_p50/p90`.
- `predicted_workload_ahead_p50/p90`.
- Service mix của nhóm phía trước: histogram/count theo service family/duration band.
- Priority mix của nhóm phía trước.
- Số lượt đã gọi nhưng chưa vào.
- Miss/requeue/abandon rate 15/60 phút.
- Join/call/start/complete rate 5/15/60 phút.
- Queue growth slope và acceleration.
- Projected assignment count/workload theo arrival bucket.
- Scheduled arrivals 15/30/60 phút.
- Forecast walk-in/arrival p50/p90 15/30/60/120/240 phút.
- Capacity hiện tại và known-future capacity.
- Batch cutoff/processing cycle nếu phòng làm theo batch.

Chỉ lưu snapshot tại prediction time; không reconstruct bằng aggregate cuối ngày.

### 8.6. Feature resource, bác sĩ và thiết bị

- Resource type, room, floor, zone, service capability/version.
- Số server/quầy/máy đang active.
- Staff pool on-shift, present, break, absent.
- Remaining work của ca đang phục vụ.
- Scheduled break/shift end trong horizon.
- Expected workload phút theo 15/30/60 phút.
- Utilization 5/15/60 phút.
- Overtime risk.
- Planned downtime và thời điểm kết thúc.
- Equipment state, last state change, degraded capacity.
- Repair ETA do hệ thống/nhân viên nhập; không để model tự tuyên bố thiết bị an toàn.
- Result pipeline backlog: collected/received/analyzing/waiting-validation.
- Continuity flag với bác sĩ.
- New/rare resource flag và pooled fallback ID.

### 8.7. Feature graph và di chuyển

- Current node và candidate node.
- Shortest accessible distance/time.
- Số lần đổi tầng.
- Elevator/stair requirement.
- Graph closure/version.
- Congestion theo corridor/elevator bucket.
- Mobility multiplier.
- Time-of-day.
- Assistance availability.
- `travel_data_quality` và thời điểm đo gần nhất.

### 8.8. Feature calendar và regime

- Local timestamp, business day, day-of-week, time bucket.
- Holiday/working-day flag.
- School/seasonal period nếu có bằng chứng ảnh hưởng tải.
- Appointment load đã biết.
- Weather chỉ được dùng ở load forecast khi đánh giá ablation chứng minh có ích; không mặc định thêm vì “càng nhiều càng tốt”.
- `surge_mode`, outbreak campaign hoặc planned event do policy xác nhận.
- Recent demand regime/shift change.

### 8.9. Trường chỉ dùng fairness/audit

Các trường nhạy cảm hoặc có nguy cơ proxy phải nằm ở audit store riêng:

- age band;
- sex/gender khi hợp pháp và cần thiết;
- region/distance band;
- language/digital access;
- disability/mobility subgroup;
- appointment/walk-in channel.

Mobility/accessibility cụ thể có thể là hard/soft constraint để giảm gánh nặng. Các thuộc tính còn lại không tự động trở thành training feature chỉ vì được thu thập.

### 8.10. Label specification

| Label | Công thức/source of truth | Missing/censoring | Loại trừ |
| --- | --- | --- | --- |
| `queue_wait_min_v1` | `entered_room_at - queue_joined_at` trong cùng episode | Right-censored nếu chưa vào tại cutoff | Episode test/duplicate, timestamp đảo, requeue không có ID. |
| `service_duration_min_v1` | `service_performed/completed - service_started` theo contract service | Right-censored nếu chưa hoàn tất | Thời gian chờ result không trộn vào active service. |
| `remaining_service_min_v1` | `service_end - prediction_time` cho ca đang chạy | Censored tại cutoff | Snapshot sau completion hoặc clock lỗi. |
| `result_tat_min_v1` | `result_released - specimen_collected/service_performed` | `unavailable`, không suy từ timestamp giả | Repeat/recollect tạo episode mới. |
| `travel_min_v1` | `arrived_next_location - departed_previous_location` | Missing nếu thiếu một đầu | Loại đoạn có service/queue xen giữa không tách được. |
| `all_results_ready_min_v1` | `all_results_ready_at - decision_time` | Censored nếu chưa đủ kết quả | Dependency/catalog không version. |
| `visit_remaining_min_v1` | `encounter_completed - prediction_time` | Right-censored | Encounter multi-day/abandoned tách label riêng. |
| `route_selected_v1` | Candidate thực tế được chọn trong full exposure set | Không dùng nếu exposure log thiếu | UI default/position không được ghi. |
| `route_override_v1` | Có chọn khác recommendation và reason | Missing reason báo riêng | Không gán “không tuân thủ” khi UI lỗi. |
| `resource_overtime_min_v1` | Work end thực tế - scheduled end | Pending đến cuối shift | Shift/attendance không chuẩn. |

### 8.10.1. Label bổ sung để không trộn lỗi bệnh viện và hành vi người bệnh

| Label ID | Công thức/source | Censoring và lưu ý |
| --- | --- | --- |
| `queue_wait_if_ready_min_v1` | `service_started_at - max(queue_joined_at, ready_at_destination_at)` | Chỉ tính khoảng người bệnh đã ready; phần tạm rời queue tách riêng. |
| `active_travel_min_v2` | tổng duration movement episode hợp lệ trên graph | Loại pause/self-delay; missing observation tạo interval/unknown. |
| `patient_ready_delay_min_v1` | `ready_at_destination_at - prediction_time` | Right-censored nếu chưa ready tại cutoff. |
| `patient_self_delay_min_v1` | tổng availability episode `TEMPORARILY_UNAVAILABLE` trong step | Reason riêng; không dùng để quy trách nhiệm hay hạ priority. |
| `unknown_gap_min_v1` | elapsed không được movement/queue/service/self-delay cover | Là data-quality label; tỷ lệ cao làm run fail gate. |
| `ready_when_called_v1` | có mặt trong `call_time + grace_window` | Pending đến hết grace; hospital-caused late call không biến thành patient miss. |
| `call_ack_delay_min_v1` | acknowledgement time − call/reminder time | Missing/censored phân biệt app offline và no response. |
| `resource_idle_due_patient_absence_min_v1` | khoảng resource đủ điều kiện nhưng người được gọi chưa ready và không có người khác được phục vụ | Phải dựa trên resource timeline, không suy từ khoảng trống log đơn thuần. |
| `hospital_caused_wait_min_v1` | tổng episode `READY_IN_QUEUE` chưa được phục vụ do resource/queue | Tách closure, priority preemption và incident reason. |
| `service_start_clock_error_min_v1` | predicted start timestamp − actual start timestamp | Báo signed error, MAE và underestimation tail. |

Mỗi label builder phải chứng minh conservation:

```text
step_elapsed ≈ active_travel + hospital_wait + self_delay + service + known_other + unknown_gap
```

Sai số conservation vượt tolerance hoặc `unknown_gap` quá lớn làm row bị gắn low-quality, không được impute mù.

### 8.11. Decision/exposure log bắt buộc

Mỗi decision ghi trước khi trả API:

```text
decision_id
prediction_time
site / encounter / service_group pseudonymous keys
full candidate set
eligibility result and reason
feature view/version/hash/watermark
missing/OOD/staleness flags
model/checkpoint/calibrator versions
raw and calibrated distributions
load forecast version
policy/constraint/graph/solver versions
objective weights
optimality gap / timeout
recommendation and reason codes
projected assignment TTL
latency breakdown
```

Sau action/outcome bổ sung:

```text
shown position
selected candidate
actor and timestamp
override/opt-out/fallback reason
actual queue/service/TAT/travel/completion
label version and maturity time
censoring/exclusion
incident IDs affecting outcome
```

Không có candidate exposure log thì không được tuyên bố ranker học được “lựa chọn tối ưu”.

### 8.12. Leakage test

Pipeline CI phải có:

- Future-sentinel columns cố ý chứa thông tin tương lai và test phải phát hiện/loại.
- Assertion `available_time <= prediction_time`.
- Không dùng `completed_at`, final result, cuối ngày load hoặc incident outcome tương lai.
- Scaler/encoder fit train only.
- Group split theo encounter/patient.
- Synthetic generator chỉ thấy real-train.
- Same feature transformation artifact giữa training và serving.

---

## 9. Sinh dữ liệu cho US2

### 9.1. Mục tiêu đúng của synthetic data

Synthetic data dùng để:

- kiểm thử state machine và data contract;
- tạo đủ tình huống queue/route/sự cố cho integration và stress test;
- khởi tạo pipeline/model challenger trước khi có dữ liệu thật;
- kiểm tra optimizer dưới nhiều regime;
- augment train **chỉ khi** real temporal holdout chứng minh có lợi.

Synthetic data không dùng để:

- tuyên bố model hiệu quả ngoài đời;
- đánh giá fairness/safety production;
- thay real validation/test;
- để một LLM tự bịa wait/service/TAT label.

### 9.2. Simulator là nguồn sự thật của nhãn

Dùng discrete-event simulation bằng SimPy hoặc engine tương đương. Simulator phải thực thi cùng taxonomy/state machine với application:

```mermaid
flowchart LR
    A[Scenario manifest + random seed] --> B[Calendar and arrival generator]
    C[Patient/service covariates] --> D[Discrete-event simulator]
    B --> D
    E[Staff/shift/capacity] --> D
    F[Equipment failure/repair] --> D
    G[Hospital graph and mobility] --> D
    H[Queue discipline and priority SOP] --> D
    I[Incident schedule] --> D
    D --> J[Raw event log]
    J --> K[Same label builder as real data]
    J --> L[Point-in-time snapshot builder]
    K --> M[Training labels]
    L --> N[Candidate feature rows]
    M --> O[Constraint/fidelity/utility audit]
    N --> O
    O -->|pass| P[Versioned synthetic dataset]
    O -->|fail| Q[Reject scenario/batch]
```

Điểm bắt buộc: simulator chỉ sinh **event**. Feature/label được build bằng cùng code với dữ liệu thật. Nhờ vậy simulator cũng kiểm thử pipeline.

### 9.3. Mô hình arrival

#### Appointment

- Số lịch theo `specialty × day × time bucket`.
- Check-in early/on-time/late distribution.
- Cancellation/no-show riêng.
- Grace period và reschedule theo policy version.

#### Walk-in

Baseline bằng non-homogeneous Poisson process:

```text
lambda = f(day_of_week, time_bucket, specialty, season, regime)
```

Để mô phỏng burst/bùng dịch, dùng Markov-modulated Poisson process hoặc regime multiplier:

- `NORMAL`.
- `PEAK`.
- `OUTBREAK_ELEVATED`.
- `OUTBREAK_SEVERE`.

Regime có duration, transition probability và tương quan với staff absence/resource pressure. Chronos-2 có thể sinh trajectory candidate cho arrival, nhưng trajectory đó chỉ là input scenario cho simulator.

### 9.4. Sinh service mix và dependency

- Service group được sinh có điều kiện theo specialty/scenario template đã được SME duyệt.
- Không cần sinh chẩn đoán chi tiết để train US2.
- Mỗi service có resource capability, preparation profile, duration family, result pipeline và dependency.
- Same-room grouping chỉ khi service point/resource pool + preparation + readiness tương thích.
- Có route một phòng, nhiều phòng, parallel-ready, sequential dependency và quay lại bác sĩ.

### 9.5. Phân phối service time

Không dùng thời gian cố định hoặc event cách đều. Gợi ý:

```text
log(service_duration) =
    base(service_family, resource_pool)
  + random_effect(staff_pool)
  + random_effect(day/shift)
  + load_effect
  + incident_effect
  + noise_heavy_tail
```

Có thể dùng lognormal/gamma/mixture distribution, fit từ real-train khi có dữ liệu. Domain randomization thay đổi mean, variance, tail và correlation giữa các simulation run để model không chỉ học một công thức simulator.

### 9.6. Result TAT

Mô phỏng theo stage thay vì một random number đơn:

```text
performed/collected
→ transport/received
→ queue at analyzer/resource
→ processing
→ validation
→ released
```

Mỗi stage có capacity, batch rule, failure/repeat và staff availability. Điều này cho phép route optimizer học rằng đi một phòng có result chậm trước có thể giúp đủ kết quả sớm hơn.

### 9.7. Staff và bác sĩ

Simulator cần:

- shift, break, late arrival, early leave;
- planned leave và unplanned absence;
- skill/resource pool eligibility;
- service time random effect có shrinkage, không gắn “bác sĩ tốt/xấu”;
- emergency reassignment;
- overtime và workload outcome.

### 9.8. Thiết bị

- Planned maintenance.
- Random failure: exponential/Weibull time-to-failure tùy dữ liệu.
- Repair duration: lognormal/gamma/empirical bootstrap.
- Degraded capacity thay vì chỉ up/down.
- Shared equipment giữa nhiều room.
- Repeat/recollect do lỗi.
- Failure trong lúc service đang chạy và transfer/retry policy.

### 9.9. Di chuyển

- Graph nhiều tầng/khu.
- Edge time có congestion và time bucket.
- Elevator queue có capacity.
- Mobility multiplier và accessible route.
- Area/elevator closure.
- Người bệnh dừng/đi sai đường ở tỷ lệ cấu hình, nhưng phải có event rõ để không trộn vào travel label sạch.

### 9.9.1. Hybrid DES + patient behavior agent

SimPy quản lý resource/queue/interrupt; mỗi người bệnh có một behavior profile điều khiển các action giữa các service:

| Trục hành vi | Giá trị synthetic tối thiểu |
| --- | --- |
| Tốc độ | `FAST`, `NORMAL`, `SLOW`, `ASSISTED` |
| Hiểu đường | quen đường, cần hướng dẫn, đi sai một nhánh rồi quay lại |
| Sẵn sàng | đi tiếp ngay, ăn sáng, đi vệ sinh, gọi điện, chờ người thân, ra ngoài tạm thời |
| Kết nối | online, notification chậm, app offline, không acknowledge |
| Route behavior | làm theo gợi ý, chọn alternative hợp lệ, ngại đổi route, quay lại muộn |
| Clinical pathway | đơn giản, nhiều xét nghiệm, nhiều imaging, dependency sâu, long-TAT, preparation conflict |

Behavior không được sinh bằng cách cộng một noise độc lập duy nhất. Nó tạo event/episode thực: `temporary_leave_started`, reminder, return, movement, queue join, missed call. Nhờ vậy cùng label builder production có thể phân rã đúng thời gian.

Các phân phối phải có overlap để model không đọc trực tiếp một flag rồi suy ra duration. Ví dụ `SLOW` ảnh hưởng hệ số travel nhưng vẫn có noise theo congestion; `BREAKFAST` có xác suất quay lại sớm/trễ và có thể được người bệnh khai báo hoặc không khai báo.

### 9.9.2. Sinh độ phức tạp hành trình

Simulator chọn latent `clinical_pathway_profile`, sau đó sinh bundle đã được bác sĩ “chỉ định” trong dữ liệu synthetic:

- `SIMPLE_CONSULT_ONLY` hoặc 1 group ngắn;
- `LAB_LIGHT` / `LAB_HEAVY`;
- `IMAGING_LIGHT` / `IMAGING_HEAVY`;
- `MULTIMODAL_PARALLEL`;
- `DEPENDENCY_DEEP`;
- `LONG_RESULT_CRITICAL_PATH`;
- `PREPARATION_CONFLICT`;
- `REPEAT_OR_RECOLLECT`.

Profile chỉ là cơ chế sinh ground truth. Predictor dataset không nhận latent profile; nó nhận các service/dependency/preparation feature đã biết tại prediction time.

### 9.10. Queue discipline

Simulator phải hỗ trợ:

- FCFS trong priority band.
- Priority/preemption theo SOP.
- Appointment grace.
- Missed call và requeue episode.
- Multiple parallel servers.
- Batch processing.
- Soft projected assignment/reservation.
- Người bệnh override recommendation.
- Abandon/leave queue tách label.

### 9.11. Incident scenario packs

Mỗi pack có manifest, seed và expected invariant:

| Pack | Biến thiên chính | Invariant/gate |
| --- | --- | --- |
| `NORMAL_DAY` | tải thấp–trung bình, không sự cố | Model/solver thắng baseline mà không tăng replan. |
| `MORNING_PEAK` | arrival burst 07:00–11:00 | Không dồn quá mức một resource. |
| `DEVICE_FAILURE` | một/nhiều máy down giữa ca | 0 assignment mới vào resource down; cohort bị ảnh hưởng được replan. |
| `DOCTOR_ABSENCE` | bác sĩ vắng đầu ca/giữa ca | 0 candidate absent; continuity được giữ khi khả thi; workload không vượt cap. |
| `URGENT_BURST` | nhiều urgent arrivals trong 5–15 phút | Urgent SLA ưu tiên; non-urgent harm trong margin đã duyệt. |
| `OUTBREAK_SURGE` | arrival 1,5–3×, staff absence tương quan | Surge mode/fallback hoạt động; uncertainty tăng; 0 unsafe candidate. |
| `ELEVATOR_DOWN` | mất accessible path chính | Người cần accessibility không bị gợi ý route không dùng được. |
| `LONG_SERVICE_TAIL` | ca đang làm kéo dài >p99 | ETA cập nhật; không thrash route toàn hệ thống. |
| `STALE_EVENT` | event muộn/đảo timestamp | Contract monitor chặn; model không dùng future data. |
| `MODEL_OUTAGE` | predictor timeout/error | Queue vẫn vận hành; fallback đạt SLO. |
| `CACHE_RESTART` | Redis mất state | Rebuild/fallback, không mất decision/audit. |
| `HERD_EFFECT` | nhiều người nhận cùng candidate tốt | Projected assignment + global allocation phân tán tải. |

Các incident/behavior pack bổ sung bắt buộc:

| Pack | Mục đích |
| --- | --- |
| `BREAKFAST_DELAY` | Người bệnh tạm nghỉ có/không khai báo return time; kiểm tra readiness và không tính thành hospital wait. |
| `RESTROOM_BREAK` | Self-delay ngắn gần thời điểm gọi; kiểm tra reminder/grace/requeue. |
| `LEFT_BUILDING` | Location rời phạm vi, return uncertainty lớn, app có thể offline. |
| `WRONG_WAY` | Movement graph có detour; không gán toàn bộ thành slow mobility. |
| `PHONE_OFF` | Mất acknowledgement nhưng location/manual confirmation có thể vẫn cho biết đang có mặt. |
| `PATIENT_NOT_READY` | Phòng sắp rảnh nhưng người bệnh chưa ready; optimizer phải tránh idle nếu có candidate khác hợp lệ. |
| `MIXED_PATHWAY_COMPLEXITY` | Cùng số người nhưng workload/minutes và dependency khác lớn. |
| `PREPARATION_CONFLICT` | Route nhanh nhất theo wait bị loại vì làm hỏng điều kiện chuẩn bị. |
| `OBSERVATION_GAP` | Event đến muộn/mất tín hiệu; kiểm tra unknown gap, abstention và fallback. |
| `COMPOUND_SHOCK` | Kết hợp patient delay + equipment failure/doctor absence/surge; dùng riêng ở holdout. |

### 9.12. Quy mô synthetic đề xuất

Không có số lượng universal. Cho dự án này có thể dùng ba profile:

| Profile | Quy mô gợi ý | Mục đích |
| --- | --- | --- |
| `smoke` | 30 ngày ảo, ~500 encounter, 1 seed | Giữ tương thích seed hiện tại, unit/integration test. |
| `train-demo` | 100–300 ngày ảo, nhiều seed, khoảng 20.000–100.000 encounter | Benchmark model/pipeline; tạo đủ service/resource/incident combination. |
| `stress-replay` | Hàng trăm–hàng nghìn run ngắn theo incident pack | Đánh giá solver, SLO, invariant và tail risk. |

Số candidate row có thể lớn gấp nhiều lần encounter. Cần deduplicate snapshot tương đương và kiểm soát sample weight để peak regime không lấn át normal regime.

### 9.13. TabDiff, REaLTabFormer và TimeDP

- **TabDiff**: sinh bảng mixed-type như profile tổng hợp, appointment attribute, mobility, channel và preference; hard constraint vẫn do validator.
- **REaLTabFormer**: sinh quan hệ `patient → appointment → encounter → task` khi đã có đủ real-train de-identified; PK/FK/cardinality phải đạt 100%.
- **TimeDP**: challenger để sinh trajectory/residual time-series sau khi có real series đủ dài; simulator vẫn nắm state transition.
- **LLM**: chỉ dùng thiết kế scenario/taxonomy hoặc text demo không PHI; không tạo nhãn queue/service/result.

### 9.14. Đánh giá synthetic

Mỗi batch phải qua:

1. **Schema/logic**: 100% PK/FK/enum/range/state/dependency/time-order hợp lệ.
2. **Queue conservation**: số vào/ra/đang chờ khớp; không phục vụ người chưa vào queue.
3. **Capacity**: không có số service đồng thời vượt capacity trừ khi scenario cố ý và được gắn incident.
4. **Distribution**: duration/inter-arrival/TAT/tail/peak và transition matrix so với real-train hoặc scenario spec.
5. **Coverage**: đủ normal + rare incident; không phóng đại rare case không có manifest.
6. **Diversity**: exact duplicate ngoài row cấu hình = 0; duplicate batch thấp.
7. **Privacy** khi fit từ real: exact/near match, membership/attribute inference và linkage audit.
8. **Utility**: TSTR và real+synthetic ablation; validation/test luôn real.

---

## 10. Train model

### 10.1. Readiness trước khi train production

Hiện tại 500 encounter/30 ngày chỉ đủ demo pipeline. Trước khi coi model có khả năng production:

- Queue snapshot phải tái tạo đúng tại prediction time.
- Timestamp có timezone và clock đồng bộ.
- Queue episode, staff presence, equipment state và incident event đầy đủ.
- Mỗi service–resource trọng yếu có đủ label không censor; ngưỡng lập kế hoạch ban đầu là khoảng `≥200` label và bao phủ `≥12 tuần`, nhưng phải power analysis theo variance thực.
- Có real train/validation/calibration/test tách theo thời gian.
- Có best heuristic baseline.
- Có decision/exposure log nếu huấn luyện ranker.

### 10.2. Dataset unit

#### Predictor dataset

```text
1 row = 1 candidate tại 1 decision time
```

Cùng decision có nhiều candidate; split phải group theo decision/encounter để tránh candidate của cùng tình huống lọt cả train/test.

#### Load forecast dataset

```text
1 row/bucket = room/resource/service pool × 5-minute bucket
```

Target có arrivals, starts, completions, queue length và workload minutes.

#### Optimizer replay dataset

- Full snapshot.
- Candidate distributions.
- Constraint/policy version.
- Action lịch sử.
- Outcome thực tế.
- Incident schedule.

### 10.3. Split

1. **Outer locked temporal test**: giai đoạn cuối, không mở trong tuning.
2. **Rolling-origin validation**: ít nhất ba cutoff.
3. **Calibration slice**: sau train, trước test.
4. **Gap**: tối thiểu bằng vòng đời label để task chưa mature không rò qua biên.
5. **Group**: patient/encounter/decision không cắt qua split.
6. **Site holdout**: bắt buộc trước tuyên bố multi-site.
7. **Synthetic isolation**: synthetic chỉ trong train fold; generator chỉ fit real-train.

Random split chỉ dùng unit test, không dùng làm kết quả chính.

### 10.4. Preprocessing

- Timezone normalize nhưng giữ local calendar feature.
- Category map/version cố định.
- Missing flag riêng, không chỉ impute.
- Rare/new category map về parent pool có ý nghĩa.
- Numerical winsorization chỉ theo train và phải giữ incident tail bằng flag; không xóa tail vì “outlier” mù quáng.
- Snapshot feature phải có freshness/quality.
- Sample weight cân bằng service/resource/regime nhưng không biến rare synthetic case thành majority giả.

### 10.5. Train CatBoost MultiQuantile

Candidate configuration ban đầu:

```text
loss = MultiQuantile(alpha=[0.1, 0.5, 0.9])
iterations = tune with early stopping
depth / learning_rate / l2 = temporal validation search
categorical = service, resource pool, room, shift, time bucket, regime, priority band, incident state
```

Có thể dùng một global model cho nhiều room/service với category và interaction, thay vì model riêng từng phòng. Lợi ích:

- chia sẻ tín hiệu;
- cold-start tốt hơn;
- ít artifact;
- dễ batch inference.

Sau đó calibration theo global + group có shrinkage. Không calibration riêng cho nhóm quá ít dữ liệu.

### 10.6. Train SurvivalAFT challenger

Dùng khi right-censoring đáng kể. Input thêm:

- `lower_bound` = thời gian đã quan sát.
- `upper_bound = +∞` cho right-censored.
- Episode maturity/cutoff.

Đánh giá bằng time-dependent loss/calibration và metric trên tập label mature; không chọn chỉ vì dùng được nhiều row hơn.

### 10.7. Train Chronos-2

Bước đầu zero-shot/in-context:

- group series liên quan;
- context đủ bao phủ daily/weekly seasonality;
- known-future covariate: appointment, shift, planned downtime, holiday, capacity;
- horizon 15–240 phút;
- output quantile.

Chỉ fine-tune/adapt nếu:

- implementation/license phù hợp;
- rolling backtest chứng minh cải thiện;
- cost/latency worker chấp nhận được.

Chronos artifact ghi model revision, frequency, context, horizon, covariate schema, scaler và reconciliation.

### 10.8. TabPFN-3 challenger

- Không train từ đầu.
- Benchmark in-context/ensemble trên temporal folds.
- Kiểm tra latency/memory và OOD.
- Calibration riêng.
- Ghi checkpoint/hash/license.
- Không deploy production bằng public non-commercial checkpoint nếu chưa có quyền phù hợp.

### 10.9. TFT/Moirai challenger

Chỉ mở khi lịch sử đủ dài và có lợi thế rõ:

- TFT: quantile head, encoder window phủ seasonality, early stopping.
- Moirai 2.0: benchmark on-prem cho load/time-series.
- Không đưa deep model vào critical path nếu CatBoost/Chronos cache đã đạt metric và SLO.

### 10.10. Synthetic augmentation ablation

Chạy ít nhất:

```text
0% / 10% / 25% / 50% synthetic trong train
```

Chọn tỷ lệ nhỏ nhất cải thiện real-test và không làm xấu:

- calibration;
- worst subgroup;
- incident robustness;
- OOD/fallback rate.

Nếu không cải thiện, synthetic chỉ dùng simulator/test. Không lặp nhiều thế hệ generator → model → generator vì dễ khuếch đại bias/model collapse.

### 10.11. Cold-start

Khi có room/service mới:

1. Hard rule/capability từ catalog.
2. Queueing/workload baseline.
3. Global pooled CatBoost dùng parent category.
4. Group calibrator không bật đến khi đủ label.
5. OOD flag và interval rộng.
6. Shadow thu dữ liệu trước khi cho model ảnh hưởng ranking mạnh.

Không tạo model riêng cho một bác sĩ/phòng với vài chục sample.

---

## 11. Đánh giá và release gate

### 11.1. Component metric

#### Wait/service/TAT

- MAE và Median AE theo phút.
- Weighted pinball loss cho p10/p50/p90.
- CRPS khi có full distribution.
- Signed bias.
- Coverage 80%/90% và interval width.
- Underestimation tail: tỷ lệ thực tế vượt ETA p90.
- Error theo service, room, shift, regime và subgroup.

#### Load forecast

- WQL/CRPS.
- MASE/RMSSE.
- Bias theo horizon.
- Peak recall/precision.
- Coverage p80/p90.

#### Rank/utility

- NDCG@3/pairwise accuracy chỉ khi exposure log đầy đủ.
- Expected utility/regret trong replay.
- Acceptance/override là UX metric phụ, không phải ground truth tối ưu.

#### Optimizer

- Mean/p90/CVaR90 total visit remaining time.
- Queue wait, travel và all-results-ready time.
- Doctor workload minutes, overtime, idle và dispersion.
- Queue concentration.
- Số replan/người.
- Solver success, latency, optimality gap.
- Hard violation và unsafe candidate.

### 11.1.1. Bộ metric chuyên biệt cho US2

Không dùng một `accuracy` chung. Báo cáo phải có bảy lớp:

#### A. Audit và khả năng tái dựng hành trình

- `event_completeness_rate` theo event bắt buộc;
- `journey_reconstruction_rate`: phần trăm step tái dựng đủ movement/queue/service/self-delay;
- `time_conservation_error_p95`;
- `unknown_gap_ratio`;
- `queue_episode_integrity_rate`;
- `action_outcome_linkage_rate`;
- `location_confident_coverage` và stale-observation rate.

#### B. ETA và uncertainty

- MAE/MedAE cho `queue_wait_if_ready`, `ready_delay`, `active_travel`, service và result TAT;
- signed bias và p90 underestimation severity;
- weighted interval score (WIS) hoặc CRPS cho distribution;
- coverage 80/90%, interval width;
- `within_5_min`, `within_10_min`;
- MAE của **đồng hồ bắt đầu phục vụ**, không chỉ duration.

#### C. Readiness và missed-call

- Brier score/Brier skill, AUPRC, calibration slope/intercept/ECE cho `ready_when_called`;
- missed-call rate và missed-call reduction so baseline;
- patient-late-to-resource rate;
- resource-late-to-ready-patient rate;
- avoidable early-arrival/rush minutes;
- resource idle do patient absence.

#### D. Giá trị end-to-end

- mean/p50/p90/CVaR90 total visit duration;
- hospital-caused wait và all-results-ready time;
- travel minutes, floor changes, wrong-way distance;
- optimizer regret so với oracle simulator;
- spillover delta trên người bệnh không trực tiếp được replan;
- throughput và completion-before-target rate.

#### E. Cân bằng nhân lực/resource

- workload-minute coefficient of variation và max–min gap trong pool;
- Jain fairness index hoặc Gini workload;
- overtime minutes, avoidable idle minutes;
- queue concentration/HHI;
- context switch và forced replan burden.

#### F. Ổn định và khả năng chống sự cố

- recommendation churn, replan rate, ping-pong rate;
- stable-without-incident rate;
- incident-to-valid-route recovery p50/p95;
- stale-decision rate, fallback rate và fallback quality gap;
- p50/p95/p99 latency, solver timeout/success.

#### G. Fairness/non-inferiority

Theo mobility, appointment/walk-in, age band, language/digital-access proxy được phép, specialty/shift và pathway complexity:

- error/bias/coverage;
- hospital wait, travel burden, missed call;
- **benefit relative to same baseline**;
- worst-group degradation + 95% CI.

### 11.1.2. `US2 Operational Value Score — US2-OVS`

`US2-OVS` là score 0–100 để xếp hạng các run sau khi qua hard gate; không thay thế metric gốc.

| Thành phần | Trọng số | Ví dụ metric đầu vào |
| --- | ---: | --- |
| Patient flow value | 30 | visit duration, hospital wait, all-results-ready, spillover |
| ETA/calibration quality | 20 | MAE skill, WIS skill, p90 coverage, underestimation |
| Readiness value | 15 | Brier skill, missed-call reduction, idle/early-arrival |
| Resource balance | 15 | workload CV/Jain, overtime, avoidable idle |
| Stability | 10 | churn, ping-pong, replan burden |
| Resilience/SLO | 10 | recovery time, fallback gap, p95 latency |

Mỗi subscore chuẩn hóa bằng target đã khóa trước test:

```text
metric_score = 100 × clip((observed - fail_target) / (good_target - fail_target), 0, 1)
US2_OVS = weighted_mean(metric_score)
```

Với metric “càng thấp càng tốt” đảo dấu tương ứng. Report luôn lưu target và raw value để score không che sự thật.

**Hard gate trước khi tính/chấp nhận score**:

- 0 hard-constraint/invalid-candidate violation;
- 100% invariant quan trọng và future-leakage test pass;
- không critical scenario fail;
- p90 subgroup của policy model không xấu hơn current heuristic quá `5%` trong MVP synthetic;
- audit reconstruction đạt ngưỡng;
- locked test chưa từng dùng để tune;
- latency và solver success đạt profile triển khai.

Run fail một gate được đánh dấu `REJECTED`, dù US2-OVS số học cao.

### 11.2. Gate offline khởi tạo

Các ngưỡng là project defaults, phải khóa trước khi mở test:

| Thành phần | Gate đề xuất |
| --- | --- |
| Wait/service/TAT predictor | MAE/WQL tốt hơn best baseline `≥10%`; p90 coverage trong `87–93%`; không subgroup trọng yếu có MAE ratio >`1,20` khi đủ mẫu. |
| Load forecast | MASE `<1`; WQL tốt hơn seasonal/EWMA `≥10%` ở horizon vận hành. |
| Route optimizer | Hard violation `=0`; replay/simulation giảm completion time `≥8%`; không tăng p90 subgroup so với current heuristic >`5%`; solver success `≥99,9%`. |
| Workload balance | Overtime không tăng; workload dispersion không xấu hơn baseline và đạt margin vận hành đã duyệt. |
| Stability | Replan không cần thiết giảm; không route thrashing trong incident pack. |
| Latency | Đạt SLO mục 1.4 dưới load target và fault injection. |

Không nới gate sau khi đã xem locked test.

### 11.3. End-to-end evaluation

So sánh ít nhất bốn policy:

1. `H0`: ticket count/mean duration.
2. `H1`: workload-ahead + accessible travel.
3. `H2`: calibrated predictors + greedy per-patient.
4. `US2`: calibrated predictors + global allocation + route stability.

Ablation cho biết lợi ích đến từ model hay solver:

- bỏ load forecast;
- bỏ projected assignment;
- bỏ p90/CVaR;
- bỏ workload fairness;
- bỏ route stability;
- model vs actual oracle trong simulator để đo headroom.

### 11.4. Shadow → canary → pilot

| Giai đoạn | Tác động người dùng | Điều kiện đi tiếp |
| --- | --- | --- |
| Offline replay | Không | Qua component gate, 0 leakage/constraint violation. |
| Shadow 4–8 tuần | Không hiển thị recommendation | SLO/coverage/fallback ổn; 0 unsafe candidate; outcome join đúng. |
| Silent prospective | Operator review nội bộ | Non-inferior safety/fairness; không tuning trên locked outcome. |
| Canary 5–10% flow/khoa | Có hiển thị trong cohort được duyệt | Hard violation 0; p90 wait/visit không tăng >5%; kill switch hoạt động. |
| Pilot có đối chứng | Theo protocol | Primary endpoint cải thiện với CI; workload/fairness/access không xấu; hội đồng phê duyệt. |

### 11.5. Human-factors test

Kịch bản bắt buộc:

- model đúng;
- model sai nhưng hợp lý;
- ETA interval rộng;
- queue stale;
- thiết bị hỏng;
- bác sĩ vắng;
- urgent burst;
- timeout/fallback;
- route đổi và không đổi do stability margin;
- người bệnh chọn candidate khác.

Gate:

- 0 critical use error do UI;
- người dùng hiểu p50/p90 ở mức phù hợp;
- override/fallback luôn thực hiện được;
- không tạo automation bias khiến nhân viên bỏ qua trạng thái resource thật.

### 11.6. Load và fault test

Test profile tối thiểu:

- 100 encounter active.
- 800 candidate rows/global replan.
- 20–40 resource/staff pools.
- Burst 10–20 event/giây trong incident.
- 100–200 SSE/WebSocket client.
- Predictor timeout, Redis restart, PostgreSQL slow query, Chronos stale, solver timeout.
- Device failure + urgent burst đồng thời.
- Full fallback trong ít nhất 30 phút simulated operation.

Báo p50/p95/p99 từng stage, CPU/RAM, queue lag, event loss/duplicate, fallback rate và recovery time.

---

## 12. Tự đánh giá và cải tiến theo thời gian

### 12.1. Không dùng continuous online learning tự do

Cho model tự cập nhật weight sau mỗi ca là rủi ro vì:

- label đến trễ và có censoring;
- policy mới làm thay đổi data distribution;
- incident có thể tạo drift tạm thời;
- một lỗi dữ liệu có thể làm model hỏng ngay;
- khó rollback/reproduce/audit.

Thiết kế nên có bốn mức:

| Mức | Tự động hóa | Cho phép production |
| --- | --- | --- |
| L0 | Thu outcome, dashboard, cảnh báo | Có |
| L1 | Rolling bias correction và conformal recalibration có giới hạn | Có, version hóa và rollback được |
| L2 | Tự train challenger theo trigger/lịch | Có trong môi trường offline/shadow |
| L3 | Tự promote champion không phê duyệt | **Không** |

### 12.2. Feedback loop

```mermaid
flowchart LR
    A[Decision/exposure] --> B[Delayed outcome join]
    B --> C[Data quality and label maturity]
    C --> D[Performance/calibration/fairness monitor]
    D --> E{Drift or scheduled trigger?}
    E -- No --> F[Continue champion]
    E -- Yes --> G[Build immutable training dataset]
    G --> H[Train challengers]
    H --> I[Temporal backtest + calibration]
    I --> J[Replay + incident simulator]
    J --> K{All gates pass?}
    K -- No --> L[Reject and report]
    K -- Yes --> M[Shadow challenger]
    M --> N{Prospective gates pass?}
    N -- No --> L
    N -- Yes --> O[Human approval]
    O --> P[Promote registry alias]
    P --> Q[Canary + rollback ready]
```

### 12.3. Outcome join

Mỗi label có maturity delay riêng:

- queue wait: khi vào phòng hoặc episode đóng;
- service duration: khi service hoàn tất;
- result TAT: khi result released;
- visit completion: khi encounter đóng;
- overtime: cuối shift.

Monitoring phải phân biệt:

- pending;
- right-censored;
- unavailable do contract thiếu;
- excluded;
- mature.

Không tính performance chỉ trên sample hoàn tất nhanh vì sẽ tạo survivorship bias.

### 12.4. Monitoring

| Lớp | Metric | Nhịp |
| --- | --- | --- |
| Contract | volume, missing, duplicate, timestamp order, freshness, unknown category, synthetic contamination | Real-time/hằng ngày |
| Input/OOD | PSI/JSD/KS/Wasserstein, new category, OOD/abstention | Hằng tuần; hard range real-time |
| Prediction | MAE/WQL/coverage/bias/interval width, underestimation tail | Khi label chín; rolling daily/monthly |
| Optimizer | completion benefit, workload dispersion, replan, queue concentration, hard violation | Real-time/daily |
| Fairness | benefit/error/wait/travel/access theo subgroup | Hằng tháng/quý |
| SLO | p50/p95/p99 latency, availability, timeout, fallback, solver gap | Real-time |
| Safety | wrong room, urgent delay, stale state, incident miss, ACL/PHI | Real-time |

ADWIN/Page-Hinkley có thể dùng trên residual/bias stream như **cảnh báo**, không tự promote/retrain chỉ dựa một detector.

### 12.5. Online adaptation an toàn

Cho phép hai điều chỉnh nhỏ, dễ rollback:

#### Bias correction

Theo `resource pool × shift/time bucket` với shrinkage:

```text
corrected_prediction = base_prediction + EWMA_recent_residual
```

Có cap, minimum sample, decay và artifact version. Nếu residual bất thường do incident, không học vĩnh viễn vào normal calibrator.

#### Rolling conformal correction

- Dùng cửa sổ label mature gần đây.
- Giữ coverage target.
- Có minimum sample và pooled fallback.
- Không thay base ranking khi correction không ổn định.

### 12.6. Trigger retraining

Một retraining run có thể được kích hoạt khi:

- đủ batch label mới theo service/resource;
- lịch định kỳ, ví dụ hàng tuần/tháng tùy volume;
- coverage/bias vượt control limit nhiều cửa sổ;
- schema/catalog/room/shift policy major change;
- resource mới đủ dữ liệu;
- sustained demand regime change;
- performance vs heuristic giảm có ý nghĩa thực tế.

Không retrain chỉ vì một ngày bùng dịch hoặc một detector PSI vượt ngưỡng universal.

### 12.7. Champion/challenger

Registry aliases:

- `champion`: model đang phục vụ.
- `challenger`: model tốt nhất đang shadow.
- `rollback`: artifact ổn định gần nhất.

Mỗi artifact gắn:

- dataset hash và period;
- feature/label/schema version;
- model/checkpoint/license;
- hyperparameter/seed;
- calibrator;
- metric + 95% CI;
- subgroup/incident/SLO result;
- approver và expiry/review date.

Promotion là đổi alias atomic; service giữ khả năng pin version và rollback tức thời.

---

## 13. Serving và MLOps

### 13.1. Thành phần đề xuất

| Service/module | Trách nhiệm |
| --- | --- |
| `event-ingestion` | Validate, deduplicate, normalize event và phát state update. |
| `online-state` | Reducer/rebuild, Redis cache, watermark/freshness. |
| `eligibility-policy` | Hard rule, candidate generation, incident/surge policy. |
| `feature-service` | Point-in-time online/offline parity. |
| `wait-predictor` | CatBoost in-memory batch inference + calibrator. |
| `load-forecast-worker` | Chronos-2 background forecast và cache. |
| `route-optimizer` | DP/RCSP, min-cost flow, CP-SAT, stability/reservation. |
| `decision-api` | Orchestrate request, audit-before-response, fallback. |
| `outcome-joiner` | Label maturity và decision outcome. |
| `training-pipeline` | Temporal split, benchmark, calibration, synthetic ablation. |
| `monitoring` | Contract/performance/fairness/SLO/safety. |
| `model-registry` | Champion/challenger/rollback lineage. |
| `simulator` | Scenario, DES, incident packs và replay. |

### 13.2. Hạ tầng

#### Demo/hackathon

- FastAPI.
- SQLite có thể giữ nếu chỉ một instance và load nhỏ, nhưng cần atomic queue ticket.
- CatBoost in-process.
- OR-Tools in-process.
- SimPy offline.
- Polling/SSE hiện có.

#### Pilot 100 concurrent

- PostgreSQL cho event/transaction/audit.
- Redis cho online state, forecast, projected assignment và idempotency.
- FastAPI decision service có ít nhất hai instance nếu hạ tầng cho phép.
- CatBoost model load trong RAM; không gọi remote model cho mỗi candidate.
- Chronos worker tách khỏi critical path.
- Object storage cho dataset/model/report.
- MLflow Registry hoặc registry tương đương.
- Prometheus/OpenTelemetry/Grafana hoặc stack nội bộ tương đương.
- SSE/WebSocket với replay cursor/dedupe.

### 13.3. Consistency

Một decision cần `snapshot_id/watermark`. Nếu giữa build feature và commit recommendation có event critical mới:

1. Optimistic check phát hiện watermark thay đổi.
2. Nếu event không ảnh hưởng candidate, có thể commit.
3. Nếu ảnh hưởng, discard và recompute.
4. Giới hạn retry; quá giới hạn thì fallback/return stable current route.

Không khóa toàn bệnh viện trong suốt solver; dùng versioned snapshot + compare-and-set.

### 13.4. Cache

Cache key phải gồm:

```text
site + resource/service pool + prediction bucket
+ feature view version + model/calibrator version
+ state watermark class
```

Không cache recommendation cá nhân chỉ theo room/time mà bỏ qua priority, mobility, dependency hoặc current route.

### 13.5. Security và privacy

- Pseudonymous key trong feature/model log.
- Direct identifier ở operational DB tách khỏi ML store.
- RBAC theo role, khoa, phòng, shift.
- Encrypt in transit/at rest.
- Audit model/decision/override/incident.
- Feature allowlist fail-closed.
- Export/train job theo purpose và dataset manifest.
- Không gửi PHI ra cloud model; Chronos/TabPFN deployment phải đáp ứng data residency/license.
- Model service không được quyền mutation queue trực tiếp; chỉ recommendation/policy service mới tạo action qua business API.

---

## 14. API contract gợi ý

### 14.1. Recommendation request

```json
{
  "encounter_id": "enc_demo_001",
  "decision_type": "NEXT_DESTINATION",
  "current_location_id": "CL-203",
  "client_state_version": 18422,
  "requested_at": "2026-07-18T08:41:02+07:00"
}
```

Client không truyền feature ML hoặc priority tùy ý. Backend đọc source-of-truth.

### 14.2. Recommendation response

```json
{
  "decision_id": "dec_demo_001",
  "snapshot_version": 18425,
  "generated_at": "2026-07-18T08:41:02.612+07:00",
  "expires_at": "2026-07-18T08:43:02.612+07:00",
  "mode": "MODEL_OPTIMIZED",
  "confidence": "NORMAL",
  "recommended": {
    "resource_pool_id": "IMG-US-01",
    "room_id": "IMG-201",
    "queue_wait_p50_min": 11,
    "queue_wait_p90_min": 19,
    "travel_p50_min": 4,
    "expected_all_results_ready_at": "2026-07-18T09:37:00+07:00",
    "reason_codes": [
      "EARLIER_ALL_RESULTS_READY",
      "LOWER_PROJECTED_OVERLOAD"
    ]
  },
  "alternatives": [],
  "route_summary": [],
  "fallback_reason": null,
  "last_state_update_at": "2026-07-18T08:41:01.900+07:00"
}
```

### 14.3. Resource incident event

```json
{
  "event_id": "evt_demo_001",
  "type": "EQUIPMENT_DOWN",
  "resource_id": "XRAY-MACHINE-02",
  "resource_pool_id": "IMG-XRAY-01",
  "effective_at": "2026-07-18T08:42:10+07:00",
  "capacity_delta": -1,
  "estimated_recovery_at": null,
  "severity": "HIGH",
  "actor_id": "staff_demo_001",
  "reason_code": "UNPLANNED_FAILURE"
}
```

### 14.4. Override

```json
{
  "decision_id": "dec_demo_001",
  "selected_candidate_id": "candidate_2",
  "actor_type": "PATIENT",
  "reason_code": "PREFER_NEARER_ROOM",
  "occurred_at": "2026-07-18T08:41:28+07:00"
}
```

Free text có thể lưu riêng theo quyền nhưng reason code cấu trúc là bắt buộc cho analytics.

---

## 15. Cấu trúc repository đề xuất

```text
backend/
  domain/
    events.py
    queue_state.py
    resource_state.py
    policies.py
  data_contracts/
    event_registry/
    feature_registry/
    label_registry/
    schemas/
  ai/
    features/
      online.py
      offline.py
      parity_tests.py
    models/
      catboost_wait.py
      survival_wait.py
      chronos_load.py
      calibration.py
      ood.py
    optimizer/
      eligibility.py
      route_dp.py
      min_cost_flow.py
      cp_sat.py
      stability.py
      fallback.py
    serving/
      decision_service.py
      audit.py
      cache.py
    training/
      datasets.py
      temporal_split.py
      train_wait.py
      train_load.py
      benchmark.py
      evaluate.py
      model_card.py
    monitoring/
      data_quality.py
      performance.py
      fairness.py
      slo.py
      rollback.py
  synthetic/
    scenarios/
    arrivals.py
    resources.py
    hospital_graph.py
    simulator.py
    incident_packs.py
    validators.py
    reports.py
  tests/
    contracts/
    features/
    models/
    optimizer/
    simulator/
    resilience/
```

Boundary quan trọng:

- `eligibility.py` không import model.
- Model wrapper không mutation state.
- Optimizer chỉ nhận candidate hợp lệ và distribution.
- Serving luôn có fallback.
- Offline/online feature cùng schema/artifact và có parity test.

---

## 15A. Execution profile tạo kết quả dùng được trong tối đa 4 giờ

### 15A.1. Phạm vi bắt buộc

Trong 4 giờ phải tạo được một pipeline độc lập, tái lập bằng một lệnh:

```bash
python -m backend.ai_us2.cli run-all \
  --config backend/ai_us2/configs/demo_4h.yaml
```

Pipeline tạo:

1. event log synthetic có patient behavior + incidents;
2. point-in-time snapshots và labels đã phân rã;
3. baseline workload-ahead;
4. CatBoost wait/readiness models;
5. OR-Tools next-destination optimizer + greedy fallback;
6. temporal/scenario holdout evaluation;
7. `US2-OVS`, hard-gate report, manifest và model artifacts.

### 15A.2. Cố ý không làm trong 4 giờ

- Chronos-2/TabPFN/TFT/Moirai benchmark;
- TabDiff/REaLTabFormer/TimeDP;
- RTLS thật, HMM tracking, mobile notification/UI;
- Redis/PostgreSQL/SSE integration;
- MLflow server, Docker/Kubernetes, CI/CD production;
- RL, causal bandit, full CP-SAT multi-step scheduling;
- real-data validation hoặc tuyên bố production.

Các mục này vẫn thuộc kiến trúc dài hạn nhưng không được làm chậm đường tới kết quả đầu tiên.

### 15A.3. Timebox

| Thời gian | Deliverable |
| --- | --- |
| `00:00–00:15` | preflight, dependency, config, deterministic seed, artifact directory |
| `00:15–01:00` | contracts + hybrid SimPy simulator + behavior/incident tests |
| `01:00–01:35` | point-in-time features, labels, conservation/leakage tests |
| `01:35–02:10` | baselines + CatBoost quantile/readiness models |
| `02:10–02:40` | eligibility + min-cost assignment/greedy fallback + constraint tests |
| `02:40–03:15` | US2 metrics, OVS, scenario/subgroup/latency evaluation |
| `03:15–03:45` | bounded improvement: 3 presets, 3 feature-group ablations, calibration |
| `03:45–04:00` | mở locked test đúng một lần, chọn champion, report và reproducibility check |

### 15A.4. Bounded improvement loop

Chỉ thử:

- CatBoost preset `fast`, `balanced`, `robust`;
- ablation `without_behavior`, `without_complexity`, `without_projected_load`;
- empirical/conformal quantile correction trên calibration slice.

Chọn champion theo thứ tự:

1. hard gate;
2. primary end-to-end outcome;
3. US2-OVS;
4. latency/complexity thấp hơn khi gần như hòa.

Dừng khi đạt một trong các điều kiện:

- còn `15 phút` tới hard stop;
- hai vòng liên tiếp cải thiện primary metric `<1%`;
- mọi preset hợp lệ đã chạy;
- pipeline/test không ổn định — ưu tiên sửa reproducibility thay vì thêm model.

Locked test chỉ mở sau khi freeze preset/feature/calibration. Nếu gate fail, output vẫn có giá trị: report nêu model không thắng, giữ workload-ahead baseline làm champion.

### 15A.5. Gate thực dụng cho synthetic MVP

- `100%` hard invariant; `0` future leakage sentinel;
- `unknown_gap_ratio ≤2%` ngoài scenario cố ý mất tín hiệu;
- wait p50 MAE tốt hơn best baseline ít nhất `5%`, hoặc baseline giữ champion;
- p90 coverage trong `85–95%`;
- Brier skill của ready classifier `>0`, hoặc dùng empirical readiness baseline;
- optimizer giảm mean hoặc p90 completion ít nhất `5%` trên holdout so current heuristic;
- không subgroup nào tăng p90 quá `5%`;
- `0` invalid route/hard constraint;
- 100-patient decision batch p95 `<500 ms` trên máy chạy, kèm hardware/runtime metadata;
- toàn bộ test pass và `run-all` tạo lại cùng manifest/metric trong tolerance.

Các gate này chỉ chứng minh **pipeline synthetic có ích cho demo/research**, không chứng minh hiệu quả tại bệnh viện thật.

---

## 16. Lộ trình triển khai

### Phase 0 — đóng nghiệp vụ và instrument

**Mục tiêu**: có dữ liệu point-in-time đúng trước khi train.

- Chốt queue discipline, priority, missed call, capacity, continuity, replan và reservation SOP.
- Chuẩn hóa timezone/event taxonomy.
- Tạo queue episode/resource/staff/equipment/incident event.
- Ghi decision/exposure log dù recommendation vẫn là heuristic.
- Xây graph bệnh viện và accessibility.
- Tạo workload-ahead baseline.

**Gate**:

- Rebuild state từ event khớp operational state.
- Future-sentinel leakage test pass.
- 0 duplicate queue ticket/episode trong concurrency test.
- Fallback hoạt động độc lập.

### Phase 1 — simulator và baseline

- Xây SimPy DES dùng cùng event/label builder.
- Implement normal/peak/device/absence/urgent/outbreak packs.
- Benchmark current heuristic, workload-ahead và queueing approximation.
- Stress 100 concurrent.

**Gate**:

- 100% state/capacity/dependency invariant.
- Incident pack đều có expected result.
- Event-to-label pipeline parity.

### Phase 2 — wait/service/TAT predictors

- Train CatBoost MultiQuantile.
- Benchmark SurvivalAFT và TabPFN-3 nếu license cho phép evaluation.
- Conformal calibration, OOD/fallback.
- Shadow predictor, chưa thay route.

**Gate**: qua component metric, calibration, subgroup và latency.

### Phase 3 — load forecast

- Chronos-2 worker + cache.
- Baseline EWMA/seasonal/CatBoost lags.
- Forecast freshness/fallback.
- Incident/surge covariate.

**Gate**: thắng baseline ở horizon vận hành; stale forecast không làm request fail.

### Phase 4 — optimizer

- DP/RCSP per-patient.
- Min-cost flow global allocation.
- CP-SAT subproblem.
- Projected assignment, replan margin và reason code.
- Replay + simulator ablation.

**Gate**: hard violation 0, completion time/workload/stability đạt gate và SLO.

### Phase 5 — shadow và human factors

- Chạy 4–8 tuần.
- Outcome join, dashboard, rollback drill.
- Simulated-use với patient/doctor/ops.
- Chốt canary protocol.

**Gate**: 0 unsafe candidate, override/fallback rõ, calibration và SLO ổn định.

### Phase 6 — canary/pilot

- 5–10% flow/khoa đã duyệt.
- Kill switch tức thời.
- Theo dõi spillover sang queue khác.
- Pilot có đối chứng nếu khả thi.

**Gate**: primary outcome, workload fairness, patient subgroup non-inferiority và safety đều đạt.

---

## 17. Definition of Done cho US2

US2 chỉ được gọi là hoàn tất khi có đồng thời:

### Dữ liệu

- [ ] Event/feature/label/data dictionary version hóa.
- [ ] Queue episode, resource, staff, equipment và incident state đầy đủ.
- [ ] Point-in-time replay và leakage test pass.
- [ ] Direct identifier không vào ML dataset/log.
- [ ] Real temporal train/validation/calibration/test.

### Synthetic

- [ ] Simulator dùng cùng state machine/event/label builder.
- [ ] Normal + toàn bộ incident pack pass invariant.
- [ ] Synthetic manifest, seed, generator version và report.
- [ ] Synthetic không vào calibration/test.
- [ ] Augmentation ablation chứng minh có lợi hoặc bị loại khỏi train.

### Model

- [ ] Baseline, champion và challenger benchmark.
- [ ] Calibration/coverage/OOD/fallback.
- [ ] Metric theo service/resource/shift/subgroup/regime.
- [ ] Latency/cost/license/data-residency đạt.
- [ ] Model card và immutable artifact.

### Optimizer

- [ ] 0 hard-constraint violation trong exhaustive/property/incident tests.
- [ ] Global allocation chống herd effect.
- [ ] Route stability/replan margin.
- [ ] CP-SAT timeout không làm request fail.
- [ ] Heuristic fallback độc lập và đã load test.

### Online/MLOps

- [ ] Decision/exposure/outcome audit đầy đủ.
- [ ] Monitoring contract, prediction, optimizer, fairness, SLO và safety.
- [ ] Champion/challenger/rollback registry.
- [ ] Shadow/human-factors/canary gates.
- [ ] Kill switch và rollback drill không gián đoạn queue.

### Nghiệp vụ và con người

- [ ] Bác sĩ quyết định dịch vụ; AI không làm clinical decision.
- [ ] Người bệnh xem được alternative hợp lệ và override.
- [ ] Ops xử lý được no eligible resource/incident.
- [ ] Workload balance được định nghĩa bằng phút công việc và SOP duyệt.
- [ ] Fairness/non-inferiority margin khóa trước test.

---

## 18. Các quyết định SOP cần bệnh viện xác nhận

1. Priority bands và quyền preempt cụ thể cho cấp cứu, trẻ em, người cao tuổi, thai phụ, người khuyết tật và lịch hẹn.
2. Queue ticket được cấp khi chọn route, khi đến khu vực hay khi scan/check-in tại phòng.
3. Projected assignment có được coi là soft reservation hay chỉ là tải dự kiến nội bộ.
4. Cách bảo toàn thứ tự khi thiết bị hỏng hoặc bác sĩ vắng.
5. Khi nào được đổi route đã xác nhận; giá trị `replan_margin`.
6. Tỷ trọng giữa p90 completion, travel, continuity, workload và overtime.
7. Workload cap/dispersion cho từng specialty/shift.
8. Overflow room/resource và surge mode nào được phê duyệt.
9. Cơ chế người walk-in nhận UI hành trình.
10. Ai có quyền bật/tắt surge mode, xác nhận equipment/staff unavailable và override hard state.
11. Primary endpoint, minimum meaningful effect và `Δ_fair`.
12. Owner model/system card, privacy, safety, on-call và rollback.

---

## 19. Khuyến nghị cuối cùng

Cho phiên bản đầu có thể triển khai thực tế, lựa chọn cân bằng nhất là:

```text
SimPy discrete-event simulator
        ↓
Point-in-time event/feature/label contract
        ↓
CatBoost MultiQuantile wait/service/TAT/readiness delay
+ calibrated ready-when-called classifier
+ rolling conformal calibration
        ↓
Chronos-2 cached short-horizon load forecast
        ↓
Graph shortest path + mobility/accessibility
        ↓
Per-patient DP/RCSP
+ global min-cost flow
+ CP-SAT only for complex constraints
        ↓
Stability + projected assignment + human override
        ↓
Outcome monitoring → challenger retraining → shadow → approval
```

Đây là phương án tốt hơn một deep model/RL duy nhất vì:

- đủ nhanh cho 100 người bệnh;
- phân tách prediction và optimization;
- hard constraint kiểm chứng được;
- có thể giải thích bằng reason code;
- xử lý sự cố bằng state transition tức thời;
- cân bằng người bệnh và bác sĩ trong cùng objective;
- model có thể học từ lịch sử nhưng không tự thay đổi production thiếu kiểm soát.

**TabPFN-3 nên là challenger nghiên cứu**, không phải mặc định production cho đến khi benchmark và giấy phép được giải quyết. **TFT/Moirai** chỉ cần khi dữ liệu chuỗi đủ dài và thực sự thắng. **RL** để dành cho simulator/research sau khi pipeline đã có exposure log, causal evaluation và constraint shield.

---

## 20. Nguồn nghiên cứu chính

> Các nguồn dưới đây hỗ trợ lựa chọn candidate và phương pháp. Benchmark công bố không thay thế temporal validation trên dữ liệu bệnh viện.

### Model bảng và calibration

1. **TabPFN-3 Technical Report** — arXiv:2605.13986, 2026.
2. **TabPFN-3 model card / license** — Prior Labs, model `tabpfn_3`, truy cập 2026-07-18.
3. **CatBoost documentation — regression objectives**: Quantile, MultiQuantile, SurvivalAft và Cox.
4. Romano, Patterson, Candès — **Conformalized Quantile Regression**, NeurIPS 2019.

### Time-series

5. Amazon Science — **Introducing Chronos-2: From univariate to universal forecasting**, 2025.
6. **Chronos-2 Technical Report** — arXiv:2510.15821.
7. **Chronos Forecasting repository/model card** — Amazon, Apache-2.0.
8. **Moirai 2.0** — arXiv:2511.11698.
9. Lim et al. — **Temporal Fusion Transformers for Interpretable Multi-horizon Time Series Forecasting**.

### Tối ưu và vận hành bệnh viện

10. Google OR-Tools — **CP-SAT Solver**, assignment và min-cost flow documentation.
11. Canellas et al. — **A Granular Approach to Optimal and Fair Patient Placement in Hospital Emergency Departments**, Production and Operations Management, DOI `10.1177/10591478241240390`.
12. Yao, Shehadeh, Padman — **Multi-resource allocation and care sequence assignment in patient management: a stochastic programming approach**, Health Care Management Science 27, 2024, DOI `10.1007/s10729-024-09675-6`.
13. **Dissatisfaction-considered waiting time prediction for outpatients with interpretable machine learning**, Health Care Management Science 27, 2024, DOI `10.1007/s10729-024-09676-5`.

### Synthetic data và simulator

14. **SimPy documentation** — discrete-event simulation, resources, interrupts, preemptive resources và real-time simulation.
15. **TabDiff: a mixed-type diffusion model for tabular data generation**, ICLR 2025.
16. **REaLTabFormer: Generating Realistic Relational and Tabular Data**, arXiv:2302.02041.
17. **TimeDP: Multi-domain synthetic time series generation**, arXiv:2501.05403.
18. NIST — **Synthetic Data Test Drive** và hướng dẫn đánh giá privacy/utility.

### MLOps, validation và quản trị

19. IMDRF — **Good Machine Learning Practice for Medical Device Development: Guiding Principles**, N88 Final, 2025.
20. NIST — **AI Risk Management Framework 1.0** và Playbook.
21. MLflow — **Model Registry workflows and aliases**.
22. River — **ADWIN** và **Page-Hinkley** drift detectors; chỉ dùng làm alarm trong thiết kế này.

### Audit hành trình, định vị và metric probabilistic

23. Newman-Casey et al. — **Designing and Validating a Low-Cost Real Time Locating System to Continuously Assess Patient Wait Times**, dùng passive RFID và hidden Markov model để làm mượt location và đo các khoảng chờ/quy trình không có trong audit EHR truyền thống.
24. Process-mining event-log practice — event cần case ID, activity/event type, timestamp và attributes; áp dụng ở đây qua `encounter_id/action_id/event_time/source/quality`.
25. Bracher et al. — **Evaluating epidemic forecasts in an interval format**, giới thiệu weighted interval score, một proper scoring rule cho forecast interval và xấp xỉ CRPS khi dùng nhiều quantile.
26. SimPy official examples — **Machine Shop**, minh họa `PreemptiveResource`, interrupt, machine failure và repair process dùng cho incident simulation.
27. OR-Tools official documentation — min-cost flow cho supply/demand/capacity và assignment; CP-SAT giữ cho constraint tổng quát hơn.
28. Chronos-2 technical report — probabilistic univariate/multivariate/covariate-informed forecasting; dùng background cache, không đặt trên request path.
29. Hybrid discrete-event + agent-based simulation literature — dùng DES cho resource/queue và agent behavior cho các quyết định/tạm dừng của người bệnh; bản 4 giờ triển khai một biến thể tối giản, deterministic và testable.

---

## 21. Liên hệ với tài liệu nguồn

Tài liệu nguồn đã xác định US2 là ưu tiên cao nhất, mô tả hai thời điểm quyết định — xếp hạng bác sĩ trước khám và tối ưu phòng tiếp theo sau chỉ định — cùng các feature/label còn thiếu. Tài liệu độc lập này giữ nguyên ranh giới đó nhưng thay đổi khuyến nghị triển khai theo hướng production thực dụng hơn:

- CatBoost là champion production ban đầu; TabPFN-3 là challenger có điều kiện license.
- Chronos-2 ra khỏi critical request path và chạy nền.
- Min-cost flow là solver chính cho 100 người bệnh; CP-SAT chỉ xử lý phần constraint phức tạp.
- Bổ sung simulator, incident packs, point-in-time contract, workload fairness, safe continual improvement và SLO cụ thể.



### 21.1. Ghi chú triển khai phiên bản 2.0

Bản 2.0 không mặc định rằng thêm nhiều feature sẽ luôn tăng chất lượng. Giá trị chính của audit chi tiết là: tái dựng đúng trạng thái, tạo label không lẫn nguồn delay, phát hiện missing/leakage và cho phép ablation. Champion phải chứng minh lợi ích riêng của `behavior`, `service complexity` và `projected load`; nếu một nhóm feature không giúp temporal/scenario holdout thì loại khỏi model nhưng vẫn có thể giữ trong audit store theo retention policy.
