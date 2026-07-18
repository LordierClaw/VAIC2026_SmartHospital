# US2 — Research notes và ánh xạ triển khai

> Rà soát: 2026-07-18  
> Phạm vi: điều phối các dịch vụ đã được bác sĩ chỉ định; không dùng để chẩn đoán, chỉ định xét nghiệm hoặc thay đổi mức ưu tiên.

## 1. Nghiên cứu nền tảng

### Stochastic care-sequence optimization

Yao, Shehadeh và Padman (2024) mô hình hóa việc phân bổ nhiều resource và xếp thứ tự hoạt động ngoại trú bằng stochastic programming. Paper dùng activity precedence, resource capacity, random activity duration và Sample Average Approximation thay cho một kịch bản thời lượng trung bình.

Áp dụng vào US2:

- tất cả route dùng chung một tập scenario ngẫu nhiên để so sánh công bằng và tái lập;
- objective dùng expected completion cùng tail risk;
- `must_follow_room_ids` biểu diễn precedence của clinical pathway;
- equipment snapshot và eligibility vẫn là hard rule trước model;
- sample count giảm có kiểm soát khi candidate tăng để bảo vệ online SLO.

Nguồn: [Multi-resource allocation and care sequence assignment in patient management](https://pmc.ncbi.nlm.nih.gov/articles/PMC11461687/), DOI `10.1007/s10729-024-09675-6`.

### Uncertainty calibration

Romano, Patterson và Candès (2019) kết hợp quantile regression với split conformal calibration để tạo prediction interval thích nghi với heteroscedasticity và có coverage hữu hạn mẫu dưới giả định exchangeability.

Áp dụng vào US2:

- CatBoost dự báo quantile p50/p90 thay vì chỉ dự báo mean;
- calibration dùng một temporal calibration set tách khỏi train/validation/test;
- artifact chỉ active khi overall p90 coverage nằm trong 87–93%;
- v3 bổ sung gate theo peak/off-peak và routine/urgent, yêu cầu subgroup đủ mẫu không thua baseline và coverage trong 80–98%.

Giới hạn: temporal hospital data không hoàn toàn exchangeable, nên coverage synthetic không phải bảo đảm cho bệnh viện thật.

Nguồn: [Conformalized Quantile Regression](https://arxiv.org/abs/1905.03222), NeurIPS 2019.

### Rolling-horizon patient flow

Bigharaz, Andersson và Gullhav (2025) cho thấy rolling-horizon matheuristic giúp chia bài toán multi-appointment lớn thành các cửa sổ quản lý được, sau đó có feasibility và improvement phase.

Áp dụng vào US2:

- route được tính lại từ snapshot mới sau queue/service/equipment event;
- route đã chọn không bị âm thầm thay trong queue transaction;
- tối đa 6 phòng dùng exhaustive search, từ 7 phòng dùng precedence-aware seed và bounded local improvement;
- lỗi inference hoặc constraint không tạo output unsafe mà quay về fallback/route rỗng.

Nguồn: [A rolling horizon-based matheuristic for the Integrated Multi-Appointment Blueprint Scheduling Problem](https://doi.org/10.1016/j.cie.2025.111700), Computers & Industrial Engineering, 2025.

### Mobility-aware hospital travel

Chen và cộng sự (2024) dùng patient-flow data, optimal path planning và multi-objective optimization cho bệnh viện nhiều tầng, đồng thời đánh giá riêng nhóm hạn chế vận động.

Áp dụng vào US2:

- travel cost gồm chênh lệch tầng và khu;
- mobility profile điều chỉnh toàn bộ các chặng trong route, không chỉ chặng đầu;
- audit snapshot lưu mobility multiplier để route có thể tái lập.

Hệ số `1,35/1,6` hiện chỉ là demo policy assumption. Production phải đo walking/wheelchair travel theo graph thang máy, hành lang, accessibility và time-of-day tại bệnh viện triển khai.

Nguồn: [Computer-aided hospital layout optimization based on patient flow analysis](https://doi.org/10.1016/j.jobe.2024.108899), Journal of Building Engineering, 2024.

### Queueing và fairness trong hospital flow

Armony và cộng sự phân tích dữ liệu patient flow quy mô bệnh viện và nhấn mạnh routing phải xét real-time occupancy, preparation/resource availability, delay và fairness thay vì chỉ tối ưu một queue cục bộ.

Áp dụng hiện tại: queue snapshot, active staff/case, equipment availability, priority subgroup audit và tail-risk objective. Chưa áp dụng fairness/load-balancing giữa nhiều bệnh nhân vì US2 MVP mới tối ưu từng encounter.

Nguồn: [On patient flow in hospitals: A data-based queueing-science perspective](https://pubsonline.informs.org/doi/10.1287/14-SSY153), Stochastic Systems.

## 2. Những phần cố ý chưa áp dụng

- Chưa joint-optimize nhiều bệnh nhân/resource trong cùng một solver.
- Chưa reservation TTL hoặc projected assignment để chống mọi bệnh nhân cùng chọn một phòng.
- Chưa có indoor graph theo thang máy, accessibility, cửa khóa và giờ hoạt động.
- Chưa tự suy clinical dependency từ tên xét nghiệm hoặc preparation text; mapping phải được clinical owner phê duyệt và version hóa.
- Chưa dùng kết quả synthetic để tuyên bố hiệu quả lâm sàng hoặc production readiness.

## 3. Tiêu chí trước pilot

1. Thu thập point-in-time queue/resource snapshot và event timestamp từ dữ liệu thật.
2. Học travel graph và mobility multiplier tại site; không dùng hệ số demo làm mặc định production.
3. Xác nhận clinical pathway/dependency với clinical safety representative.
4. Chạy temporal replay, subgroup audit, stress test và shadow mode 4–8 tuần.
5. Chỉ canary khi hard violation bằng 0, route vượt heuristic, coverage đạt gate và end-to-end p95 dưới 1 giây.
