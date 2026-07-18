# Smart Hospital — nghiệp vụ, dữ liệu, kiến trúc hiện tại và thiết kế AI mục tiêu

> - Cập nhật: 2026-07-18
> - Phiên bản tài liệu: **2.0 — bổ sung thiết kế model, sinh dữ liệu, đánh giá và MLOps**
> - Phạm vi: MVP hackathon quản lý hành trình khám ngoại trú tại một bệnh viện giả lập
> - Trạng thái tài liệu: mô tả **đúng hiện trạng repository** và tách riêng **kiến trúc AI mục tiêu** chưa được huấn luyện/tích hợp
> - Lưu ý: toàn bộ bệnh viện, người bệnh, nhân viên, kết quả và giá trong demo là dữ liệu tổng hợp; hệ thống không phải phần mềm y tế đã được thẩm định và không được dùng với dữ liệu người bệnh thật.
> - Nguyên tắc bằng chứng: model chỉ được gọi là “đạt” sau khi vượt baseline trên tập kiểm thử **dữ liệu thật, tách theo thời gian**, qua shadow mode và các cổng an toàn. Kết quả trên dữ liệu synthetic không được dùng để tuyên bố hiệu quả thực tế.

## 1. Mục đích tài liệu

Tài liệu này là nguồn tham chiếu thống nhất cho sáu nhóm công việc:

1. Hiểu luồng nghiệp vụ khám ngoại trú mà sản phẩm đang mô phỏng.
2. Đối chiếu nghiệp vụ mong muốn với phần đã triển khai trong backend và frontend.
3. Xác định dữ liệu phải ghi nhận để phân tích vận hành và xây dựng mô hình AI sau này.
4. Chỉ ra ranh giới giữa quy tắc nghiệp vụ, heuristic hiện tại và bài toán thực sự cần AI.
5. Chốt candidate model, chiến lược train/sinh dữ liệu, metric, validation, MLOps và cổng nghiệm thu cho US1–US3.
6. Biến các khoảng trống ở mục 17 thành remediation có owner gợi ý và acceptance criteria, nhưng không giả định code đã được sửa.

Tài liệu dùng sáu nhãn:

| Nhãn | Ý nghĩa |
| --- | --- |
| **Đã có** | Đã tồn tại trong code và có thể chạy trong MVP. |
| **Mock/heuristic** | Có giao diện hoặc thuật toán minh họa nhưng chưa phải tích hợp thật hay mô hình AI. |
| **Thiếu** | Chưa có trong code hiện tại. |
| **Kiến trúc đích** | Thiết kế được đề xuất trong tài liệu này; chưa mặc nhiên tồn tại trong repository. |
| **Cổng nghiệm thu** | Metric/ngưỡng bắt buộc trước khi model được chuyển từ offline sang shadow/canary/production. |
| **US1/US2/US3** | Thuộc một trong ba use case AI đã chốt; mọi bài toán AI khác nằm ngoài phạm vi. |

## 2. Kết luận nhanh về hiện trạng

MVP hiện đã chạy được một ca ngoại trú xuyên ba vai trò:

- Bệnh nhân đặt lịch, check-in, thanh toán mock, vào hàng chờ và theo dõi hành trình.
- Nhân viên y tế tiếp nhận walk-in, điều phối bác sĩ/phòng, quản lý hàng chờ cận lâm sàng, trả kết quả và phát thuốc.
- Bác sĩ gọi số, xác nhận người bệnh vào phòng, ghi khám, chọn dịch vụ từ catalog, xem kết quả, kết luận và kê đơn.
- Dịch vụ cùng một phòng được gom thành một lượt phục vụ và dùng chung số chờ; kết quả vẫn lưu riêng từng dịch vụ.
- Chọn điểm đến cận lâm sàng đồng thời đưa người bệnh vào hàng chờ.
- Lần vắng thứ nhất đưa người bệnh xuống cuối hàng; lần thứ hai chỉ gỡ khỏi hàng chờ hiện tại, không xóa chỉ định.
- Tái khám chỉ mở khi tất cả kết quả cận lâm sàng đã hoàn tất.
- Frontend nhận cập nhật bằng SSE và polling; không có Text-to-Speech, WebSocket hay push notification.
- Backend ghi event nghiệp vụ trong cùng transaction với thay đổi trạng thái và có thể xuất các tập CSV tổng hợp.

Tuy nhiên, đây vẫn là MVP trình diễn:

- Gợi ý lịch và gợi ý phòng chưa phải AI; chỉ là xếp hạng theo số lịch, hàng chờ và khoảng cách tầng/khu.
- Phạm vi AI chỉ gồm ba use case và ưu tiên theo thứ tự **US2 tối ưu lộ trình khám → US1 gợi ý lịch hẹn → US3 dự báo nhu cầu bệnh nhân/vật tư/thiết bị**.
- Kết quả cận lâm sàng chưa tự về nền; nhân viên bấm trả từng kết quả.
- Chưa có sơ đồ SVG/bản đồ thật; frontend mới hiển thị tòa nhà, tầng, khu, phòng và hướng dẫn dạng chữ.
- Hồ sơ bệnh án chưa có chữ ký/xác nhận điện tử, versioning, chuẩn liên thông hay đầy đủ trường theo hồ sơ bệnh án thật.
- Tài khoản **Nhân viên y tế** đang gộp lễ tân, điều dưỡng, kỹ thuật viên và dược sĩ vào role kỹ thuật `ops`.
- Dữ liệu tổng hợp phù hợp để demo pipeline và kiểm thử, không đủ giá trị để huấn luyện mô hình quyết định lâm sàng.

Phần 14 của bản 2.0 mô tả **kiến trúc AI mục tiêu**, không thay đổi sự thật rằng repository hiện chưa có model đã huấn luyện. Với quy mô khoảng 500 encounter/30 ngày, model mạnh có thể được benchmark để kiểm tra pipeline nhưng chưa đủ bằng chứng cho production. Model không được chọn chỉ vì “lớn” hoặc “deep”; model được chọn theo Pareto **chất lượng dự báo – calibration – độ trễ – chi phí – khả năng triển khai tại chỗ**, và phải thắng baseline trên dữ liệu thật.

Lựa chọn nhanh: US2 dùng TabPFN-3/Chronos-2 để dự báo rồi CP-SAT tối ưu route; US1 dùng TabPFN-3 cho no-show/wait và Chronos-2 cho tải; US3 dùng Chronos-2, benchmark TFT/Moirai 2.0 khi đủ lịch sử; synthetic dùng simulator + TabDiff/REaLTabFormer/TimeDP. GPT-5.6 chỉ sinh text/scenario synthetic không PHI, không tham gia quyết định online.

## 3. Cơ sở nghiệp vụ tham khảo tại Việt Nam

Quyết định 1313/QĐ-BYT mô tả bốn khối chính của khám ngoại trú: tiếp đón; khám lâm sàng và chẩn đoán, có thể kèm xét nghiệm/chẩn đoán hình ảnh/thăm dò chức năng; thanh toán; phát và lĩnh thuốc. Người bệnh chờ theo số thứ tự, vào khám khi được thông báo, đến nơi thực hiện kỹ thuật và quay lại buồng khám. Bộ Y tế cũng khuyến khích chuyển kết quả trực tiếp về buồng khám và bố trí chỉ dẫn rõ ràng để giảm di chuyển, chờ đợi.

Các chỉ số thời gian trong Quyết định 1313 là mục tiêu cải tiến quy trình, không nên diễn giải thành SLA tuyệt đối của mọi bệnh viện hiện nay: khám lâm sàng đơn thuần dưới 2 giờ; có một kỹ thuật cận lâm sàng cơ bản dưới 3 giờ; hai kỹ thuật dưới 3,5 giờ; ba kỹ thuật dưới 4 giờ. Khi triển khai thật, cơ sở phải cấu hình SLA theo năng lực, loại kỹ thuật, mức ưu tiên và quy trình nội bộ.

Ba điểm cần phân biệt rõ giữa văn bản tham khảo và thiết kế của MVP:

- Việc **gom mọi dịch vụ cùng phòng thành một lượt**, công thức gợi ý phòng và quy tắc **vắng hai lần** là chính sách vận hành do hệ thống đề xuất, không phải yêu cầu bắt buộc nêu trong Quyết định 1313. Bệnh viện pilot phải phê duyệt chúng thành SOP.
- Chỉ được gom khi các dịch vụ dùng cùng điểm phục vụ/resource pool, có điều kiện chuẩn bị tương thích, không có dependency buộc làm trước–sau và đều sẵn sàng cùng lúc. Trùng `room_id` là điều kiện MVP đơn giản, chưa đủ cho production.
- “Tái khám” trong hành trình hiện tại chủ yếu là **quay lại bác sĩ trong cùng đợt khám sau khi đủ kết quả** (`REVIEW_AFTER_RESULTS`). Nó khác với một lịch tái khám vào ngày khác, vốn phải là appointment/encounter mới.

Quyết định 1313 đặt khâu thanh toán sau phần khám/chẩn đoán trong luồng tổng quát, còn thực tế từng cơ sở có thể thu tạm ứng, thu phí khám trước, thu cận lâm sàng theo đợt hoặc quyết toán cuối ca. MVP hiện xác nhận phí khám trước điều phối chỉ là mock; thứ tự thanh toán thật vẫn là quyết định nghiệp vụ cần chốt.

Luồng số hóa trong MVP giữ nguyên bản chất trên nhưng thay “nộp phiếu/hồ sơ vào khay” bằng ba thao tác điện tử:

1. Chọn hoặc được xác nhận điểm đến.
2. Vào hàng chờ điện tử của điểm phục vụ.
3. Phòng phục vụ gọi số và xác nhận người bệnh thực sự vào phòng.

Hệ thống không loại bỏ hàng chờ. Nó làm hàng chờ nhìn thấy được, nối hàng chờ với hồ sơ điện tử và ghi đầy đủ timestamp phục vụ.

## 4. Phạm vi nghiệp vụ

### 4.1. Trong phạm vi MVP

- Một cơ sở giả lập, một tòa nhà, bốn tầng.
- Khám ngoại trú theo lịch hẹn hoặc walk-in.
- Check-in và thanh toán phí khám giả lập.
- Điều phối bác sĩ và phòng khám.
- Hàng chờ tại phòng khám, cận lâm sàng và nhà thuốc.
- Gọi số, xác nhận có mặt/vắng mặt, bắt đầu và hoàn tất lượt.
- Chỉ định nhiều dịch vụ, gom dịch vụ theo phòng.
- Kết quả riêng cho từng dịch vụ.
- Tái khám khi đủ kết quả.
- Bệnh án tóm tắt, kết luận, đơn thuốc, lịch tái khám.
- Timeline sự kiện, dữ liệu tổng hợp và xuất dataset.

### 4.2. Ngoài phạm vi hiện tại

- Cấp cứu thật, nội trú, phẫu thuật, ICU và quản lý giường.
- BHYT, giấy chuyển tuyến, duyệt quyền lợi và giám định chi phí.
- Thanh toán thật, hóa đơn điện tử hoặc đối soát.
- LIS/RIS/PACS, máy xét nghiệm, DICOM, chữ ký số và liên thông đơn thuốc.
- Tích hợp căn cước/VNeID, OTP, định danh người bệnh thật.
- Push notification, SMS, Zalo, kiosk, màn hình gọi số hoặc loa thật.
- Bản đồ trong nhà, định vị thời gian thực, beacon hoặc đo quãng đường thực.
- Tích hợp model AI đã huấn luyện vào implementation hiện tại; kiến trúc mục tiêu được đặc tả ở §14 nhưng chưa tồn tại trong code. Quyết định lâm sàng tự động tiếp tục nằm ngoài phạm vi.
- Chứng nhận tuân thủ, vận hành production hoặc lưu dữ liệu y tế thật.

## 5. Luồng nghiệp vụ đích

```mermaid
flowchart TD
    A[Đặt lịch hoặc walk-in] --> B[Check-in và xác nhận phí]
    B --> C[Điều phối bác sĩ và phòng khám]
    C --> D[Vào hàng chờ khám ban đầu]
    D --> E[Gọi số và xác nhận vào phòng]
    E --> F[Bác sĩ khám và lập chỉ định]
    F --> G{Có cận lâm sàng?}
    G -- Không --> N[Kết luận và kê đơn]
    G -- Có --> H[Nhóm dịch vụ theo phòng]
    H --> I[Gợi ý hoặc tự chọn điểm đến]
    I --> J[Tự động vào hàng chờ của phòng]
    J --> K[Gọi số, xác nhận vào phòng, làm cả nhóm]
    K --> L{Còn phòng phải đến?}
    L -- Có --> I
    L -- Không --> M[Chờ đủ kết quả]
    M --> O[Vào hàng chờ tái khám]
    O --> N
    N --> P[Vào hàng chờ nhà thuốc]
    P --> Q[Phát thuốc và đóng ca]
```

### 5.1. Chi tiết từng bước và hiện trạng triển khai

| Bước | Nghiệp vụ | Ai thao tác | Trạng thái/event chính | Hiện trạng | AI |
| --- | --- | --- | --- | --- | --- |
| 1 | Bệnh nhân chọn lịch hoặc đến trực tiếp | Bệnh nhân / lễ tân | `appointment_created` hoặc `walk_in_registered` | **Đã có** | **US1**: xếp hạng khung giờ phù hợp và ít chờ; hiện chỉ là mock. |
| 2 | Xác nhận đã đến viện | Bệnh nhân / nhân viên y tế (`ops`) | Encounter có `checkin_at`, event `checked_in` | **Đã có** | Không cần AI. |
| 3 | Xác nhận phí khám ngoại trú | Bệnh nhân / nhân viên y tế (`ops`) | `paid_at`, `outpatient_fee_paid` | **Mock** 150.000đ | Không cần AI. |
| 4 | Gán bác sĩ cùng chuyên khoa và phòng khám | Nhân viên y tế (`ops`) | `doctor_room_assigned`; tạo consultation task | **Đã có**, bác sĩ tự động là người ít ca hoạt động nhất | **US2**: xếp hạng bác sĩ phù hợp trong tập hợp hợp lệ. |
| 5 | Vào hàng chờ khám ban đầu | Bệnh nhân | Task `queued → arrived`, cấp số, `queue_joined` | **Đã có** | ETA là tín hiệu đầu vào của **US2**; cấp số là rule. |
| 6 | Gọi số và xác nhận người bệnh vào phòng | Bác sĩ | `patient_called`, sau đó `service_started` | **Đã có** | Không cần AI. |
| 7 | Nếu vắng, xử lý lại hàng chờ | Bác sĩ/nhân viên y tế (`ops`) | `patient_missed_call` | **Đã có**: lần 1 xuống cuối hàng; lần 2 rời hàng và trở lại `queued` | Không cần AI. |
| 8 | Bác sĩ ghi triệu chứng, ghi chú, chẩn đoán và chỉ định | Bác sĩ | `clinical_consultation_completed`, `lab_ordered` | **Đã có** dạng text + catalog | AI không gợi ý chỉ định/chẩn đoán; bác sĩ quyết định, **US2** chỉ tối ưu lộ trình sau đó. |
| 9 | Backend ánh xạ dịch vụ sang phòng | Backend | Một `CareTask` cho mỗi dịch vụ; nhóm suy ra theo `(encounter_id, room_id)` | **Đã có** | Không cần AI. |
| 10 | Tạo lượt tái khám bị khóa | Backend | Follow-up `blocked`, dependencies trỏ tới từng task | **Đã có** | Không cần AI. |
| 11 | Xếp hạng các phòng còn phải đến | Backend + patient UI | `recommended_room_id`, wait/travel/score | **Heuristic** cập nhật mỗi 5 giây | **US2 — ưu tiên cao nhất**. |
| 12 | Bệnh nhân chọn phòng gợi ý hoặc phòng khác hợp lệ | Bệnh nhân | `route_selected` | **Đã có** | **US2** học từ lựa chọn/override; quyết định cuối vẫn thuộc người bệnh. |
| 13 | Chọn phòng đồng thời vào hàng chờ | Backend | Cả nhóm `queued → arrived`, chung `queue_number` | **Đã có** | Không cần AI. |
| 14 | Phòng gọi số và xác nhận vào phòng | Nhân viên y tế (`ops`) / bác sĩ phụ trách | `patient_called`, `service_started` | **Đã có** | Không cần AI. |
| 15 | Làm tất cả dịch vụ cùng phòng trong một lượt | Nhân viên y tế (`ops`) | Cả nhóm `in_progress → waiting_result`, `service_performed` | **Đã có** | Thời lượng thực tế là tín hiệu cho **US2**; gom nhóm là rule. |
| 16 | Trả kết quả riêng từng dịch vụ | Nhân viên y tế (`ops`) | Mỗi task `waiting_result → completed`; `service_completed`, `lab_result_ready` | **Đã có nhưng thủ công** | TAT kết quả là tín hiệu cho **US2**; phân tích bất thường nằm ngoài phạm vi AI. |
| 17 | Đi tiếp ngay sau khi đã thực hiện xong một phòng | Bệnh nhân | `selected_room_id` được xóa, gợi ý phòng còn lại | **Đã có** | **US2** tối ưu điểm đến kế tiếp. |
| 18 | Đủ mọi kết quả mới mở tái khám | Backend | Follow-up `blocked → queued`, `care_task_ready` | **Đã có** | Không cần AI. |
| 19 | Tái khám, xem kết quả, kết luận, kê đơn | Bác sĩ | `clinical_consultation_completed`, `prescription_issued` | **Đã có** dạng đơn giản | AI hỗ trợ chẩn đoán/kê đơn nằm ngoài phạm vi. |
| 20 | Vào hàng nhà thuốc, gọi số, phát thuốc | Bệnh nhân / nhân viên y tế (`ops`) | Pharmacy task, `medicine_dispensed` | **Đã có** | Không thuộc ba US hiện tại. |
| 21 | Đóng ca và rời viện | Backend/nhân viên y tế (`ops`) | Encounter `completed`, `checked_out` | **Đã có** | Không cần AI. |

### 5.2. Quy tắc gom dịch vụ theo điểm phục vụ

`CareTask` vẫn là đơn vị dữ liệu nhỏ nhất: một chỉ định, một kết quả, một mã dịch vụ. Trải nghiệm hàng chờ lại dùng nhóm điểm đến:

```text
destination_group = tất cả CareTask lab có cùng encounter_id và room_id
```

Đây là phép gom suy ra phục vụ MVP, không phải chuẩn quốc gia. Trước pilot, khóa nhóm nên mở rộng ít nhất thành `service_point/resource_pool + preparation_profile + dependency/readiness window`; nếu hai kỹ thuật ở cùng phòng nhưng cần chuẩn bị hoặc thứ tự khác nhau thì phải tách lượt.

Ví dụ:

- `CBC` + `GLU` cùng `LAB-105` → một điểm đến, một số chờ, một lần gọi, một lần xác nhận thực hiện, hai kết quả riêng.
- `XRAY` ở `IMG-202` → một điểm đến khác.
- `USABD` ở `IMG-201` → một điểm đến khác.

Với bốn chỉ định trên, người bệnh đi ba điểm, không đi bốn lượt.

