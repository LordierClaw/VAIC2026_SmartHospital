# US2 — Tối ưu lộ trình khám

> Cập nhật: 2026-07-18  
> Trạng thái: **đã triển khai MVP synthetic/offline**, chưa phải hệ thống production bệnh viện.

## 1. Mục tiêu nghiệp vụ

Sau khi bác sĩ đã chỉ định cận lâm sàng, hệ thống đề xuất thứ tự đi qua các điểm phục vụ để giảm:

- tổng thời gian từ lúc bắt đầu cận lâm sàng đến khi đủ kết quả;
- thời gian chờ tại phòng;
- thời gian di chuyển;
- rủi ro bị kéo dài bởi dịch vụ có turnaround time lớn.

US2 **không** chọn xét nghiệm, không thay đổi priority, không chẩn đoán, không kê đơn và không tự đưa bệnh nhân vào queue. Quyết định cuối cùng vẫn thuộc bệnh nhân trong tập phòng hợp lệ.

## 2. Luồng hiện tại

```text
Bác sĩ chỉ định dịch vụ
        ↓
Backend kiểm tra service/room hợp lệ và gom task cùng room
        ↓
US2 dự báo wait/service/TAT p50-p90
        ↓
Optimizer xếp thứ tự phòng
        ↓
UI hiển thị route + ETA + reason code
        ↓
Bệnh nhân chọn phòng → backend ghi route_selected → vào queue
```

Các dịch vụ cùng `room_id` dùng chung queue number và `queue_episode_id`, nhưng kết quả vẫn được lưu riêng cho từng task.

## 3. Kiến trúc kỹ thuật

### Predictor

US2 v3 gồm ba CatBoost `MultiQuantile` predictor chạy local CPU:

| Model | Output |
|---|---|
| `US2-WAIT` | Thời gian chờ p50/p90 |
| `US2-SERVICE` | Thời gian thực hiện p50/p90 |
| `US2-TAT` | Thời gian trả kết quả p50/p90 |

Các predictor sử dụng queue snapshot, service mix, room, nhân lực, thiết bị, peak hour, priority và thời điểm dự đoán. Dữ liệu lâm sàng tự do, tên, số điện thoại và raw patient ID không được đưa vào feature.

### Optimizer

- Hard rule được kiểm tra trước model: service–room compatibility, trạng thái task, equipment availability và eligibility.
- Tối đa 6 phòng: tìm toàn bộ permutation hợp lệ.
- Từ 7 phòng: tạo route precedence-aware rồi cải thiện bằng bounded insertion local search; điều này tránh độ phức tạp giai thừa làm chậm luồng khám trực tuyến.
- Mỗi route được mô phỏng bằng phân phối gần đúng từ p50/p90; objective ưu tiên expected completion và tail risk p90.
- `must_follow_room_ids` là hard constraint cho thứ tự clinical pathway; cycle hoặc dependency không tồn tại trả route rỗng thay vì gợi ý sai.
- Chi phí di chuyển được điều chỉnh theo mobility profile. Hệ số demo: `none=1,0`, `walking_aid=1,35`, `wheelchair=1,6`; đây là giả định policy cần đo lại tại từng bệnh viện, không phải hằng số lâm sàng từ paper.
- Route được tính lại sau các event làm thay đổi trạng thái; việc bệnh nhân đã chọn route không bị tự ý thay đổi trong transaction queue.

### Fallback

Backend quay về heuristic `queue_wait + travel` khi:

- thiếu hoặc sai version model artifact;
- feature thiếu/OOD;
- inference lỗi hoặc timeout;
- model manifest không đạt activation gate;
- không có candidate hợp lệ.

Fallback không làm request queue thất bại.

## 4. Data contract và audit

Mỗi decision được lưu ở bảng `us2_route_decisions` với:

- `decision_id`, encounter và prediction time;
- feature hash/version;
- model/calibrator version;
- toàn bộ candidate snapshot;
- route đề xuất, source và fallback reason;
- phòng bệnh nhân thực sự chọn, thời điểm chọn và cờ override;
- outcome sau khi label đủ trưởng thành.

Mỗi lần bệnh nhân vào lại queue tạo `queue_episode_id` mới. Đây là điều kiện cần để không trộn lần chờ đầu với lần requeue khi huấn luyện.

API encounter/dashboard bổ sung:

```json
{
  "recommended_room_id": 3,
  "recommended_route_room_ids": [3, 12, 11],
  "predicted_completion_p50_min": 92,
  "predicted_completion_p90_min": 102,
  "recommendation_source": "model",
  "recommendation_reason_codes": ["LOWER_P90_WAIT"],
  "model_version": "us2-route-v3"
}
```

Mỗi destination group còn có wait/service/TAT p50 và p90 để UI giải thích ETA.

## 5. Huấn luyện và artifact

Sinh dữ liệu:

```bash
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.simulator \
  --output backend/ai_data/us2_candidates.csv
```