### 5.3. Quy tắc chọn điểm đến và vào hàng

Backend chỉ chấp nhận `room_id` đang có dịch vụ `queued` của đúng ca khám. Người bệnh không thể đổi một dịch vụ sang phòng không hỗ trợ dịch vụ đó.

Khi chọn phòng:

1. Ghi event `route_selected` cùng snapshot `score`, `queue_wait_min`, `travel_min` và cờ có chọn đúng gợi ý hay không.
2. Lưu `encounters.selected_room_id`.
3. Ngay trong request đó, chuyển toàn bộ task cùng phòng sang `arrived` và cấp số chờ chung.
4. Polling tiếp theo không tự đổi lựa chọn khi người bệnh đang chờ.

### 5.4. Quy tắc gọi số và vắng mặt

- Chỉ gọi task `arrived` chưa từng được gọi trong lượt hiện tại.
- Phải gọi số nhỏ nhất đang chờ tại phòng trong ngày.
- Sau khi gọi, nhân viên chọn một trong hai kết quả:
  - **Bệnh nhân vào phòng**: nhóm chuyển sang `in_progress`.
  - **Vắng mặt**:
    - Lần 1: xóa `called_at`, cấp số mới cuối hàng, vẫn là `arrived`.
    - Lần 2: xóa `arrived_at`, `queue_number`, `called_at`, chuyển về `queued`, xóa `selected_room_id` nếu đang chọn phòng này.
- “Xóa khỏi queue” không có nghĩa xóa chỉ định. Người bệnh có thể chọn lại phòng và nhận số mới sau đó.

Ngưỡng hai lần gọi là cấu hình/SOP cục bộ. Cần lưu số lần gọi, khoảng cách giữa các lần gọi, người thao tác và lý do ngoại lệ; không nên hard-code chính sách này nếu đi pilot.

### 5.5. Quy tắc hoàn tất kết quả và tái khám

- Một lần `perform` chuyển mọi dịch vụ trong nhóm sang `waiting_result`.
- Mỗi dịch vụ chỉ chuyển `completed` khi kết quả riêng của nó được nhập.
- Follow-up có dependency tới từng task dịch vụ.
- `refresh_ready_tasks()` chỉ mở follow-up khi số dependency chưa `completed` bằng 0.
- Giờ hẹn quay lại hiện chưa phải ràng buộc cứng; đủ kết quả thì có thể vào hàng tái khám ngay.
- Lượt này nên được đặt tên rõ là `review_after_results` trong data contract để không trộn với lịch tái khám tương lai (`follow_up_appointment`).

## 6. State machine

### 6.1. Encounter

```mermaid
stateDiagram-v2
    [*] --> booked: đặt lịch
    [*] --> registered: walk-in
    booked --> checked_in: check-in
    registered --> checked_in: check-in
    checked_in --> assigned: thanh toán + điều phối
    assigned --> in_care: bác sĩ tạo chỉ định
    in_care --> awaiting_pharmacy: tái khám + kê đơn
    awaiting_pharmacy --> completed: phát thuốc
```

Các trạng thái hiện có trong code: `booked`, `registered`, `checked_in`, `assigned`, `in_care`, `awaiting_pharmacy`, `completed`.

### 6.2. CareTask

```mermaid
stateDiagram-v2
    [*] --> queued
    [*] --> blocked: follow-up chờ kết quả
    blocked --> queued: mọi dependency hoàn tất
    queued --> arrived: vào hàng chờ
    arrived --> in_progress: gọi số + xác nhận vào phòng
    arrived --> arrived: vắng lần 1 / xuống cuối hàng
    arrived --> queued: vắng lần 2 / rời hàng
    in_progress --> waiting_result: đã thực hiện cận lâm sàng
    waiting_result --> completed: kết quả sẵn sàng
    in_progress --> completed: khám hoặc phát thuốc hoàn tất
```

Loại task hiện có:

| `kind` | Ý nghĩa | Ai xử lý |
| --- | --- | --- |
| `consultation` | Khám lâm sàng ban đầu | Bác sĩ được phân công |
| `followup` | Tái khám sau khi đủ kết quả | Cùng bác sĩ |
| `lab` | Tên kỹ thuật nội bộ chung cho mọi dịch vụ cận lâm sàng, kể cả xét nghiệm, hình ảnh và thăm dò | Nhân viên y tế (`ops`) trong MVP |
| `pharmacy` | Nhận thuốc | Nhân viên y tế (`ops`) trong MVP |

## 7. Vai trò và màn hình

### 7.1. Bệnh nhân

**Đã có**:

- Chọn tài khoản demo và đăng nhập session.
- Xem ba slot ngày mai, số lượt đã đặt và nhãn “AI gợi ý (mock)”.
- Đặt lịch.
- Check-in và xác nhận thanh toán mock.
- Xem bác sĩ phụ trách, trạng thái encounter và task.
- Vào hàng khám ban đầu, tái khám và nhà thuốc.
- Xem phòng gợi ý, các dịch vụ làm cùng lượt, số chờ và lượt phía trước.
- Chọn một phòng khác trong danh sách chỉ định.
- Chọn phòng và tự động vào queue.
- Nhận banner khi đã được gọi.
- Xem kết quả, bệnh án tóm tắt, đơn thuốc và 12 event gần nhất.
- Nhận refresh ngay qua SSE và refresh định kỳ 5 giây.

**Thiếu/giới hạn**:

- Walk-in do nhân viên y tế (role `ops`) tạo không sinh tài khoản/session cho người bệnh đó, nên người walk-in không thể tự mở patient view.
- Không có hủy/đổi lịch, no-show thật, OTP, hồ sơ người thân hoặc định danh.
- Không có input chọn chuyên khoa trên giao diện đặt lịch; API có trường specialty nhưng UI dùng mặc định.
- Không có giờ gọi dự kiến tuyệt đối; mới có phút chờ và số lượt phía trước.
- Chưa có rung/push khi tab đóng; toast chỉ hoạt động khi trang đang mở.
- Không có bản đồ đồ họa bốn tầng; chỉ có thông tin vị trí và lời chỉ dẫn.

### 7.2. Bác sĩ

**Đã có**:

- Chỉ xem consultation/follow-up được gán cho mình.
- Gọi đúng số đầu hàng.
- Xác nhận vào phòng hoặc vắng mặt.
- Mở hồ sơ sau khi task đã `in_progress`.
- Nhập triệu chứng, ghi chú, chẩn đoán.
- Chọn dịch vụ từ catalog 25 kỹ thuật, được nhóm theo khoa thực hiện.
- Xem phòng, tầng, thời lượng và hướng dẫn chuẩn bị.
- Sau khi lưu chỉ định, xem các nhóm điểm đến và xác nhận hộ người bệnh đã đến một phòng.
- Khi tái khám, xem từng kết quả, nhập kết luận và kê đơn.
- Nhận cập nhật SSE và polling 15 giây.

**Thiếu/giới hạn**:

- Khám ban đầu bắt buộc phải chọn ít nhất một dịch vụ; chưa hỗ trợ kết luận/kê đơn ngay khi không cần cận lâm sàng, dù quy trình thực tế cho phép.
- Triệu chứng, chẩn đoán và thuốc chủ yếu là text tự do; chưa có ICD, mã triệu chứng, route/dose/frequency/duration chuẩn hóa.
- Ngày tái khám đang hard-code `2026-08-01` trong frontend thay vì input.
- Không có chữ ký/xác nhận điện tử, khóa hồ sơ sau ký, sửa đổi có phiên bản hoặc đồng ký.
- Không có cảnh báo tương tác thuốc, dị ứng, chống chỉ định hay phê duyệt kết quả.
- Không có ảnh, PDF, DICOM hoặc xem phim chẩn đoán hình ảnh.

### 7.3. Nhân viên y tế

Tên hiển thị chung là **Nhân viên y tế**. Role kỹ thuật `ops` hiện đại diện cho lễ tân, điều dưỡng, kỹ thuật viên cận lâm sàng và dược sĩ.

**Đã có**:

- Tạo walk-in.
- Check-in, thanh toán mock, chọn bác sĩ hoặc để backend tự điều phối.
- Xem các encounter đang hoạt động và timeline.
- Xem cận lâm sàng đã gom theo bệnh nhân–phòng–số chờ.
- Gọi số, xác nhận vào phòng/vắng, hoàn tất lượt theo nhóm.
- Trả kết quả riêng từng task.
- Quản lý queue nhà thuốc và đóng ca sau phát thuốc.
- Tải ZIP dataset.
- Nhận cập nhật SSE và polling 15 giây.

**Thiếu/giới hạn**:

- UI nhân viên y tế chưa có nút xác nhận “đã đến” cho nhóm đang `queued`, dù API cho phép role `ops` gọi endpoint `/arrive`.
- Không chọn điểm phục vụ/tab theo phòng; tất cả phòng cận lâm sàng nằm trong một danh sách.
- Không có phân quyền chi tiết để kỹ thuật viên chỉ xem đúng phòng/ca trực của mình.
- Kết quả hiện là một nút nhập chuỗi “trong giới hạn bình thường”, chưa dùng `result_schema_json`.
- Danh sách bác sĩ trên UI không lọc theo chuyên khoa; backend mới là lớp từ chối lựa chọn sai.

## 8. Bệnh viện và catalog giả lập

### 8.1. Quy mô

Seed hiện tạo:

- 1 bệnh viện tổng hợp giả lập.
- 10 khoa/phòng ban.
- 8 chuyên khoa.
- 18 phòng/điểm phục vụ.
- 25 dịch vụ/kỹ thuật.
- 14 bác sĩ.
- 8 điều dưỡng.
- 6 kỹ thuật viên xét nghiệm.
- 4 kỹ thuật viên hình ảnh.
- 4 dược sĩ.
- 4 nhân sự tiếp đón/điều phối.
- 40 hồ sơ nhân viên tổng hợp và lịch ca trong 30 ngày.

### 8.2. Bố trí bốn tầng

| Tầng | Khu vực/phòng chính | Vai trò trong luồng |
| --- | --- | --- |
| 1 | `REG-01`, `PHARM-01`, `PHARM-02`, `ER-101`, `ER-102` | Tiếp đón, nhà thuốc; phòng cấp cứu chỉ là dữ liệu catalog/edge case. |
| 2 | `CL-201`…`CL-206` | Nội tổng quát, chuyên khoa, tim mạch, nhi, da liễu, sản phụ khoa và một số thăm dò tại phòng khám. |
| 3 | `LAB-105`, `LAB-106`, `ICU-301`, `WARD-301` | Hai điểm xét nghiệm; ICU/buồng theo dõi chưa tham gia luồng ngoại trú. |
| 4 | `IMG-201`, `IMG-202`, `OR-401` | Siêu âm, X-quang/CT; phòng mổ chưa tham gia luồng. |

### 8.3. Chuyên khoa

- Nội tổng quát (`GENERAL`)
- Tim mạch (`CARDIO`)
- Nhi khoa (`PED`)
- Cơ xương khớp (`ORTHO`)
- Da liễu (`DERM`)
- Tai Mũi Họng (`ENT`)
- Sản phụ khoa (`OBGYN`)
- Thần kinh (`NEURO`)

### 8.4. Dịch vụ

Thời gian và giá dưới đây chỉ là mock.

| Mã | Dịch vụ | Phòng | Tầng | Làm trung bình | Trả kết quả | Giá mock |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `CBC` | Công thức máu | `LAB-105` | 3 | 10 phút | 45 phút | 95.000đ |
| `GLU` | Đường huyết | `LAB-105` | 3 | 5 phút | 30 phút | 45.000đ |
| `LIPID` | Mỡ máu | `LAB-106` | 3 | 10 phút | 60 phút | 120.000đ |
| `ECG` | Điện tâm đồ | `CL-203` | 2 | 15 phút | 10 phút | 80.000đ |
| `ECHO` | Siêu âm tim | `IMG-201` | 4 | 25 phút | 20 phút | 350.000đ |
| `XRAY` | X-quang ngực | `IMG-202` | 4 | 15 phút | 25 phút | 180.000đ |
| `USABD` | Siêu âm bụng | `IMG-201` | 4 | 20 phút | 20 phút | 280.000đ |
| `URINE` | Tổng phân tích nước tiểu | `LAB-106` | 3 | 10 phút | 40 phút | 65.000đ |
| `CRP` | CRP định lượng | `LAB-105` | 3 | 10 phút | 50 phút | 110.000đ |
| `STREP` | Test liên cầu nhanh | `LAB-105` | 3 | 5 phút | 20 phút | 90.000đ |
| `VITD` | Vitamin D | `LAB-106` | 3 | 10 phút | 90 phút | 250.000đ |
| `KNEE` | X-quang khớp gối | `IMG-202` | 4 | 15 phút | 30 phút | 220.000đ |
| `SPINE` | X-quang cột sống | `IMG-202` | 4 | 20 phút | 35 phút | 260.000đ |
| `URIC` | Axit uric | `LAB-105` | 3 | 5 phút | 40 phút | 55.000đ |
| `SKIN` | Soi da | `CL-205` | 2 | 15 phút | 5 phút | 150.000đ |
| `ALLERGY` | Test dị ứng | `LAB-106` | 3 | 20 phút | 70 phút | 400.000đ |
| `EAR` | Nội soi tai | `CL-202` | 2 | 15 phút | 10 phút | 180.000đ |
| `SINUS` | X-quang xoang | `IMG-202` | 4 | 15 phút | 30 phút | 200.000đ |
| `PAP` | Phết tế bào cổ tử cung | `LAB-106` | 3 | 20 phút | 1.440 phút | 350.000đ |
| `PELVIC` | Siêu âm phụ khoa | `IMG-201` | 4 | 20 phút | 25 phút | 300.000đ |
| `HCG` | Beta hCG | `LAB-105` | 3 | 10 phút | 60 phút | 160.000đ |
| `CTHEAD` | CT sọ não | `IMG-202` | 4 | 30 phút | 90 phút | 1.200.000đ |
| `NEURO` | Khám thần kinh chuyên sâu | `CL-201` | 2 | 25 phút | 10 phút | 250.000đ |
| `LIVER` | Chức năng gan | `LAB-105` | 3 | 10 phút | 60 phút | 130.000đ |
| `RENAL` | Chức năng thận | `LAB-106` | 3 | 10 phút | 60 phút | 120.000đ |

Catalog còn lưu hướng dẫn chuẩn bị và schema kết quả JSON cho từng dịch vụ. Runtime hiện chỉ dùng hướng dẫn chuẩn bị, thời gian phục vụ và phòng; UI nhập kết quả chưa dùng schema có cấu trúc.

## 9. Dữ liệu tổng hợp hiện có

### 9.1. Cách sinh dữ liệu

- Dùng Python standard library và `random.Random(20260601)`.
- Anchor cố định `2026-06-01` được lưu vào `app_meta`.
- Seed idempotent: chạy lại không nhân đôi dữ liệu và không xóa bản ghi người dùng có sẵn.
- Lịch sử tổng hợp mặc định bật ở development, tắt ở production; có thể override bằng `SMART_HOSPITAL_SEED_HISTORY`.
- Mỗi bản ghi tổng hợp có `is_synthetic=1` ở các bảng chính.

### 9.2. Quy mô baseline

- 500 encounter hoàn tất trong 30 ngày.
- Khoảng 65% lịch hẹn, 35% walk-in.
- Thêm 8 lịch hủy và 8 no-show không tạo encounter hoàn tất.
- 8.000–12.000 event; generator hiện tạo khoảng 16 event/encounter.
- Ngày thường nhiều hơn cuối tuần.
- Hai dải cao điểm: 07:00–11:00 và 13:00–15:30.
- Chuyên khoa, chỉ định, chẩn đoán và thuốc lấy từ template nhất quán theo chuyên khoa.

Database local tại thời điểm viết tài liệu có thêm một số ca demo thủ công, nên tổng đếm có thể lớn hơn baseline; ví dụ hiện có 507 encounter và 8.206 event. Con số dùng để test seed vẫn là 500 encounter tổng hợp.

### 9.3. Trường hợp đặc biệt được tạo có chủ đích

- Ưu tiên khẩn mock và triage level cao hơn.
- Hàng chờ dài.
- Walk-in.
- Kết quả bất thường.
- Nhiều dịch vụ trong một lượt.
- Đổi phòng/đổi tuyến giả lập.
- Có lịch tái khám.
- Thiết bị ở trạng thái bảo trì.
- Trẻ em, người cao tuổi, người cần xe lăn/gậy hỗ trợ.
- Bệnh mạn tính, dị ứng, thuốc đang dùng, hút thuốc và tình trạng thai kỳ giả lập.
- Lịch hủy, no-show và phản hồi chờ lâu.

### 9.4. Giới hạn của dữ liệu tổng hợp

Dữ liệu này tốt cho demo join, export, dashboard và pipeline ML. Nó không chứng minh khả năng dự đoán ngoài đời vì:

- Chẩn đoán, thuốc và dịch vụ sinh từ template theo chuyên khoa, tạo tương quan quá sạch và leakage trực tiếp.
- Event cách nhau đều khoảng 5 phút, không phản ánh nhiễu vận hành thực.
- Nhiều timestamp hàng chờ/service trong `care_tasks` của lịch sử tổng hợp chưa đầy đủ; event có thời gian nhưng `arrived_at`, `called_at`, `started_at` có thể rỗng.
- Kết quả chủ yếu “bình thường/bất thường” đơn giản, chưa có phân bố xét nghiệm thực.
- Nhân sự/ca trực được seed và export nhưng chưa thực sự điều khiển thời gian chờ của live flow.
- Dữ liệu chỉ từ một bệnh viện tưởng tượng, không có external validation.

Không dùng accuracy cao trên dữ liệu này để tuyên bố mô hình có giá trị y khoa.

### 9.5. Mục đích và ranh giới của dữ liệu tổng hợp thế hệ mới

Generator hiện tại vẫn được giữ làm **baseline tái lập** cho test nghiệp vụ. Kiến trúc đích bổ sung dữ liệu tổng hợp bằng model mạnh, nhưng không biến synthetic data thành “sự thật thay thế” cho bệnh viện:

- Dùng cho unit/integration/E2E test, kiểm tra schema, stress test hàng chờ, mô phỏng edge case và khởi tạo pipeline ML.
- Chỉ dùng để augment tập train khi ablation trên **real temporal holdout** chứng minh có lợi; không đưa synthetic row vào validation, calibration, test hay external validation.
- Không dùng dữ liệu synthetic để thẩm định an toàn, fairness, hiệu quả lâm sàng hoặc tuyên bố model production.
- Không sinh nhãn tối ưu trực tiếp từ một LLM. Nhãn wait/service/TAT phải đến từ simulator có state machine hoặc từ timestamp thật; nếu không, model đích chỉ học lại giả định của model sinh dữ liệu.
- Generator học từ dữ liệu thật chỉ được fit trên **real-train split** đã khử định danh. Real-validation và real-test không bao giờ được nhìn thấy bởi generator.

### 9.6. Pipeline sinh dữ liệu huấn luyện đề xuất

```mermaid
flowchart LR
    A["Real-train đã pseudonymize"] --> B["Data profile và constraint"]
    B --> C["TabDiff: hồ sơ/appointment/task hỗn hợp"]
    B --> D["Chronos-2: kịch bản arrival/load có covariate"]
    C --> E["Discrete-event simulator"]
    D --> E
    F["GPT-5.6 Sol: thiết kế edge-case không PHI"] --> E
    E --> G["State machine + catalog + capacity validator"]
    G --> H["Privacy, fidelity, utility audit"]
    H -->|đạt| I["Kho synthetic có manifest"]
    H -->|không đạt| J["Loại bỏ hoặc huấn luyện lại"]
    I --> K["Real train + tỷ lệ synthetic được kiểm soát"]
    K --> L["Model train"]
    L --> M["Đánh giá chỉ trên real holdout"]
```

1. **Profile và constraint**: tạo data dictionary, khóa ngoại, enum, đơn vị, range, dependency, state transition và quy tắc timestamp. Đây là nguồn sự thật; model sinh không được tự sửa rule.
2. **Hồ sơ dạng bảng/quan hệ**: dùng **TabDiff** cho bảng mixed-type; dùng **REaLTabFormer** cho parent–child sau khi đủ dữ liệu seed đã de-identify. Sinh có điều kiện theo khoa, nguồn ca, nhóm tuổi, mobility và edge-case đã phê duyệt; constraint engine vẫn kiểm soát PK/FK/cardinality.
3. **Chuỗi nhu cầu**: dùng **Chronos-2** tạo các quỹ đạo xác suất của arrival/service load có known-future covariate như lịch làm việc, ngày nghỉ và capacity. Chuỗi này chỉ là input cho simulator, không phải ground truth đánh giá model forecast.
4. **Event log**: dùng discrete-event simulation theo queue discipline, capacity, service-time distribution, result TAT, dependency và graph di chuyển. **TimeDP** chỉ được benchmark như challenger tạo residual/trajectory khi đã có chuỗi thật đủ dài; simulator vẫn là lớp bảo toàn state machine và taxonomy/version.
5. **Free text demo**: chỉ khi UI cần ghi chú/triệu chứng giả, dùng **GPT-5.6 Sol** để thiết kế taxonomy và edge-case; dùng **GPT-5.6 Terra** cho sinh khối lượng lớn với Structured Outputs. Không gửi PHI thật, không dùng text này làm feature/label của US1–US3, luôn chạy terminology/constraint validator. Nếu bắt buộc on-prem, benchmark `gpt-oss-120b` như phương án thay thế nhưng không mặc nhiên coi tương đương.
6. **Hậu kiểm**: repair chỉ được sửa lỗi hình thức xác định trước; row vi phạm dependency, capacity, time order hoặc khóa ngoại phải bị loại, không được âm thầm “đoán” lại.
7. **Lineage**: mỗi batch lưu `generator_name`, model/checkpoint, code commit, prompt hash, random seed, real-train dataset ID, privacy budget, constraint version, timestamp và report đánh giá.

**Vì sao không dùng một LLM rất lớn để sinh toàn bộ CSV**: LLM mạnh ở kịch bản/text nhưng không bảo đảm khóa ngoại, phân bố số, time-to-event, queue conservation hay privacy. Thiết kế hybrid dùng diffusion cho bảng, foundation model cho chuỗi, simulator cho quy luật và LLM chỉ cho phần ngữ nghĩa là mạnh hơn đồng thời kiểm soát được.

### 9.7. Model sinh dữ liệu và phương án dự phòng

| Thành phần | Champion đề xuất | Challenger/baseline | Điều kiện sử dụng |
| --- | --- | --- | --- |
| Bảng mixed-type một thực thể | **TabDiff** | TabSyn; CTGAN/TVAE chỉ làm baseline | Chỉ fit trên real-train; đánh giá theo từng subgroup và rare category. |
| Dữ liệu nhiều bảng | **REaLTabFormer** theo parent→child + constraint engine | SDV/HMA hoặc generator rule hiện tại | Chỉ dùng sau khi đủ seed đã de-identify; khóa ngoại, cardinality và uniqueness phải đạt 100%. |
| Arrival/load scenario | **Chronos-2** quantile/sampling có covariate | block bootstrap; seasonal profile | Chỉ cung cấp scenario cho simulator; không dùng chính scenario này để test Chronos-2 của US3. |
| Event/time series cấp encounter | Discrete-event simulator; **TimeDP** chỉ làm challenger cho residual/trajectory sau khi đủ real seed | Generator `random.Random` hiện tại | State machine, capacity, timestamp và dependency là hard constraint; TimeDP không được tự tạo transition trái rule. |
| Ghi chú demo/edge-case | **GPT-5.6 Sol** cho thiết kế; **GPT-5.6 Terra** cho batch | Template được bác sĩ duyệt; `gpt-oss-120b` on-prem | Synthetic-only, Structured Outputs, không PHI, không tạo nhãn vận hành/lâm sàng. |

Tên model là **candidate tại ngày 18/07/2026**, không phải pin vĩnh viễn. Khi tái huấn luyện phải chạy lại benchmark champion–challenger; license, data residency, khả năng on-prem, latency và chi phí là tiêu chí bắt buộc bên cạnh độ chính xác.

### 9.8. Đánh giá chất lượng, utility và privacy của dữ liệu synthetic

Không có một “synthetic quality score” duy nhất. Mỗi batch phải vượt cả bốn nhóm sau; bảng ghi ngưỡng khởi tạo cho pilot, sau đó hội đồng dữ liệu của bệnh viện hiệu chỉnh bằng bootstrap confidence interval.

| Nhóm | Metric bắt buộc | Cổng khởi tạo |
| --- | --- | --- |
| Schema/logic | FK, unique, enum/range/unit, state transition, dependency acyclic, time order | **100%** hard constraint hợp lệ; 0 identifier thật; 0 event đi ngược state machine. |
| Fidelity đơn biến | KS/Wasserstein cho số; total variation/Jensen–Shannon cho category; missingness delta | Báo cáo theo cột và subgroup; không cột trọng yếu nào vượt tolerance được data owner phê duyệt. |
| Fidelity đa biến/chuỗi | Correlation error, MMD, transition matrix distance, path-length, inter-arrival/service/TAT distribution, peak-load profile | 95% metric nằm trong bootstrap envelope của real-train; rare path không bị mất hoặc phóng đại ngoài giới hạn. |
| Diversity/coverage | duplicate rate, category/edge-case coverage, nearest-neighbor distance | Exact duplicate ngoài các row phổ biến cho phép = 0; duplicate batch <1%; edge-case trong manifest đạt 100% target. |
| Utility | TSTR so với TRTR; train-real+synthetic so với train-real; calibration/fairness trên real-test | TSTR đạt tối thiểu 90% metric chính của TRTR; augmentation chỉ được giữ nếu real-test cải thiện và không làm xấu calibration/fairness quá tolerance. |
| Privacy thực nghiệm | membership-inference advantage/AUC, attribute inference, record linkage, DCR/NNDR tail, exact-match audit | MIA AUC ≤0,55 và 95% CI chứa 0,5; không exact match nhạy cảm; không release nếu attack vượt ngưỡng. |
| Privacy hình thức | Differential privacy nếu batch được chia sẻ ngoài vùng kiểm soát | Ghi rõ `(epsilon, delta)`, accountant và composition; privacy officer phê duyệt ngân sách. Không tuyên bố “ẩn danh” chỉ vì dữ liệu do model sinh. |

Tỷ lệ augmentation phải được thử theo ablation `0% / 10% / 25% / 50% synthetic`; chọn tỷ lệ nhỏ nhất mang lại cải thiện có ý nghĩa trên real-test. Không lặp vòng train-generator → train-model → sinh tiếp nhiều thế hệ vì dễ khuếch đại bias và model collapse.

### 9.9. Điều kiện tối thiểu trước khi dùng synthetic để train model production

- Có real-train đủ dài, đại diện ít nhất các ngày trong tuần, mùa/đợt cao điểm và thay đổi vận hành; 30 ngày hiện tại chưa đạt.
- Có real-validation, real-test theo thời gian và nếu có thể một cơ sở ngoài train; tất cả hoàn toàn cô lập khỏi generator.
- Có lawful purpose, de-identification, quyền truy cập và privacy review cho việc fit generator.
- Có report fidelity–utility–privacy được version hóa và reviewer độc lập phê duyệt.
- Có ablation chứng minh model real+synthetic tốt hơn real-only; nếu không, synthetic chỉ ở lại phạm vi test/simulation.
- Nếu chỉ có dữ liệu hiện tại, mọi model mang nhãn **demo/offline research**, không chuyển sang shadow với người bệnh thật.

## 10. Mô hình dữ liệu backend

### 10.1. Nhóm bảng nghiệp vụ lõi

| Bảng | Mục đích | Khóa/liên kết quan trọng | Trường tiêu biểu |
| --- | --- | --- | --- |
| `patients` | Danh tính người bệnh trong cơ sở | `id`; được `appointments`, `encounters` tham chiếu | tên, điện thoại, ngày sinh, giới tính, tỉnh, nhóm tuổi, `is_synthetic` |
| `users` | Tài khoản đăng nhập và role | `patient_id` hoặc bác sĩ | email, password hash, role, tên hiển thị, chuyên khoa |
| `appointments` | Lịch hẹn | `patient_id`; có thể nối một encounter | giờ hẹn, chuyên khoa, trạng thái, rank gợi ý, kênh đặt, thời điểm đặt, metadata |
| `encounters` | Một đợt khám ngoại trú | patient, appointment, doctor, selected room | nguồn ca, lý do, priority/triage, trạng thái, check-in, paid, complete |
| `rooms` | Điểm phục vụ vật lý | code duy nhất | tên, khoa, tòa, tầng, khu, hướng dẫn |
| `care_tasks` | Đơn vị công việc/dịch vụ cốt lõi | encounter, room, doctor, requester, service code | kind, status, số chờ, mọi timestamp, result, ETA, abnormal flag |
| `task_dependencies` | Điều kiện mở task | task → prerequisite task | dùng để khóa follow-up đến khi đủ kết quả |
| `clinical_records` | Ghi nhận khám ban đầu/kết luận | encounter, doctor | phase, symptoms, notes, diagnosis, timestamp |
| `prescriptions` | Đơn thuốc | encounter, doctor | thuốc, hướng dẫn, ngày tái khám |
| `events` | Nhật ký nghiệp vụ append-only theo quy ước app | encounter/task/room/actor | timestamp, type, department, metadata JSON |

### 10.2. Nhóm danh mục và nhân lực

| Bảng | Nội dung |
| --- | --- |
| `hospital_info` | Tên, địa chỉ và liên hệ giả lập. |
| `departments` | 10 khoa/phòng ban. |
| `specialties` | 8 chuyên khoa và khoa chủ quản. |
| `service_catalog` | Mã dịch vụ, chuyên khoa, khoa thực hiện, phòng, thời lượng, TAT, chuẩn bị, giá, schema kết quả. |
| `staff_profiles` | Role chuyên môn, khoa, chức danh, mã nhân viên, trình độ, số năm kinh nghiệm, kỹ năng. |
| `staff_shifts` | Ngày, mã ca, tên ca và phòng làm việc. |
| `app_meta` | Marker/version/anchor của seed. |

### 10.3. Nhóm feature tổng hợp phục vụ AI

| Bảng | Tín hiệu |
| --- | --- |
| `patient_profiles` | Nghề nghiệp, bảo hiểm, khoảng cách, nơi cư trú, hỗ trợ di chuyển, bệnh nền, dị ứng, thuốc, lịch sử khám/no-show, hút thuốc, thai kỳ. |
| `vital_signs` | Nhiệt độ, mạch, huyết áp, nhịp thở, SpO₂, chiều cao, cân nặng, BMI, đau, ý thức, chất lượng đo. |
| `clinical_features` | Lý do khám, mã triệu chứng, khởi phát, mức độ, nhóm bệnh, chẩn đoán sơ bộ/cuối, outcome, tiền sử. |
| `operational_snapshots` | Số người chờ, nhân viên hoạt động, phòng khả dụng, thiết bị, tải, cao điểm, thời tiết mock. |
| `patient_feedback` | Hài lòng, cảm nhận chờ, hiểu hướng dẫn, nhóm phàn nàn, ý định quay lại, quay lại trong 30 ngày. |

Tên nhóm “phục vụ AI” trong schema hiện tại không đồng nghĩa mọi cột được phép vào model. Allowlist §15.12 là contract có hiệu lực: vitals/clinical/diagnosis/result/prescription mặc định bị loại khỏi US1–US3; thuộc tính nhạy cảm nằm trong audit store có kiểm soát để đánh giá fairness, không tự động là training feature.

### 10.4. Event contract

Event live lưu:

```text
id
timestamp
type
actor_user_id
encounter_id
care_task_id
room_id
department
metadata_json
```

`transition()` gọi mutation trước, sau đó chèn event trong cùng context transaction SQLite; exception làm rollback cả hai. “Bất biến” hiện là quy ước của tầng ứng dụng: không có API sửa/xóa event, nhưng database chưa có trigger ngăn `UPDATE/DELETE` trực tiếp.

Các event live quan trọng:

- Đăng ký: `appointment_created`, `walk_in_registered`.
- Tiếp đón: `checked_in`, `outpatient_fee_paid`, `doctor_room_assigned`.
- Hàng chờ: `queue_joined`, `patient_called`, `patient_missed_call`, `service_started`.
- Lâm sàng: `clinical_consultation_completed`, `lab_ordered`, `followup_created`, `care_task_ready`.
- Di chuyển: `route_selected`.
- Dịch vụ/kết quả: `service_performed`, `service_completed`, `lab_result_ready`.
- Thuốc/ra viện: `prescription_issued`, `medicine_dispensed`, `checked_out`.

Event tổng hợp hiện dùng thêm một vocabulary khác như `encounter_registered`, `triage_completed`, `sample_collected`, `result_reviewed`, `room_reassignment`, `route_changed`. Trước khi huấn luyện thật cần chuẩn hóa taxonomy live và synthetic, nếu không pipeline sẽ học hai ngôn ngữ event khác nhau.

## 11. Dataset export hiện tại

`GET /api/data/export.zip` chỉ cho role kỹ thuật `ops` (Nhân viên y tế) và tạo 15 CSV cùng một manifest JSON:

| File | Nội dung | Phạm vi sử dụng |
| --- | --- | --- |
| `patients.csv` | Nhân khẩu học + profile tổng hợp | Chỉ lấy trường tối thiểu cần cho US1/US2 và fairness audit. |
| `staff.csv` | Nhân viên, chuyên môn, kinh nghiệm, kỹ năng | US2: tập bác sĩ/phòng hợp lệ; US3: capacity tổng hợp. |
| `shifts.csv` | Ca trực theo ngày/phòng | US2 và US3. |
| `appointments.csv` | Slot, kênh đặt, status, lead time | US1; tổng nhu cầu đầu vào cho US3. |
| `encounters.csv` | Nguồn ca, priority, bác sĩ, thời lượng tổng | US1/US2/US3 ở mức đợt khám. |
| `vitals.csv` | Sinh hiệu và chất lượng đo | Dữ liệu nghiệp vụ; không dùng cho ba US mặc định. |
| `clinical.csv` | Triệu chứng, nhóm bệnh, chẩn đoán, outcome | Audit hồ sơ; không dùng để làm AI lâm sàng. |
| `services.csv` | Task, catalog, thời lượng dịch vụ | US2: ETA/TAT; US3: volume dịch vụ. |
| `queues.csv` | Số chờ và timestamp queue | US2. |
| `movements.csv` | Event thay đổi vị trí/phòng/tầng | US2. |
| `prescriptions.csv` | Thuốc, hướng dẫn, tái khám | Nghiệp vụ/audit; ngoài phạm vi AI. |
| `operations.csv` | Tải, nhân lực, phòng, thiết bị, cao điểm | US2 và US3. |
| `feedback.csv` | Hài lòng và cảm nhận chờ | Đánh giá UX, không phải model riêng trong phạm vi hiện tại. |
| `events.csv` | Event raw tổng hợp | Process mining và tạo label cho US1/US2/US3. |
| `hospital_catalog.csv` | Service, room, specialty | Dimension table cho US2/US3. |
| `dataset_manifest.json` | Version, synthetic flag, thời điểm tạo, row count | lineage và kiểm tra gói |

Lưu ý kỹ thuật cần sửa trước khi coi đây là data contract ổn định:

- Seed marker là `mock_dataset_v2`, manifest ghi `mock_dataset_v3`.
- UI ghi “16 bộ dữ liệu”; thực tế là 15 CSV + 1 manifest.
- `services.csv` lấy tất cả care task của synthetic encounter, nên consultation không có service catalog vẫn có thể xuất với field catalog rỗng.
- `events.csv` raw và CSV event riêng có schema khác nhau; endpoint `events/export.csv` còn chứa `patient_name` và không nên dùng với dữ liệu thật khi chưa de-identify.
- `vitals.csv`, `clinical.csv`, `operations.csv` và `feedback.csv` chưa tự lọc `is_synthetic` một cách tường minh. Khi database bắt đầu có dữ liệu thật, nhãn `synthetic_only` trong manifest không đủ ngăn rò rỉ; mỗi truy vấn export phải join về encounter/patient và cưỡng chế bộ lọc.
- Chưa có data dictionary/version cho từng cột, đơn vị đo, nullability và enum.

**Quyết định contract bản 2.0**: trong profile `demo/synthetic`, mọi appointment/encounter/event tạo từ UI hoặc seed đều mang provenance `source_environment=demo` và `is_synthetic=1`; trong profile production, seed/demo account bị vô hiệu và dữ liệu thật luôn `is_synthetic=0`. Không suy nhãn từ loại tài khoản tại lúc export. Mỗi row con kế thừa provenance từ encounter/patient bằng constraint/trigger hoặc service trung tâm. Quyết định này giải quyết bất nhất test nêu ở §18 nhưng vẫn cần code/migration/test trước khi đổi trạng thái implementation.

## 12. Kiến trúc backend hiện tại

### 12.1. Stack

- Python.
- FastAPI + Pydantic.
- SQLite qua module `sqlite3` chuẩn, không ORM.
- Session cookie ký bằng Starlette `SessionMiddleware`.
- SSE bằng `StreamingResponse`.
- CSV/ZIP bằng Python standard library.
- Pytest + FastAPI TestClient.

### 12.2. Cấu trúc source

| File | Vai trò |
| --- | --- |
| [`backend/app.py`](../backend/app.py) | App FastAPI, schema lõi, migration nhẹ, auth, business rules, endpoints, SSE và export. |
| [`backend/mock_data.py`](../backend/mock_data.py) | Schema tham chiếu/enrichment, catalog, nhân lực, ca trực, generator 500 ca và edge cases. |
| [`backend/tests/test_flow.py`](../backend/tests/test_flow.py) | Full flow lịch hẹn → thuốc, event và export. |
| [`backend/tests/test_service_groups.py`](../backend/tests/test_service_groups.py) | Gom dịch vụ, route selection, queue stale ticket và hai lần vắng. |
| [`backend/tests/test_mock_data.py`](../backend/tests/test_mock_data.py) | Quy mô/quan hệ/edge cases/idempotency/production seed. |