Train:

```bash
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.train \
  --dataset backend/ai_data/us2_candidates.csv \
  --output backend/ai/us2/artifacts/current
```

Dataset demo hiện có 84 ngày mô phỏng và 19.989 candidate rows. Split theo thời gian:

- 60% train;
- 10% validation để chọn hyperparameter;
- 15% calibration;
- 15% locked temporal test.

Runtime chỉ load artifact khi `manifest.active=true` và `feature_version` khớp. File model `.cbm` được Git-ignore; artifact cần được quản lý qua model registry hoặc Git LFS khi chia sẻ.

## 6. Kết quả kiểm thử hiện tại

### Model replay trên synthetic locked test

| Chỉ số | Kết quả |
|---|---:|
| Wait MAE improvement | 84,37% |
| Service MAE improvement | 36,08% |
| TAT MAE improvement | 37,29% |
| p90 coverage | 90,08–90,86% |
| Route completion improvement | 8,03% |
| Runtime recommendation p95 (6 phòng, exhaustive) | 277 ms |
| Runtime p95 (8 phòng, bounded local search) | 10,3 ms |
| Stress runtime p95 (100 phòng) | 158 ms |

### Kiểm thử nghiệp vụ

Đã kiểm tra thành công:

- gom CBC + GLU cùng phòng thành một lượt;
- route chỉ chứa phòng có task được chỉ định;
- phòng không hợp lệ trả lỗi;
- bệnh nhân override được gợi ý;
- task cùng nhóm dùng chung queue number/episode;
- gọi số, bắt đầu, thực hiện và trả kết quả đúng state machine;
- follow-up bị khóa cho đến khi đủ kết quả;
- model không load được thì fallback heuristic.
- phòng có snapshot thiết bị `maintenance` bị loại khỏi candidate và không thể được chọn;
- feature `NaN`/không hợp lệ trả heuristic an toàn, không làm hỏng model đang hoạt động;
- lỗi inference tạm thời chỉ fallback cho request đó, request sau vẫn dùng model;
- candidate đổi thứ tự đầu vào cho cùng một route kết quả như nhau;
- từ 7 phòng chuyển sang bounded local search để bảo vệ SLO phản hồi trực tuyến;
- precedence hợp lệ/cycle/dependency không tồn tại;
- mobility-adjusted travel cho người dùng xe lăn;
- duplicate room, quantile crossing, `NaN`, số draw bằng 0 và mobility multiplier lỗi;
- 50 bộ randomized property test kiểm tra determinism, không bỏ/nhân đôi phòng, p90 ≥ p50 và 0 hard violation;
- stress latency với 4, 6, 7, 8, 20 và 100 phòng.

Backend hiện có 30 test pass; frontend lint/build pass (còn 3 cảnh báo Fast Refresh có sẵn trong UI component exports).

Chi tiết paper, quyết định áp dụng và phần chưa triển khai nằm tại [`US2_RESEARCH_NOTES.md`](US2_RESEARCH_NOTES.md).

## 7. Đánh giá mức phù hợp với bệnh viện thật

### Đã phù hợp ở mức workflow MVP

- Bác sĩ vẫn là người chỉ định dịch vụ.
- AI chỉ xếp hạng trong tập lựa chọn hợp lệ.
- Bệnh nhân có quyền override.
- Queue transaction và audit event không bị model thay thế.
- Uncertainty p50/p90 và fallback được hiển thị/lưu lại.

### Chưa đủ cho production

- Model đang học từ synthetic data, chưa có real temporal holdout.
- Travel time mới là heuristic tầng/khu, chưa phải movement measurement thực.
- Gom nhóm hiện chủ yếu dựa vào `room_id`, chưa bao phủ đầy đủ preparation/resource pool.
- Chưa có reservation công suất chống dồn nhiều bệnh nhân vào cùng phòng.
- Queue number còn cần unique constraint và serialization khi có request đồng thời.
- Timestamp live và các mốc specimen/departure/arrival cần chuẩn hóa timezone/provenance.
- Equipment snapshot thiếu hiện được coi là available; production cần eligibility service fail-closed.

Vì vậy, US2 hiện được phép dùng cho demo và offline research; chưa được dùng để tự động điều phối bệnh nhân thật.

## 8. Lộ trình tiếp theo

1. Thu thập queue snapshot và event timestamp từ bệnh viện thật.
2. Bổ sung graph di chuyển, preparation profile, resource pool và equipment registry.
3. Chạy shadow mode 4–8 tuần, không tác động quyết định vận hành.
4. Đánh giá theo service/room/priority/mobility/subgroup, calibration và latency.
5. Chỉ canary khi model vượt heuristic trên temporal test và không có hard-constraint violation.

Mã nguồn chính: [`backend/ai/us2/`](../backend/ai/us2/), runtime tích hợp tại [`backend/app.py`](../backend/app.py), UI tại [`frontend/src/App.tsx`](../frontend/src/App.tsx).