`app.py` là monolith khoảng 1.300 dòng. Với hackathon, đây là lựa chọn tối giản hợp lý. Chỉ nên tách router/service/repository khi số luồng hoặc số người phát triển khiến file trở thành nút nghẽn thực tế.

### 12.3. Luồng request

```mermaid
flowchart LR
    FE[React frontend] -->|fetch + session cookie| API[FastAPI app.py]
    FE -->|EventSource| SSE[/api/events/stream]
    API --> AUTH[Role dependency]
    AUTH --> RULES[Business rule + transition]
    RULES --> DB[(SQLite)]
    RULES --> EVENTS[(events)]
    SSE --> DB
    API --> EXPORT[CSV/ZIP stdlib]
    EXPORT --> DB
    SEED[mock_data.py] --> DB
```

### 12.4. Auth và phân quyền

- Ba role: `patient`, `doctor`, `ops`.
- Ba tài khoản demo công khai dùng `demo123`.
- Password demo được hash bằng `hashlib.scrypt`; so sánh constant-time bằng `hmac.compare_digest`.
- Session lưu `user_id` trong cookie ký.
- Production bắt buộc `SESSION_SECRET`; development có secret fallback.
- Cookie `https_only` khi production hoặc `COOKIE_SECURE=1`; `same_site=lax`.
- CORS mặc định chỉ cho localhost Vite và gửi credential.
- Patient chỉ xem encounter của `patient_id` liên kết.
- Doctor chỉ xem encounter được gán cho mình.
- Nhân viên y tế (role `ops`) xem toàn bộ ca đang hoạt động.
- Doctor chỉ xử lý hàng khám của mình; nhân viên y tế (`ops`) xử lý lab/pharmacy.

Giới hạn production: chưa có CSRF token, rate limit, lockout, password reset, MFA, refresh/session rotation, audit đăng nhập hoặc RBAC theo khoa/phòng/ca trực. Hàm seed vẫn có thể tạo ba tài khoản/mật khẩu demo khi bảng `users` rỗng, nên bản build hiện tại tuyệt đối không được đưa thẳng lên Internet. Các user synthetic khác có password marker `mock` không đúng định dạng scrypt; nếu cố đăng nhập bằng email đó, hàm kiểm tra hash có thể lỗi thay vì trả 401.

### 12.5. Heuristic điều phối và định tuyến

**Điều phối bác sĩ**:

1. Lọc bác sĩ đúng chuyên khoa.
2. Nếu nhân viên y tế không chọn, chọn người có ít encounter đang hoạt động nhất.
3. Mặc định phòng khám `CL-201` nếu không truyền `room_id`.

**Gợi ý phòng**:

```text
queue_wait_min = tổng estimated service time của các nhóm có số nhỏ hơn đang chờ tại phòng
travel_min = 3 × số tầng chênh lệch + 2 nếu khác khu
score = queue_wait_min + travel_min
recommended = phòng queued có score nhỏ nhất
```

Vị trí hiện tại là phòng gần nhất người bệnh đã đến/làm; nếu chưa có thì dùng phòng khám ban đầu.

Đây là heuristic minh bạch, không phải AI và chưa dùng staff shift, service variability, priority, xác suất vắng hay congestion theo hành lang.

Việc cấp số hiện lấy `MAX(queue_number) + 1` trong SQLite nhưng chưa có unique constraint cho `(room, ngày, queue_number)` hoặc cơ chế retry/serialization rõ. Hai request đồng thời có thể tranh số; cần xử lý trước khi chạy nhiều quầy thật. Timestamp hiện chủ yếu là datetime local không timezone, nên ranh giới “trong ngày” cũng có thể sai khi deploy khác timezone.

### 12.6. SSE

- Khi client kết nối, cursor bắt đầu từ event ID lớn nhất lúc đó.
- Mỗi 2 giây backend query event mới.
- Nhân viên y tế (`ops`) nhận mọi event mới.
- Patient chỉ nhận event của encounter thuộc patient.
- Doctor chỉ nhận event của encounter được gán cho mình.
- Stream gửi keep-alive nếu chưa có event.

Giới hạn: không replay event cũ qua `Last-Event-ID`, không broker, mỗi connection polling SQLite riêng, chưa phù hợp scale nhiều instance. Cursor chỉ tiến theo event client được phép nhìn thấy; event không thuộc scope có thể tiếp tục bị query lại ở một số nhịp. Frontend cũng chưa có `EventSource.onerror`/backoff hiển thị trạng thái kết nối rõ ràng.

### 12.7. API inventory

| Method/path | Role | Mục đích |
| --- | --- | --- |
| `GET /api/health` | Public | Health check. |
| `POST /api/auth/login` | Public | Tạo session. |
| `POST /api/auth/logout` | Auth | Xóa session. |
| `GET /api/auth/me` | Auth | Lấy người dùng hiện tại. |
| `GET /api/rooms` | Auth | Danh sách phòng. |
| `GET /api/service-catalog` | Doctor | Catalog chỉ định. |
| `GET /api/appointments/suggestions` | Patient | Ba slot mock ngày mai. |
| `POST /api/appointments` | Patient | Tạo appointment + encounter. |
| `POST /api/encounters/walk-in` | Nhân viên y tế (`ops`) | Tạo patient + encounter walk-in. |
| `GET /api/encounters/{id}` | Chủ ca/nhân viên y tế (`ops`) | Hồ sơ đầy đủ, task, group, record, prescription. |
| `GET /api/patient/dashboard` | Patient | Encounter đang hoạt động và hành trình. |
| `POST /api/encounters/{id}/check-in` | Chủ ca/nhân viên y tế (`ops`) | Ghi đã đến viện. |
| `POST /api/encounters/{id}/pay` | Chủ ca/nhân viên y tế (`ops`) | Ghi thanh toán mock. |
| `POST /api/encounters/{id}/assign` | Nhân viên y tế (`ops`) | Gán bác sĩ/phòng và tạo khám ban đầu. |
| `POST /api/encounters/{id}/route-selection` | Patient | Chọn phòng + vào queue nhóm. |
| `POST /api/care-tasks/{id}/arrive` | Chủ ca/nhân viên y tế (`ops`) | Vào queue trực tiếp. |
| `POST /api/care-tasks/{id}/call` | Doctor/nhân viên y tế (`ops`) phụ trách | Gọi đúng đầu hàng. |
| `POST /api/care-tasks/{id}/start` | Doctor/nhân viên y tế (`ops`) phụ trách | Xác nhận vào phòng. |
| `POST /api/care-tasks/{id}/miss` | Doctor/nhân viên y tế (`ops`) phụ trách | Xử lý vắng. |
| `POST /api/care-tasks/{id}/perform` | Nhân viên y tế (`ops`) | Hoàn tất lượt cận lâm sàng theo nhóm. |
| `POST /api/care-tasks/{id}/result` | Nhân viên y tế (`ops`) | Trả kết quả riêng. |
| `POST /api/care-tasks/{id}/complete` | Nhân viên y tế (`ops`) | Hoàn tất nhà thuốc và encounter. |
| `GET /api/doctor/dashboard` | Doctor | Hàng khám được gán. |
| `POST /api/encounters/{id}/clinical` | Doctor phụ trách | Lưu khám/chỉ định/kết luận/đơn. |
| `GET /api/ops/dashboard` | Nhân viên y tế (`ops`) | Ca, lab, pharmacy, doctors, rooms. |
| `GET /api/encounters/{id}/events` | Chủ ca/nhân viên y tế (`ops`) | Timeline đầy đủ. |
| `GET /api/events/stream` | Auth | SSE theo role. |
| `GET /api/events/export.csv` | Nhân viên y tế (`ops`) | CSV event chung. |
| `GET /api/data/export.zip` | Nhân viên y tế (`ops`) | Dataset tổng hợp. |

## 13. Kiến trúc frontend hiện tại

### 13.1. Stack

- React 19 + TypeScript.
- Vite.
- Tailwind CSS 4.
- shadcn-style components trên Radix UI.
- Lucide icons.
- Sonner toast.
- Không React Router, query library hoặc global state library.

### 13.2. Cấu trúc

| File | Vai trò |
| --- | --- |
| [`frontend/src/App.tsx`](../frontend/src/App.tsx) | Types, API helper, auth shell và toàn bộ ba view. |
| [`frontend/src/index.css`](../frontend/src/index.css) | Theme, layout, responsive và component-level utility CSS. |
| [`frontend/src/components/ui`](../frontend/src/components/ui) | Các component shadcn đã dùng. |
| [`frontend/vite.config.ts`](../frontend/vite.config.ts) | React, Tailwind và alias `@`. |

Frontend hiện là single-page conditional render theo `user.role`, không có URL route riêng. `App.tsx` khoảng 560 dòng và giữ state local bằng hook. Với MVP, cách này giảm boilerplate; khi view tăng hoặc cần deep link mới đáng tách route/component.

### 13.3. Gọi API và state

- `API` lấy từ `VITE_API_URL`, mặc định `http://127.0.0.1:8000/api`.
- Helper `api<T>()` dùng `fetch`, JSON và `credentials: include`.
- Lỗi backend `detail` được hiển thị bằng toast.
- Khi khởi động, gọi `/auth/me`; nếu 401 thì về login.
- Không cache/query invalidation; mỗi action thành công gọi refresh view.
- Response chỉ được type-cast bằng TypeScript, chưa có runtime schema validation; thay đổi payload backend có thể gây lỗi UI muộn.
- Request gợi ý lịch chưa có nhánh `catch` riêng, và chưa có xử lý tập trung cho session hết hạn ở mọi request.

### 13.4. Realtime

| View | SSE | Polling dự phòng |
| --- | --- | --- |
| Patient | Có | 5 giây |
| Doctor | Có | 15 giây |
| Nhân viên y tế (`ops`) | Có | 15 giây |

Patient toast khi ID event gần nhất thay đổi. SSE không phát âm thanh/TTS. Khi trang đóng, không có notification hệ điều hành.

Polling và SSE hiện đều gọi refresh toàn view, có thể tạo request trùng và race hiển thị trong lúc người dùng thao tác. Đây chưa phải lỗi nghiêm trọng ở một máy demo, nhưng cần deduplicate/abort request cũ nếu mở rộng.

### 13.5. Responsive và UI kit

- Desktop: header sticky, sidebar 14rem, content grid.
- Mobile dưới 800px: ẩn sidebar, chuyển grid về một cột, thêm bottom navigation.
- Bảng nhân viên y tế có horizontal scroll.
- Có label, aria-label cho navigation và nút logout; nút chọn dịch vụ dùng `aria-pressed`.
- Chưa có kiểm thử tự động accessibility, keyboard-only, screen reader hoặc contrast.
- `frontend/index.html` hiện còn `lang="en"` và title mặc định `frontend`; cần đổi sang `lang="vi"`, tên sản phẩm và metadata tiếng Việt.
- Một số input walk-in dùng placeholder thay label, trạng thái gọi số chưa có vùng `aria-live`, và heading/card title chưa có hierarchy semantic ổn định.

### 13.6. Map/chỉ đường

Frontend dùng `LocationCard` để hiển thị:

- Tên phòng.
- Tòa nhà, tầng, khu.
- Chuỗi hướng dẫn từ catalog.

Không có SVG floor plan, route line, vị trí hiện tại hay highlight phòng trên sơ đồ. Vì vậy yêu cầu “show bản đồ” mới đạt phần hướng dẫn chữ, chưa đạt bản đồ trực quan.

CSS vẫn còn selector/animation bản đồ như `.hospital-map`, `.route-line`, `.map-room` nhưng component hiện không render chúng. Đây là dead CSS, không phải bằng chứng tính năng bản đồ đã tồn tại. `frontend/README.md` cũng vẫn là boilerplate Vite, chưa mô tả cách chạy hoặc kiến trúc dự án.

## 14. Ba use case AI đã chốt

### 14.1. Phạm vi và thứ tự ưu tiên

AI của dự án chỉ tập trung vào ba use case, theo thứ tự bắt buộc:

1. **US2 — tối ưu lộ trình khám**: ưu tiên cao nhất.
2. **US1 — gợi ý thời gian đặt lịch**: thực hiện sau US2.
3. **US3 — dự báo nhu cầu bệnh nhân, vật tư và thiết bị**: chỉ thực hiện nếu còn thời gian.

Queue, dependency, điều kiện chuẩn bị, gom dịch vụ theo điểm phục vụ, quyền truy cập và audit vẫn là rule xác định. AI chỉ dự báo hoặc xếp hạng trong tập hợp lựa chọn hợp lệ và luôn có heuristic fallback. Dự án không làm AI chẩn đoán, gợi ý chỉ định xét nghiệm, đọc kết quả, kê đơn hoặc triage lâm sàng.

| Use case | Hiện trạng code | Kiến trúc mục tiêu trong bản 2.0 |
| --- | --- | --- |
| US2 | Heuristic `active cases`, `queue_wait + travel` | TabPFN-3/Chronos-2 predictors + calibrated uncertainty + constrained rolling-horizon optimizer. |
| US1 | Đếm appointment và gắn nhãn mock | TabPFN-3 no-show/wait + Chronos-2 load + preference/capacity-aware ranker. |
| US3 | Chưa có model; dữ liệu synthetic | Chronos-2 hierarchical probabilistic forecast; material/equipment chỉ sau khi đủ contract. |

Các tên model ở cột mục tiêu là candidate được kiểm tra tại ngày 18/07/2026, không phải tuyên bố đã triển khai hoặc bảo đảm luôn thắng baseline.

### 14.2. US2 — gợi ý bác sĩ và tối ưu lộ trình khám

**Mục tiêu**: giảm tổng thời gian từ khi người bệnh đến viện đến khi hoàn tất cận lâm sàng, đủ kết quả và quay lại bác sĩ khám lượt cuối.

US2 gồm hai thời điểm ra quyết định:

1. **Trước khám lâm sàng**: lọc cứng theo chuyên khoa, lịch làm việc, quyền khám và điều kiện phù hợp; sau đó xếp hạng các bác sĩ hợp lệ theo thời gian chờ dự kiến, tải hiện tại, tính liên tục điều trị và ưu tiên thời gian của người bệnh. AI không tự suy luận chẩn đoán hay chuyển chuyên khoa.
2. **Sau khi bác sĩ chỉ định**: backend gom dịch vụ tương thích theo điểm phục vụ; hệ thống xếp hạng phòng tiếp theo dựa trên thời gian di chuyển, thời gian chờ, thời lượng thực hiện, thời gian trả kết quả, dependency và điều kiện chuẩn bị. Sau mỗi lượt hoàn tất, lộ trình được tính lại từ trạng thái mới nhất.

| Thành phần | Nội dung |
| --- | --- |
| Output | Danh sách bác sĩ/phòng đã xếp hạng; ETA p50/p90; thời gian dự kiến đủ kết quả và quay lại bác sĩ; lý do gợi ý. |
| Feature chính | Chuyên khoa và ca trực; queue snapshot; loại dịch vụ; thời lượng thực tế; TAT kết quả; vị trí/tầng/khu; dependency; chuẩn bị; mức ưu tiên; hạn chế di chuyển; thời điểm dự đoán. |
| Label | Thời gian chờ, thời gian phục vụ, TAT kết quả, tổng thời gian hoàn tất, số lần đổi lộ trình, phòng người bệnh chọn và việc có làm theo gợi ý hay không. |
| Baseline hiện tại | Bác sĩ có ít ca hoạt động nhất; phòng có `queue_wait + travel` nhỏ nhất. |
| Dữ liệu hiện có | Task/event, queue, room/floor, catalog, staff/shift và route selection; phần lớn lịch sử là synthetic. |
| Còn thiếu | Sơ đồ node–edge thật, queue snapshot tại prediction time, ca trực live, thiết bị/downtime, duration phân phối thật, điều kiện chuẩn bị có cấu trúc và kết quả đúng TAT. |
| Metric chính | Giảm tổng thời gian ca khám và thời gian chờ; tỷ lệ hoàn tất trước giờ dự kiến; sai số ETA; tỷ lệ chấp nhận gợi ý; không làm tăng chờ ở subgroup. |

Ràng buộc an toàn: bác sĩ là người duy nhất quyết định dịch vụ cần làm; người bệnh được chọn phòng khác trong danh sách hợp lệ; AI không được chuyển dịch vụ sang phòng không tương thích hoặc bỏ qua dependency/chuẩn bị.

### 14.3. US1 — gợi ý thời gian đặt lịch

**Mục tiêu**: đề xuất khung giờ vừa nằm trong khoảng thời gian người bệnh có thể đi khám, vừa giảm thời gian chờ và phân tán tải cho bệnh viện.

| Thành phần | Nội dung |
| --- | --- |
| Output | Top khung giờ phù hợp; thời gian chờ p50/p90; tải dự kiến; lý do như “ít chờ hơn” hoặc “phù hợp khoảng 08:00–10:00”. |
| Feature chính | Khoảng thời gian người bệnh chấp nhận; chuyên khoa/bác sĩ; lịch và công suất; số lịch đã đặt; lịch sử đến/hủy/no-show; walk-in theo giờ; ngày trong tuần, mùa và ngày lễ. |
| Label | Slot được chọn, đến đúng lịch hay không, thời gian chờ thực tế, tổng thời gian khám và tải tại thời điểm phục vụ. |
| Baseline hiện tại | Xếp slot theo số appointment đã đặt; nhãn “AI gợi ý (mock)”. |
| Dữ liệu hiện có | Appointment, thời điểm đặt, kênh, trạng thái, encounter và event check-in; chủ yếu synthetic. |
| Còn thiếu | Input thời gian thuận tiện của người bệnh, capacity thật theo bác sĩ/phòng, dữ liệu hủy/no-show đủ dài, lịch nghỉ/ngày lễ và walk-in thực tế. |
| Metric chính | Giảm thời gian chờ; giảm chênh lệch tải giữa các slot; tỷ lệ người bệnh chọn gợi ý; no-show không tăng. |

Người bệnh luôn được xem các slot khác và tự quyết định. Không dùng đặc điểm nhạy cảm để giảm quyền tiếp cận lịch khám.

### 14.4. US3 — dự báo nhu cầu bệnh nhân, vật tư và thiết bị

**Mục tiêu**: dự báo số lượt khám và số lượt dịch vụ theo thời gian để bệnh viện chuẩn bị đủ vật tư, thiết bị và năng lực phục vụ.

| Thành phần | Nội dung |
| --- | --- |
| Output | Dự báo p50/p90 số bệnh nhân theo ngày/giờ/chuyên khoa; số lượt từng dịch vụ; lượng vật tư cần; tải và nguy cơ thiếu công suất thiết bị. |
| Feature chính | Appointment/walk-in; lịch sử service code; mùa/ngày lễ; ca trực; công suất và downtime thiết bị; định mức vật tư theo dịch vụ; tồn kho, lô/hạn dùng, lead time nhập và hao hụt. |
| Label | Số lượt thực tế; lượng xuất dùng; stockout; vật tư hết hạn/hao hụt; số giờ thiết bị hoạt động/dừng; ca bị hoãn vì thiếu nguồn lực. |
| Baseline | Moving average theo ngày trong tuần và chuyên khoa; định mức vật tư × số lượt dự báo; ngưỡng công suất thiết bị. |
| Dữ liệu hiện có | Encounter/service tổng hợp, staff shift và operational snapshot synthetic. |
| Còn thiếu | Bảng tồn kho và giao dịch nhập–xuất–điều chỉnh, mapping dịch vụ–vật tư, equipment registry chuẩn, downtime/bảo trì/calibration và lead time nhà cung cấp. |
| Metric chính | Sai số forecast theo horizon; tỷ lệ stockout; vật tư hết hạn/hao hụt; số ca hoãn; mức sử dụng thiết bị. |

US3 chưa nên dự báo lượng vật tư khi chưa có mapping dịch vụ–vật tư và giao dịch kho thật; ở MVP chỉ nên dự báo số lượt bệnh nhân/dịch vụ.

### 14.5. Lộ trình triển khai AI

0. **Phase 0 — instrumentation**: đóng event/label/feature contract, decision/exposure log, timezone, queue episode, data quality và heuristic baseline; chưa train model nếu snapshot không tái tạo point-in-time.
1. **Phase 1 — US2**: benchmark TabPFN-3/TFT/CatBoost cho ETA/TAT và Chronos-2 cho tải ngắn hạn; calibrate interval; sau đó mới nối constrained optimizer và replay/shadow.
2. **Phase 2 — US1**: bổ sung preference/capacity/lifecycle; benchmark TabPFN-3 no-show/wait, Chronos-2 load và ranker; không dùng no-show risk để hạn chế access.
3. **Phase 3 — US3**: trước hết benchmark Chronos-2/TFT/Moirai 2.0 cho lượt bệnh nhân/dịch vụ và reconcile hierarchy; chỉ mở vật tư/thiết bị sau khi có BOM/inventory/equipment contract.
4. **Phase 4 — prospective validation**: shadow → human-factors → canary → pilot có đối chứng; model chỉ promote khi qua toàn bộ gate §14.12/§18.1.

Chỉ đưa model vào khi tốt hơn baseline trên dữ liệu theo thời gian, có metric theo subgroup, có giám sát drift và có thể quay lại heuristic ngay khi model lỗi.

### 14.6. Nguyên tắc chọn “model mạnh và hiệu quả”

Không dùng LLM để dự báo số phút chờ, no-show, tải hoặc route. Đây là dữ liệu bảng/chuỗi thời gian có ràng buộc; model chuyên biệt vừa chính xác hơn, rẻ hơn, dễ calibration và dễ triển khai on-prem. Kiến trúc dùng bốn lớp:

1. **Foundation model cho bảng**: `TabPFN-3` làm candidate chất lượng cao cho regression/classification trên dữ liệu vận hành nhỏ–trung bình; dùng checkpoint OOD khi benchmark cho giai đoạn drift. Trọng số public chỉ cho non-commercial evaluation; production phải có giấy phép thương mại hoặc chọn challenger có license phù hợp.
2. **Foundation model chuỗi thời gian**: `Chronos-2` cho forecast đa biến, probabilistic và known-future covariate; `TabPFN-TS-3` là challenger cho horizon ngắn.
3. **Model production challenger/fallback**: CatBoost quantile/classification/ranking, AutoGluon stacked ensemble hoặc model tree tương đương. Đây không phải “model đơn giản”; chúng là đối chứng production mạnh, CPU latency thấp và giúp phát hiện khi foundation model chỉ thắng benchmark chung nhưng không thắng dữ liệu bệnh viện.
4. **Solver xác định**: CP-SAT/min-cost flow/resource-constrained shortest path nhận distribution p50/p90 từ model và tối ưu dưới hard constraint. Solver không được thay bằng reinforcement learning trong pilot vì khó chứng minh an toàn, dễ tạo feedback loop và cần exploration trên người bệnh thật.

Model được promote theo Pareto frontier: metric chính, calibration, worst-subgroup, p95 latency, memory/cost, license/data-residency và khả năng fallback. “Model lớn nhất” không tự động là model tốt nhất.

### 14.7. Model catalog và vai trò cụ thể

| ID | Bài toán | Champion candidate | Challenger/fallback | Output đã calibration | Không được làm |
| --- | --- | --- | --- | --- | --- |
| `M-US2-WAIT` | Wait/service/result TAT theo candidate room/task | **TabPFN-3 regression ensemble** + conformalized quantile regression | Fine-tuned TFT khi đủ chuỗi; CatBoost `MultiQuantile`; queueing baseline | p10/p50/p90, interval, OOD/fallback flag | Không quyết định phòng hợp lệ. |
| `M-US2-LOAD` | Arrival/queue load 15–240 phút tới | **Chronos-2** multivariate + covariate | TabPFN-TS-3; fine-tuned TFT; seasonal profile | Quantile load theo room/service/horizon | Không tự cấp số/đổi priority. |
| `M-US2-RANK` | Xếp hạng bác sĩ/phòng hợp lệ | Utility rank từ `M-US2-WAIT` + CatBoostRanker khi đủ exposure log | Hand-tuned weighted score | score, NDCG features, reason codes | Không học mù từ lựa chọn lịch sử; không vượt eligibility. |
| `OPT-US2` | Chọn chuỗi điểm đến | **Receding-horizon CP-SAT/resource-constrained shortest path** tối ưu robust p90 | Heuristic `wait + travel` hiện tại | route, ETA, optimality gap, violated-soft-constraints | Hard-constraint violation phải bằng 0. |
| `M-US1-NOSHOW` | Xác suất no-show/late-arrival | **TabPFN-3 binary classifier** + isotonic/temperature calibration | CatBoost classifier; empirical rate | calibrated probability + interval | Không từ chối/giảm quyền đặt lịch. |
| `M-US1-WAIT` | Wait/load nếu chọn từng slot | **TabPFN-3 regression + Chronos-2 load feature** | CatBoost quantile | p50/p90 wait, expected load | Không tạo capacity giả. |
| `M-US1-RANK` | Top slot trong preference window | Contextual utility ranker; CatBoost YetiRankPairwise khi có candidate exposure/propensity | Constraint + weighted utility | top-k, utility decomposition, reason codes | Không dùng thuộc tính nhạy cảm để hạn chế access. |
| `M-US3-DEMAND` | Lượt encounter/service theo giờ/ngày/horizon | **Chronos-2** covariate-informed multivariate probabilistic forecast | Fine-tuned TFT; Moirai 2.0 on-prem; TabPFN-TS-3; seasonal naïve | p10/p50/p90 theo hierarchy | Không dự báo vật tư khi chưa có BOM/transaction. |
| `REC-US3` | Reconcile hospital→khoa→service | **MinT/shrinkage reconciliation** | bottom-up | forecast cộng khớp hierarchy | Không sửa số thật trong source. |
| `M-US3-EQUIP` | Tải/downtime hoặc nguy cơ thiếu công suất | Chronos-2 cho utilization; TabPFN-3 cho downtime risk khi có label | capacity threshold | load quantile/risk probability | Không tự lên lịch bảo trì khi chưa có SOP. |

**Candidate không đồng nghĩa champion**. Champion cuối cùng là model thắng protocol và gate tại §14.11–§14.12. Nếu CatBoost hoặc baseline thắng TabPFN/Chronos trên temporal holdout, phải dùng model thắng; cố giữ foundation model chỉ vì mới hơn là sai quy trình.

#### 14.7.1. Chiến lược train/fine-tune theo model

| Model | Cách dùng/train | Objective/tuning | Artifact bắt buộc |
| --- | --- | --- | --- |
| TabPFN-3 | Không train từ đầu. Chạy in-context/ensemble trên real-train; benchmark default, binary/regression và OOD checkpoint phù hợp. Fine-tune chỉ khi license/tooling và data đủ. | Chọn ensemble/preprocessor trên temporal validation; calibration riêng. Không chọn theo locked test. | Checkpoint/hash/license, preprocessing, context sampling, ensemble config, calibrator. |
| Chronos-2 | Zero-shot/in-context là mốc đầu; group các series liên quan và cung cấp past/known-future covariate. Chỉ fine-tune/adapt nếu implementation chính thức hỗ trợ và rolling backtest chứng minh lợi ích. | Weighted quantile loss theo horizon/series; tune context/group/covariate mapping, không tune vào test. | Model revision, context/horizon, frequency, scaler, covariate schema, reconciliation version. |
| TFT | Chỉ train khi có lịch sử site đủ dài. Dùng encoder window phủ seasonality cần thiết, quantile head `0.1/0.5/0.9`, early stopping. | Search hidden size/head/dropout/learning rate bằng rolling-origin validation; primary WQL, secondary coverage/latency. | Code/env seed, hyperparameter search space/trials, best epoch, checkpoint, calibrator. |
| CatBoost | Tạo strong production challenger CPU: `MultiQuantile` cho duration, classifier cho no-show, YetiRankPairwise cho ranking khi có exposure log. | Early stopping; class weight/cost threshold chỉ fit validation; monotonic constraint nếu được domain owner phê duyệt. | Feature order/category map, params, trees/hash, threshold/calibrator. |
| TabDiff/REaLTabFormer/TimeDP | Chỉ fit trên real-train đã de-identify; condition theo scenario/subgroup; generator validation tách khỏi downstream real-test. | Chọn epoch/config theo fidelity + privacy trên train/validation nội bộ; không dùng downstream locked test để lặp chỉnh generator. | Generator/checkpoint, schema/constraint, DP accountant nếu có, seed, synthetic report/manifest. |
| GPT-5.6 Sol/Terra | Không fine-tune cho MVP; Structured Outputs từ fact bundle synthetic, prompt/version cố định. Sol tạo/duyệt taxonomy-gold scenarios, Terra sinh batch. | SME rubric + rule validator + sample dual review; retry không được thay structured ground truth. | Model ID, prompt hash, JSON schema, input fact hash, output, validator/reviewer result; không PHI. |

Mọi thí nghiệm ghi GPU/CPU/RAM, wall-clock, energy/cost ước tính, batch/online latency và peak memory. Model có metric nhỉnh hơn nhưng vượt SLO/cost/data-residency hoặc license không phù hợp không được promote.

### 14.8. Thiết kế chi tiết US2

#### 14.8.1. US2-A — dự báo wait, service time và result TAT

- Tạo một row cho mỗi `(decision_id, candidate_room_id, service_group_id, prediction_time)`; feature chỉ lấy từ snapshot tại `prediction_time`.
- `M-US2-WAIT` dự báo riêng `queue_wait_min`, `service_duration_min`, `result_tat_min` và `travel_min`; tổng ETA được Monte Carlo/quantile composition, không cộng p90 một cách ngây thơ.
- Với label chưa kết thúc tại cutoff, dùng censoring flag và time-to-event evaluation hoặc loại theo rule có version; không điền bằng median tương lai.
- TabPFN-3 được benchmark ở chế độ regression ensemble. Quantile/CDF sau model được conformalize trên calibration slice; CatBoost MultiQuantile là challenger latency thấp.
- `M-US2-LOAD` cung cấp forecast tải ngắn hạn để tránh dự báo tĩnh khi nhiều người cùng nhận một gợi ý.

#### 14.8.2. US2-B — xếp hạng bác sĩ

1. Eligibility service lọc theo chuyên khoa, phạm vi hành nghề, ca trực, phòng, gender/language preference hợp lệ và continuity policy.
2. Mỗi candidate nhận wait p50/p90, workload dự kiến và continuity flag.
3. Utility mặc định: giảm p90 completion time, giới hạn overload, ưu tiên continuity trong biên được SOP duyệt.
4. Learning-to-rank chỉ bật khi log đủ `candidate_set`, vị trí hiển thị, action và propensity; dùng inverse-propensity/doubly-robust evaluation để không học lại bias của UI cũ.

#### 14.8.3. US2-C — route optimizer

```text
minimize  E[visit_completion_time]
        + lambda_risk * CVaR_90(completion_time)
        + lambda_move * travel_time
        + lambda_replan * number_of_replans
        + soft_penalties approved by SOP
```

Hard constraint: room–service compatibility, opening/shift/capacity, dependency, preparation, equipment availability, mobility/accessibility và không bỏ task. Optimizer chạy receding horizon sau mỗi event; route đã chọn chỉ bị thay khi lợi ích vượt `replan_margin_min` hoặc candidate hiện tại không còn hợp lệ. Allocation phải congestion-aware: giữ reservation TTL ngắn hoặc đưa projected assignment của các decision đồng thời vào solver để tránh mọi người dồn về một phòng.

#### 14.8.4. US2-D — uncertainty và fallback

Fallback sang heuristic nếu thiếu feature bắt buộc, OOD score vượt ngưỡng, p90–p10 quá rộng, prediction stale, model/feature version không tương thích, inference timeout hoặc drift alarm đỏ. UI hiển thị reason code xác định như `LOWER_P90_WAIT`, `SHORTER_TRAVEL`, `CONTINUITY_OF_CARE`, không diễn giải SHAP như quan hệ nhân quả.

### 14.9. Thiết kế chi tiết US1

US1 không phải một classifier “slot tốt/xấu”. Với mỗi slot hợp lệ trong preference window:

1. `M-US1-WAIT` dự báo p50/p90 wait và tải tại thời điểm phục vụ, dùng capacity thật và forecast walk-in từ Chronos-2.
2. `M-US1-NOSHOW` dự báo xác suất no-show/late-arrival để bệnh viện dự báo tải và gửi nhắc lịch; xác suất này không được dùng để ẩn slot, overbook tự động hoặc ưu tiên người “dễ đến” hơn nếu chưa có chính sách công bằng được duyệt.
3. `M-US1-RANK` tối ưu utility gồm phù hợp preference, p90 wait, expected visit duration và load smoothing. Slot ngoài thời gian người bệnh chấp nhận bị loại trước khi model chạy.
4. UI luôn cho xem slot khác, lưu candidate exposure, vị trí, lựa chọn và override. Acceptance rate chỉ là UX metric phụ vì có thể bị default/position bias.
5. Nếu triển khai safe contextual bandit sau này, bắt đầu bằng off-policy evaluation, capped exploration và hospital-approved guardrail; không exploration trực tiếp trong MVP/pilot đầu.

### 14.10. Thiết kế chi tiết US3

#### 14.10.1. Forecast hierarchy

Chronos-2 là champion cold-start để forecast đồng thời `encounter_count`, `service_count` theo giờ/ngày, khoa và service code với known-future covariate: lịch hẹn, capacity/shift, ngày trong tuần, ngày nghỉ, chiến dịch, planned downtime. Khi site có lịch sử đủ dài, fine-tune TFT và benchmark Moirai 2.0 on-prem/TabPFN-TS-3 làm challenger; model tốt nhất theo từng horizon có thể khác nhau. Output p10/p50/p90 được reconcile bằng MinT để tổng service khớp khoa và tổng khoa khớp bệnh viện.

Horizon tối thiểu phải benchmark riêng: `1h`, `4h`, `1d`, `7d`, `28d`. Model có thể khác theo horizon; không lấy một metric trung bình che lỗi ở horizon quan trọng.

#### 14.10.2. Vật tư

Chỉ mở sau khi có mapping version hóa `service_code → material_code + quantity`, giao dịch kho theo lô/hạn dùng, hao hụt và lead time. Nhu cầu vật tư được suy từ **distribution lượt dịch vụ × distribution định mức**, sau đó đưa vào stochastic inventory optimizer. Model không tự bịa BOM hoặc thay đổi safety stock.

#### 14.10.3. Thiết bị

Chronos-2 dự báo utilization/demand; TabPFN-3 chỉ dự báo downtime/failure risk khi có maintenance log và đủ positive event. Quyết định bảo trì vẫn do SOP/CMMS và kỹ sư thiết bị; output AI chỉ là tín hiệu lập kế hoạch.

### 14.11. Protocol train, split và calibration

1. **Đóng băng spec**: intended use, target, prediction time, exclusion, censoring, feature allowlist, metric, subgroup và action/fallback.
2. **Point-in-time join**: mọi feature có `event_time` và `available_time`; automated leakage test thử chèn “future sentinel” và phải phát hiện/loại được.
3. **Outer temporal test**: giữ giai đoạn cuối hoàn toàn ngoài train/tuning; group theo patient/encounter. Không dùng random split làm kết quả chính.
4. **Rolling-origin validation**: tối thiểu 3 cutoffs cho US1/US2 và 5 cutoffs cho US3; có gap tối thiểu bằng vòng đời label để tránh task chưa hoàn tất rò qua biên.
5. **Calibration slice**: nằm sau train và trước test; isotonic/temperature cho probability, conformalized quantile regression cho interval. Không calibration trên test.
6. **Synthetic isolation**: generator chỉ fit real-train; synthetic chỉ nằm trong train fold; test/calibration luôn real.
7. **External validation**: trước pilot nhiều cơ sở, giữ ít nhất một bệnh viện hoàn toàn ngoài train. Single-site result không được mô tả là generalizable.
8. **Confidence interval**: block bootstrap theo ngày/tuần và cluster theo encounter; báo point estimate + 95% CI, không chỉ một số trung bình.
9. **Locked test**: model selection dựa trên validation; test chỉ mở sau khi freeze. Mọi lần xem test tiếp theo tạo dataset version mới và được audit.

Ngưỡng readiness ban đầu để lập kế hoạch, không thay power analysis: US2 cần tối thiểu 200 label không censor cho mỗi service–room trọng yếu và bao phủ ≥12 tuần; US1 cần bao phủ ≥6 tháng cùng đủ positive no-show/late-arrival cho từng khoa; US3 hourly cần ≥6 tháng cho pilot và ≥12–24 tháng để đánh giá seasonality năm. Dữ liệu hiện tại 30 ngày chỉ đủ demo pipeline.

### 14.12. Metrics và cổng nghiệm thu từng model

Các ngưỡng dưới đây là **project defaults để bắt đầu thiết kế**, không phải chuẩn pháp lý hay bằng chứng universal. Trước khi mở locked test, bệnh viện phải chốt primary endpoint, minimum meaningful effect, non-inferiority/fairness margin và sample size/power; có thể siết ngưỡng nhưng không được nới sau khi đã xem test.

#### 14.12.1. Component metrics

| Model | Metric chính | Metric calibration/guardrail | Cổng offline khởi tạo |
| --- | --- | --- | --- |
| `M-US2-WAIT` | MAE/MedAE theo phút; weighted pinball loss p50/p90; CRPS | Coverage 80/90%, interval width, signed bias, subgroup MAE | WQL và MAE tốt hơn best baseline ≥10%; coverage 90% nằm 87–93%; không subgroup trọng yếu có MAE ratio >1,20 nếu CI đủ tin cậy. |
| `M-US2-LOAD` | WQL, RMSSE/MASE theo horizon | Bias, coverage, peak recall | MASE <1 và WQL tốt hơn seasonal baseline ≥10% ở horizon vận hành. |
| `M-US2-RANK` | NDCG@3, pairwise accuracy, expected utility/regret | Exposure/position bias, override | NDCG@3 tăng ≥5% và replay utility tốt hơn baseline với 95% CI không cắt 0. |
| `OPT-US2` | Total visit duration, p90 wait, completion time/CVaR90 | Hard violation, solver timeout/gap, replan count, load concentration | Hard violation = 0; replay/simulation giảm completion time ≥8%; không tăng p90 subgroup >5%; solver success ≥99,9%. |
| `M-US1-NOSHOW` | AUPRC; Brier score; log loss | ECE, calibration slope/intercept, subgroup calibration | AUPRC tăng ≥5% tương đối và Brier skill >0; ECE ≤0,03; slope 0,9–1,1. |
| `M-US1-WAIT` | MAE, WQL p50/p90 | Coverage, bias, subgroup MAE | Tốt hơn baseline ≥10%; coverage trong ±3 điểm % nominal. |
| `M-US1-RANK` | NDCG@3, expected wait/load utility | No-show/access non-inferiority, slot coverage | NDCG@3 tăng ≥5%; projected wait giảm ≥5%; no-show và access gap không xấu quá margin đã duyệt. |
| `M-US3-DEMAND` | Weighted quantile loss/CRPS; RMSSE/MASE; WAPE theo horizon | Bias, 80/90% coverage, hierarchy coherence | WQL tốt hơn seasonal naïve ≥10%; MASE <1; absolute bias ≤5%; coverage trong ±5 điểm %; incoherence sau reconcile = 0. |
| `M-US3-EQUIP` | AUPRC/Brier cho downtime hoặc WQL cho utilization | Calibration, false-alert burden | Vượt capacity/rule baseline và không quá alert budget của đội thiết bị. |

`Accuracy`, AUROC đơn lẻ, acceptance rate hoặc R² đơn lẻ không đủ để promote. Với class hiếm dùng AUPRC; với probability dùng Brier/calibration; với quantile dùng pinball/coverage; với quyết định route phải đo outcome end-to-end và constraint.

#### 14.12.2. End-to-end và online gates

| Giai đoạn | Thời lượng tối thiểu | Điều kiện đi tiếp |
| --- | --- | --- |
| Offline replay | ≥3 temporal folds | Vượt component gate; 0 leakage/constraint violation; dataset/model card hoàn tất. |
| Shadow | 4–8 tuần, không tác động UI | p95 prediction <300 ms/model, end-to-end route <1 s; availability ≥99,9%; coverage/calibration không drift quá tolerance; 0 unsafe candidate. |
| Silent prospective validation | Đủ sample size đã đăng ký trước | Outcome thực tế và subgroup non-inferior; operator review reason/fallback log; không tuning trên outcome đang bị khóa. |
| Canary | 5–10% flow/khoa đã duyệt | Hard violation = 0; p90 wait/visit không tăng >5%; error/fallback trong budget; có nút tắt tức thời. |
| Pilot có đối chứng | stepped-wedge hoặc cluster/time randomized nếu khả thi | Primary endpoint cải thiện với CI theo protocol; no-show/access/fairness không xấu; hội đồng phê duyệt rollout. |

Rollback ngay khi có candidate không hợp lệ, timestamp/feature corruption, hard-constraint violation, p95 latency vượt SLO liên tiếp, subgroup harm vượt margin, calibration alarm đỏ hoặc model version/feature version không khớp. Rollback đưa toàn bộ decision về heuristic đã kiểm thử, không để request thất bại.

### 14.13. Kiến trúc inference và MLOps mục tiêu

```mermaid
flowchart LR
    A["Event + operational DB"] --> B["Point-in-time feature builder"]
    B --> C[("Offline feature store")]
    B --> D[("Online feature cache")]
    C --> E["Train + rolling backtest"]
    E --> F["Calibration + model card"]
    F --> G["Model registry"]
    D --> H["Decision service"]
    G --> H
    H --> I["Eligibility and policy rules"]
    I --> J["Predictors"]
    J --> K["Constrained optimizer"]
    K --> L["Recommendation API"]
    L --> M["Human choice or override"]
    H --> N["Decision audit log"]
    M --> N
    N --> O["Drift, quality, outcome monitoring"]
    O --> P{"Alarm?"}
    P -- Yes --> Q["Heuristic fallback and rollback"]
    P -- No --> R["Continue and periodic review"]
```

Mỗi prediction ghi `decision_id`, `prediction_time`, entity/candidate set, feature view/version/hash, model/checkpoint/calibrator version, raw output, calibrated output/interval, rule/optimizer version, recommendation, action thực tế, override/fallback reason, latency và outcome khi có. Training và serving dùng cùng feature transformation artifact để tránh offline–online skew.

## 15. Data contract cho US1, US2 và US3

### 15.1. Định danh và lineage

- `patient_key`, `encounter_id`, `appointment_id`, `task_id`, `queue_ticket_id`, `event_id` ổn định.
- Khóa dùng cho ML phải pseudonymized; thông tin định danh trực tiếp tách khỏi feature store.
- `source_system`, `source_record_id`, `schema_version`, `created_at`, `updated_at`, `ingested_at`.
- `is_synthetic`, `consent/purpose`, retention class và data owner.

### 15.2. Thời gian

Mọi mốc dùng ISO 8601 có timezone và clock đồng bộ:

- appointment created/scheduled/cancelled.
- hospital arrived/check-in/payment.
- route recommended/selected.
- room arrived/queue joined/called/missed/entered.
- service started/performed/completed.
- sample collected/received/analyzed/validated/released.
- all-results-ready/follow-up queued/called/completed.
- prescribed/pharmacy queued/dispensed/checked-out.

Các mốc `sample_collected/received/analyzed/validated/released`, `departed_location/arrived_location` và `all-results-ready` là **contract mục tiêu**; live flow hiện chưa ghi đủ. Cho đến khi có event thật, label tương ứng phải là `unavailable`, không được suy diễn từ timestamp seed đều 5 phút.

Không suy duration từ event thiếu hoặc timestamp server/client lẫn lộn mà không có provenance.

### 15.3. Người bệnh

- **US1**: khoảng ngày/giờ có thể đi khám, chuyên khoa/bác sĩ mong muốn, khoảng cách hoặc thời gian đến viện, lịch sử appointment/hủy/no-show.
- **US2**: hạn chế di chuyển, nhu cầu hỗ trợ, ngôn ngữ/người đi cùng và preference về bác sĩ/điểm đến.
- Chỉ dùng nhóm tuổi hoặc priority khi có chính sách nghiệp vụ rõ; không mặc định đưa bệnh án, bệnh nền, dị ứng hay thuốc vào feature của ba US.
- Không giữ tên, số điện thoại, địa chỉ chi tiết hoặc patient ID trực tiếp trong training set.

### 15.4. Nhân viên

- Mã nhân viên pseudonymized.
- Role, khoa, chuyên khoa chính/phụ, phạm vi hành nghề, kỹ năng/kỹ thuật được phép.
- Ca trực, phòng, giờ vào/ra thực tế, nghỉ giữa ca.
- Workload đồng thời, số task hoàn tất, service duration.
- **US1/US2** dùng capacity và availability, không dùng model để chấm điểm chất lượng cá nhân.
- **US3** dùng tổng năng lực theo ca/phòng; không xuất forecast đánh giá riêng từng nhân viên.

### 15.5. Phòng, thiết bị và dịch vụ

- Mã tòa/tầng/khu/phòng; tọa độ graph hoặc thời gian đi thực nghiệm giữa các node.
- Mã service chuẩn, phiên bản catalog, preparation, duration target, TAT target.
- Máy/thiết bị, trạng thái, downtime, calibration/repeat.
- Capacity theo ca, số quầy/máy/phòng đang hoạt động.
- **US3** cần thêm mapping `service_code → material_code + quantity`, danh mục vật tư/đơn vị, tồn theo lô–hạn dùng, giao dịch nhập/xuất/điều chỉnh/hủy, safety stock và lead time nhà cung cấp.

### 15.6. Queue snapshot

Tại thời điểm recommend/select/arrive/call cần lưu:

- Số nhóm phía trước, không chỉ số ticket.
- Service mix của nhóm phía trước.
- Người đang được gọi/đang thực hiện.
- Nhân viên và thiết bị khả dụng.
- Priority class và lý do ưu tiên.
- Estimated wait tại thời điểm đó và actual wait sau này.
- Phiên bản thuật toán/model, feature snapshot và confidence.

### 15.7. Dữ liệu lấy từ luồng khám nhưng không làm AI lâm sàng

- **US2** chỉ cần chuyên khoa/bác sĩ hợp lệ, service code do bác sĩ đã chỉ định, priority đã được xác nhận, điều kiện chuẩn bị, dependency và trạng thái kết quả.
- **US3** dùng số lượt service code để dự báo nhu cầu, không dùng nội dung chẩn đoán để đề xuất điều trị.
- Triệu chứng, chẩn đoán, kết quả chi tiết và đơn thuốc vẫn thuộc hồ sơ nghiệp vụ/audit nhưng mặc định không đi vào feature store của ba US.
- Nếu sau này muốn dùng dữ liệu lâm sàng cho mục đích khác, phải mở một phạm vi, đánh giá pháp lý và validation riêng; không gộp vào roadmap hiện tại.

### 15.8. Nhãn

| Use case | Nhãn nên dùng |
| --- | --- |
| **US1** | Slot được chọn; check-in/no-show; `called_at - checkin_at`; tải phòng/bác sĩ lúc phục vụ. |
| **US2** | Queue wait, service time, result TAT, travel time, thời điểm đủ kết quả, thời điểm quay lại bác sĩ, tổng visit duration và việc chấp nhận/override gợi ý. |
| **US3** | Lượt encounter/service theo horizon; lượng vật tư xuất dùng/hao hụt/stockout; equipment utilization/downtime và ca hoãn do thiếu nguồn lực. |

### 15.9. Tránh data leakage

- Feature chỉ được chứa dữ liệu đã biết tại `prediction_time`.
- Không dùng `completed_at`, kết quả cuối, tồn kho tương lai hoặc tổng tải cuối ngày để dự báo quyết định xảy ra trước đó.
- Split theo thời gian và theo patient; không để cùng patient/template lọt cả train và test.
- Fit scaler/encoder chỉ trên train.
- Với routing, không dùng queue wait thực tế tương lai làm feature; chỉ dùng snapshot lúc recommend.
- Với US3, không dùng giao dịch nhập kho phát sinh sau horizon forecast làm feature.
- Giữ một giai đoạn hoàn toàn ngoài train để temporal validation; nếu mở rộng nhiều cơ sở thì giữ thêm một bệnh viện ngoài train.

### 15.10. Decision/exposure log bắt buộc

Nhãn “đã chọn” chỉ có ý nghĩa khi biết người dùng đã được thấy những lựa chọn nào. Mỗi lần recommend phải ghi một record bất biến:

| Nhóm trường | Trường tối thiểu |
| --- | --- |
| Định danh | `decision_id`, use case, patient/encounter/appointment pseudonymous key, `prediction_time`, site. |
| Candidate exposure | Toàn bộ `candidate_id`, eligibility result/reason, vị trí hiển thị, capacity snapshot, score cũ nếu có. |
| Feature lineage | `feature_view_version`, event-time watermark, feature hash, missing/OOD flags. Không ghi PHI thừa vào log. |
| Model | Model/checkpoint/calibrator version, raw score/distribution, calibrated quantile/probability, uncertainty, latency. |
| Policy/optimizer | Rule/constraint/graph/solver version, objective weights, optimality gap, timeout, fallback state. |
| Action | Recommendation, lựa chọn thực tế, timestamp, actor, override/opt-out/fallback reason. |
| Outcome | Label version, thời điểm nhãn chín, actual wait/service/TAT/visit duration/no-show/count và censoring. |
| Causal/OPE | Logging-policy probability/propensity khi thực sự có randomization an toàn; không bịa propensity cho policy xác định. |

Không log candidate set đồng nghĩa không thể đánh giá ranking đúng, không thể đo exposure fairness và không thể dùng off-policy evaluation đáng tin cậy.

### 15.11. Label specification

| Label ID | Công thức/source of truth | Censoring/missing | Exclusion chính |
| --- | --- | --- | --- |
| `queue_wait_min_v1` | `(started_at hoặc entered_room_at) - queue_joined_at` của cùng queue episode | Chưa start tại cutoff là right-censored; không điền bằng wait trung bình tương lai | Ticket test/duplicate, timestamp đảo, requeue không có episode ID. |
| `service_duration_min_v1` | `service_performed_at - started_at` hoặc `completed_at - started_at` theo service contract | Censored nếu chưa hoàn tất; tách active work khỏi result TAT | Batch record không có start thật, sửa tay không audit. |
| `result_tat_min_v1` | `result_released_at - specimen_collected_at/service_performed_at`; provenance theo loại dịch vụ | Nếu live flow chưa có mốc collect/release thì gắn `label_unavailable`, không suy diễn từ seed | Result hủy/recollect phải là episode mới. |
| `travel_min_v1` | `arrived_next_location_at - departed_previous_location_at` với node graph | Thiếu một đầu mốc là missing, không dùng floor distance làm label | Thời gian có service/đợi xen giữa mà không tách được. |
| `visit_duration_min_v1` | `checked_out_at - checkin_at` | Right-censored khi encounter chưa đóng; báo abandonment riêng | Multi-day encounter hoặc clock lỗi. |
| `no_show_v1` | Không check-in trước `scheduled_at + grace_period` và không có cancellation hợp lệ trước cutoff | Pending cho đến khi qua grace/cutoff; late arrival là label riêng | Lịch test, bệnh viện hủy, bác sĩ hủy, reschedule phải tách. |
| `slot_selected_v1` | Slot người bệnh chọn trong candidate exposure | Chỉ dùng cho UX/ranker phụ, không coi là ground-truth “slot tối ưu” | Không có exposure log hoặc UI default không được ghi. |
| `encounter_count_v1` | Count encounter hợp lệ theo event-time bucket/site/khoa | Zero là quan sát thật, không đổi thành null | Test/demo trộn real, duplicate encounter. |
| `service_count_v1` | Count service performed theo service code/version và bucket | Repeated/recollected giữ reason code | Catalog không version hoặc service mapping mơ hồ. |
| `material_consumption_v1` | Tổng inventory issue/adjustment có reason, lot và unit chuẩn | Missing transaction không được suy thành 0 | Chưa có BOM/unit conversion/version. |

Mỗi label cần owner, SQL/code commit, schema version, timezone, unit, freshness, expected delay, quality test và change log. Thay định nghĩa label tạo version mới; không cập nhật âm thầm bảng cũ.

### 15.12. Feature allowlist theo use case

| Nhóm dữ liệu | US1 | US2 | US3 | Ghi chú |
| --- | --- | --- | --- | --- |
| Appointment/capacity/calendar | Cho phép | Cho phép khi liên quan queue/shift | Cho phép | Point-in-time only. |
| Queue/task/service/room/graph | Tải tổng hợp | Cho phép | Count/capacity tổng hợp | Service code do bác sĩ đã chỉ định; AI không sinh chỉ định. |
| Staff/shift | Capacity/availability | Eligibility + capacity | Aggregate capacity | Không dùng model để xếp hạng chất lượng cá nhân. |
| Mobility/accessibility/preference | Chỉ preference lịch | Hard/soft constraint được SOP duyệt | Không | Dùng để giảm gánh nặng, không giảm quyền tiếp cận. |
| Age/sex/region/language | Audit fairness; feature chỉ khi có lý do được phê duyệt | Audit fairness; feature hạn chế | Aggregate demand nếu hợp pháp/cần thiết | Kho audit tách và hạn chế quyền. |
| Vitals, symptoms, diagnosis, result text, prescription | **Cấm mặc định** | **Cấm mặc định** | **Cấm mặc định** | Mở phạm vi mới nếu muốn AI lâm sàng. |
| Tên, điện thoại, địa chỉ chi tiết, raw patient ID | Cấm | Cấm | Cấm | Chỉ pseudonymous key trong ML. |
| `is_synthetic`/source/quality flags | Bắt buộc | Bắt buộc | Bắt buộc | Không để synthetic lọt vào test/monitor production. |

### 15.13. Dataset/model manifest cho mỗi lần train

Manifest phải có: dataset ID/hash, source site và period; schema/event/feature/label version; inclusion/exclusion; row/patient/encounter count; missingness; subgroup distribution; synthetic ratio/generator manifest; split boundaries; leakage-test result; code/environment lock; base model/checkpoint/license; hyperparameter/prompt hash nếu có; calibration method; metric và confidence interval; approver. Model artifact không có manifest hoặc license không rõ không được đưa vào registry production.

## 16. Quản trị, bảo mật và AI safety

Tại thời điểm tài liệu này được rà soát (18/07/2026), Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 và Nghị định 356/2025/NĐ-CP đã có hiệu lực từ 01/01/2026; Nghị định 356 thay thế khung Nghị định 13/2023 trước đó. Thông tin về tình trạng sức khỏe thuộc dữ liệu cá nhân nhạy cảm. Đây là mốc pháp lý phải đánh giá lại cùng chuyên gia pháp chế khi chuyển từ demo sang pilot, không phải tuyên bố tuân thủ của repo.

Nếu dùng xử lý tự động/AI trên dữ liệu cá nhân, khung hiện hành đặt ra yêu cầu thông báo, giải thích nguyên tắc hoạt động và ảnh hưởng của hệ thống, đồng thời cung cấp lựa chọn từ chối trong trường hợp áp dụng. Vì vậy mỗi AI use case phải có `purpose`, `prediction_time`, dữ liệu đầu vào, output, người chịu trách nhiệm, cách override/opt-out và audit trail; không được chỉ thêm một model vào pipeline kỹ thuật.

Thông tin sức khỏe và hồ sơ bệnh án là dữ liệu nhạy cảm. Nếu đi xa hơn hackathon, tối thiểu cần:

- Mục đích xử lý và căn cứ pháp lý rõ cho vận hành, nghiên cứu và huấn luyện model.
- Data minimization: nhiều dữ liệu hơn không đồng nghĩa model tốt hơn; trường không có mục đích chỉ làm tăng rủi ro và nhiễu.
- Phân quyền theo vai trò, khoa, phòng, ca trực và quan hệ điều trị.
- Mã hóa khi truyền/lưu, secret management, backup/restore và audit truy cập.
- Ký/xác nhận điện tử nội dung bệnh án theo quy định hiện hành nếu triển khai thật.
- De-identification/pseudonymization trước khi đưa dữ liệu sang môi trường phân tích.
- Registry cho dataset/model, intended use, owner, version, metric, subgroup evaluation và approval.
- Human override, fallback deterministic và rollback model.
- Theo dõi drift, calibration, lỗi, near-miss và tác động theo nhóm tuổi/giới/khu vực/khả năng vận động.
- Không dùng dữ liệu synthetic để chứng nhận an toàn lâm sàng.

WHO nhấn mạnh quyền tự chủ, an toàn, minh bạch, trách nhiệm, công bằng và tính bền vững; AI y tế phải hỗ trợ chứ không thay thế trách nhiệm chuyên môn của con người.

Hồ sơ bệnh án điện tử cần tham chiếu Thông tư 13/2025/TT-BYT về đầy đủ nội dung, xác nhận điện tử, bảo mật, sao lưu/khôi phục và lộ trình triển khai. Đơn thuốc điện tử hiện còn là text JSON đơn giản trong MVP; nếu kết nối thật phải đánh giá Thông tư 26/2025/TT-BYT và hệ thống đơn thuốc quốc gia. Các yêu cầu đó đang ngoài phạm vi implementation hiện tại.

### 16.1. Ranh giới LLM/RAG

Ba use case US1–US3 **không dùng RAG/LLM ở đường quyết định online**. Không dùng LLM để xác định priority, chuyên khoa, eligibility, preparation, dependency, ETA, phòng hoặc hướng dẫn lâm sàng. Lý do gợi ý được tạo bằng reason code từ dữ liệu có cấu trúc và template đã phê duyệt.

Nếu sau này thêm trợ lý hỏi đáp SOP/catalog/map, phải mở use case thứ tư với corpus version hóa, effective date, ACL và validation riêng: retrieval Recall@k/NDCG/MRR; citation precision/completeness; unsupported-claim/contradiction/stale-document rate; prompt-injection, source poisoning và PHI/ACL leakage. Unsupported critical instruction và unauthorized retrieval phải bằng 0. LLM-as-judge chỉ là metric phụ sau khi được đối chiếu chuyên gia.

### 16.2. Safety case và hazard register

Trước shadow phải có hazard log tối thiểu cho: trì hoãn người bệnh ưu tiên; room/service không tương thích; bỏ dependency/preparation; route không tiếp cận được; queue/staff/equipment overload; stockout; stale/incorrect timestamp; automation bias; privacy/ACL failure; model/vendor outage. Mỗi hazard ghi severity, likelihood, detectability, preventive control, monitoring, owner và rollback.

Hard rule nằm ngoài model và luôn thắng output model. Một output vi phạm hard rule phải bị reject trước API response, phát incident và chuyển sang heuristic; không “cảnh báo rồi vẫn cho đi tiếp”. Vì đây là AI vận hành chứ không phải chẩn đoán/điều trị, không mặc định gọi hệ thống là SaMD, nhưng trước pilot vẫn phải có memo phân loại pháp lý dựa trên intended use tại Việt Nam. Nếu mở sang triage, chẩn đoán, chỉ định hoặc kê đơn, phải tạo hồ sơ validation lâm sàng hoàn toàn mới.

### 16.3. Model card, system card và phê duyệt

Mỗi model card ghi model/version/hash, base model/license, intended/prohibited use, owner/approver, source/split dữ liệu, synthetic ratio, feature/label/horizon, metric + 95% CI, subgroup/site/time validation, calibration, known failure/OOD, latency/compute, privacy/security review, fallback, monitor, expiry và change log.

US2 là một **hệ thống** gồm nhiều predictor + rules + optimizer + UI, nên ngoài model card phải có system card và end-to-end validation report. Approval tối thiểu: product/operations owner, data/ML owner, security/privacy, clinical safety representative và pháp chế khi chuyển sang dữ liệu thật.

### 16.4. Human-factors và automation bias

Simulated-use test phải có bệnh nhân lớn tuổi, người cần hỗ trợ di chuyển, người ít kỹ năng số, lễ tân/điều dưỡng/kỹ thuật viên/bác sĩ. Kịch bản gồm model đúng, model sai nhưng có vẻ hợp lý, ETA uncertainty rộng, stale queue, timeout/fallback, override và route không khả dụng.

Metric: critical-task completion; wrong-room/dependency error; time-on-task; hiểu đúng p50/p90; override success/time; tỷ lệ chấp nhận đúng và từ chối sai; automation-bias rate; alert burden. Gate: 0 critical use error do UI/giải thích; override và fallback luôn thực hiện được; human+AI ít nhất non-inferior workflow heuristic trên safety endpoint. SUS/NASA-TLX chỉ là metric UX phụ.

### 16.5. Drift, monitoring và retraining

| Lớp | Metric/cảnh báo | Nhịp |
| --- | --- | --- |
| Contract | schema/version, volume, missing/late/duplicate, timestamp order, freshness, unknown category, synthetic contamination | Mỗi batch và hằng ngày |
| Input/OOD | PSI/JSD/KS/Wasserstein theo feature, khoa, ca, site; OOD/abstention rate | Hằng tuần; real-time cho hard range |
| Performance | MAE/WQL/coverage/bias; AUPRC/Brier/calibration; WAPE/MASE; benefit-vs-baseline | Khi label chín, tối thiểu hằng tháng |
| Fairness | Error, coverage, access, wait/walking burden và benefit-vs-baseline theo subgroup/intersection đủ mẫu | Hằng tháng/quý |
| Vận hành | p50/p95/p99 latency, availability, timeout, fallback, solver gap, replan/override | Real-time và hằng ngày |
| Safety/privacy | constraint/ACL violation, wrong room, near-miss, urgent delay, PHI leakage, complaint | Real-time |

Không dùng một ngưỡng PSI phổ quát để tự động retrain. Control limit phải học từ baseline và practical effect size. Không continuous online learning. Retraining tạo immutable version mới, chạy lại temporal validation, calibration, fairness, safety và approval; thay UI/output yêu cầu human-factors review lại.

### 16.6. Stop rule và rollback drill

Rollback ngay khi có bất kỳ hard-rule/ACL violation; feature schema không tương thích; không xác định được prediction-time snapshot; safety/subgroup harm vượt margin; calibration/latency vượt release limit trong cửa sổ liên tiếp; hoặc model service lỗi mà fallback không hoạt động. Mỗi quý chạy rollback drill: vô hiệu model, chuyển heuristic, xác minh audit log và khôi phục bản model trước. Rollback phải hoàn thành mà không làm gián đoạn queue transaction.

## 17. Khoảng trống và kế hoạch xử lý

Các mục dưới đây là khoảng trống của implementation đã được phát hiện khi rà repository. Bản 2.0 **xử lý đầy đủ ở cấp thiết kế, contract và tiêu chí nghiệm thu**; những mục cần code/database/UI vẫn mang trạng thái `CHƯA TRIỂN KHAI` cho đến khi có commit và test tương ứng. Không đổi nhãn thành “Đã có” chỉ vì tài liệu đã mô tả cách sửa.

### 17.1. P0 — cần trước khi demo được xem là nhất quán

1. Cho phép bác sĩ kết luận/kê đơn ngay ở khám ban đầu khi không cần cận lâm sàng.
2. Điều phối đúng phòng khám theo chuyên khoa thay vì mặc định mọi ca vào `CL-201`.
3. Lọc bác sĩ đúng chuyên khoa trên UI nhân viên y tế.
4. Thêm thao tác để nhân viên y tế xác nhận người bệnh đã đến cho nhóm `queued`.
5. Dùng form kết quả theo `result_schema_json` và cho abnormal flag; không hard-code kết quả bình thường.
6. Thay ngày tái khám hard-code bằng input.
7. Đồng bộ event taxonomy live/synthetic và version seed/manifest.
8. Nêu rõ UI “15 CSV + manifest”, tránh gọi mơ hồ 16 dataset.

### 17.2. P1 — tăng chất lượng nghiệp vụ

1. Tạo cơ chế để người walk-in nhận session/link/QR hoặc mã truy cập hành trình.
2. Thêm triage/sinh hiệu live trước điều phối, có priority policy rõ.
3. Tách điểm phục vụ của nhân viên y tế theo phòng và giới hạn theo ca trực.
4. Tự sinh kết quả nền trong demo theo `result_turnaround_min`, nhưng vẫn cho nhân viên y tế nhập tay.
5. Thêm expected return time và progress “x/y kết quả”.
6. Thêm sơ đồ SVG bốn tầng hoặc graph node–edge, highlight điểm hiện tại/tiếp theo.
7. Chuẩn hóa prescription và diagnosis ở mức vừa đủ.
8. Bổ sung cancellation/no-show/late-arrival workflow cho ca thật.

### 17.3. P2 — chuẩn bị pilot/AI

1. Data dictionary, schema version, timezone, enum và unit.
2. **US2**: ghi feature snapshot tại lúc gợi ý/chọn/đến/gọi; bổ sung graph di chuyển, staff shift, equipment và queue snapshot live.
3. **US1**: bổ sung khoảng thời gian thuận tiện của người bệnh, capacity slot và lifecycle hủy/no-show/late-arrival.
4. **US3**: chỉ sau US2 và US1, bổ sung mapping dịch vụ–vật tư, inventory transaction, equipment registry và downtime.
5. De-identification/export policy; loại tên/số điện thoại khỏi dataset.
6. Baseline và dashboard chất lượng dữ liệu theo đúng thứ tự US2 → US1 → US3.
7. Tách API/router/service hoặc thay SQLite/SSE chỉ khi phạm vi/concurrency đo được thực sự vượt trần MVP.

### 17.4. Rủi ro kỹ thuật phải đóng trước khi chứa dữ liệu thật

1. Tách hoàn toàn demo seeding khỏi production; vô hiệu hóa tài khoản `demo123`, sửa parser password hash để mọi dữ liệu sai định dạng trả 401 an toàn.
2. Cưỡng chế `synthetic_only` ở từng truy vấn export và kiểm thử rằng một row thật giả lập không xuất hiện trong bất kỳ CSV nào.
3. Thêm CSRF/rate limit/login audit, RBAC theo khoa–phòng–ca trực, secret rotation và chính sách session production.
4. Làm queue ticket atomic, có unique constraint/idempotency/retry; không dựa đơn thuần vào `MAX + 1` khi có nhiều quầy.
5. Dùng timestamp có timezone, clock chuẩn và quy tắc ngày nghiệp vụ rõ; thêm index cho truy vấn queue/event nóng.
6. Ràng buộc state transition, status enum và dependency acyclic ở service/database thay vì để endpoint tự cập nhật rời rạc.
7. Tách role `ops` thành lễ tân, điều dưỡng, kỹ thuật viên, bác sĩ đọc kết quả và dược sĩ; kiểm tra cả phòng được phân công và shift đang hoạt động.
8. Bảo đảm export, log, exception và analytics không chứa identifier trực tiếp ngoài mục đích được cấp quyền.
9. Bổ sung SSE reconnect/replay hoặc chấp nhận polling có deduplication; tránh mỗi tab tạo một vòng query SQLite không giới hạn.
10. Thay `CareTask.kind = lab` dùng chung cho cả X-quang, siêu âm, ECG bằng taxonomy loại dịch vụ rõ mà vẫn giữ migration tương thích.

### 17.5. Remediation P0 — nhất quán demo

| ID | Owner gợi ý | Biện pháp đã chốt trong thiết kế | Acceptance criteria trước khi đổi trạng thái |
| --- | --- | --- | --- |
| P0-1 | Backend + Doctor UI | Tách consultation outcome `NO_ANCILLARY_REQUIRED`; cho phép kết luận/kê đơn ở phase ban đầu và đi thẳng pharmacy/checkout theo state machine. | E2E ca không chỉ định: không tạo follow-up blocked; lưu clinical record/prescription; pharmacy và checkout hợp lệ; ca có chỉ định vẫn bị khóa đến đủ result. |
| P0-2 | Backend | Eligibility service ánh xạ specialty→consultation room theo catalog/version/shift; bỏ fallback cứng `CL-201`. | Property test mọi specialty có ≥1 room hợp lệ hoặc trả lỗi nghiệp vụ rõ; 0 assignment sai specialty; audit mapping version. |
| P0-3 | Frontend + API | API trả candidate doctor đã lọc; UI chỉ hiển thị candidate hợp lệ và reason nếu không có. Server tái kiểm tra, không tin UI. | UI/API contract test; request doctor sai specialty trả 409/422; 0 bypass bằng gọi API trực tiếp. |
| P0-4 | Ops UI + Backend | Thêm `confirm_arrival` cho queue group đang `queued`, actor/room/shift scoped; idempotent. | Transition test queued→arrived; double click không cấp số mới; actor sai room/shift bị 403; event duy nhất. |
| P0-5 | Frontend + Catalog | Dynamic form từ `result_schema_json`; validate type/range/unit/required; abnormal flag theo reference/rule version nhưng cho reviewer override có lý do. | Schema tests cho mọi service; invalid result không lưu; audit raw value/unit/reference/override; bỏ hard-code “bình thường”. |
| P0-6 | Doctor UI | `followup_date` là input ISO date có timezone/business rule; phân biệt review cùng encounter và appointment ngày khác. | Không hard-code; ngày quá khứ/không hợp lệ bị chặn; timezone test; lịch mới có liên kết nguồn. |
| P0-7 | Data + Backend | Một event taxonomy registry/version dùng chung live/synthetic; seed/manifest lấy cùng `dataset_version` từ một source. Migration alias cho vocabulary cũ. | Contract test mọi event thuộc registry; seed/manifest version bằng nhau; unknown event fail CI; migration không mất lineage. |
| P0-8 | Frontend | Đổi nhãn thành “15 tệp CSV + 1 manifest JSON”; manifest không được gọi là dataset CSV thứ 16. | Snapshot/UI test đúng số file; ZIP inventory test 15 `.csv` + 1 `.json`. |

### 17.6. Remediation P1 — chất lượng nghiệp vụ

| ID | Owner gợi ý | Biện pháp đã chốt trong thiết kế | Acceptance criteria |
| --- | --- | --- | --- |
| P1-1 | Product + Security | Walk-in nhận QR/link chứa opaque one-time journey token, TTL và scope encounter; không encode patient ID/PHI. Có quy trình cấp lại/thu hồi. | Token hết hạn/replay/đoán brute-force bị chặn; QR không lộ identifier; audit issue/revoke; accessibility fallback tại quầy. |
| P1-2 | Clinical Ops + Backend | Triage/sinh hiệu live trước điều phối; priority là policy/SOP xác định do người có quyền xác nhận. AI không tự triage. | Required fields/unit/range; audit actor/time; priority reason bắt buộc; urgent path test; model US1–US3 không sửa priority. |
| P1-3 | IAM + Ops | Tách lễ tân/điều dưỡng/kỹ thuật viên/bác sĩ đọc kết quả/dược sĩ; phân công service point theo room+shift. | RBAC matrix + negative tests; người ngoài room/shift không gọi/trả kết quả/phát thuốc; break-glass có audit. |
| P1-4 | Demo engine | Scheduler nền chỉ trong synthetic/demo environment, dùng `result_turnaround_min` + seeded jitter; nhập tay có optimistic lock và hủy job idempotent. | Production flag vô hiệu; restart không trả trùng; manual result thắng theo policy; clock/test deterministic. |
| P1-5 | Patient UI | Hiển thị `x/y`, expected return p50/p90, last-updated và uncertainty/fallback; không dùng ETA stale. | Progress khớp task state; stale badge; accessibility test; ETA lỗi vẫn hiển thị quy trình chứ không chặn ca. |
| P1-6 | Frontend + Facilities | Floor plan SVG hoặc graph node–edge version hóa, accessible node, elevator/stairs, closure; highlight current/next route. | Mọi room active nối graph; shortest-path/accessible-path test; closure replan; text direction fallback. |
| P1-7 | Clinical data | Diagnosis/prescription schema có code/text/version, dose/route/frequency/duration/instruction và electronic confirmation boundary; không tự code bằng LLM. | Validation/unit test; required field; version/audit; export round-trip; vẫn ghi rõ chưa phải ePrescription production. |
| P1-8 | Appointment domain | State machine `booked/rescheduled/cancelled/no_show/late_arrival/checked_in`; reason/actor/effective time; grace period version hóa. | Transition matrix test, idempotency, late/no-show label test, reschedule giữ lineage, không double capacity. |

### 17.7. Remediation P2 — pilot và AI

| ID | Owner gợi ý | Biện pháp đã chốt trong bản 2.0 | Acceptance criteria |
| --- | --- | --- | --- |
| P2-1 | Data governance | Data dictionary cho từng field: owner, type, enum, unit, timezone, nullability, event/available time, sensitivity, retention và schema version. | 100% feature/label trọng yếu có dictionary; CI schema validation; breaking change tạo major version. |
| P2-2 | Data/ML + Ops | US2 ghi decision/exposure log, queue snapshot, graph, shift/equipment và candidate state tại prediction time theo §15.6/§15.10. | Point-in-time replay tái tạo cùng feature; queue episode đầy đủ; freshness SLO; leakage test đạt; không snapshot thì fallback. |
| P2-3 | Product + Scheduling | US1 thu preference window tùy chọn, capacity thật và lifecycle hủy/no-show/late; log toàn candidate exposure. | Không slot ngoài preference/capacity; no-show label version; opt-out; access/subgroup audit; capacity reconciliation. |
| P2-4 | Supply/Facilities | US3 có service–material BOM version, inventory transaction theo lot/unit/expiry, equipment registry, downtime/maintenance/calibration và supplier lead time. | 100% service pilot có BOM/unit; stock ledger cân; downtime episode valid; chỉ khi đạt mới bật material/equipment forecast. |
| P2-5 | Privacy + Data | Export allowlist/pseudonymization, per-query `synthetic_only`, purpose/role, kênh mã hóa, expiry; direct identifiers tách khỏi ML. | 0 name/phone/direct ID trong ML export; canary real row không lọt synthetic ZIP; privacy test/approval và immutable audit. |
| P2-6 | Data/ML | Dashboard data quality + baseline + model gates theo đúng thứ tự US2→US1→US3; model/system card và validation protocol khóa trước test. | Freshness/completeness/leakage/drift/calibration/subgroup/SLO hiển thị; alert owner; promote bị chặn khi gate fail. |
| P2-7 | Architecture | Đặt trigger đo được trước khi scale: concurrent users, write TPS, DB p95 lock, SSE connections, queue latency, data volume/recovery objective. | Load test vượt trigger mới tách service/PostgreSQL/message broker; migration/rollback plan và parity test. Không rewrite chỉ vì dự đoán. |

P2 bổ sung bắt buộc cho AI: statistical analysis plan; temporal locked test; subgroup audit store tách feature store; synthetic fidelity/privacy report; shadow + human-factors + pilot prospective; external validation trước tuyên bố multi-site; drift/stop/rollback drill. Các nội dung này được đặc tả tại §9, §14–§16 và §18.1.

### 17.8. Remediation rủi ro trước dữ liệu thật

| ID | Owner gợi ý | Biện pháp | Acceptance criteria trước real data |
| --- | --- | --- | --- |
| R-1 | DevOps + Security | Profile production không import seed/demo account; xóa/disable `demo123`; password parser fail-closed. | Production boot test không demo data/account; malformed hash trả 401 không 500; secret scan đạt. |
| R-2 | Data + Security | Enforce row-level `is_synthetic`/source filter trong repository layer, không dựa manifest; test canary real row. | Canary không xuất hiện ở bất kỳ CSV/event endpoint/log nào; query review coverage 100%. |
| R-3 | Security/IAM | CSRF, rate-limit, login audit, MFA/SSO nếu có, RBAC khoa–phòng–shift, secret rotation, secure cookie/session. | Threat model + pentest; negative authorization suite; rotation/expiry test; audit immutable và alert brute force. |
| R-4 | Backend/DB | Queue ticket cấp trong transaction/sequence; unique `(queue, business_day, number)`; idempotency key và retry. | Concurrency stress không duplicate/lost ticket; retry trả cùng result; deadlock/timeout trong SLO. |
| R-5 | Platform/Data | UTC storage + timezone display, NTP/clock monitor, business-day policy, hot-index và retention/partition plan. | Timestamp contract test DST/timezone; clock-skew alert; query p95 đạt SLO ở target volume. |
| R-6 | Backend/DB | State transition service trung tâm + DB constraint/enum; dependency DAG validation; mutation và event atomic. | Exhaustive/property tests 100%; cycle insert bị chặn; không state mutation thiếu event. |
| R-7 | IAM/Ops | Role split và room/shift assignment như P1-3; least privilege + break-glass. | RBAC matrix ký duyệt; 0 cross-room/shift operation trong negative suite; quarterly access review. |
| R-8 | Privacy/Observability | Structured logging redaction, PHI allowlist, exception sanitizer, encrypted analytics, DLP scan và access audit. | Synthetic canary identifiers bị DLP bắt; 0 direct identifier trong sample log/export/error; incident workflow diễn tập. |
| R-9 | Frontend/Platform | SSE dùng event ID, reconnect/backoff/replay window và client dedupe; hoặc polling có ETag/cursor/rate limit. | Disconnect/reconnect không mất/nhân đôi state; tab-count/load test; server resource cap và fallback polling. |
| R-10 | Domain/Data | Taxonomy `consultation/laboratory/imaging/functional_test/pharmacy/...`, service subtype/catalog version; migration map từ `lab`. | Migration round-trip; mọi service có type hợp lệ; UI/queue/export không vỡ; model feature dùng taxonomy version. |

### 17.9. Definition of Done cho từng remediation

Một mục chỉ chuyển sang `ĐÃ TRIỂN KHAI` khi có đồng thời: code/migration; automated positive + negative + concurrency/security test phù hợp; audit/event/data-contract update; user-facing acceptance test; monitoring/rollback; và liên kết commit/release trong bảng này. Bản tài liệu hiện tại hoàn tất **thiết kế**, không giả lập bằng chứng implementation.

## 18. Kiểm thử hiện có và tiêu chí chấp nhận

Repository hiện có 10 backend tests, bao phủ:

- Full flow từ lịch hẹn tới nhận thuốc.
- Session/SSE unauthorized.
- Điều phối không lặp.
- Không lưu khám trước khi gọi và xác nhận vào phòng.
- Gom `CBC + GLU` cùng phòng, chung số, kết quả riêng.
- Ba phòng cho bốn chỉ định `CBC + GLU + XRAY + USABD`.
- Chọn phòng không hợp lệ bị từ chối.
- Route selection tự vào queue.
- Hàng chờ bỏ qua stale ticket.
- Sau perform, lựa chọn phòng tiếp theo không bị ghi đè.
- Gọi → vào phòng và gọi → vắng hai lần.
- Follow-up chỉ mở khi đủ mọi kết quả.
- Event thứ tự và CSV/ZIP export.
- Production bắt buộc session secret.
- Seed 500 ca, quan hệ hợp lệ, event tăng dần, edge case và idempotency.

Kết quả kiểm chứng ngày 18/07/2026:

- Chạy pytest theo cấu hình mặc định: **10 passed**; 21 warning từ API startup FastAPI/Starlette đã deprecated. Lần kiểm chứng gần nhất có thêm một `PytestCacheWarning` do quyền ghi `.pytest_cache`, không ảnh hưởng kết quả test.
- Nếu ép `SMART_HOSPITAL_SEED_HISTORY=0` cho toàn suite: **9 passed, 1 failed** ở `test_complete_outpatient_queue_flow`, vì ZIP được gắn `synthetic_only=true` nhưng ca vừa tạo bằng tài khoản demo không được coi là synthetic, làm `events.csv` bằng 0. Cấu hình mặc định có 500 ca seed nên che khuất bất nhất này. Cần chốt rõ demo live có phải synthetic hay không và sửa test/export theo cùng một contract.
- Frontend lint exit 0 với 3 warning Fast Refresh trong component UI; production build exit 0.

Frontend chưa có test component/E2E được lưu trong repo. Browser manual verification đã được thực hiện trong quá trình phát triển, nhưng chưa thành test có thể chạy lại tự động.

### 18.1. Kiểm thử AI cần bổ sung

Mười backend test hiện có là bằng chứng cho software flow, **không phải** bằng chứng model performance, calibration, fairness hoặc safety. Trước khi có model thật cần thêm:

| Suite | Nội dung | Hard gate |
| --- | --- | --- |
| Data contract | Schema/unit/timezone/event order, point-in-time join, label SQL, train/test isolation, future-sentinel leakage | 0 critical error/leakage. |
| Synthetic | Constraint, fidelity, rare coverage, TSTR, exact/near duplicate, membership/attribute inference | Đạt toàn bộ §9.8; synthetic không vào test. |
| Component model | Temporal backtest, baseline/challenger, calibration, OOD/risk–coverage, subgroup, latency/cost | Đạt §14.12 với 95% CI. |
| Rule/optimizer | Exhaustive/property test candidate eligibility, dependency, preparation, accessibility, capacity, route stability | 0 hard-constraint violation. Với 0 lỗi trong `n`, vẫn báo upper 95% bound xấp xỉ `3/n`. |
| End-to-end replay | Predictors + solver + policy + UI trên lịch sử và simulator chưa thấy | Primary outcome tốt hơn baseline, không spillover/subgroup harm quá margin. |
| Prospective shadow | Live feature/prediction, không hiển thị/tác động | 4–8 tuần; 0 unsafe output; SLO, coverage, drift đạt. |
| Human factors | Appropriate reliance, model sai có chủ đích, uncertainty, override/fallback | 0 critical use error do thiết kế; override/fallback thành công. |
| Pilot | Protocol/endpoint/margin/stop rule đăng ký trước; stepped-wedge/cluster/time control nếu khả thi | Superiority hoặc non-inferiority theo SAP; safety/fairness gate đạt. |
| Resilience/security | Model/feature store/LLM vendor outage, stale cache, rollback, prompt injection nếu có RAG, ACL/PHI leakage | Fallback không gián đoạn queue; 0 ACL/PHI/hard-rule violation. |

### 18.2. Fairness/non-inferiority

Audit tối thiểu theo tuổi, giới nếu hợp pháp/phù hợp, khu vực/khoảng cách, mobility/accessibility, ngôn ngữ/mức tiếp cận số, appointment/walk-in, kênh đặt, priority, khoa/ca/site và intersection khi đủ mẫu. Báo MAE/bias/coverage, wait/visit/walking burden, slot access, no-show/override/completion và **benefit so với cùng baseline**.

Không subgroup nào được xấu hơn heuristic quá margin `Δfair` khóa trước test. Báo absolute gap, ratio và 95% CI; “không có ý nghĩa thống kê” không đủ để kết luận công bằng. Nhóm ít mẫu dùng hierarchical shrinkage/period dài hơn và gắn `insufficient_evidence`, không che bằng average toàn hệ thống.

### 18.3. Release artifacts bắt buộc

- Validation protocol + statistical analysis plan và locked primary endpoint.
- Dataset card, label/feature spec, leakage report và synthetic report.
- Model card cho từng predictor; system card cho pipeline/optimizer/UI.
- Temporal/external/subgroup/calibration/human-factors report.
- Threat/privacy/regulatory-classification memo và hazard log.
- Monitoring dashboard, on-call owner, stop rule, signed approval, rollback drill và immutable artifacts.

Thiếu một artifact bắt buộc thì release gate fail, kể cả metric trung bình rất tốt.

## 19. Các quyết định cần xác nhận cho giai đoạn tiếp theo

Các câu hỏi này không cản trở tài liệu hiện tại, nhưng sẽ thay đổi thiết kế tiếp theo:

1. Sau hackathon, sản phẩm vẫn là demo synthetic hay hướng tới pilot với bệnh viện thật?
2. Walk-in sẽ nhận tài khoản bằng OTP, QR/mã ca tạm thời hay chỉ dùng màn hình tại viện?
3. Chính sách ưu tiên queue cụ thể cho cấp cứu, trẻ em, người cao tuổi, thai phụ, người khuyết tật và lịch hẹn là gì?
4. Thanh toán cận lâm sàng diễn ra trước từng dịch vụ, gom một lần, hay quyết toán cuối ca?
5. Kết quả phải qua các vai trò nào: kỹ thuật viên nhập, bác sĩ chuyên khoa xác nhận, rồi mới “ready”?
6. Nếu vắng lần hai, người bệnh được tự chọn vào lại ngay hay phải nhân viên mở lại?
7. Bệnh viện chấp nhận cloud model trên dữ liệu **không PHI** hay yêu cầu toàn bộ model/generator on-prem? Ai chịu trách nhiệm kiểm tra license và data residency?
8. Primary endpoint và minimum meaningful effect cho US2/US1/US3 là gì; `Δfair`, no-show/access non-inferiority margin và stop rule do ai phê duyệt?
9. Route optimizer có được giữ reservation TTL/projected load để tránh dồn hàng hay chỉ hiển thị gợi ý không giữ chỗ?
10. Có thể thu thập bao nhiêu tháng dữ liệu thật và có site external holdout không? Nếu chưa đủ, dự án có chấp nhận giữ model ở research/shadow không?
11. Tỷ trọng giữa p90 completion, quãng đường, continuity và load balancing trong objective được SOP phê duyệt thế nào?
12. Quy trình model/system card, privacy impact, legal classification, human-factors, release approval, on-call và rollback thuộc owner nào?

Phạm vi AI đã chốt: single-site, synthetic-only cho demo; ưu tiên **US2 → US1 → US3**; không triển khai clinical decision support. TabPFN-3, Chronos-2, TFT/CatBoost challenger, TabDiff/REaLTabFormer/TimeDP và GPT-5.6 cho synthetic text là **candidate kiến trúc**, chưa phải model đã mua license, huấn luyện hoặc nghiệm thu.

## 20. Nguồn tham khảo

### 20.1. Nghiệp vụ, pháp lý và quản trị y tế

- [Bộ Y tế — giải thích Quyết định 1313/QĐ-BYT và bốn bước khám ngoại trú](https://moh.gov.vn/bo-truong-tra-loi-cu-tri-va-dai-bieu-quoc-hoi/-/asset_publisher/ukP8Pc2PcXiG/content/ve-kham-chua-benh-vien-phi-y-uc?inheritRedirect=false)
- [Quyết định 1313/QĐ-BYT — bản PDF quy trình khám tại Khoa Khám bệnh](https://bvyhoccotruyenhatinh.vn/images/vanban/QD1313BYT%20%281%29.pdf)
- [Bộ Y tế — rà soát, chấn chỉnh quy trình khám bệnh năm 2023](https://moh.gov.vn/tin-lien-quan/-/asset_publisher/vjYyM7O9aWnX/content/ra-soat-chan-chinh-quy-trinh-kham-benh-va-an-ninh-trat-tu-tai-benh-vien)
- [Luật Khám bệnh, chữa bệnh số 15/2023/QH15 — Cơ sở dữ liệu quốc gia về VBPL](https://vbpl.vn/botuphap/Pages/vbpq-toanvan.aspx?ItemID=168125)
- [Thông tư 13/2025/TT-BYT — hướng dẫn triển khai hồ sơ bệnh án điện tử](https://vbpl.vn/boyte/Pages/vbpq-toanvan.aspx?ItemID=178219)
- [Thông tư 26/2025/TT-BYT — đơn thuốc và kê đơn thuốc hóa dược, sinh phẩm trong điều trị ngoại trú](https://vbpl.vn/boyte/Pages/vbpq-toanvan.aspx?ItemID=179735)
- [Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15](https://vbpl.vn/TW/Pages/ivbpq-luocdo.aspx?ItemID=179252)
- [Nghị định 356/2025/NĐ-CP — quy định chi tiết một số điều và biện pháp thi hành Luật Bảo vệ dữ liệu cá nhân](https://vbpl.vn/bocongan/Pages/vbpq-toanvan.aspx?ItemID=187276)
- [Bộ Y tế — yêu cầu bảo mật, toàn vẹn và sẵn sàng khi chia sẻ dữ liệu y tế](https://moh.gov.vn/tin-tong-hop/-/asset_publisher/k206Q9qkZOqn/content/moi-ket-noi-va-chia-se-du-lieu-y-te-phai-bao-am-tinh-bao-mat-toan-ven)
- [WHO — Ethics and governance of artificial intelligence for health](https://www.who.int/publications/i/item/9789240029200)
- [WHO — Regulatory considerations on AI for health](https://www.who.int/news/item/19-10-2023-who-outlines-considerations-for-regulation-of-artificial-intelligence-for-health)

### 20.2. Model dự báo, xếp hạng và tối ưu

- [TabPFN-3 — technical report (2026)](https://arxiv.org/abs/2605.13986)
- [TabPFN-3 — model card, intended use, giới hạn và license](https://huggingface.co/Prior-Labs/tabpfn_3)
- [TabPFN v2 — Nature: accurate predictions on small tabular data](https://www.nature.com/articles/s41586-024-08328-6)
- [Chronos-2 — Amazon Science: multivariate, covariate-informed probabilistic forecasting](https://www.amazon.science/blog/introducing-chronos-2-from-univariate-to-universal-forecasting)
- [Chronos-2 — technical report](https://arxiv.org/abs/2510.15821)
- [Temporal Fusion Transformers — interpretable multi-horizon forecasting](https://research.google/pubs/temporal-fusion-transformers-for-interpretable-multi-horizon-time-series-forecasting/)
- [Moirai 2.0 — on-prem time-series foundation model challenger](https://arxiv.org/abs/2511.11698)
- [Google OR-Tools — CP-SAT](https://developers.google.com/optimization/cp/cp_solver)
- [Google OR-Tools — routing](https://developers.google.com/optimization/routing)
- [Conformalized Quantile Regression — NeurIPS](https://proceedings.neurips.cc/paper_files/paper/2019/hash/5103c3584b063c431bd1268e9b5e76fb-Abstract.html)

### 20.3. Sinh và đánh giá dữ liệu tổng hợp

- [TabDiff — ICLR 2025: mixed-type diffusion for tabular generation](https://proceedings.iclr.cc/paper_files/paper/2025/hash/5c882988ce5fac487974ee4f415b96a9-Abstract-Conference.html)
- [REaLTabFormer — relational and tabular data generation](https://arxiv.org/abs/2302.02041)
- [TimeDP — diffusion model cho synthetic time series](https://arxiv.org/abs/2501.05403)
- [NIST Synthetic Data Test Drive — utility/privacy evaluation](https://pages.nist.gov/HLG-MOS_Synthetic_Data_Test_Drive/)
- [NIST SP 800-226 — evaluating differential privacy guarantees](https://www.nist.gov/publications/guidelines-evaluating-differential-privacy-guarantees)
- [KDD 2025 — Synthetic Tabular Data: Methods, Attacks and Defenses](https://arxiv.org/abs/2506.06108)
- [Membership Inference Attacks against Machine Learning Models](https://www.ieee-security.org/TC/SP2017/papers/313.pdf)
- [OpenAI — GPT-5.6 Sol model card](https://developers.openai.com/api/docs/models/gpt-5.6-sol)
- [OpenAI — GPT-5.6 Terra model card](https://developers.openai.com/api/docs/models/gpt-5.6-terra)

### 20.4. Validation, reporting và quản trị rủi ro AI

- [IMDRF N88 — Good Machine Learning Practice, bản cuối 2025](https://www.imdrf.org/sites/default/files/2025-01/IMDRF_AIML%20WG_GMLP_N88%20Final_0.pdf)
- [TRIPOD+AI — BMJ 2024](https://www.bmj.com/content/385/bmj-2023-078378)
- [DECIDE-AI — early-stage clinical evaluation of AI decision support](https://www.nature.com/articles/s41591-022-01772-9)
- [FDA — Good Machine Learning Practice guiding principles](https://www.fda.gov/medical-devices/software-medical-device-samd/good-machine-learning-practice-medical-device-development-guiding-principles)
- [FDA/MHRA — transparency for machine-learning-enabled medical devices](https://www.fda.gov/medical-devices/software-medical-device-samd/transparency-machine-learning-enabled-medical-devices-guiding-principles)
- [NIST AI Risk Management Framework 1.0](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10)

Các nguồn pháp lý dùng để định hướng nghiệp vụ và nhận diện khoảng trống, không phải xác nhận MVP hiện tuân thủ. Paper/model card chỉ hỗ trợ lựa chọn candidate; benchmark công bố không thay thế temporal/external validation trên dữ liệu của bệnh viện.

## 21. Bản đồ từ yêu cầu sang code

| Yêu cầu | Nơi triển khai chính |
| --- | --- |
| Session auth và role | `backend/app.py`: `SessionMiddleware`, `user_from_request()`, `require()`; `frontend/src/App.tsx`: `Login`, `App` |
| Đặt lịch/gợi ý slot | `appointment_suggestions()`, `create_appointment()`; `PatientView` |
| Walk-in/check-in/pay | `create_walk_in()`, `check_in()`, `pay()`; `OpsView`, `PatientView` |
| Điều phối | `assign()`; tab Tiếp đón |
| Queue và số chờ | `join_queue()`, `call_task()`, `start_task()`, `miss_task()` |
| Gom dịch vụ theo phòng | `task_group()`, `destination_groups()`; `groupLabTasks()` |
| Gợi ý route | `queue_wait_minutes()`, `destination_groups()`, `select_route()` |
| Chỉ định catalog | `service_catalog()`, `save_clinical()`; `DoctorView` |
| Result/follow-up | `record_result()`, `refresh_ready_tasks()` |
| Kê đơn/nhà thuốc | nhánh final của `save_clinical()`, `complete_task()` |
| Realtime | `event_stream()`; ba `EventSource` trong frontend |
| Event/export | `event()`, `transition()`, `export_events()`, `export_datasets()` |
| Synthetic data | `backend/mock_data.py` |
| Invariant tests | `backend/tests/test_flow.py`, `test_service_groups.py`, `test_mock_data.py` |

### 21.1. Module mục tiêu chưa tồn tại trong repository

| Module đề xuất | Trách nhiệm | Trạng thái |
| --- | --- | --- |
| `data_contracts/` | Schema/event/feature/label registry, dictionary, compatibility và quality tests | Kiến trúc đích |
| `ai/features/` | Point-in-time feature views và offline–online parity | Kiến trúc đích |
| `ai/training/` | Temporal backtest, candidate benchmark, calibration, synthetic isolation | Kiến trúc đích |
| `ai/models/` | Wrapper TabPFN/Chronos/TFT/CatBoost, artifact/license metadata | Kiến trúc đích |
| `ai/optimizer/` | Eligibility, objective, CP-SAT/routing, congestion/replan và heuristic fallback | Kiến trúc đích |
| `ai/serving/` | Decision API, online cache, OOD/abstention, decision/exposure audit | Kiến trúc đích |
| `ai/monitoring/` | Data/performance/calibration/fairness/SLO/safety drift và rollback | Kiến trúc đích |
| `synthetic/` | Simulator, TabDiff/REaLTabFormer/TimeDP, LLM text sandbox, privacy/utility report | Kiến trúc đích |

Tên module là gợi ý cấu trúc, không phải bằng chứng file đã tồn tại. Khi triển khai có thể điều chỉnh theo repository nhưng phải giữ ranh giới trách nhiệm và test contract tương đương.
